"""Metrics, savings and reconciliation for a location candidate.

The GUI never aggregates cuts itself.  It reads the deterministic
``simplification_summary.json``; the functions here are the only place where
totals are recomputed and reconciled with the candidate metrics and the
location report.
"""

from __future__ import annotations

from typing import Any

from . import SUMMARY_SCHEMA_VERSION, TOOL_NAME, LOCATION_VERSION
from .util import as_int, rounded, sha256_json

SUMMARY_METRICS = ("triangles", "vertices", "draw_calls", "texture_vram",
                   "lights", "actors", "stream_bytes")


def savings(before: dict, after: dict) -> dict:
    out = {}
    for key in SUMMARY_METRICS:
        if key not in before and key not in after:
            continue
        change = as_int(after.get(key)) - as_int(before.get(key))
        item = {"before": as_int(before.get(key)),
                "after": as_int(after.get(key)),
                "delta": change}
        if key == "triangles" and as_int(before.get(key)):
            item["pct"] = rounded(100.0 * change / as_int(before[key]), 2)
        elif as_int(before.get(key)):
            item["pct"] = rounded(100.0 * change / as_int(before[key]), 2)
        out[key] = item
    return out


def reconcile(before: dict, after: dict, cuts: list[dict]) -> dict:
    """Recompute totals from cuts and compare with the claimed after values."""
    computed = {key: as_int(before.get(key))
                for key in set(SUMMARY_METRICS) | set(before)}
    for cut in cuts:
        for key, delta in (cut.get("delta") or {}).items():
            if key.endswith("_pct"):
                continue
            computed[key] = computed.get(key, 0) + as_int(delta)
    mismatches = {}
    for key in sorted(set(computed) | set(after)):
        claimed = as_int(after.get(key))
        actual = as_int(computed.get(key))
        if claimed != actual:
            mismatches[key] = {"claimed": claimed, "computed": actual,
                               "difference": claimed - actual}
    return {
        "status": "passed" if not mismatches else "failed",
        "mismatches": mismatches,
    }


def budget_outcome(candidate: dict) -> dict:
    compliance = candidate.get("budget_compliance") or {}
    return {
        "status": compliance.get("status", "unknown"),
        "target_fps": as_int((candidate.get("budget") or {}).get("target_fps"),
                             20),
        "checks": compliance.get("checks") or [],
    }


