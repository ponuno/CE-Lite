"""JSON operations the external AI agent drives.

The tool does not decide which candidate is best. It exposes deterministic
operations (analyze/classify/simplify/generate_lod/render_views/validate/
export/rollback), writes metrics and images, and keeps an undo history. The
agent sends JSON and chooses the parameters; recipes make the final result
reproducible without the agent.
"""

from __future__ import annotations

import json
import os
import shutil

import numpy as np

from . import TOOL_VERSION
from .exporter import export_model
from .importer import import_nif
from .lod import make_policy
from .metrics import (bbox_error, material_report, metrics_report,
                      render_metrics)
from .model import Model, sha256_file
from .optimizer import SimplifySettings, optimize_vertex_cache, simplify_model
from .recipes import (asset_id, load_profile, make_recipe, settings_from_profile)
from .renderer import (DEFAULT_VIEWS, TextureProvider, contact_sheet,
                       difference, render, render_views, save_png)
from .validator import ValidationLimits, validate, validate_exported

CANDIDATE_VIEWS = ("front", "three_quarter", "gameplay_close",
                   "gameplay_medium", "gameplay_distant")


class AgentSession:
    def __init__(self, source_path: str, work_dir: str, game: str = "",
                 profile: str = "static_prop", size: int = 384,
                 views=CANDIDATE_VIEWS):
        self.source_path = os.path.abspath(source_path)
        self.work_dir = os.path.abspath(work_dir)
        os.makedirs(self.work_dir, exist_ok=True)
        self.profile_name = profile
        self.profile = load_profile(profile)
        self.size = int(size)
        self.views = tuple(views)
        self.model = import_nif(self.source_path, game=game)
        self.original = self.model.clone()
        self.asset_id = asset_id(self.source_path, self.model.source_sha256)
        self.textures = TextureProvider(game or self.model.game)
        self.protect: list[str] = list(self.profile.get("protect_regions") or [])
        self.history: list[dict] = []
        self.candidates: dict[str, dict] = {}
        self.last_eval: dict | None = None
        self.last_settings: dict | None = None
        self._baseline: dict | None = None
        self._seq = 0
        self._load_state()
        self._save_current()

    # -- persistence ------------------------------------------------------
    @property
    def state_path(self) -> str:
        return os.path.join(self.work_dir, "session.json")

    @property
    def current_path(self) -> str:
        return os.path.join(self.work_dir, "current.npz")

    def _load_state(self) -> None:
        if not os.path.isfile(self.state_path):
            return
        try:
            with open(self.state_path, "r", encoding="utf-8") as f:
                state = json.load(f)
            if state.get("source_sha256") != self.model.source_sha256:
                return
            if os.path.isfile(self.current_path):
                cached = Model.load_npz(self.current_path)
                if cached.source_sha256 == self.model.source_sha256:
                    self.model = cached
            self.protect = list(state.get("protect") or self.protect)
            self.history = list(state.get("history") or [])
            self.candidates = dict(state.get("candidates") or {})
            self.last_settings = state.get("last_settings")
            self._seq = int(state.get("seq", 0))
            self.profile_name = state.get("profile", self.profile_name)
            self.profile = load_profile(self.profile_name)
        except Exception:  # noqa: BLE001 - a broken cache must not block work
            pass

    def _save_state(self) -> None:
        state = {
            "tool_version": TOOL_VERSION,
            "source": self.source_path,
            "source_sha256": self.model.source_sha256,
            "profile": self.profile_name,
            "protect": self.protect,
            "history": self.history,
            "candidates": self.candidates,
            "last_settings": self.last_settings,
            "seq": self._seq,
        }
        with open(self.state_path, "w", encoding="utf-8") as f:
            json.dump(state, f, indent=2)

    def _save_current(self) -> None:
        self.model.save_npz(self.current_path)
        self._save_state()

    def _push_history(self, label: str) -> None:
        index = len(self.history)
        stem = f"snap_{index:04d}"
        self.model.save_npz(os.path.join(self.work_dir, "history", stem + ".npz"))
        entry = {"index": index, "label": label,
                 "triangles": self.model.triangle_count}
        with open(os.path.join(self.work_dir, "history", stem + ".json"), "w",
                  encoding="utf-8") as f:
            json.dump(entry, f, indent=2)
        self.history.append(entry)

    # -- helpers ----------------------------------------------------------
    def _baseline_renders(self, size: int | None = None) -> dict:
        size = size or self.size
        if self._baseline is None or self._baseline.get("size") != size:
            out = os.path.join(self.work_dir, "baseline")
            paths = render_views(self.original, out, self.views, size=size,
                                 mode="shaded", textures=self.textures)
            self._baseline = {"size": size, "views": paths}
        return self._baseline["views"]

    def _evaluate(self, model: Model, out_dir: str,
                  size: int | None = None) -> dict:
        size = size or self.size
        os.makedirs(out_dir, exist_ok=True)
        metrics = metrics_report(self.original, model)
        baseline = self._baseline_renders(size)
        optimized = render_views(model, out_dir, self.views, size=size,
                                 mode="shaded", textures=self.textures)
        render_stats = render_metrics(baseline, optimized)
        metrics.update(render_stats)
        diffs = {}
        for view in self.views:
            if view not in baseline or view not in optimized:
                continue
            diff = difference(baseline[view]["render"],
                              optimized[view]["render"])
            path = os.path.join(out_dir, f"{view}_difference.png")
            save_png(diff, path)
            diffs[view] = path
        metrics["difference_views"] = diffs
        metrics["view_paths"] = {v: optimized[v]["path"] for v in optimized}
        with open(os.path.join(out_dir, "metrics.json"), "w",
                  encoding="utf-8") as f:
            json.dump(metrics, f, indent=2)
        self.last_eval = metrics
        return metrics

    def _limits(self, override: dict | None = None) -> ValidationLimits:
        cfg = dict(self.profile.get("validation") or {})
        cfg.update(override or {})
        return ValidationLimits(**{k: v for k, v in cfg.items()
                                   if k in ValidationLimits().__dict__})

    def _next_candidate_id(self) -> str:
        self._seq += 1
        return f"c{self._seq:03d}"

    # -- operations -------------------------------------------------------
    def analyze(self, payload: dict | None = None) -> dict:
        payload = payload or {}
        return {
            "ok": True,
            "operation": "analyze",
            "tool_version": TOOL_VERSION,
            "source": self.source_path,
            "source_sha256": self.model.source_sha256,
            "asset_id": self.asset_id,
            "game": self.model.game,
            "counts": {
                "meshes": len(self.model.meshes),
                "triangles": self.model.triangle_count,
                "vertices": self.model.vertex_count,
                "materials": len(self.model.materials),
            },
            "bounds": {"min": self.model.bounds()[0].tolist(),
                       "max": self.model.bounds()[1].tolist()},
            "materials": [m.to_dict() for m in self.model.materials],
            "meshes": [m.to_dict() for m in self.model.meshes],
            "metadata": self.model.metadata,
            "classification": self.classify(),
            "profiles": _profile_names(),
            "current_state": self.state(),
            "operations": [
                "analyze", "classify", "simplify", "generate_lod",
                "protect_region", "render_views", "validate", "export_nif",
                "save_recipe", "rollback", "reset", "set_decision", "state",
                "candidates", "lod_policy", "character_lod", "hlod",
                "impostor", "plan", "profile_assets", "collision",
            ],
        }

    def classify(self, payload: dict | None = None) -> dict:
        name = (self.source_path + " " + " ".join(
            m.name for m in self.model.meshes)).lower().replace("\\", "/")
        evidence = []
        rules = [
            ("foliage", ("tree", "bush", "shrub", "plant", "leaf", "grass",
                         "foliage", "cactus", "vine")),
            ("weapon", ("weapon", "rifle", "pistol", "gun", "shotgun", "knife",
                        "grenade", "ammo", "missile", "launcher")),
            ("building", ("house", "building", "shack", "saloon", "store",
                          "school", "warehouse", "station", "church", "ruin",
                          "roof", "wall", "door")),
            ("clutter", ("clutter", "junk", "cup", "bottle", "plate", "tire",
                         "crate", "barrel", "box", "sign", "lamp", "chair",
                         "table", "shelf", "machine", "vending")),
            ("interior", ("interior", "room", "int/", "int_")),
        ]
        suggested = "static_prop"
        for label, words in rules:
            hits = [w for w in words if w in name]
            if hits:
                suggested = label
                evidence.append(f"name matches {hits[:3]}")
                break
        if suggested == "static_prop":
            evidence.append("no clear name keyword")
        material = self.model.materials
        if any(m.alpha_test for m in material):
            evidence.append("alpha-test material")
            if suggested == "static_prop" and len(self.model.meshes) <= 2:
                suggested = "foliage"
                evidence.append("single alpha-card mesh")
        if self.model.metadata.get("unsupported_properties"):
            evidence.append("unsupported shader properties present")
        if any(m.texture and "_lod" in m.texture.lower() for m in material):
            evidence.append("texture name contains LOD")
        return {
            "suggested": suggested,
            "confidence": 0.65 if evidence and "no clear" not in evidence[-1]
            else 0.4,
            "evidence": evidence,
            "note": "suggestion only; the agent chooses the final profile",
        }

    def _settings_from_payload(self, payload: dict, ratio: float | None = None
                               ) -> SimplifySettings:
        base = dict(self.profile)
        base.update(payload.get("settings") or {})
        for key in ("silhouette_weight", "normal_weight", "uv_weight",
                    "material_boundary_weight", "color_weight",
                    "preserve_hard_edges", "preserve_uv_seams",
                    "preserve_material_boundaries", "max_error_ratio",
                    "crease_angle_deg", "remove_hidden_geometry",
                    "hidden_samples", "hidden_resolution",
                    "hidden_cull_backfaces"):
            if key in payload:
                base[key] = payload[key]
        if ratio is not None:
            base["target_ratio"] = ratio
            base["target_triangles"] = None
        elif payload.get("target_ratio") is not None:
            base["target_ratio"] = payload["target_ratio"]
            base["target_triangles"] = None
        elif payload.get("target_triangles") is not None:
            base["target_triangles"] = int(payload["target_triangles"])
            base["target_ratio"] = None
        elif payload.get("target_vertices") is not None:
            base["target_vertices"] = int(payload["target_vertices"])
            base["target_triangles"] = None
            base["target_ratio"] = None
        protect = payload.get("protect_regions")
        if protect is None:
            protect = payload.get("protected_regions")
        if protect is None:
            protect = list(self.protect)
        base["protect_regions"] = tuple(protect)
        if payload.get("protect_thin") is not None:
            base["protect_thin"] = bool(payload["protect_thin"])
        if payload.get("allow_hidden_geometry_removal") is not None:
            base["remove_hidden_geometry"] = bool(
                payload["allow_hidden_geometry_removal"])
        return SimplifySettings.from_dict(base)

    def simplify(self, payload: dict | None = None) -> dict:
        payload = payload or {}
        from_source = bool(payload.get("from_source", True))
        base = self.original if from_source else self.model
        settings = self._settings_from_payload(payload)
        self._push_history("before simplify")
        optimized, stats = simplify_model(base, settings)
        self.model = optimized
        self.last_settings = settings.to_dict()
        cid = self._next_candidate_id()
        cdir = os.path.join(self.work_dir, "candidates", cid)
        metrics = self._evaluate(optimized, cdir, size=payload.get("size"))
        if payload.get("cache_size"):
            self.model, cache_stats = optimize_vertex_cache(
                self.model, int(payload["cache_size"]))
            stats["vertex_cache"] = cache_stats
            metrics = self._evaluate(self.model, cdir, size=payload.get("size"))
        self._save_current()
        self.candidates[cid] = {
            "candidate": cid,
            "status": "candidate",
            "settings": self.last_settings,
            "from_source": from_source,
            "stats": stats,
            "metrics": metrics,
            "dir": cdir,
        }
        self.model.save_npz(os.path.join(cdir, "model.npz"))
        self._save_state()
        return {
            "ok": True,
            "operation": "simplify",
            "candidate": cid,
            "status": "candidate",
            "from_source": from_source,
            "settings": self.last_settings,
            "stats": stats,
            "metrics": metrics,
            "images": metrics.get("view_paths"),
            "difference": metrics.get("difference_views"),
            "state": self.state(),
        }

    def generate_lod(self, payload: dict | None = None) -> dict:
        payload = dict(payload or {})
        ratio = float(payload.get("ratio", 0.5))
        payload.setdefault("target_ratio", ratio)
        payload.pop("target_triangles", None)
        result = self.simplify(payload)
        result["operation"] = "generate_lod"
        result["ratio"] = ratio
        return result

    def protect_region(self, payload: dict | None = None) -> dict:
        payload = payload or {}
        region = payload.get("region")
        if region and region not in self.protect:
            self.protect.append(region)
            self._save_state()
        return {"ok": True, "operation": "protect_region",
                "regions": list(self.protect)}

    def render_views(self, payload: dict | None = None) -> dict:
        payload = payload or {}
        mode = payload.get("mode", "shaded")
        modes = payload.get("modes") or [mode]
        views = tuple(payload.get("views") or self.views)
        size = int(payload.get("size", self.size))
        model = self.model
        cid = payload.get("candidate")
        if cid and cid in self.candidates:
            candidate_model = os.path.join(self.candidates[cid]["dir"],
                                           "model.npz")
            if os.path.isfile(candidate_model):
                model = Model.load_npz(candidate_model)
        out = os.path.join(self.work_dir, "renders")
        paths = {}
        for mode_name in modes:
            result = render_views(model, os.path.join(out, mode_name), views,
                                  size=size, mode=mode_name,
                                  textures=self.textures)
            paths[mode_name] = {v: res["path"] for v, res in result.items()}
        return {"ok": True, "operation": "render_views", "paths": paths,
                "counts": {"triangles": model.triangle_count,
                           "vertices": model.vertex_count}}

    def validate(self, payload: dict | None = None) -> dict:
        payload = payload or {}
        metrics = metrics_report(self.original, self.model)
        if payload.get("renders", True):
            cdir = os.path.join(self.work_dir, "validate")
            evaluated = self._evaluate(self.model, cdir,
                                       size=payload.get("size"))
            metrics.update({k: v for k, v in evaluated.items()
                            if k in ("silhouette_error", "normal_error",
                                     "visible_area_difference")})
        report = validate(self.original, self.model, metrics,
                          limits=self._limits(payload.get("limits")),
                          source_path=self.source_path)
        return {"ok": True, "operation": "validate", "report": report,
                "metrics": metrics}

    def export_nif(self, payload: dict | None = None) -> dict:
        payload = payload or {}
        out_path = payload.get("output")
        if not out_path:
            out_path = os.path.join(self.work_dir, "outputs",
                                    f"{self.asset_id}_optimized.nif")
        os.makedirs(os.path.dirname(os.path.abspath(out_path)) or ".",
                    exist_ok=True)
        export = export_model(self.model, self.source_path, out_path)
        check = validate_exported(out_path, self.model,
                                  limits=self._limits(payload.get("limits")))
        export["sha256"] = sha256_file(out_path)
        export["validation"] = check
        return {"ok": True, "operation": "export_nif", "export": export,
                "validation": check}

    def save_recipe(self, payload: dict | None = None) -> dict:
        payload = payload or {}
        operations = payload.get("operations")
        if not operations:
            if not self.last_settings:
                raise ValueError("simplify first or pass operations")
            operations = [{
                "type": "simplify",
                "settings": dict(self.last_settings),
            }]
            if payload.get("cache_size", 16):
                operations.append({
                    "type": "optimize_vertex_cache",
                    "settings": {"cache_size": int(payload.get("cache_size", 16))},
                })
        out_path = payload.get("output") or os.path.join(
            self.work_dir, "outputs", f"{self.asset_id}_optimized.nif")
        export = export_model(self.model, self.source_path, out_path)
        metrics = metrics_report(self.original, self.model)
        if self.last_eval:
            metrics.update({k: self.last_eval.get(k) for k in
                            ("silhouette_error", "normal_error",
                             "visible_area_difference")
                            if k in self.last_eval})
        metrics["output_sha256"] = sha256_file(out_path)
        classification = payload.get("classification") or \
            self.classify()["suggested"]
        validation = payload.get("validation") or {
            "status": "pending", "checks": [], "errors": [], "warnings": []}
        recipe = make_recipe(
            self.original, classification, self.profile, operations, metrics,
            validation, review=payload.get("review"),
            game=self.model.game, notes=payload.get("notes", ""),
            lod_policy=make_policy(
                self.original,
                ratios=payload.get("ratios") or self.profile.get(
                    "lod_ratios", [1.0, 0.5, 0.2, 0.08]),
                viewport_height=int(payload.get("viewport", 240)),
                fov_y=float(payload.get("fov", 60.0)),
                hysteresis=float(payload.get("hysteresis", 0.25))))
        path = payload.get("recipe_path") or os.path.join(
            self.work_dir, "recipe.json")
        os.makedirs(os.path.dirname(os.path.abspath(path)) or ".", exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(recipe, f, indent=2)
        shutil.copyfile(path, os.path.join(self.work_dir, "outputs",
                                           "recipe.json"))
        return {"ok": True, "operation": "save_recipe", "recipe": path,
                "recipe_data": recipe, "export": export}

    def rollback(self, payload: dict | None = None) -> dict:
        if not self.history:
            return {"ok": False, "operation": "rollback",
                    "error": "history is empty"}
        entry = self.history.pop()
        stem = os.path.join(self.work_dir, "history",
                            f"snap_{int(entry['index']):04d}")
        if os.path.isfile(stem + ".npz"):
            self.model = Model.load_npz(stem + ".npz")
        for suffix in (".npz", ".json"):
            try:
                os.remove(stem + suffix)
            except OSError:
                pass
        self._save_current()
        return {"ok": True, "operation": "rollback", "restored": entry,
                "state": self.state()}

    def reset(self, payload: dict | None = None) -> dict:
        self._push_history("before reset")
        self.model = self.original.clone()
        self.protect = list(self.profile.get("protect_regions") or [])
        self.last_settings = None
        self.last_eval = None
        self._save_current()
        return {"ok": True, "operation": "reset", "state": self.state()}

    def set_decision(self, payload: dict | None = None) -> dict:
        payload = payload or {}
        decision = payload.get("decision", payload)
        path = os.path.join(self.work_dir, "decision.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump(decision, f, indent=2)
        return {"ok": True, "operation": "set_decision", "path": path}

    def candidates_run(self, payload: dict | None = None) -> dict:
        """Generate a parameter grid. The agent still chooses the winner."""
        payload = payload or {}
        ratios = payload.get("ratios") or self.profile.get(
            "candidate_ratios", [0.6, 0.5, 0.4, 0.3])
        scales = payload.get("weight_scales") or self.profile.get(
            "candidate_weight_scales", [0.8, 1.0, 1.5])
        results = []
        for ratio in ratios:
            for scale in scales:
                settings = settings_from_profile(
                    self.profile, float(ratio), float(scale),
                    protect_regions=self.protect)
                model, stats = simplify_model(self.original, settings)
                cid = self._next_candidate_id()
                cdir = os.path.join(self.work_dir, "candidates", cid)
                metrics = self._evaluate(model, cdir)
                model.save_npz(os.path.join(cdir, "model.npz"))
                entry = {
                    "candidate": cid,
                    "status": "candidate",
                    "ratio": float(ratio),
                    "weight_scale": float(scale),
                    "settings": settings.to_dict(),
                    "stats": stats,
                    "metrics": metrics,
                    "dir": cdir,
                }
                self.candidates[cid] = entry
                results.append(entry)
        self._save_state()
        return {"ok": True, "operation": "candidates",
                "count": len(results), "candidates": results,
                "note": "no winner selected; agent decides"}

    def plan(self, payload: dict | None = None) -> dict:
        from .planner import plan_asset
        plan = plan_asset(self.original, self.profile)
        return {"ok": True, "operation": "plan", "plan": plan}

    def profile_assets(self, payload: dict | None = None) -> dict:
        from .material_analysis import analyze_materials
        from .metrics import metrics_report
        materials = analyze_materials(self.original)
        metrics = metrics_report(self.original, self.original)
        return {"ok": True, "operation": "profile_assets",
                "counts": {"triangles": self.model.triangle_count,
                           "vertices": self.model.vertex_count,
                           "meshes": len(self.model.meshes)},
                "materials": materials,
                "metrics": metrics}

    def collision(self, payload: dict | None = None) -> dict:
        from .collision import analyze_collision, suggest_collision
        analysis = analyze_collision(self.source_path)
        suggestion = suggest_collision(analysis, self.profile)
        return {"ok": True, "operation": "collision",
                "analysis": analysis, "suggestion": suggestion}

    def lod_policy(self, payload: dict | None = None) -> dict:
        from .lod import make_policy
        payload = payload or {}
        policy = make_policy(
            self.original,
            ratios=(payload.get("ratios") or self.profile.get(
                "lod_ratios", [1.0, 0.5, 0.2, 0.08])),
            viewport_height=int(payload.get("viewport", 240)),
            fov_y=float(payload.get("fov", 60.0)),
            hysteresis=float(payload.get("hysteresis", 0.25)))
        return {"ok": True, "operation": "lod_policy", "policy": policy}

    def character_lod(self, payload: dict | None = None) -> dict:
        from .character_lod import plan_character_lods
        payload = payload or {}
        policy = plan_character_lods(
            bones=int(payload.get("bones", 60)),
            partitions=int(payload.get("partitions", 6)),
            base_animation_hz=float(payload.get("animation_hz", 30.0)),
            allow_facial=bool(payload.get("allow_facial", True)),
            allow_cloth=bool(payload.get("allow_cloth", True)))
        return {"ok": True, "operation": "character_lod", "policy": policy}

    def hlod(self, payload: dict | None = None) -> dict:
        from .hlod import build_hlod
        payload = payload or {}
        paths = payload.get("models") or [self.source_path]
        report = build_hlod(
            paths, payload.get("out") or os.path.join(self.work_dir, "hlod"),
            ratio=float(payload.get("ratio", 0.25)), game=self.model.game,
            group_by_material=not payload.get("merge_all", False))
        return {"ok": True, "operation": "hlod", "report": report}

    def impostor(self, payload: dict | None = None) -> dict:
        from .impostor import export_impostor
        payload = payload or {}
        report = export_impostor(
            self.source_path,
            payload.get("out") or os.path.join(self.work_dir, "impostor"),
            mode=payload.get("mode", "cross"),
            material_index=payload.get("material"),
            scale=float(payload.get("scale", 1.0)))
        return {"ok": True, "operation": "impostor", "report": report}

    def state(self) -> dict:        return {
            "source": self.source_path,
            "source_sha256": self.model.source_sha256,
            "asset_id": self.asset_id,
            "profile": self.profile_name,
            "triangles": self.model.triangle_count,
            "vertices": self.model.vertex_count,
            "materials": len(self.model.materials),
            "protect_regions": list(self.protect),
            "history_depth": len(self.history),
            "candidates": len(self.candidates),
            "last_settings": self.last_settings,
            "work_dir": self.work_dir,
        }

    # -- dispatch ---------------------------------------------------------
    def dispatch(self, request: dict) -> dict:
        operation = (request or {}).get("operation", "")
        handlers = {
            "analyze": self.analyze,
            "classify": self.classify,
            "simplify": self.simplify,
            "generate_lod": self.generate_lod,
            "protect_region": self.protect_region,
            "render_views": self.render_views,
            "validate": self.validate,
            "export_nif": self.export_nif,
            "save_recipe": self.save_recipe,
            "rollback": self.rollback,
            "reset": self.reset,
            "set_decision": self.set_decision,
            "candidates": self.candidates_run,
            "lod_policy": self.lod_policy,
            "plan": self.plan,
            "profile_assets": self.profile_assets,
            "collision": self.collision,
            "character_lod": self.character_lod,
            "hlod": self.hlod,
            "impostor": self.impostor,
            "state": lambda payload=None: {"ok": True,
                                           "operation": "state",
                                           "state": self.state()},
        }
        handler = handlers.get(operation)
        if handler is None:
            return {"ok": False, "operation": operation,
                    "error": f"unknown operation {operation!r}",
                    "operations": sorted(handlers)}
        try:
            return handler(request)
        except Exception as exc:  # noqa: BLE001 - return a JSON error
            return {"ok": False, "operation": operation,
                    "error": f"{type(exc).__name__}: {exc}"}


def _profile_names() -> list[str]:
    from .recipes import list_profiles
    return list_profiles()


def serve(source_path: str, work_dir: str, game: str = "",
          profile: str = "static_prop", size: int = 384,
          stdin=None, stdout=None) -> int:
    """JSON-lines request/response loop for an external agent."""
    import sys
    stdin = stdin or sys.stdin
    stdout = stdout or sys.stdout
    session = AgentSession(source_path, work_dir, game=game, profile=profile,
                           size=size)
    for line in stdin:
        line = line.strip()
        if not line:
            continue
        try:
            request = json.loads(line)
        except json.JSONDecodeError as exc:
            response = {"ok": False, "error": f"invalid JSON: {exc}"}
        else:
            response = session.dispatch(request)
        stdout.write(json.dumps(response, ensure_ascii=False) + "\n")
        stdout.flush()
    return 0
