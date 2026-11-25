"""Validation and acceptance gates for optimized meshes and recipes."""

from __future__ import annotations

import os
import sys

_ASSETS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                       "assets")
if _ASSETS not in sys.path:
    sys.path.insert(0, _ASSETS)

import nif as nif_mod  # noqa: E402

from .importer import import_nif  # noqa: E402
from .model import Model, sha256_file  # noqa: E402


class ValidationLimits:
    def __init__(self, max_silhouette_error: float = 0.03,
                 max_normal_error: float = 0.08,
                 max_uv_error: float = 0.05,
                 max_material_changes: int = 0,
                 max_bbox_error: float = 0.005,
                 max_hole_edges: int = 0,
                 max_new_uv_seams: int = 0,
                 min_triangle_reduction: float = 0.0):
        self.max_silhouette_error = max_silhouette_error
        self.max_normal_error = max_normal_error
        self.max_uv_error = max_uv_error
        self.max_material_changes = max_material_changes
        self.max_bbox_error = max_bbox_error
        self.max_hole_edges = max_hole_edges
        self.max_new_uv_seams = max_new_uv_seams
        self.min_triangle_reduction = min_triangle_reduction

    def to_dict(self) -> dict:
        return dict(self.__dict__)


def _check_error(check: dict) -> str:
    """Human-readable error for a failed hard check."""
    name = check.get("name", "unknown")
    value = check.get("value")
    limit = check.get("limit")
    message = check.get("message") or ""
    detail = f"{name}: value={value!r}"
    if limit is not None:
        detail += f", limit={limit!r}"
    if message:
        detail += f" ({message})"
    return detail


def _failed_errors(failed: list[str], checks: list[dict]) -> list[str]:
    """Failed checks are errors, never silent warnings."""
    by_name = {c.get("name"): c for c in checks}
    return [_check_error(by_name[name]) for name in failed if name in by_name]