def build_simplification_summary(*, graph, candidate: dict,
                                 report: dict,
                                 comments: list[dict] | None = None,
                                 ai_commentary: dict | None = None) -> dict:
    """Aggregate a candidate change log into ``simplification_summary.json``.

    ``candidate`` is the full metrics object returned by
    ``candidates.apply_plan`` (it contains ``cuts`` and ``before``/``after``).
    """
    cuts = [dict(cut) for cut in candidate.get("cuts") or []]
    all_keys = sorted(set(SUMMARY_METRICS)
                      | set(candidate.get("before") or {})
                      | set(candidate.get("after") or {}))
    before = {key: as_int(candidate.get("before", {}).get(key))
              for key in all_keys}
    after = {key: as_int(candidate.get("after", {}).get(key))
             for key in all_keys}
    # Recompute totals, then compare with the candidate and the report.
    recomputed = {key: before[key] for key in all_keys}
    for cut in cuts:
        for key, delta in (cut.get("delta") or {}).items():
            if key.endswith("_pct"):
                continue
            recomputed[key] = recomputed.get(key, 0) + as_int(delta)
    reconciliation = reconcile(before, after, cuts)
    report_totals = report.get("measured") or {}
    report_mismatch = {
        key: {"summary": before[key], "report": as_int(report_totals.get(key))}
        for key in SUMMARY_METRICS
        if key in report_totals and as_int(report_totals.get(key)) != before[key]
    }
    if report_mismatch:
        reconciliation["status"] = "failed"
        reconciliation["report_mismatch"] = report_mismatch

    by_operation: dict[str, int] = {}
    for cut in cuts:
        operation = str(cut.get("operation") or "unknown")
        by_operation[operation] = by_operation.get(operation, 0) + 1

    comment_map: dict[str, dict] = {}
    for comment in comments or []:
        cut_id = str(comment.get("cut_id") or "")
        if not cut_id:
            continue
        comment_map[cut_id] = dict(comment)

    for cut in cuts:
        supplied = comment_map.get(cut["cut_id"])
        if supplied:
            status = "consistent"
            if not comment_matches(cut, supplied):
                status = "inconsistent"
            cut["comment"] = {
                "text": str(supplied.get("text") or ""),
                "source": "ai",
                "confidence": rounded(float(supplied.get("confidence", 0.5)), 2),
                "provider": dict(supplied.get("provider") or {}),
                "prompt_hash": str(supplied.get("prompt_hash") or ""),
                "response_hash": str(supplied.get("response_hash") or ""),
                "status": status,
            }
        else:
            cut["comment"] = {
                "text": deterministic_comment(cut),
                "source": "deterministic",
                "confidence": 1.0,
                "provider": None,
                "prompt_hash": "",
                "response_hash": "",
                "status": "consistent",
            }

    deterministic = sum(1 for cut in cuts
                        if cut["comment"]["source"] == "deterministic")
    flagged = sum(1 for cut in cuts
                  if cut["comment"]["status"] == "inconsistent")
    commentary = {
        "enabled": bool(ai_commentary),
        "summary": (ai_commentary or {}).get("summary") or "",
        "provider": (ai_commentary or {}).get("provider"),
        "comments_total": len(cuts),
        "comments_deterministic": deterministic,
        "comments_flagged_inconsistent": flagged,
    }
    if not commentary["summary"]:
        commentary["summary"] = _narrative(by_operation, candidate)

    protected_touched = sorted(candidate.get("protected_refs_touched") or [])
    summary = {
        "schema_version": SUMMARY_SCHEMA_VERSION,
        "tool_version": LOCATION_VERSION,
        "tool": TOOL_NAME,
        "location": str(candidate.get("location") or graph.location),
        "candidate_id": str(candidate.get("candidate_id")),
        "budget": budget_outcome(candidate),
        "summary": {
            "cuts_total": len(cuts),
            "operations_total": len(by_operation),
            "by_operation": {key: by_operation[key]
                             for key in sorted(by_operation)},
            "before": before,
            "after": after,
            "delta": {
                "triangles": after["triangles"] - before["triangles"],
                "triangles_pct": rounded(
                    100.0 * (after["triangles"] - before["triangles"])
                    / max(1, before["triangles"]), 2),
                "draw_calls": after["draw_calls"] - before["draw_calls"],
                "texture_vram": after["texture_vram"]
                - before["texture_vram"],
                "lights": after["lights"] - before["lights"],
                "actors": after["actors"] - before["actors"],
                "stream_bytes": after["stream_bytes"]
                - before["stream_bytes"],
            },
            "estimated_fps_before": rounded(
                (report.get("estimated") or {}).get("estimated_fps")
                or _estimate_fps(report.get("measured") or {}), 2),
            "estimated_fps_after": rounded(
                candidate.get("estimated_fps")
                or (candidate.get("metrics") or {}).get("estimated_fps")
                or 0.0, 2),
            "visual_error": rounded(float(
                candidate.get("visual_error")
                or (candidate.get("metrics") or {}).get("visual_error")
                or 0.0), 4),
            "protected_refs_touched": len(protected_touched),
            "protected_refs": protected_touched,
        },
        "reconciliation": reconciliation,
        "cuts": cuts,
        "ai_commentary": commentary,
    }
    summary["summary_sha256"] = sha256_json(summary)
    return summary


def _estimate_fps(measured: dict) -> float:
    frame = float(measured.get("frame_ms") or 0.0)
    if frame > 0:
        return 1000.0 / frame
    fps = float(measured.get("fps") or 0.0)
    return fps


def _narrative(by_operation: dict[str, int], candidate: dict) -> str:
    if not by_operation:
        return "No changes were applied; the location is preserved as-is."
    parts = [f"{count} {operation.replace('_', ' ')}"
             for operation, count in sorted(by_operation.items())]
    tris = candidate.get("delta", {}).get("triangles", 0)
    draws = candidate.get("delta", {}).get("draw_calls", 0)
    return ("Applied " + ", ".join(parts) + f"; triangles {tris:+d} and "
            f"draw calls {draws:+d} versus the baseline.")


def deterministic_comment(cut: dict) -> str:
    operation = str(cut.get("operation") or "").replace("_", " ")
    scope = cut.get("scope") or {}
    target = scope.get("model") or scope.get("texture") or scope.get("ref") \
        or scope.get("cell") or "scope"
    before = cut.get("before") or {}
    after = cut.get("after") or {}
    if "triangles" in before:
        return (f"{operation}: {target} reduced from "
                f"{as_int(before.get('triangles'))} to "
                f"{as_int(after.get('triangles'))} triangles.")
    if "texture_vram" in before:
        return (f"{operation}: {target} texture VRAM reduced from "
                f"{as_int(before.get('texture_vram'))} to "
                f"{as_int(after.get('texture_vram'))} bytes.")
    if "draw_calls" in before:
        return (f"{operation}: {target} batches merged from "
                f"{as_int(before.get('draw_calls'))} to "
                f"{as_int(after.get('draw_calls'))} draw calls.")
    if "lights" in before:
        return f"{operation}: {target} removed from the dynamic light budget."
    if "actors" in before:
        return f"{operation}: {target} downgraded to crowd LOD."
    return f"{operation}: {target} adjusted."


