"""Bounded, deterministic candidate generation and ranking.

Generation is deterministic: the same source, profile, region constraints and
tool version produce the same candidate IDs, metrics and order.  The AI may
choose a candidate but can never make a failed candidate eligible.  No
candidate is selected merely because it has the smallest triangle count.
"""

from __future__ import annotations

import hashlib
import json
import os
import time

from .classify import SAFE_OPERATIONS
from .regions import optimizer_boxes, optimizer_constraints

DEFAULT_LIMITS = {
    "max_candidates": 6,
    "max_runtime_s": 120.0,
    "max_output_bytes": 8 * 1024 * 1024,
    "max_retries": 1,
    "max_ai_requests": 8,
}

CANDIDATE_RENDER_SIZE = 128

# Documented ranking weights.  Triangle reduction alone is 40%; silhouette,
# normal and UV fidelity make up the rest.  A failed hard gate is never ranked.
RANK_WEIGHTS = {
    "triangle_reduction": 0.40,
    "silhouette": 0.30,
    "normal": 0.15,
    "uv": 0.10,
    "draw_calls": 0.05,
}


class CandidateError(RuntimeError):
    pass


def _limits_object(policy_limits: dict):
    from niflod.validator import ValidationLimits

    known = set(ValidationLimits().__dict__)
    return ValidationLimits(**{key: value for key, value in
                               (policy_limits or {}).items() if key in known})


def _candidate_id(index: int, ratio: float, scale: float) -> str:
    return f"c{index:02d}_r{int(round(ratio * 1000)):04d}_w" \
           f"{int(round(scale * 100)):03d}"


def _score(metrics: dict, limits: dict, draw_calls: int) -> float:
    reduction = float(metrics.get("triangle_reduction") or 0.0)
    silhouette = float(metrics.get("silhouette_error") or 0.0)
    normal = float(metrics.get("normal_error") or 0.0)
    uv = float(metrics.get("uv_error") or 0.0)
    sil_limit = max(float(limits.get("max_silhouette_error") or 0.03), 1e-9)
    norm_limit = max(float(limits.get("max_normal_error") or 0.08), 1e-9)
    uv_limit = max(float(limits.get("max_uv_error") or 0.05), 1e-9)
    score = (
        RANK_WEIGHTS["triangle_reduction"] * max(0.0, min(1.0, reduction))
        + RANK_WEIGHTS["silhouette"] * max(
            0.0, 1.0 - silhouette / sil_limit)
        + RANK_WEIGHTS["normal"] * max(0.0, 1.0 - normal / norm_limit)
        + RANK_WEIGHTS["uv"] * max(0.0, 1.0 - uv / uv_limit)
        + RANK_WEIGHTS["draw_calls"] * (1.0 / (1.0 + max(0, draw_calls)))
    )
    return round(score, 6)