def nif_health(path: str) -> dict:
    result = {"path": os.path.abspath(path), "ok": False, "warnings": [],
              "errors": []}
    try:
        with open(path, "rb") as f:
            data = f.read()
        nif = nif_mod.NifFile(data)
        scene = nif.scene()
        skinned = [b.type for b in nif.blocks
                   if "Skin" in b.type and "Instance" in b.type]
        try:
            shapes = nif.collision_shapes()
            degenerate = 0
            for shape in shapes:
                idx = shape.indices
                for i in range(0, len(idx), 3):
                    tri = idx[i:i + 3]
                    if len(tri) == 3 and len(set(tri)) < 3:
                        degenerate += 1
            collision = {
                "shapes": len(shapes),
                "types": sorted({shape.type for shape in shapes}),
                "triangles": sum(len(shape.indices) // 3 for shape in shapes),
                "vertices": sum(len(shape.vertices) for shape in shapes),
                "degenerate": degenerate,
            }
        except Exception as exc:  # noqa: BLE001
            collision = {"error": str(exc)}
        result.update({
            "ok": True,
            "bytes": len(data),
            "sha256": sha256_file(path),
            "blocks": len(nif.blocks),
            "meshes": len(scene.meshes),
            "triangles": sum(len(m.indices) // 3 for m in scene.meshes),
            "vertices": sum(len(m.vertices) for m in scene.meshes),
            "textures": list(scene.textures),
            "unsupported_properties": dict(scene.unsupported_properties),
            "skinned": skinned,
            "collision": collision,
        })
        if skinned:
            result["warnings"].append("skinned meshes are present")
        if scene.unsupported_properties:
            result["warnings"].append(
                "unsupported shader properties: "
                + ", ".join(sorted(scene.unsupported_properties)))
    except Exception as exc:  # noqa: BLE001
        result["error"] = str(exc)
        result["errors"].append(f"NIF import failed: {exc}")
    return result


_CORE_METRICS = (
    "triangle_reduction",
    "material_changes",
    "texture_changes",
    "uv_error",
    "bounding_box_error",
    "hole_edges_delta",
)


def validate(original: Model, optimized: Model, metrics: dict,
             limits: ValidationLimits | None = None,
             exported_path: str | None = None,
             source_path: str | None = None,
             require_render_metrics: bool = False) -> dict:
    """Validate a candidate without inventing measurements.

    Missing core metrics make the result ``not_checked``; they never become a
    favourable zero.  Render-derived silhouette/normal checks form a separate
    acceptance level: their absence is reported in ``not_checked`` and makes
    the result geometry-only unless ``require_render_metrics`` is requested.
    """
    limits = limits or ValidationLimits()
    checks: list[dict] = []
    warnings: list[str] = []
    not_checked: list[str] = []

    def check(name: str, ok: bool, value=None, limit=None, message=""):
        checks.append({"name": name, "ok": bool(ok), "value": value,
                       "limit": limit, "message": message})

    missing_core = [key for key in _CORE_METRICS if key not in metrics]
    meshes_after = (metrics.get("meshes") or {}).get("after")
    if not isinstance(meshes_after, list):
        missing_core.append("meshes.after")
    for key in missing_core:
        not_checked.append(key)

    if "triangle_reduction" in metrics:
        check("triangles_reduced",
              metrics["triangle_reduction"] >= limits.min_triangle_reduction,
              metrics["triangle_reduction"], limits.min_triangle_reduction)
    else:
        not_checked.append("triangles_reduced")
    if "material_changes" in metrics:
        check("material_changes",
              metrics["material_changes"] <= limits.max_material_changes,
              metrics["material_changes"], limits.max_material_changes,
              "materials must not be reassigned")
    if "texture_changes" in metrics:
        check("texture_changes",
              metrics["texture_changes"] == 0,
              metrics["texture_changes"], 0,
              "texture references must not change")
    if "uv_error" in metrics:
        check("uv_distortion",
              metrics["uv_error"] <= limits.max_uv_error,
              metrics["uv_error"], limits.max_uv_error,
              "texel density must not drift")
    if "new_uv_seams" in metrics:
        check("uv_seams",
              metrics["new_uv_seams"] <= limits.max_new_uv_seams,
              metrics["new_uv_seams"], limits.max_new_uv_seams,
              "no new UV cracks allowed")
    if "bounding_box_error" in metrics:
        check("bounding_box",
              metrics["bounding_box_error"] <= limits.max_bbox_error,
              metrics["bounding_box_error"], limits.max_bbox_error)
    if "hole_edges_delta" in metrics:
        check("no_holes",
              metrics["hole_edges_delta"] <= limits.max_hole_edges,
              metrics["hole_edges_delta"], limits.max_hole_edges)
    if isinstance(meshes_after, list):
        degenerate = [m.get("degenerate_triangles") for m in meshes_after]
        if all(isinstance(value, int) for value in degenerate):
            check("no_degenerate_triangles",
                  sum(degenerate) == 0, sum(degenerate), 0)
        else:
            not_checked.append("no_degenerate_triangles")

    for name, key, limit in (
            ("silhouette_error", "silhouette_error",
             limits.max_silhouette_error),
            ("normal_error", "normal_error", limits.max_normal_error)):
        value = metrics.get(key)
        if value is None:
            not_checked.append(name)
        else:
            check(name, value <= limit, value, limit)

    if exported_path:
        health = nif_health(exported_path)
        check("nif_import", health.get("ok", False), health.get("error"),
              True, "exported NIF must parse")
        if health.get("ok"):
            check("nif_meshes", health["meshes"] == len(optimized.meshes),
                  health["meshes"], len(optimized.meshes))
            check("nif_triangles",
                  health["triangles"] == optimized.triangle_count,
                  health["triangles"], optimized.triangle_count)
            if health.get("warnings"):
                warnings.extend(health["warnings"])
        else:
            warnings.append(f"exported NIF failed to parse: {health.get('error')}")

    if source_path:
        check("source_hash",
              original.source_sha256 == sha256_file(source_path),
              original.source_sha256, sha256_file(source_path),
              "source asset must not change")

    failed = [c["name"] for c in checks if not c["ok"]]
    errors = _failed_errors(failed, checks)
    if failed:
        status = "failed"
    elif missing_core or (require_render_metrics and any(
            name in not_checked for name in ("silhouette_error",
                                             "normal_error"))):
        status = "not_checked"
    else:
        status = "passed"
    render_measured = all(metrics.get(key) is not None for key in
                          ("silhouette_error", "normal_error"))
    if status == "passed":
        acceptance_level = "full" if render_measured else "geometry-only"
    else:
        acceptance_level = "none"
    return {
        "status": status,
        "failed": failed,
        "not_checked": sorted(set(not_checked)),
        "acceptance_level": acceptance_level,
        "errors": errors,
        "checks": checks,
        "warnings": warnings,
        "limits": limits.to_dict(),
        "exported": os.path.abspath(exported_path) if exported_path else None,
    }


def validate_exported(exported_path: str, optimized: Model,
                      limits: ValidationLimits | None = None) -> dict:
    """Validate a written NIF against the in-memory optimized model."""
    limits = limits or ValidationLimits()
    health = nif_health(exported_path)
    checks = []
    if not health.get("ok"):
        message = health.get("error") or "exported NIF did not parse"
        return {"status": "failed", "failed": ["nif_import"],
                "errors": [f"nif_import: {message}"],
                "checks": [{"name": "nif_import", "ok": False,
                            "message": message}],
                "warnings": health.get("warnings", [])}
    try:
        reloaded = import_nif(exported_path, allow_skinned=True)
    except Exception as exc:  # noqa: BLE001
        return {"status": "failed", "failed": ["nif_reimport"],
                "errors": [f"nif_reimport: {exc}"],
                "checks": [{"name": "nif_reimport", "ok": False,
                            "message": str(exc)}],
                "warnings": health.get("warnings", [])}
    def check(name, ok, value=None, limit=None, message=""):
        checks.append({"name": name, "ok": bool(ok), "value": value,
                       "limit": limit, "message": message})
    check("mesh_count", len(reloaded.meshes) == len(optimized.meshes),
          len(reloaded.meshes), len(optimized.meshes))
    check("triangle_count", reloaded.triangle_count == optimized.triangle_count,
          reloaded.triangle_count, optimized.triangle_count)
    merged = bool(optimized.metadata.get("material_merge"))
    if merged:
        check("material_count",
              len(reloaded.materials) >= len(optimized.materials),
              len(reloaded.materials), len(optimized.materials))
    else:
        check("material_count",
              len(reloaded.materials) == len(optimized.materials),
              len(reloaded.materials), len(optimized.materials))
    tex_a = sorted(set((m.texture or "", m.normal_texture or "")
                       for m in optimized.materials))
    tex_b = sorted(set((m.texture or "", m.normal_texture or "")
                       for m in reloaded.materials))
    check("textures_preserved", tex_a == tex_b, tex_b, tex_a)
    if optimized.metadata.get("skinned"):
        check("skin_preserved", bool(health.get("skinned")),
              health.get("skinned"), True)
        try:
            from .skinning import describe_skinning
            skin = describe_skinning(exported_path)
            check("skin_weights", skin["weights"]["bad_sums"] == 0,
                  skin["weights"]["bad_sums"], 0)
            check("skin_partitions", not skin["partition_issues"],
                  skin["partition_issues"], [])
        except Exception as exc:  # noqa: BLE001
            check("skin_analysis", False, str(exc), "readable")
    collision_lod = optimized.metadata.get("collision_lod")
    if collision_lod:
        collision = health.get("collision", {})
        check("collision_present", collision.get("shapes", 0) > 0,
              collision.get("shapes", 0), ">=1")
        if "mesh" in (collision.get("types") or []):
            check("collision_triangles", collision.get("triangles", 0) > 0,
                  collision.get("triangles", 0), ">0")
        check("collision_degenerate", collision.get("degenerate", 0) == 0,
              collision.get("degenerate", 0), 0)
    check("uv_preserved",
          all((a.uvs is None) == (b.uvs is None)
              for a, b in zip(optimized.meshes, reloaded.meshes)), True, True)
    from .metrics import uv_distortion
    uv = uv_distortion(optimized, reloaded)
    if uv.get("uv_measured"):
        check("uv_density_preserved", uv["uv_error"] <= 1e-3,
              uv["uv_error"], 1e-3,
              "exported UV density must match the optimized model")
    failed = [c["name"] for c in checks if not c["ok"]]
    return {"status": "passed" if not failed else "failed", "failed": failed,
            "errors": _failed_errors(failed, checks),
            "checks": checks, "warnings": health.get("warnings", []),
            "health": health}
