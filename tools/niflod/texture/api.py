"""JSON-lines API for the external texture agent."""

from __future__ import annotations

import json
import os
import shutil

import numpy as np
from PIL import Image

from . import metrics as tex_metrics
from . import recipes as tex_recipes
from . import resize as tex_resize
from . import text as tex_text
from .atlas import build_atlas
from .classify import classify
from .image import (TextureImage, choose_format, load_texture,
                    load_texture_from_game, save_preview, save_texture)


class TextureSession:
    def __init__(self, source: str, work_dir: str, game: str = "",
                 semantic: str | None = None, preview_size: int = 512):
        self.source = source
        self.work_dir = os.path.abspath(work_dir)
        os.makedirs(self.work_dir, exist_ok=True)
        self.game = game
        self.preview_size = int(preview_size)
        self.original = (load_texture(source) if os.path.isfile(source)
                         else load_texture_from_game(source, game))
        self.current = self.original.rgba.copy()
        self.levels = [self.current]
        self.semantic = semantic or classify(self.original)[ "semantic"]
        self.text_regions: list[dict] = []
        self.history: list[str] = []
        self.operations: list[dict] = []
        self.last_metrics: dict | None = None
        self._load_state()

    @property
    def state_path(self) -> str:
        return os.path.join(self.work_dir, "texture_session.json")

    def _load_state(self) -> None:
        if not os.path.isfile(self.state_path):
            return
        try:
            with open(self.state_path, "r", encoding="utf-8") as f:
                state = json.load(f)
            if state.get("source_sha256") != self.original.source_sha256:
                return
            current = os.path.join(self.work_dir, "current.npy")
            if os.path.isfile(current):
                self.current = np.load(current)
            self.semantic = state.get("semantic", self.semantic)
            self.text_regions = state.get("text_regions", [])
            self.history = state.get("history", [])
            self.operations = state.get("operations", [])
        except Exception:  # noqa: BLE001
            pass

    def _save_state(self) -> None:
        np.save(os.path.join(self.work_dir, "current.npy"),
                np.asarray(self.current, dtype=np.uint8))
        state = {
            "source": self.source,
            "source_sha256": self.original.source_sha256,
            "semantic": self.semantic,
            "text_regions": self.text_regions,
            "history": self.history,
            "operations": self.operations,
            "size": [int(self.current.shape[1]), int(self.current.shape[0])],
        }
        with open(self.state_path, "w", encoding="utf-8") as f:
            json.dump(state, f, indent=2)

    def _snapshot(self, label: str) -> None:
        index = len(self.history)
        path = os.path.join(self.work_dir, "history", f"snap_{index:04d}.npy")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        np.save(path, self.current)
        self.history.append(label)
        self._save_state()

    def _image(self, rgba=None) -> TextureImage:
        return TextureImage(path=self.original.path,
                            rgba=self.current if rgba is None else rgba,
                            source_format=self.original.source_format,
                            source_bytes=self.original.source_bytes,
                            source_sha256=self.original.source_sha256,
                            mip_count=self.original.mip_count)

    def _metrics(self) -> dict:
        # Output size/quality are unknown until export; probe a temporary DDS
        # and measure the decoded result so compression error is included.
        tmp = os.path.join(self.work_dir, "_size_probe.dds")
        quality = self.current
        output_mips = len(self.levels)
        try:
            save_texture(self._image(), tmp,
                         fmt=choose_format(self.original, "auto"),
                         mipmaps=self.levels)
            output_bytes = os.path.getsize(tmp)
            decoded = load_texture(tmp)
            quality = decoded.rgba
            output_mips = max(1, decoded.mip_count)
            os.remove(tmp)
        except Exception:  # noqa: BLE001
            output_bytes = int(self.current.nbytes)
        text_report = (tex_text.compare_regions(self.original.rgba, quality,
                                                self.text_regions)
                       if self.text_regions else None)
        metrics = tex_metrics.compare(
            self.original.rgba, quality, self.semantic, self.text_regions,
            self.original.source_bytes, output_bytes,
            max(1, self.original.mip_count), output_mips, text_report)
        acceptance = tex_metrics.acceptance(metrics)
        metrics["status"] = acceptance["status"]
        metrics["acceptance"] = acceptance
        self.last_metrics = metrics
        return metrics

    def _previews(self) -> dict:
        out = os.path.join(self.work_dir, "previews")
        os.makedirs(out, exist_ok=True)
        paths = {}
        paths["original"] = save_preview(self.original, os.path.join(out, "original.png"))
        paths["optimized"] = save_preview(self._image(), os.path.join(out, "optimized.png"))
        src = self.original.rgba
        opt = tex_metrics._upscale(self.current, src.shape[1], src.shape[0])
        diff = np.abs(src[..., :3].astype(np.int16) - opt[..., :3].astype(np.int16))
        diff_img = np.zeros((src.shape[0], src.shape[1], 4), dtype=np.uint8)
        diff_img[..., 0] = np.clip(diff.max(axis=2) * 4, 0, 255)
        diff_img[..., 3] = 255
        paths["difference"] = save_preview(
            TextureImage(path="difference", rgba=diff_img),
            os.path.join(out, "difference.png"))
        alpha = np.zeros((self.current.shape[0], self.current.shape[1], 4),
                         dtype=np.uint8)
        alpha[..., 0] = alpha[..., 1] = alpha[..., 2] = self.current[..., 3]
        alpha[..., 3] = 255
        paths["alpha"] = save_preview(
            TextureImage(path="alpha", rgba=alpha),
            os.path.join(out, "alpha.png"))
        norm = self.current.copy()
        if self.semantic == "normal":
            norm[..., :3] = np.clip(
                (norm[..., :3].astype(np.float32) / 127.5 - 1.0) * 127.5 + 127.5,
                0, 255).astype(np.uint8)
        paths["normal"] = save_preview(
            TextureImage(path="normal", rgba=norm),
            os.path.join(out, "normal.png"))
        for i, level in enumerate(self.levels):
            paths[f"mip{i}"] = save_preview(
                TextureImage(path=f"mip{i}", rgba=level),
                os.path.join(out, f"mip{i}.png"))
        return paths

    def analyze(self, payload: dict | None = None) -> dict:
        return {"ok": True, "operation": "analyze",
                "texture": self.original.to_dict(),
                "semantic": self.semantic,
                "classification": classify(self.original),
                "state": self.state(),
                "operations": ["analyze", "classify", "set_semantic",
                               "set_text_regions", "resize", "variants",
                               "metrics", "render_previews", "export",
                               "save_recipe", "rollback", "reset", "state",
                               "atlas"]}

    def classify(self, payload: dict | None = None) -> dict:
        return {"ok": True, "operation": "classify",
                "classification": classify(self.original)}

    def set_semantic(self, payload: dict) -> dict:
        semantic = payload.get("semantic", self.semantic)
        self.semantic = semantic
        self._save_state()
        return {"ok": True, "operation": "set_semantic",
                "semantic": semantic, "state": self.state()}

    def set_text_regions(self, payload: dict) -> dict:
        regions = payload.get("regions")
        if regions is None:
            regions = tex_text.detect_text(self.original.rgba)
        self.text_regions = regions
        self._save_state()
        return {"ok": True, "operation": "set_text_regions",
                "regions": regions, "ocr_available": tex_text.ocr_available()}

    def resize(self, payload: dict) -> dict:
        ratio = payload.get("ratio")
        width = payload.get("width")
        height = payload.get("height")
        if width is None or height is None:
            if ratio is None:
                raise ValueError("resize needs width/height or ratio")
            width, height = tex_resize.fit_dimensions(
                self.original.width, self.original.height, float(ratio),
                int(payload.get("align", 4)))
        self._snapshot("before resize")
        semantic = payload.get("semantic", self.semantic)
        self.semantic = semantic
        current, warnings = tex_resize.resize(
            self.original, int(width), int(height),
            semantic=semantic,
            text_regions=self.text_regions,
            filter_name=payload.get("filter", "auto"))
        self.current = current
        if payload.get("generate_mipmaps", True):
            self.levels, mip_stats = tex_resize.generate_mipmaps(
                current, semantic=payload.get("semantic", self.semantic),
                min_size=int(payload.get("min_size", 4)))
        else:
            self.levels, mip_stats = [current], []
        self.operations = [{
            "type": "resize", "width": int(width), "height": int(height),
            "filter": payload.get("filter", "auto"),
            "semantic": payload.get("semantic", self.semantic),
        }]
        if payload.get("generate_mipmaps", True):
            self.operations.append({"type": "generate_mipmaps",
                                    "alpha_coverage": True})
        metrics = self._metrics()
        previews = self._previews()
        self._save_state()
        return {"ok": True, "operation": "resize",
                "resolution": [int(width), int(height)],
                "warnings": warnings, "mipmaps": mip_stats,
                "metrics": metrics, "previews": previews,
                "state": self.state()}

    def variants(self, payload: dict | None = None) -> dict:
        payload = payload or {}
        ratios = payload.get("ratios") or [1.0, 0.75, 0.5, 0.25, 0.125]
        variants = []
        for ratio in ratios:
            width, height = tex_resize.fit_dimensions(
                self.original.width, self.original.height, float(ratio), 4)
            current, warnings = tex_resize.resize(
                self.original, width, height, semantic=self.semantic,
                text_regions=self.text_regions)
            levels, mip_stats = tex_resize.generate_mipmaps(current, self.semantic)
            metrics = tex_metrics.compare(
                self.original.rgba, current, self.semantic, self.text_regions,
                self.original.source_bytes, int(current.nbytes),
                max(1, self.original.mip_count), len(levels))
            acceptance = tex_metrics.acceptance(metrics)
            metrics["status"] = acceptance["status"]
            metrics["acceptance"] = acceptance
            variants.append({"ratio": ratio, "resolution": [width, height],
                             "metrics": metrics, "mipmaps": mip_stats,
                             "errors": acceptance.get("errors", []),
                             "warnings": warnings})
        return {"ok": True, "operation": "variants", "variants": variants,
                "note": "no winner selected; agent decides"}

    def metrics(self, payload: dict | None = None) -> dict:
        return {"ok": True, "operation": "metrics",
                "metrics": self._metrics(), "state": self.state()}

    def render_previews(self, payload: dict | None = None) -> dict:
        return {"ok": True, "operation": "render_previews",
                "previews": self._previews()}

    def export(self, payload: dict | None = None) -> dict:
        payload = payload or {}
        fmt = payload.get("format", "auto")
        ext = payload.get("extension")
        if not ext:
            ext = ".tga" if str(fmt).lower() == "tga" else (
                ".png" if str(fmt).lower() == "png" else ".dds")
        out = payload.get("output") or os.path.join(
            self.work_dir, "outputs",
            f"{os.path.splitext(os.path.basename(self.source))[0]}"
            f"_{self.current.shape[1]}x{self.current.shape[0]}{ext}")
        os.makedirs(os.path.dirname(os.path.abspath(out)) or ".", exist_ok=True)
        written = save_texture(self._image(), out, fmt=fmt, mipmaps=self.levels)
        written["sha256"] = tex_recipes._sha256_file(out)
        metrics = self._metrics()
        return {"ok": True, "operation": "export", "export": written,
                "metrics": metrics}

    def save_recipe(self, payload: dict | None = None) -> dict:
        payload = payload or {}
        export = self.export({"output": payload.get("output")})["export"]
        metrics = self._metrics()
        operations = payload.get("operations") or (self.operations or [{
            "type": "resize", "width": self.current.shape[1],
            "height": self.current.shape[0], "filter": "auto",
        }, {"type": "generate_mipmaps", "alpha_coverage": True}])
        recipe = tex_recipes.make_texture_recipe(
            self.original, self.semantic, operations, metrics,
            text_regions=self.text_regions,
            review=payload.get("review"),
            limits=payload.get("validation"),
            output_sha256=export["sha256"])
        path = payload.get("recipe_path") or os.path.join(
            self.work_dir, "texture_recipe.json")
        os.makedirs(os.path.dirname(os.path.abspath(path)) or ".", exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(recipe, f, indent=2)
        return {"ok": True, "operation": "save_recipe", "recipe": path,
                "recipe_data": recipe, "export": export, "metrics": metrics}

    def rollback(self, payload: dict | None = None) -> dict:
        if not self.history:
            return {"ok": False, "operation": "rollback",
                    "error": "history is empty"}
        index = len(self.history) - 1
        path = os.path.join(self.work_dir, "history", f"snap_{index:04d}.npy")
        if os.path.isfile(path):
            self.current = np.load(path)
        self.history.pop()
        self.levels = [self.current]
        self._save_state()
        return {"ok": True, "operation": "rollback", "state": self.state()}

    def reset(self, payload: dict | None = None) -> dict:
        self._snapshot("before reset")
        self.current = self.original.rgba.copy()
        self.levels = [self.current]
        self.operations = []
        self._save_state()
        return {"ok": True, "operation": "reset", "state": self.state()}

    def atlas(self, payload: dict) -> dict:
        paths = payload.get("textures") or []
        items = []
        for path in paths:
            items.append(load_texture(path) if os.path.isfile(path)
                         else load_texture_from_game(path, self.game))
        result = build_atlas(items, max_size=int(payload.get("max_size", 2048)),
                             padding=int(payload.get("padding", 2)),
                             name=payload.get("name", "atlas"))
        name = payload.get("name", "atlas")
        atlas_path = os.path.join(self.work_dir, f"{name}.dds")
        levels = tex_resize.generate_mipmaps(result["rgba"],
                                             semantic="diffuse")[0]
        written = save_texture(
            TextureImage(path=f"{name}.dds", rgba=result["rgba"]), atlas_path,
            fmt=payload.get("format", "dxt5"), mipmaps=levels)
        preview = os.path.join(self.work_dir, "atlas_preview.png")
        save_preview(TextureImage(path="atlas", rgba=result["rgba"]), preview)
        mapping_path = os.path.join(self.work_dir, "atlas_mapping.json")
        mapping = [{**entry, "atlas": f"{name}.dds"}
                   for entry in result["mapping"]]
        with open(mapping_path, "w", encoding="utf-8") as f:
            json.dump({"name": name,
                       "width": result["width"],
                       "height": result["height"],
                       "atlas": f"{name}.dds",
                       "texture": written,
                       "mapping": mapping,
                       "used_ratio": result["used_ratio"]}, f, indent=2)
        return {"ok": True, "operation": "atlas",
                "width": result["width"], "height": result["height"],
                "used_ratio": result["used_ratio"], "preview": preview,
                "texture": written,
                "mapping": mapping_path,
                "note": "apply the mapping with the model recipe atlas_uv"}

    def state(self) -> dict:
        return {
            "source": self.source,
            "source_sha256": self.original.source_sha256,
            "semantic": self.semantic,
            "resolution": [int(self.current.shape[1]), int(self.current.shape[0])],
            "original_resolution": [self.original.width, self.original.height],
            "mipmaps": len(self.levels),
            "history_depth": len(self.history),
            "text_regions": len(self.text_regions),
            "work_dir": self.work_dir,
        }

    def dispatch(self, request: dict) -> dict:
        operation = (request or {}).get("operation", "")
        handlers = {
            "analyze": self.analyze,
            "classify": self.classify,
            "set_semantic": self.set_semantic,
            "set_text_regions": self.set_text_regions,
            "resize": self.resize,
            "variants": self.variants,
            "metrics": self.metrics,
            "render_previews": self.render_previews,
            "export": self.export,
            "save_recipe": self.save_recipe,
            "rollback": self.rollback,
            "reset": self.reset,
            "atlas": self.atlas,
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
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "operation": operation,
                    "error": f"{type(exc).__name__}: {exc}"}


def serve(source: str, work_dir: str, game: str = "",
          semantic: str | None = None, preview_size: int = 512,
          stdin=None, stdout=None) -> int:
    import sys
    stdin = stdin or sys.stdin
    stdout = stdout or sys.stdout
    session = TextureSession(source, work_dir, game=game, semantic=semantic,
                             preview_size=preview_size)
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
