"""Authoring engine: inspect -> classify -> plan -> candidates -> AI -> recipe.

The engine is deterministic unless an ``AgentClient`` is supplied.  Provider
failure, a malformed response or a failed hard gate leaves the candidates
intact and marks the asset ``needs_review``.  Approval is always explicit.
"""

from __future__ import annotations

import json
import os
import shutil
import tempfile

from . import AUTHOR_VERSION
from .candidates import (eligible_candidate, generate_candidates)
from .classify import (classify_evidence, merge_ai_classification,
                       plan_policy)
from .evidence import evidence_hash, inspect_asset
from .providers import AgentCall, AgentClient, NullProvider
from .recipes import approve_recipe, make_author_recipe, write_recipe
from .regions import (normalize_regions, optimizer_boxes,
                      optimizer_constraints, save_regions)
from .schemas import REQUEST_VERSION, sha256_json, validate_request


class AuthoringError(RuntimeError):
    pass


def _write_json(value, path: str) -> str:
    os.makedirs(os.path.dirname(os.path.abspath(path)) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(value, handle, indent=2, sort_keys=True)
        handle.write("\n")
    return path


def _read_json(path: str, default=None):
    if not os.path.isfile(path):
        return default
    with open(path, "r", encoding="utf-8") as handle:
        return json.load(handle)


def _candidate_request_entry(candidate: dict) -> dict:
    gates = candidate.get("hard_gates") or {}
    eligible = candidate.get("status") == "validated" and all(gates.values())
    return {
        "candidate_id": candidate.get("candidate_id"),
        "status": "validated" if eligible else "failed",
        "ratio": candidate.get("ratio"),
        "score": candidate.get("score"),
        "rank": candidate.get("rank"),
        "metrics": candidate.get("metrics") or {},
        "hard_gates": gates,
        "validation_status": (candidate.get("validation") or {}).get(
            "status"),
        "views": candidate.get("views") or [],
    }


def build_request(session, job: dict, evidence: dict, classification: dict,
                  policy: dict, candidate_result: dict,
                  regions: list[dict]) -> dict:
    region_hash = sha256_json(regions)
    request = {
        "request_version": REQUEST_VERSION,
        "asset_id": job["asset_id"],
        "kind": job["kind"],
        "source_sha256": evidence["source"]["sha256"],
        "normalized_asset_hash": evidence["normalized_asset_hash"],
        "target": dict(session.target),
        "classification": {
            "suggested": classification["category"],
            "confidence": classification["confidence"],
            "evidence": classification.get("evidence", []),
        },
        "metrics": evidence.get("metrics") or {},
        "views": evidence.get("views") or [],
        "candidates": [_candidate_request_entry(candidate)
                       for candidate in candidate_result.get("candidates")
                       or []],
        "constraints": {
            "policy": policy,
            "regions": regions,
            "region_hash": region_hash,
            "tool_version": AUTHOR_VERSION,
            "target": dict(session.target),
        },
        "allowed_decisions": [],
    }
    if candidate_result.get("eligible"):
        request["allowed_decisions"].append("select_candidate")
    request["allowed_decisions"].extend(["preserve", "request_review"])
    return request


def _candidate_cache_matches(path: str, expected: dict) -> bool:
    value = _read_json(path)
    return isinstance(value, dict) and value == expected


def _generate_or_load_candidates(session, job: dict, policy: dict,
                                 regions: list[dict], limits: dict,
                                 force: bool = False) -> dict:
    out_dir = session.candidate_dir(job["asset_id"])
    inputs = {
        "source_sha256": job["source_sha256"],
        "profile": policy.get("profile"),
        "category": policy.get("category"),
        "regions_sha256": sha256_json(regions),
        "limits": limits,
        "tool_version": AUTHOR_VERSION,
        "target": session.target,
    }
    inputs_path = os.path.join(out_dir, "_inputs.json")
    result_path = os.path.join(out_dir, "candidates.json")
    if not force and os.path.isfile(result_path) and \
            _candidate_cache_matches(inputs_path, inputs):
        cached = _read_json(result_path)
        if isinstance(cached, dict):
            cached["from_cache"] = True
            return cached
    result = generate_candidates(
        job["local_path"], job["kind"], out_dir, policy,
        regions=regions, limits=limits)
    result["from_cache"] = False
    _write_json(inputs, inputs_path)
    return result


def _default_decision(candidate_result: dict) -> dict:
    eligible = candidate_result.get("eligible") or []
    if not eligible:
        return {"decision": "request_review", "candidate_id": None,
                "reason": "no candidate passed deterministic hard gates"}
    return {"decision": "select_candidate", "candidate_id": eligible[0],
            "reason": "deterministic ranking fallback; human approval still "
                      "required"}


def _operations_for_candidate(candidate: dict) -> list[dict]:
    operations = [{"type": "simplify",
                   "settings": dict(candidate.get("settings") or {})}]
    return operations


def _verify_model_recipe(source: str, recipe: dict, output_sha: str,
                         game: str = "") -> dict:
    """Reapply the recipe from source and compare the produced bytes."""
    from niflod.recipes import apply_recipe
    from niflod.exporter import export_model
    from niflod.importer import import_nif
    from niflod.model import sha256_file

    temp = tempfile.mkdtemp(prefix="ce-author-verify-")
    try:
        model = import_nif(source, game=game)
        optimized, info = apply_recipe(model, recipe, source_path=source)
        path = os.path.join(temp, os.path.basename(source))
        export_model(optimized, source, path)
        produced = sha256_file(path)
        return {
            "status": "passed" if produced == output_sha else "failed",
            "output_sha256": produced,
            "expected_sha256": output_sha,
            "warnings": list(info.get("warnings") or []),
        }
    except Exception as exc:  # noqa: BLE001
        return {"status": "failed", "errors": [str(exc)]}
    finally:
        shutil.rmtree(temp, ignore_errors=True)


def _verify_texture_recipe(source: str, recipe: dict, candidate: dict,
                           game: str = "") -> dict:
    from niflod.texture.recipes import apply_texture_recipe

    temp = tempfile.mkdtemp(prefix="ce-author-texverify-")
    try:
        path = os.path.join(temp, "recipe.json")
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(recipe, handle)
        report = apply_texture_recipe(source, path, temp, game=game)
        produced = report.get("output_sha256")
        expected = (candidate.get("export") or {}).get("sha256")
        return {
            "status": "passed" if produced == expected else "needs_review",
            "output_sha256": produced,
            "expected_sha256": expected,
            "warnings": list(report.get("warnings") or []),
            "note": "texture output encoding may differ; review required "
                    "when the hash differs",
        }
    except Exception as exc:  # noqa: BLE001
        return {"status": "failed", "errors": [str(exc)]}
    finally:
        shutil.rmtree(temp, ignore_errors=True)


def _texture_operations(candidate: dict) -> list[dict]:
    width, height = candidate.get("resolution") or [None, None]
    operations = []
    if width and height:
        operations.append({"type": "resize", "width": int(width),
                           "height": int(height), "semantic":
                           candidate.get("semantic", "diffuse")})
        operations.append({"type": "generate_mipmaps"})
    return operations


def run_asset(session, asset_id: str, *, client: AgentClient | None = None,
              no_ai: bool = False, human_only: bool = False,
              force: bool = False, category_override: str | None = None,
              runtime_limit_s: float | None = None) -> dict:
    from .classify import plan_policy

    job = session.job(asset_id)
    if job is None:
        raise AuthoringError(f"unknown asset {asset_id!r}")
    if not os.path.isfile(job.get("local_path") or ""):
        raise AuthoringError(f"source is missing: {job.get('local_path')}")
    session.update_job(asset_id, status="running", error="")
    evidence_dir = session.evidence_dir(asset_id)
    try:
        evidence = inspect_asset(job["local_path"], evidence_dir,
                                 game=session.target.get("game", ""))
    except Exception as exc:  # noqa: BLE001
        session.update_job(asset_id, status="failed", error=str(exc))
        session.set_asset_state(asset_id, "failed", actor="engine",
                                payload={"error": str(exc)},
                                job_status="failed")
        return {"asset_id": asset_id, "status": "failed", "error": str(exc)}
    session.write_json(asset_id, "evidence.json", evidence)

    classification = classify_evidence(evidence)
    if category_override:
        classification["category"] = category_override
        classification["suggested"] = category_override
        classification["source"] = "human"
        classification["requires_review"] = False
    policy = plan_policy(classification["category"], job["kind"],
                         classification)
    regions = normalize_regions(
        [{"type": "bbox", "name": name, "space": "model",
          "bbox": [0, 0, 0, 0], "confidence": 1.0, "source": "deterministic",
          "constraint_only": True}
         for name in _default_regions(policy, job["kind"])])
    session.write_json(asset_id, "classification.json", classification)
    session.write_json(asset_id, "policy.json", policy)
    save_regions(regions, os.path.join(session.asset_dir(asset_id),
                                       "regions.json"))
    session.update_job(asset_id, category=policy["category"],
                       estimated_cost=int(
                           (evidence.get("metrics") or {}).get(
                               "triangles_before") or 0))

    limits = {key: session.config.get(key) for key in (
        "max_candidates", "max_runtime_s", "max_output_bytes",
        "max_retries", "max_ai_requests") if key in session.config}
    limits = {key: value for key, value in limits.items() if value is not None}
    if runtime_limit_s is not None and runtime_limit_s > 0:
        limits["max_runtime_s"] = min(
            float(limits.get("max_runtime_s") or runtime_limit_s),
            float(runtime_limit_s))
    candidate_result = _generate_or_load_candidates(
        session, job, policy, regions, limits, force=force)
    session.write_json(asset_id, "candidates.json", candidate_result)

    if candidate_result.get("status") == "preserved":
        reason = candidate_result.get("reason", "preserved by policy")
        # Preserving an unsupported asset is a successful, terminal outcome,
        # not a failed optimization.  The review UI can then show the reason
        # and the asset remains usable as-is.
        session.set_asset_state(asset_id, "needs_review", actor="engine",
                                payload={"reason": reason,
                                         "disposition": "preserved"},
                                job_status="preserved")
        return {"asset_id": asset_id, "status": "preserved",
                "classification": classification, "policy": policy,
                "reason": reason, "candidates": candidate_result}

    request = build_request(session, job, evidence, classification, policy,
                            candidate_result, regions)
    request_report = validate_request(request)
    if request_report["errors"]:
        session.update_job(asset_id, status="failed",
                           error="; ".join(request_report["errors"]))
        return {"asset_id": asset_id, "status": "failed",
                "errors": request_report["errors"]}
    request_path = session.write_json(asset_id, "request.json", request)
    request_sha = sha256_json(request)

    call = AgentCall(ok=False, operation="rank_candidates")
    decision = None
    ai_error = ""
    regions_changed = False
    use_ai = (not no_ai and not human_only and client is not None
              and not isinstance(getattr(client, "agent", None), NullProvider))
    cache_config = (client.agent.config if use_ai else None)
    cache_key = None
    if use_ai:
        cache_key = session.cache_key(
            source_sha256=evidence["source"]["sha256"],
            normalized_hash=evidence["normalized_asset_hash"],
            settings={"candidates": [c.get("candidate_id")
                                     for c in candidate_result.get(
                                         "candidates") or []],
                      "regions": regions},
            profile=policy.get("profile", ""),
            profile_version=1,
            prompt_version=cache_config.prompt_version,
            model=cache_config.model)
        cached = session.cache_lookup(cache_key)
        if cached and cached.get("request_sha256") == request_sha:
            call = _cached_call(cached)
            decision = cached.get("response")
        else:
            call = client.call("rank_candidates", request)
            if call.ok:
                decision = call.response
                session.cache_store(cache_key, {
                    "request_sha256": request_sha,
                    "call": call.to_dict(),
                    "response": decision,
                })
        session.log("ai_calls.jsonl", call.to_dict())
        if not call.ok:
            ai_error = call.error
    else:
        call.provider = "deterministic"
        call.model = "none"
        call.prompt_version = "none"
        call.request_sha256 = request_sha
        call.attempts = 0

    if decision:
        classification = merge_ai_classification(classification, decision)
        policy = plan_policy(classification["category"], job["kind"],
                             classification)
        session.write_json(asset_id, "classification.json", classification)
        session.write_json(asset_id, "policy.json", policy)
        if decision.get("decision") == "select_candidate" and \
                "simplify" in (policy.get("forbidden_operations") or ()):
            decision = dict(decision)
            decision["decision"] = "request_review"
            decision["candidate_id"] = None
            decision["requires_human_review"] = True
            decision["reasoning_summary"] = (
                str(decision.get("reasoning_summary") or "")
                + " | downgraded to review: policy forbids simplification")
        elif decision.get("decision") == "select_candidate" and \
                candidate_result.get("policy") not in (
                    None, policy.get("category")):
            decision = dict(decision)
            decision["decision"] = "request_review"
            decision["candidate_id"] = None
            decision["requires_human_review"] = True
            decision["reasoning_summary"] = (
                str(decision.get("reasoning_summary") or "")
                + " | downgraded to review: AI changed the category after "
                  "candidate generation")
        raw_regions = decision.get("protected_regions") or []
        if raw_regions:
            merged = normalize_regions(
                [region for region in regions
                 if region.get("source") == "deterministic"] + raw_regions,
                source="ai")
            # AI may only add or refine constraints, never remove existing
            # deterministic protections silently.
            regions = merged
            save_regions(regions, os.path.join(session.asset_dir(asset_id),
                                               "regions.json"))
            new_constraints = optimizer_constraints(regions)
            new_boxes = optimizer_boxes(regions)
            if decision.get("decision") == "select_candidate" and (
                    sorted(new_constraints) != sorted(
                        candidate_result.get("protect_regions") or [])
                    or sorted(new_boxes) != sorted(
                        candidate_result.get("protect_boxes") or [])):
                # The AI added a geometric constraint (flag or box) after
                # candidates were generated. Regenerate so the optimizer
                # actually consumes it; candidate ids carry the same
                # ratio/weight index.
                candidate_result = _generate_or_load_candidates(
                    session, job, policy, regions, limits)
                session.write_json(asset_id, "candidates.json",
                                   candidate_result)
                regions_changed = True
    else:
        fallback = _default_decision(candidate_result)
        decision = {
            "decision": fallback["decision"],
            "candidate_id": fallback["candidate_id"],
            "classification": classification["category"],
            "protected_regions": [],
            "parameters": {},
            "confidence": classification["confidence"],
            "reasoning_summary": fallback["reason"],
            "requires_human_review": True,
            "provider": call.provider,
            "model": call.model,
        }
        session.write_json(asset_id, "decision.json",
                           {"fallback": True, "decision": decision,
                            "ai_error": ai_error})

    decision_path = session.write_json(asset_id, "decision.json", decision)

    if decision.get("decision") == "preserve":
        session.set_asset_state(asset_id, "needs_review", actor="engine",
                                payload={"decision": decision,
                                         "reason": "preserve"},
                                job_status="preserved")
        return {"asset_id": asset_id, "status": "preserved",
                "classification": classification, "decision": decision,
                "decision_path": decision_path}

    if decision.get("decision") == "request_review":
        session.set_asset_state(asset_id, "needs_review", actor="engine",
                                payload={"decision": decision,
                                         "reason": "request_review"},
                                job_status="needs_review")
        return {"asset_id": asset_id, "status": "needs_review",
                "classification": classification, "decision": decision,
                "decision_path": decision_path,
                "candidates": candidate_result}

    candidate = eligible_candidate(candidate_result,
                                   decision.get("candidate_id"))
    if candidate is None:
        session.set_asset_state(
            asset_id, "needs_review", actor="engine",
            payload={"decision": decision,
                     "error": "selected candidate failed hard gates"},
            job_status="needs_review")
        return {"asset_id": asset_id, "status": "needs_review",
                "classification": classification, "decision": decision,
                "error": "selected candidate failed deterministic hard gates",
                "candidates": candidate_result}

    provenance = {
        "tool_version": AUTHOR_VERSION,
        "source_sha256": evidence["source"]["sha256"],
        "normalized_asset_hash": evidence["normalized_asset_hash"],
        "target": dict(session.target),
        "candidate_id": candidate["candidate_id"],
        "profile": policy.get("profile"),
        "category": policy.get("category"),
        "candidate_policy": candidate_result.get("policy"),
        "protected_regions": regions,
        "regions_changed_after_decision": regions_changed,
        "evidence_sha256": evidence_hash(evidence),
        "decision": decision,
        "ai": call.to_dict(),
        "candidate_hard_gates": candidate.get("hard_gates") or {},
    }
    # Model candidates carry "validation"; texture candidates carry the same
    # verdict under "acceptance" — without this mapping a texture recipe can
    # never reach validation_result.status == "passed" and can never be
    # approved or exported.
    validation = dict(candidate.get("validation")
                      or candidate.get("acceptance") or {})
    operations = (_operations_for_candidate(candidate)
                  if job["kind"] == "model"
                  else _texture_operations(candidate))
    recipe = make_author_recipe(
        asset_id=asset_id, kind=job["kind"], source=job["source"],
        source_sha256=evidence["source"]["sha256"],
        normalized_asset_hash=evidence["normalized_asset_hash"],
        game=session.target.get("game", ""),
        platform=session.target.get("platform", ""),
        policy=policy, operations=operations,
        metrics=candidate.get("metrics") or {},
        validation=validation, regions=regions,
        provenance=provenance, candidate_id=candidate["candidate_id"],
        output_sha256=(candidate.get("export") or {}).get("sha256", ""),
        state="generated", review_actor=decision.get("provider", ""),
        semantic=candidate.get("semantic", ""),
        text_regions=(evidence.get("metrics") or {}).get(
            "text_indicators", {}).get("regions") or [],
        source_resolution=[(evidence.get("metrics") or {}).get("width"),
                           (evidence.get("metrics") or {}).get("height")]
        if job["kind"] == "texture" else None,
        output_extension=os.path.splitext(
            (candidate.get("export") or {}).get("path", ""))[1]
        if job["kind"] == "texture" else "")
    recipe["candidate_id"] = candidate["candidate_id"]

    if job["kind"] == "model":
        verify = _verify_model_recipe(
            job["local_path"], recipe,
            (candidate.get("export") or {}).get("sha256", ""),
            game=session.target.get("game", ""))
    else:
        verify = _verify_texture_recipe(
            job["local_path"], recipe, candidate,
            game=session.target.get("game", ""))
    recipe["deterministic_reapply"] = verify
    hard_ok = (validation.get("status") == "passed"
               and verify.get("status") == "passed")
    if verify.get("status") == "passed":
        target_state = "validated"
    elif verify.get("status") == "needs_review":
        target_state = "needs_review"
    else:
        target_state = "failed"
    if not hard_ok and target_state != "failed":
        target_state = "needs_review"
    if decision.get("requires_human_review") or \
            classification.get("requires_review") or \
            float(decision.get("confidence", 0.0) or 0.0) < 0.7 or \
            ai_error:
        if target_state == "validated":
            target_state = "needs_review"
    recipe["state"] = target_state
    recipe = transition_for_write(recipe, target_state, decision)

    recipe_path = session.recipe_path(asset_id)
    try:
        written = write_recipe(
            recipe, recipe_path, source_path=job["local_path"],
            produced_path=_produced_path(session, asset_id, candidate),
            source_skinned=bool(
                (evidence.get("metrics") or {}).get("skinned")))
    except Exception as exc:  # noqa: BLE001
        session.set_asset_state(asset_id, "failed", actor="engine",
                                payload={"error": str(exc)},
                                job_status="failed")
        return {"asset_id": asset_id, "status": "failed",
                "error": str(exc), "candidate": candidate,
                "recipe": recipe}
    job_status = {"validated": "validated", "needs_review": "needs_review",
                  "failed": "failed"}.get(target_state, "needs_review")
    session.set_asset_state(asset_id, target_state, actor="engine",
                            payload={"decision": decision,
                                     "recipe": os.path.relpath(
                                         recipe_path, session.root)},
                            job_status=job_status)
    return {
        "asset_id": asset_id,
        "status": target_state,
        "classification": classification,
        "policy": policy,
        "regions": regions,
        "candidate": candidate,
        "decision": decision,
        "ai_error": ai_error,
        "recipe": written,
        "reapply": verify,
        "candidates": candidate_result,
    }


def _cached_call(cached: dict) -> AgentCall:
    value = cached.get("call") or {}
    return AgentCall(
        ok=bool(value.get("ok", True)),
        operation=value.get("operation", "rank_candidates"),
        provider=value.get("provider", ""),
        model=value.get("model", ""),
        prompt_version=value.get("prompt_version", ""),
        request_sha256=value.get("request_sha256", ""),
        response_sha256=value.get("response_sha256", ""),
        response=value.get("response"),
        errors=list(value.get("errors") or []),
        warnings=list(value.get("warnings") or []),
        attempts=int(value.get("attempts") or 0),
        error=value.get("error", ""))


def _produced_path(session, asset_id: str, candidate: dict) -> str | None:
    relative = (candidate.get("export") or {}).get("path")
    if not relative:
        return None
    return os.path.join(session.candidate_dir(asset_id), relative)


def _default_regions(policy: dict, kind: str) -> list[str]:
    category = policy.get("category")
    if kind == "model":
        if category in ("building", "weapon", "clutter", "static_prop"):
            return ["outer_silhouette", "hard_edges", "uv_seams"]
        if category == "foliage":
            return ["thin_parts", "outer_silhouette"]
        if category == "sign_text":
            return ["sign_text"]
    return []


def transition_for_write(recipe: dict, target_state: str, decision: dict
                         ) -> dict:
    """Set the initial state without faking a validation transition."""
    value = json.loads(json.dumps(recipe))
    value["state"] = "validated" if target_state == "validated" else (
        "needs_review" if target_state == "needs_review" else "failed")
    value["review"] = {
        "status": {
            "validated": "pending",
            "needs_review": "needs_review",
            "failed": "failed",
        }[value["state"]],
        "author": decision.get("provider", ""),
        "notes": "generated by ce-author; approval is explicit",
    }
    return value


def approve_asset(session, asset_id: str, *, actor: str,
                  notes: str = "") -> dict:
    path = session.recipe_path(asset_id)
    if not os.path.isfile(path):
        raise AuthoringError(f"no recipe for {asset_id!r}")
    with open(path, "r", encoding="utf-8") as handle:
        recipe = json.load(handle)
    recipe = approve_recipe(recipe, actor=actor, notes=notes)
    written = write_recipe(recipe, path)
    session.set_asset_state(asset_id, "approved", actor=actor,
                            payload={"recipe_sha256": written["sha256"],
                                     "notes": notes},
                            job_status="approved")
    return {"asset_id": asset_id, "status": "approved",
            "recipe": recipe, "written": written}


def reject_asset(session, asset_id: str, *, actor: str,
                 reason: str) -> dict:
    path = session.recipe_path(asset_id)
    if os.path.isfile(path):
        with open(path, "r", encoding="utf-8") as handle:
            recipe = json.load(handle)
        from .recipes import transition_recipe
        recipe = transition_recipe(recipe, "failed", actor=actor,
                                   notes=reason)
        write_recipe(recipe, path)
    session.set_asset_state(asset_id, "failed", actor=actor,
                            payload={"reason": reason}, job_status="failed")
    return {"asset_id": asset_id, "status": "failed", "reason": reason}