def comment_matches(cut: dict, comment: dict) -> bool:
    """Reject a comment that claims numbers different from the cut."""
    claimed = comment.get("numbers")
    if not isinstance(claimed, dict):
        return True
    for key, value in claimed.items():
        if key in cut.get("after", {}) and as_int(value) != as_int(
                cut["after"][key]):
            return False
        if key in cut.get("before", {}) and key not in cut.get(
                "after", {}) and as_int(value) != as_int(cut["before"][key]):
            return False
    return True


def summary_markdown(summary: dict) -> str:
    s = summary.get("summary") or {}
    lines = [
        f"# Simplification summary — {summary.get('location')} "
        f"({summary.get('candidate_id')})",
        "",
        f"* Target: {summary.get('budget', {}).get('target_fps')} FPS · "
        f"status: **{summary.get('budget', {}).get('status')}**",
        f"* Before: {s.get('before', {}).get('triangles')} tris / "
        f"{s.get('before', {}).get('draw_calls')} draws / "
        f"{s.get('before', {}).get('texture_vram')} B VRAM / "
        f"{s.get('before', {}).get('lights')} lights",
        f"* After:  {s.get('after', {}).get('triangles')} tris / "
        f"{s.get('after', {}).get('draw_calls')} draws / "
        f"{s.get('after', {}).get('texture_vram')} B VRAM / "
        f"{s.get('after', {}).get('lights')} lights",
        f"* Cuts: {s.get('cuts_total')} across "
        f"{s.get('operations_total')} operations",
        f"* Estimated FPS: {s.get('estimated_fps_before')} → "
        f"{s.get('estimated_fps_after')} · visual error "
        f"{s.get('visual_error')} · protected refs touched: "
        f"{s.get('protected_refs_touched')}",
        "",
        "> AI comments are explanatory only; counts and validation are "
        "deterministic.",
        "",
        "## Operations",
        "",
        "| Operation | Cuts |",
        "|---|---:|",
    ]
    for operation, count in sorted((s.get("by_operation") or {}).items()):
        lines.append(f"| {operation} | {count} |")
    lines += ["", "## Cuts", "",
              "| Cut | Operation | Scope | Before → After | Δ | Reason | "
              "Source | Confidence |",
              "|---|---|---|---|---|---|---|---|"]
    for cut in summary.get("cuts") or ():
        before = cut.get("before") or {}
        after = cut.get("after") or {}
        if "triangles" in before:
            change = f"{before.get('triangles')} → {after.get('triangles')} tris"
        elif "texture_vram" in before:
            change = (f"{before.get('texture_vram')} → "
                      f"{after.get('texture_vram')} B")
        elif "draw_calls" in before:
            change = (f"{before.get('draw_calls')} → "
                      f"{after.get('draw_calls')} draws")
        elif "lights" in before:
            change = "1 → 0 lights"
        elif "actors" in before:
            change = "full → crowd LOD"
        else:
            change = "-"
        delta = cut.get("delta") or {}
        delta_text = ", ".join(f"{key} {value:+d}" for key, value in
                               sorted(delta.items()) if not key.endswith("_pct"))
        scope = cut.get("scope") or {}
        target = (scope.get("ref") or scope.get("texture")
                  or scope.get("model") or scope.get("cell") or "-")
        comment = cut.get("comment") or {}
        lines.append(
            f"| {cut.get('cut_id')} | {cut.get('operation')} | {target} | "
            f"{change} | {delta_text} | {cut.get('reason')} | "
            f"{comment.get('source')} | {comment.get('confidence')} |")
    lines += ["", "## AI commentary", "",
              str((summary.get("ai_commentary") or {}).get("summary") or ""),
              ""]
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------------------
# Visual metrics (renders are optional; without them the proxy is used)
# ---------------------------------------------------------------------------


