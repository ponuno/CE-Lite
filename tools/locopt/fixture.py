"""Synthetic Goodsprings session used by the fixture GUI and tests.

The fixture is deliberately complete: a 3x3 location graph, a budget report,
five deterministic candidates, profiling history, renders, a mock AI decision and
a 37-cut simplification summary.  It uses no game assets and no hardware.
"""

from __future__ import annotations

import os
from typing import Any

from . import LOCATION_VERSION
from .agent_api import build_agent_request, decision_record
from . import cameras as cameras_mod
from . import candidates as candidates_mod
from . import changes as changes_mod
from . import cost as cost_mod
from . import metrics as metrics_mod
from .gui import profiling as profiling_mod
from . import recipes as recipes_mod
from . import validate as validate_mod
from .location_graph import build_synthetic_graph, form_id
from .profile import budget_for, profile_graph
from .util import form_id as _form_id, read_json, sha256_json, write_json, \
    write_text

SESSION_SCHEMA_VERSION = 1
LOCATION = "Goodsprings"
FIXTURE_CANDIDATE = "c002"

_LARGE = [("GSPropA", 1024, "DXT1", 262144)]
_LARGE += [(f"GSProp{chr(ord('B') + index)}", 512, "DXT5", 131072)
           for index in range(8)]
_OTHER_512 = [f"GSOther512_{index}" for index in range(1, 9)]
_OTHER_256 = [f"GSOther256_{index}" for index in range(1, 5)]
_SMALL = [f"GSClutterTex{index}" for index in range(1, 9)]


def _texture_key(name: str) -> str:
    return f"textures/fixture/{name.lower()}.dds"


def _model_key(name: str) -> str:
    return f"meshes/fixture/{name.lower()}.nif"


def _textures_spec() -> dict:
    spec: dict[str, dict] = {}
    for name, width, fourcc, byte_count in _LARGE:
        spec[_texture_key(name)] = {
            "width": width, "height": width, "fourcc": fourcc,
            "bytes": byte_count,
        }
    for name in _OTHER_512:
        spec[_texture_key(name)] = {
            "width": 256, "height": 256, "fourcc": "DXT1", "bytes": 32768,
        }
    for name in _OTHER_256:
        spec[_texture_key(name)] = {
            "width": 256, "height": 256, "fourcc": "DXT5", "bytes": 32768,
        }
    for name in _SMALL:
        spec[_texture_key(name)] = {
            "width": 128, "height": 128, "fourcc": "DXT1", "bytes": 8192,
        }
    return spec


def _models_spec() -> dict:
    spec: dict[str, dict] = {}
    prop_values = [
        ("GSPropA", 6300, 4095, "GSPropA", "GSOther512_1", 200000),
        ("GSPropB", 5600, 3640, "GSPropB", "GSOther512_2", 190000),
        ("GSPropC", 5100, 3315, "GSPropC", "GSOther512_3", 180000),
        ("GSPropD", 4450, 2893, "GSPropD", "GSOther512_4", 170000),
        ("GSPropE", 4000, 2600, "GSPropE", "GSOther512_5", 160000),
        ("GSPropF", 4012, 2608, "GSPropF", "GSOther512_6", 160000),
    ]
    for name, tris, verts, large, other, byte_count in prop_values:
        spec[_model_key(name)] = {
            "triangles": tris, "vertices": verts, "materials": 10,
            "meshes": 10, "alpha_surfaces": 1,
            "collision_triangles": 24, "collision_shapes": 1,
            "bytes": byte_count,
            "textures": [_texture_key(large), _texture_key(other)],
        }
    for index, name in enumerate(("ZLightFixtureA", "ZLightFixtureB")):
        spec[_model_key(name)] = {
            "triangles": 24, "vertices": 16, "materials": 4, "meshes": 2,
            "alpha_surfaces": 0, "collision_triangles": 0,
            "collision_shapes": 0, "bytes": 4096,
            "textures": [_texture_key(_LARGE[6 + index][0]),
                         _texture_key(_OTHER_512[6 + index])],
        }
    spec[_model_key("GSDoorA")] = {
        "triangles": 40, "vertices": 20, "materials": 2, "meshes": 2,
        "alpha_surfaces": 0, "collision_triangles": 12,
        "collision_shapes": 1, "bytes": 3072,
        "textures": [_texture_key("GSPropI"), _texture_key("GSOther256_1")],
    }
    spec[_model_key("GSDoorB")] = {
        "triangles": 40, "vertices": 20, "materials": 2, "meshes": 2,
        "alpha_surfaces": 0, "collision_triangles": 12,
        "collision_shapes": 1, "bytes": 3072,
        "textures": [_texture_key("GSOther256_2")],
    }
    for index, name in enumerate(_SMALL, start=1):
        spec[_model_key(f"GSClutterCrate{index:02d}")] = {
            "triangles": 120, "vertices": 80, "materials": 3, "meshes": 1,
            "alpha_surfaces": 0, "collision_triangles": 12,
            "collision_shapes": 1, "bytes": 8192,
            "textures": [_texture_key(name)],
        }
    spec[_model_key("GSDetailRock")] = {
        "triangles": 10, "vertices": 8, "materials": 1, "meshes": 1,
        "alpha_surfaces": 0, "collision_triangles": 0, "collision_shapes": 0,
        "bytes": 2048,
        "textures": [_texture_key("GSOther256_3"), _texture_key("GSOther256_4")],
    }
    return spec