def _write_json(value, path: str) -> str:
    os.makedirs(os.path.dirname(os.path.abspath(path)) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(value, handle, indent=2, sort_keys=True)
        handle.write("\n")
    return path


def _sha256_file(path: str) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def generate_model_candidates(source_path: str, out_dir: str, policy: dict,
                              regions=None, limits: dict | None = None,
                              ratios=None, weight_scales=None,
                              game: str = "", render: bool = True,
                              render_size: int = CANDIDATE_RENDER_SIZE
                              ) -> dict:
    from niflod.exporter import export_model
    from niflod.importer import import_nif
    from niflod.metrics import metrics_report, render_metrics
    from niflod.model import sha256_file
    from niflod.optimizer import simplify_model
    from niflod.recipes import load_profile, settings_from_profile
    from niflod.renderer import render_views
    from niflod.validator import validate, validate_exported

    limits = {**DEFAULT_LIMITS, **(limits or {})}
    if policy.get("category") in ("character", "unknown"):
        return {
            "status": "preserved",
            "reason": f"{policy.get('category')} assets are inspect-only",
            "candidates": [], "eligible": [],
        }
    forbidden = set(policy.get("forbidden_operations") or ())
    if "simplify" in forbidden:
        return {
            "status": "preserved",
            "reason": "simplify is forbidden for this policy",
            "candidates": [], "eligible": [],
        }

    profile = load_profile(policy.get("profile") or "static_prop")
    ratios = list(ratios or profile.get("candidate_ratios")
                  or [0.5, 0.4, 0.3])
    scales = list(weight_scales or profile.get("candidate_weight_scales")
                  or [1.0])
    max_candidates = max(1, int(limits["max_candidates"]))
    max_runtime = float(limits["max_runtime_s"])
    max_bytes = int(limits["max_output_bytes"])
    protect = optimizer_constraints(regions or [])
    protect_boxes = optimizer_boxes(regions or [])
    if profile.get("protect_regions"):
        protect = list(dict.fromkeys(
            protect + list(profile["protect_regions"])))

    started = time.monotonic()
    original = import_nif(source_path, game=game, allow_skinned=True)
    source_sha = sha256_file(source_path)
    os.makedirs(out_dir, exist_ok=True)
    baseline = None
    if render:
        baseline = render_views(original, os.path.join(out_dir, "_baseline"),
                               ("front", "three_quarter"), size=render_size,
                               mode="shaded")

    candidates = []
    truncated = False
    index = 0
    for ratio in ratios:
        for scale in scales:
            if len(candidates) >= max_candidates:
                truncated = True
                break
            if time.monotonic() - started > max_runtime:
                truncated = True
                break
            index += 1
            cid = _candidate_id(index, float(ratio), float(scale))
            cdir = os.path.join(out_dir, cid)
            os.makedirs(cdir, exist_ok=True)
            settings = settings_from_profile(
                profile, float(ratio), float(scale),
                protect_regions=protect,
                protect_boxes=protect_boxes)
            simplified, stats = simplify_model(original, settings)
            metrics = metrics_report(original, simplified,
                                     settings=settings.to_dict())
            views = []
            if render and baseline:
                optimized = render_views(
                    simplified, os.path.join(cdir, "views"),
                    ("front", "three_quarter"), size=render_size,
                    mode="shaded")
                metrics.update(render_metrics(baseline, optimized))
                views = [
                    {"name": name,
                     "path": os.path.relpath(result["path"], out_dir)
                     .replace("\\", "/")}
                    for name, result in sorted(optimized.items())
                ]
            output_path = os.path.join(cdir, "output.nif")
            export_error = None
            try:
                export_model(simplified, source_path, output_path)
                exported = validate_exported(
                    output_path, simplified, _limits_object(
                        policy.get("validation_limits")))
                output_bytes = os.path.getsize(output_path)
                output_sha = sha256_file(output_path)
            except Exception as exc:  # noqa: BLE001
                export_error = str(exc)
                exported = {"status": "failed", "errors": [export_error]}
                output_bytes = 0
                output_sha = ""
            if output_bytes > max_bytes:
                export_error = (f"candidate output {output_bytes} bytes "
                                f"exceeds limit {max_bytes}")
            validation = validate(
                original, simplified, metrics,
                limits=_limits_object(policy.get("validation_limits")),
                exported_path=output_path if os.path.isfile(output_path)
                else None,
                source_path=source_path)
            if export_error:
                validation["status"] = "failed"
                validation.setdefault("errors", []).append(export_error)
            gates = {
                "policy_operation_allowed": "simplify" not in forbidden
                and "simplify" in SAFE_OPERATIONS,
                "validation_passed": validation.get("status") == "passed",
                "export_passed": exported.get("status") == "passed",
                "source_hash_unchanged": sha256_file(source_path) == source_sha,
                "output_size_ok": 0 < output_bytes <= max_bytes,
                "output_hash_present": bool(output_sha),
                "material_changes_zero":
                    int(metrics.get("material_changes") or 0) == 0,
            }
            eligible = all(gates.values())
            draw_calls = int(metrics.get("draw_calls_estimate") or 0)
            candidate = {
                "candidate_id": cid,
                "kind": "model",
                "status": "validated" if eligible else "failed",
                "ratio": float(ratio),
                "weight_scale": float(scale),
                "settings": settings.to_dict(),
                "protect_regions": list(protect),
                "protect_boxes": [list(box) for box in protect_boxes],
                "metrics": metrics,
                "validation": validation,
                "export": {
                    "path": os.path.relpath(output_path, out_dir)
                    .replace("\\", "/"),
                    "sha256": output_sha,
                    "bytes": output_bytes,
                },
                "views": views,
                "stats": stats,
                "hard_gates": gates,
                "score": _score(metrics, policy.get("validation_limits") or {},
                                draw_calls) if eligible else None,
                "rank": None,
            }
            _write_json(candidate, os.path.join(cdir, "candidate.json"))
            candidates.append(candidate)
        if truncated:
            break

    eligible = [candidate for candidate in candidates
                if candidate["status"] == "validated"]
    ranked = sorted(eligible, key=lambda item: (-float(item["score"] or 0.0),
                                                item["candidate_id"]))
    for rank, candidate in enumerate(ranked, start=1):
        candidate["rank"] = rank
    result = {
        "status": "ok",
        "asset_kind": "model",
        "policy": policy.get("category"),
        "profile": profile.get("name"),
        "protect_regions": protect,
        "protect_boxes": [list(box) for box in protect_boxes],
        "limits": {
            "max_candidates": max_candidates,
            "max_runtime_s": max_runtime,
            "max_output_bytes": max_bytes,
        },
        "truncated": truncated,
        "candidates": candidates,
        "eligible": [candidate["candidate_id"] for candidate in ranked],
        "ranking": {
            "weights": RANK_WEIGHTS,
            "order": [candidate["candidate_id"] for candidate in ranked],
            "note": "failed candidates never rank; triangle count alone "
                    "does not decide",
        },
        "runtime_s": round(time.monotonic() - started, 3),
    }
    _write_json(result, os.path.join(out_dir, "candidates.json"))
    return result


def generate_texture_candidates(source_path: str, out_dir: str, policy: dict,
                                regions=None, limits: dict | None = None,
                                ratios=None, game: str = "",
                                render: bool = True) -> dict:
    from niflod.texture import metrics as tex_metrics
    from niflod.texture import resize as tex_resize
    from niflod.texture.classify import classify
    from niflod.texture.image import load_texture, save_texture

    limits = {**DEFAULT_LIMITS, **(limits or {})}
    if policy.get("category") in ("character", "unknown", "sign_text", "ui"):
        return {
            "status": "preserved",
            "reason": f"{policy.get('category')} textures are inspect-only",
            "candidates": [], "eligible": [],
        }
    image = load_texture(source_path, game=game)
    semantic = classify(image, path=source_path)["semantic"]
    ratios = list(ratios or [1.0, 0.75, 0.5, 0.25])
    max_candidates = max(1, int(limits["max_candidates"]))
    os.makedirs(out_dir, exist_ok=True)
    started = time.monotonic()
    candidates = []
    for index, ratio in enumerate(ratios[:max_candidates], start=1):
        cid = f"t{index:02d}_r{int(round(float(ratio) * 1000)):04d}"
        cdir = os.path.join(out_dir, cid)
        os.makedirs(cdir, exist_ok=True)
        width, height = tex_resize.fit_dimensions(
            image.width, image.height, float(ratio), 4)
        current, warnings = tex_resize.resize(
            image, width, height, semantic=semantic)
        levels, mip_stats = tex_resize.generate_mipmaps(current,
                                                        semantic=semantic)
        output_path = os.path.join(cdir, "output.png")
        save_texture(type(image)(path=source_path, rgba=current,
                                 source_format=image.source_format,
                                 source_bytes=image.source_bytes,
                                 source_sha256=image.source_sha256),
                     output_path)
        output_bytes = os.path.getsize(output_path)
        output_sha = _sha256_file(output_path)
        metrics = tex_metrics.compare(
            image.rgba, current, semantic, [],
            image.source_bytes, output_bytes, max(1, image.mip_count),
            len(levels))
        acceptance = tex_metrics.acceptance(metrics)
        gates = {
            "acceptance_passed": acceptance.get("status") == "passed",
            "texture_reduced": float(ratio) < 0.999,
            "output_size_ok": 0 < output_bytes <= int(
                limits["max_output_bytes"]),
            "semantic_preserved": semantic == classify(
                image, path=source_path)["semantic"],
        }
        eligible = all(gates.values())
        candidate = {
            "candidate_id": cid,
            "kind": "texture",
            "status": "validated" if eligible else "failed",
            "ratio": float(ratio),
            "resolution": [int(width), int(height)],
            "semantic": semantic,
            "metrics": metrics,
            "acceptance": acceptance,
            "warnings": warnings,
            "mipmaps": mip_stats,
            "export": {
                "path": os.path.relpath(output_path, out_dir)
                .replace("\\", "/"),
                "sha256": output_sha,
                "bytes": output_bytes,
            },
            "hard_gates": gates,
            "score": (round(
                0.7 * float(metrics.get("ssim", 0.0) or 0.0)
                + 0.3 * max(0.0, float(
                    metrics.get("size_saving", 0.0) or 0.0)), 6)
                      if eligible else None),
            "rank": None,
        }
        _write_json(candidate, os.path.join(cdir, "candidate.json"))
        candidates.append(candidate)
    eligible = [candidate for candidate in candidates
                if candidate["status"] == "validated"]
    ranked = sorted(eligible, key=lambda item: (-float(item["score"] or 0.0),
                                                item["candidate_id"]))
    for rank, candidate in enumerate(ranked, start=1):
        candidate["rank"] = rank
    result = {
        "status": "ok",
        "asset_kind": "texture",
        "policy": policy.get("category"),
        "semantic": semantic,
        "limits": {"max_candidates": max_candidates},
        "candidates": candidates,
        "eligible": [candidate["candidate_id"] for candidate in ranked],
        "ranking": {
            "weights": "ssim and byte savings",
            "order": [candidate["candidate_id"] for candidate in ranked],
            "note": "failed candidates never rank",
        },
        "runtime_s": round(time.monotonic() - started, 3),
    }
    _write_json(result, os.path.join(out_dir, "candidates.json"))
    return result


def generate_candidates(source_path: str, kind: str, out_dir: str,
                        policy: dict, regions=None,
                        limits: dict | None = None, **kwargs) -> dict:
    if kind == "model":
        return generate_model_candidates(
            source_path, out_dir, policy, regions=regions, limits=limits,
            **kwargs)
    if kind == "texture":
        return generate_texture_candidates(
            source_path, out_dir, policy, regions=regions, limits=limits,
            **kwargs)
    raise CandidateError(f"unsupported asset kind {kind!r}")


def find_candidate(result: dict, candidate_id: str) -> dict | None:
    for candidate in result.get("candidates") or []:
        if candidate.get("candidate_id") == candidate_id:
            return candidate
    return None


def eligible_candidate(result: dict, candidate_id: str) -> dict | None:
    """Return a candidate only if every hard gate passed."""
    candidate = find_candidate(result, candidate_id)
    if not candidate or candidate.get("status") != "validated":
        return None
    if not all((candidate.get("hard_gates") or {}).values()):
        return None
    return candidate