def image_metrics(before_path: str, after_path: str) -> dict:
    """Global SSIM, mean absolute error and silhouette IoU for two renders."""
    try:
        from PIL import Image
        import numpy as np
    except Exception as exc:  # noqa: BLE001 - optional dependency
        return {"status": "unavailable", "error": str(exc)}
    try:
        with Image.open(before_path) as before_image:
            before = before_image.convert("RGB")
        with Image.open(after_path) as after_image:
            after = after_image.convert("RGB")
        if before.size != after.size:
            after = after.resize(before.size)
        a = np.asarray(before, dtype=np.float64)
        b = np.asarray(after, dtype=np.float64)
        gray_a = a.mean(axis=2)
        gray_b = b.mean(axis=2)
        mae = float(np.abs(a - b).mean() / 255.0)
        mu_a = float(gray_a.mean())
        mu_b = float(gray_b.mean())
        var_a = float(gray_a.var())
        var_b = float(gray_b.var())
        cov = float(((gray_a - mu_a) * (gray_b - mu_b)).mean())
        c1 = (0.01 * 255) ** 2
        c2 = (0.03 * 255) ** 2
        ssim = ((2 * mu_a * mu_b + c1) * (2 * cov + c2)) / (
            (mu_a * mu_a + mu_b * mu_b + c1)
            * (var_a + var_b + c2))
        # Silhouette: pixels that differ from the corner background.
        def mask(image):
            background = image[0, 0]
            return np.abs(image - background).sum(axis=2) > 24
        mask_a = mask(a)
        mask_b = mask(b)
        intersection = np.logical_and(mask_a, mask_b).sum()
        union = np.logical_or(mask_a, mask_b).sum()
        iou = float(intersection / union) if union else 1.0
        return {
            "status": "passed",
            "width": before.size[0],
            "height": before.size[1],
            "ssim": rounded(float(ssim), 5),
            "mae": rounded(mae, 5),
            "silhouette_iou": rounded(iou, 5),
            "pixels_changed_pct": rounded(
                100.0 * float((np.abs(a - b).sum(axis=2) > 8).mean()), 3),
        }
    except Exception as exc:  # noqa: BLE001
        return {"status": "failed", "error": f"{type(exc).__name__}: {exc}"}


def compare_render_sets(before_paths: dict[str, str],
                        after_paths: dict[str, str]) -> dict:
    views = {}
    for name in sorted(set(before_paths) & set(after_paths)):
        views[name] = image_metrics(before_paths[name], after_paths[name])
    statuses = [view.get("status") for view in views.values()]
    return {
        "status": "passed" if views and all(
            value == "passed" for value in statuses) else "unavailable",
        "views": views,
        "ssim_min": min((view.get("ssim", 0.0) for view in views.values()),
                        default=None),
        "silhouette_iou_min": min(
            (view.get("silhouette_iou", 0.0) for view in views.values()),
            default=None),
    }


def ocr_check(before_path: str, after_path: str,
              regions: list[dict] | None = None) -> dict:
    """Compare sign text with pytesseract when it is installed."""
    try:
        import pytesseract  # type: ignore
        from PIL import Image
    except Exception:  # noqa: BLE001
        return {"status": "unavailable",
                "reason": "pytesseract is optional and not installed"}
    try:
        outputs = []
        for path in (before_path, after_path):
            with Image.open(path) as image:
                outputs.append(pytesseract.image_to_string(image).strip())
        before_text, after_text = outputs
        return {
            "status": "passed" if before_text == after_text else "needs_review",
            "before": before_text,
            "after": after_text,
            "regions": regions or [],
        }
    except Exception as exc:  # noqa: BLE001
        return {"status": "failed", "error": str(exc)}


def visibility_coverage(graph, cameras: dict) -> dict:
    """Approximate fraction of refs inside at least one sampled view frustum."""
    import math
    views = cameras.get("views") or []
    if not views:
        return {"status": "unavailable", "coverage": 0.0, "refs": 0}
    covered = 0
    refs = graph.refs
    for ref in refs:
        position = ref.get("position") or [0, 0, 0]
        for view in views:
            origin = view["position"]
            target = view["target"]
            dx = position[0] - origin[0]
            dy = position[1] - origin[1]
            dz = position[2] - origin[2]
            vx = target[0] - origin[0]
            vy = target[1] - origin[1]
            vz = target[2] - origin[2]
            length = math.sqrt(vx * vx + vy * vy + vz * vz) or 1.0
            vx, vy, vz = vx / length, vy / length, vz / length
            distance = math.sqrt(dx * dx + dy * dy + dz * dz)
            if distance <= 1e-6:
                covered += 1
                break
            dot = (dx * vx + dy * vy + dz * vz) / distance
            if dot >= math.cos(math.radians(view.get("fov", 60.0) * 0.6)):
                covered += 1
                break
    return {
        "status": "passed",
        "coverage": rounded(covered / max(1, len(refs)), 3),
        "refs": len(refs),
        "covered": covered,
        "views": len(views),
    }


def changed_objects(cuts: list[dict]) -> list[dict]:
    changed = []
    for cut in cuts:
        scope = cut.get("scope") or {}
        if not scope.get("ref") and not scope.get("texture"):
            continue
        changed.append({
            "cut_id": cut.get("cut_id"),
            "operation": cut.get("operation"),
            "ref": scope.get("ref"),
            "texture": scope.get("texture"),
            "change": cut.get("delta") or {},
        })
    return sorted(changed, key=lambda item: str(item.get("cut_id")))