def _cells_spec() -> list[dict]:
    ref_id = 0x00100000
    base_id = 0x00200000
    refs: list[dict] = []

    def add(signature, edid, model, *, protected=False, reasons=None,
            kind=None, position=None, scale=1.0, teleport=None,
            flags=0, quest_alias=False):
        nonlocal ref_id, base_id
        ref_id += 1
        base_id += 1
        ref = {
            "ref": _form_id(ref_id),
            "base": _form_id(base_id),
            "signature": signature,
            "edid": edid,
            "model": model,
            "position": position or [0.0, 0.0, 0.0],
            "scale": scale,
            "flags": flags,
        }
        if protected:
            ref["protected"] = True
            ref["protected_reasons"] = reasons or ["explicit"]
        if kind:
            ref["kind"] = kind
        if teleport:
            ref["teleport"] = teleport
        if quest_alias:
            ref["quest_alias"] = True
        refs.append(ref)
        return ref

    door_refs = []
    for index, name in enumerate(("GSPropA", "GSPropB", "GSPropC", "GSPropD",
                                  "GSPropE", "GSPropF")):
        for copy in range(2):
            add("STAT", f"{name}Ref{copy + 1}", _model_key(name),
                position=[-1200 + index * 360 + copy * 90,
                          120 + index * 40, 32.0])
    for index, name in enumerate(_SMALL, start=1):
        add("MISC", f"GSClutterCrate{index:02d}", _model_key(
            f"GSClutterCrate{index:02d}"),
            position=[-900 + index * 180, -400 + index * 20, 16.0])
    for index, name in enumerate(("ZLightFixtureA", "ZLightFixtureB")):
        for copy in range(5):
            add("STAT", f"{name}Ref{copy + 1}", _model_key(name),
                position=[-700 + copy * 320 + index * 120,
                          600 + index * 120, 180.0])
    for index in range(2):
        door = add("DOOR", f"GSDoor{chr(ord('A') + index)}",
                   _model_key(f"GSDoor{chr(ord('A') + index)}"),
                   position=[-400 + index * 800, -900, 0.0],
                   teleport={"dest": ""})
        door_refs.append(door)
    for index in range(95):
        add("STAT", f"GSDetailRock{index:02d}", _model_key("GSDetailRock"),
            position=[-1800 + (index % 19) * 190,
                      -1600 + (index // 19) * 300, 8.0])
    for index in range(2):
        add("LIGH", f"GSLight{index + 1:02d}", None, kind="light",
            position=[-300 + index * 600, 0.0, 260.0])
    for index in range(18):
        add("ACHR", f"GSSettler{index + 1:02d}", None, kind="actor",
            position=[-900 + (index % 6) * 300,
                      -200 + (index // 6) * 260, 0.0])
    # Door destinations point at the other door so every destination resolves.
    door_refs[0]["teleport"]["dest"] = door_refs[1]["ref"]
    door_refs[1]["teleport"]["dest"] = door_refs[0]["ref"]

    return [{
        "edid": LOCATION,
        "form_id": _form_id(0x000F0000),
        "gx": -17,
        "gy": 1,
        "interior": False,
        "world": "0x000DA726",
        "refs": refs,
    }, {
        "edid": "GoodspringsNorth", "form_id": _form_id(0x000F0001),
        "gx": -17, "gy": 2, "interior": False, "world": "0x000DA726",
        "refs": [],
    }, {
        "edid": "GoodspringsSouth", "form_id": _form_id(0x000F0002),
        "gx": -17, "gy": 0, "interior": False, "world": "0x000DA726",
        "refs": [],
    }, {
        "edid": "GoodspringsEast", "form_id": _form_id(0x000F0003),
        "gx": -16, "gy": 1, "interior": False, "world": "0x000DA726",
        "refs": [],
    }, {
        "edid": "GoodspringsWest", "form_id": _form_id(0x000F0004),
        "gx": -18, "gy": 1, "interior": False, "world": "0x000DA726",
        "refs": [],
    }, {
        "edid": "GoodspringsNE", "form_id": _form_id(0x000F0005),
        "gx": -16, "gy": 2, "interior": False, "world": "0x000DA726",
        "refs": [],
    }, {
        "edid": "GoodspringsNW", "form_id": _form_id(0x000F0006),
        "gx": -18, "gy": 2, "interior": False, "world": "0x000DA726",
        "refs": [],
    }, {
        "edid": "GoodspringsSE", "form_id": _form_id(0x000F0007),
        "gx": -16, "gy": 0, "interior": False, "world": "0x000DA726",
        "refs": [],
    }, {
        "edid": "GoodspringsSW", "form_id": _form_id(0x000F0008),
        "gx": -18, "gy": 0, "interior": False, "world": "0x000DA726",
        "refs": [],
    }]


def fixture_graph():
    spec = {
        "location": LOCATION,
        "kind": "area",
        "cells": _cells_spec(),
        "models": _models_spec(),
        "textures": _textures_spec(),
        "source_sha256": {
            "esm": "f" * 64,
            "cell": sha256_json({"fixture": LOCATION}),
        },
    }
    return build_synthetic_graph(spec)


def fixture_grid() -> list[dict]:
    return [
        {"id": "c001", "name": "conservative", "max_refs": 0,
         "decimate": 0.90, "mesh_bin": 0, "hlod": 0.0, "texture": 512,
         "drop_small": 0, "keep_lights": 0},
        {"id": FIXTURE_CANDIDATE, "name": "balanced", "max_refs": 119,
         "decimate": 0.70, "mesh_bin": 1024, "hlod": 0.0, "texture": 256,
         "drop_small": 0, "keep_lights": 0},
        {"id": "c003", "name": "aggressive", "max_refs": 110,
         "decimate": 0.55, "mesh_bin": 512, "hlod": 0.0, "texture": 128,
         "drop_small": 0, "keep_lights": 0},
        {"id": "c004", "name": "clutter_cap", "max_refs": 119,
         "decimate": 0.85, "mesh_bin": 1024, "hlod": 0.0, "texture": 512,
         "drop_small": 0, "keep_lights": 0},
        {"id": "c005", "name": "texture_first", "max_refs": 0,
         "decimate": 0.95, "mesh_bin": 0, "hlod": 0.0, "texture": 64,
         "drop_small": 0, "keep_lights": 0},
    ]


def _mock_comments(cuts: list[dict]) -> list[dict]:
    comments = []
    for index, cut in enumerate(cuts):
        numbers: dict[str, int] = {}
        after = cut.get("after") or {}
        before = cut.get("before") or {}
        for key in ("triangles", "texture_vram", "draw_calls", "lights",
                    "actors"):
            if key in after:
                numbers[key] = int(after[key])
                break
        if not numbers:
            for key in ("triangles", "texture_vram", "draw_calls", "lights"):
                if key in before:
                    numbers[key] = int(before[key])
                    break
        if index == 3 and "triangles" in numbers:
            numbers["triangles"] += 100  # fixture: flagged inconsistent
        operation = str(cut.get("operation") or "").replace("_", " ")
        scope = cut.get("scope") or {}
        target = (scope.get("ref") or scope.get("texture")
                  or scope.get("model") or scope.get("cell") or "scope")
        text = (f"{operation} on {target}: the deterministic cut is "
                f"consistent with the location budget; kept silhouettes and "
                f"protected refs.")
        comments.append({
            "cut_id": cut.get("cut_id"),
            "text": text,
            "confidence": round(0.72 + (index % 5) * 0.04, 2),
            "numbers": numbers,
            "provider": {"name": "fixture-agent", "model": "mock-local-1"},
            "prompt_hash": sha256_json({"fixture": index}),
            "response_hash": sha256_json({"comment": index}),
        })
    return comments


def _mock_agent_decision(request: dict, location_report: dict,
                         candidates: dict) -> dict:
    response = {
        "response_version": 1,
        "asset_id": request.get("asset_id"),
        "decision": "select_candidate",
        "classification": "building",
        "confidence": 0.78,
        "reasoning_summary": (
            "GPU triangles and draws are not the limiter after c002; texture "
            "VRAM and streaming are. c002 meets the 20 FPS planning budget "
            "without touching protected doors or quest refs."),
        "requires_human_review": True,
        "provider": "fixture-agent",
        "model": "mock-local-1",
        "candidate_id": FIXTURE_CANDIDATE,
        "parameters": {"decimate": 0.70, "texture_max": 256},
    }
    return decision_record(
        response, request,
        provider={"name": "fixture-agent", "model": "mock-local-1"})


def _timeline(*, graph, report, candidates, decision, validation,
              summary) -> list[dict]:
    steps = [
        {
            "id": "scan",
            "title": "Scan location",
            "status": "done",
            "input_digest": graph.source_sha256.get("cell", ""),
            "output_digest": graph.graph_hash(),
            "detail": f"{len(graph.cells)} cells, {len(graph.refs)} refs, "
                      f"{len(graph.models)} models",
        },
        {
            "id": "profile",
            "title": "Profile budget",
            "status": report.get("status") or "done",
            "input_digest": graph.graph_hash(),
            "output_digest": report.get("graph_sha256", ""),
            "detail": "hotspots: " + ", ".join(report.get("hotspots") or [])
                      if report.get("hotspots") else "no hotspot",
        },
        {
            "id": "candidates",
            "title": "Generate candidates",
            "status": "done",
            "input_digest": report.get("graph_sha256", ""),
            "output_digest": sha256_json(candidates),
            "detail": f"{len(candidates.get('candidates') or [])} deterministic "
                      f"candidates",
        },
        {
            "id": "agent_decision",
            "title": "Agent decision",
            "status": decision["validation"]["status"],
            "input_digest": decision.get("prompt_hash", ""),
            "output_digest": decision.get("response_hash", ""),
            "provider": decision.get("provider"),
            "decision": decision.get("decision"),
            "candidate_id": decision.get("candidate_id"),
            "confidence": decision.get("confidence"),
            "rationale": decision.get("reasoning_summary"),
            "requires_human_review": decision.get(
                "requires_human_review"),
        },
        {
            "id": "validate",
            "title": "Validate candidate",
            "status": validation.get("status"),
            "input_digest": sha256_json(summary.get("summary") or {}),
            "output_digest": validation.get("validation_sha256", ""),
            "detail": "failed: " + ", ".join(validation.get("failed") or [])
                      if validation.get("failed") else "all checks passed",
        },
        {
            "id": "apply",
            "title": "Apply location recipe",
            "status": "pending",
            "input_digest": summary.get("summary_sha256", ""),
            "output_digest": "",
            "detail": "pack is built in fixture/pack; approval is pending",
        },
    ]
    return steps


# ---------------------------------------------------------------------------
# Renders
# ---------------------------------------------------------------------------


_PALETTE = [
    (118, 126, 138), (139, 112, 92), (96, 122, 104), (132, 118, 91),
    (92, 106, 128), (124, 98, 108), (102, 126, 123), (142, 128, 108),
]


def _render_scene(graph, view: dict, *, removed: set[str],
                  ratio: float, label: str, path: str) -> None:
    try:
        from PIL import Image, ImageDraw, ImageFont
    except Exception:
        return
    width, height = 640, 360
    image = Image.new("RGB", (width, height), (22, 25, 30))
    draw = ImageDraw.Draw(image)
    for y in range(140):
        shade = int(20 + y * 0.25)
        draw.rectangle([0, y, width, y + 1], fill=(shade, shade + 4,
                                                   shade + 10))
    draw.rectangle([0, 140, width, height], fill=(40, 44, 38))
    for line in range(0, width, 48):
        draw.line([(line, 360), (width // 2, 140)], fill=(48, 52, 44))
    refs = sorted(graph.refs, key=lambda ref: (
        float((ref.get("position") or [0, 0, 0])[1]),
        ref["ref"]))
    xs = [float((ref.get("position") or [0, 0, 0])[0]) for ref in refs] or [0]
    ys = [float((ref.get("position") or [0, 0, 0])[1]) for ref in refs] or [0]
    min_x, max_x = min(xs) - 1, max(xs) + 1
    min_y, max_y = min(ys) - 1, max(ys) + 1
    for ref in refs:
        if ref["ref"] in removed:
            continue
        model = graph.model(ref.get("model")) or {}
        position = ref.get("position") or [0, 0, 0]
        sx = int(40 + (float(position[0]) - min_x) / (max_x - min_x)
                 * (width - 80))
        sy = int(300 - (float(position[1]) - min_y) / (max_y - min_y) * 120)
        size = int(min(40, max(5, (_as_int(model.get("triangles")) ** 0.5)
                               * 0.55 * ratio)))
        kind = ref.get("kind") or "static"
        if kind == "actor":
            color = (180, 160, 120)
            draw.ellipse([sx - 4, sy - 14, sx + 4, sy - 2], fill=color)
        elif kind == "light":
            color = (220, 190, 90)
            draw.ellipse([sx - 5, sy - 5, sx + 5, sy + 5], fill=color)
        elif kind == "door":
            color = (150, 90, 60)
            draw.rectangle([sx - 6, sy - 22, sx + 6, sy], fill=color)
        else:
            color = _PALETTE[_stable_index(ref.get("model") or ref["ref"])
                             % len(_PALETTE)]
            draw.rectangle([sx - size, sy - size, sx + size, sy], fill=color)
        if ref.get("protected"):
            draw.rectangle([sx - size - 2, sy - size - 2, sx + size + 2,
                            sy + 2], outline=(230, 180, 80))
    draw.rectangle([0, 0, width - 1, 28], fill=(12, 14, 18))
    draw.text((12, 8), f"{graph.location} · {view['name']} · {label}",
              fill=(220, 224, 230))
    draw.rectangle([0, height - 24, width, height], fill=(12, 14, 18))
    draw.text((12, height - 20),
              "fixture render · not a hardware capture",
              fill=(150, 156, 166))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    image.save(path)


def _as_int(value: Any) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def _stable_index(value: str) -> int:
    return int(sha256_json({"value": str(value)})[:8], 16)


def _render_all(graph, candidate: dict, renders_dir: str) -> dict:
    removed = {
        str(cut.get("scope", {}).get("ref"))
        for cut in candidate.get("cuts") or []
        if cut.get("operation") in ("cap_refs", "drop_small", "remove_hidden")
    }
    ratio = float((candidate.get("spec") or {}).get("decimate") or 1.0)
    camera_value = cameras_mod.build_cameras(graph)
    layout = {}
    for view in camera_value["views"][:3]:
        name = view["id"]
        baseline = os.path.join(renders_dir, "baseline", f"{name}.png")
        after = os.path.join(renders_dir, "after", f"{name}.png")
        diff = os.path.join(renders_dir, "diff", f"{name}.png")
        _render_scene(graph, view, removed=set(), ratio=1.0,
                      label="before", path=baseline)
        _render_scene(graph, view, removed=removed, ratio=ratio,
                      label="after", path=after)
        try:
            from PIL import Image, ImageChops
            with Image.open(baseline) as before_image, \
                    Image.open(after) as after_image:
                difference = ImageChops.difference(before_image.convert("RGB"),
                                                   after_image.convert("RGB"))
                gray = difference.convert("L").point(
                    lambda value: 255 if value > 8 else 0)
                overlay = Image.new("RGB", before_image.size, (18, 20, 24))
                overlay.paste((220, 80, 70), mask=gray)
                os.makedirs(os.path.dirname(diff), exist_ok=True)
                overlay.save(diff)
        except Exception:
            pass
        layout[name] = {"before": f"renders/baseline/{name}.png",
                        "after": f"renders/after/{name}.png",
                        "diff": f"renders/diff/{name}.png"}
    return layout


# ---------------------------------------------------------------------------
# Session builder
# ---------------------------------------------------------------------------


def build_session(out_dir: str) -> dict:
    out_dir = os.path.abspath(out_dir)
    os.makedirs(out_dir, exist_ok=True)
    graph = fixture_graph()
    camera_value = cameras_mod.build_cameras(graph)
    report = profile_graph(
        graph, target_fps=20,
        budget_override={"lights": 2, "actors": 20})
    report["estimated"] = cost_mod.estimate_report(report, source="fixture")
    budget = report["budget"]
    grid = fixture_grid()
    candidate_result = candidates_mod.generate_candidates(
        graph, budget=budget, grid=grid,
        out_dir=os.path.join(out_dir, "candidates"))
    selected = candidates_mod.apply_plan(
        graph, next(spec for spec in grid
                    if spec["id"] == FIXTURE_CANDIDATE), budget=budget)
    selected_plan = candidates_mod.build_plan(
        graph, next(spec for spec in grid
                    if spec["id"] == FIXTURE_CANDIDATE), budget, selected)
    change_log = {
        "schema_version": 1,
        "tool_version": LOCATION_VERSION,
        "location": graph.location,
        "candidate_id": FIXTURE_CANDIDATE,
        "before": selected["before"],
        "after": selected["after"],
        "cuts": selected["cuts"],
    }

    comments = _mock_comments(selected["cuts"])
    commentary = {
        "summary": (
            "Most of the win came from removing eight disposable clutter refs, "
            "decimating the six repeated shack props and resizing nine distant "
            "textures. Protected doors and the two quest-related markers were "
            "untouched."),
        "provider": {"name": "fixture-agent", "model": "mock-local-1"},
    }
    summary = changes_mod.build_summary(
        graph, selected, report, comments=comments, ai_commentary=commentary)
    summary_path = os.path.join(
        out_dir, "candidates", FIXTURE_CANDIDATE, "simplification_summary.json")
    write_json(summary, summary_path)
    write_text(metrics_mod.summary_markdown(summary),
               os.path.join(os.path.dirname(summary_path),
                            "simplification_summary.md"))

    recipe = candidates_mod.build_location_recipe(
        graph, next(spec for spec in grid
                    if spec["id"] == FIXTURE_CANDIDATE), budget, selected)
    metrics_doc = read_json(os.path.join(
        out_dir, "candidates", FIXTURE_CANDIDATE, "metrics.json"))
    validation = validate_mod.validate_candidate(
        graph, report, selected, recipe=recipe, summary=summary)
    validation_path = os.path.join(
        out_dir, "candidates", FIXTURE_CANDIDATE, "validation.json")
    write_json(validation, validation_path)

    # Build the pack twice: the second pass records the deterministic payload
    # hash in the recipe and the final validation result.
    pack_dir = os.path.join(out_dir, "pack")
    first = recipes_mod.apply_recipe(
        recipe, out_dir=pack_dir, report=report, metrics=metrics_doc,
        summary=summary, plan=selected_plan, change_log=change_log,
        validation=validation)
    recipe["result"]["output_sha256"] = first["output_sha256"]
    recipe["recipe_sha256"] = recipes_mod.location_recipe_sha256(recipe)
    validation = validate_mod.validate_candidate(
        graph, report, selected, recipe=recipe, summary=summary,
        output_sha256=first["output_sha256"])
    recipe["result"]["validation"] = validation["status"]
    recipe["recipe_sha256"] = recipes_mod.location_recipe_sha256(recipe)
    applied = recipes_mod.apply_recipe(
        recipe, out_dir=pack_dir, report=report, metrics=metrics_doc,
        summary=summary, plan=selected_plan, change_log=change_log,
        validation=validation)
    verify = recipes_mod.verify_recipe(
        recipe, out_dir=pack_dir, report=report, metrics=metrics_doc,
        summary=summary, plan=selected_plan, change_log=change_log,
        validation=validation)
    write_json(validation, validation_path)
    write_json(recipe, os.path.join(
        out_dir, "candidates", FIXTURE_CANDIDATE, "recipe.json"))

    renders = _render_all(graph, selected, os.path.join(out_dir, "renders"))

    # Agent request/decision.
    agent_view = build_agent_request(
        location_report=report, candidates=candidate_result,
        profiling=profiling_mod.synthetic_snapshot(
            location=graph.location, target_fps=20),
        constraints={"budget_override": {"lights": 2, "actors": 20}})
    request = agent_view["request"]
    decision = _mock_agent_decision(request, report, candidate_result)
    timeline = _timeline(graph=graph, report=report,
                         candidates=candidate_result, decision=decision,
                         validation=validation, summary=summary)
    timeline[-1]["output_digest"] = applied["output_sha256"]
    timeline[-1]["status"] = validation.get("status", "pending")
    timeline[-1]["detail"] = (
        f"pack payload {applied['output_sha256'][:12]}… · verification "
        f"{verify['status']} · human approval pending")
    agent_dir = os.path.join(out_dir, "agent")
    write_json(decision, os.path.join(agent_dir, "decision.json"))
    write_json(timeline, os.path.join(agent_dir, "timeline.json"))
    write_json({
        "bridge_version": "1",
        "config": {"kind": "static", "name": "fixture-agent",
                   "model": "mock-local-1"},
        "request": agent_view,
        "decision": decision,
    }, os.path.join(agent_dir, "provenance.json"))

    # Profiling store: latest stays the hardware-offline baseline; the estimate
    # is kept in history for the runtime comparison and never used for
    # acceptance.
    store = profiling_mod.ProfilingStore(os.path.join(out_dir, "profiling"))
    store.import_snapshot(profiling_mod.estimated_snapshot(
        report, report["estimated"]))
    store.import_snapshot(profiling_mod.synthetic_snapshot(
        location=graph.location, target_fps=20))

    # Core artifacts.
    write_json(graph.to_dict(), os.path.join(out_dir, "location_graph.json"))
    write_json(report, os.path.join(out_dir, "location_report.json"))
    write_json(camera_value, os.path.join(out_dir, "cameras.json"))
    write_json(candidate_result,
               os.path.join(out_dir, "candidates", "candidates.json"))
    write_json(selected_plan, os.path.join(
        out_dir, "candidates", FIXTURE_CANDIDATE, "plan.json"))
    write_json(change_log, os.path.join(
        out_dir, "candidates", FIXTURE_CANDIDATE, "change_log.json"))
    write_json(summary, summary_path)

    state = {
        "schema_version": SESSION_SCHEMA_VERSION,
        "tool_version": LOCATION_VERSION,
        "fixture": True,
        "location": graph.location,
        "target": {"game": "Fallout: New Vegas",
                   "platform": "Nintendo 3DS"},
        "budget": budget,
        "budget_override": {"lights": 2, "actors": 20},
        "selected_candidate": FIXTURE_CANDIDATE,
        "recipe_state": "needs_review",
        "approval": "pending",
        "files": {
            "graph": "location_graph.json",
            "report": "location_report.json",
            "cameras": "cameras.json",
            "candidates": "candidates/candidates.json",
            "profiling": "profiling/latest.json",
            "profiling_history": "profiling/index.json",
            "summary": f"candidates/{FIXTURE_CANDIDATE}/simplification_summary.json",
            "summary_markdown": f"candidates/{FIXTURE_CANDIDATE}/simplification_summary.md",
            "metrics": f"candidates/{FIXTURE_CANDIDATE}/metrics.json",
            "plan": f"candidates/{FIXTURE_CANDIDATE}/plan.json",
            "change_log": f"candidates/{FIXTURE_CANDIDATE}/change_log.json",
            "validation": f"candidates/{FIXTURE_CANDIDATE}/validation.json",
            "recipe": f"candidates/{FIXTURE_CANDIDATE}/recipe.json",
            "agent_timeline": "agent/timeline.json",
            "agent_decision": "agent/decision.json",
            "agent_provenance": "agent/provenance.json",
            "renders": "renders",
            "renders_map": renders,
            "pack": "pack",
            "runtime_index": "pack/runtime/world.idx",
        },
        "verification": verify,
    }
    write_json(state, os.path.join(out_dir, "state.json"))
    write_text(
        "Fixture session built by locopt. No game assets are present.\n"
        "Launch: py -3.13 tools/locopt/gui.py --session <this directory>\n",
        os.path.join(out_dir, "README.txt"))
    return state


def ensure_session(path: str) -> str:
    state_path = os.path.join(path, "state.json")
    if not os.path.isfile(state_path):
        build_session(path)
    return os.path.abspath(path)
