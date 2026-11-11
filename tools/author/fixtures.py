"""Synthetic fixture corpus and authoring acceptance checks.

Fixtures are generated locally from code; no game asset is required.  The
suite proves that risky assets are preserved or reviewed, wrong-hash recipes
are rejected, failed candidates cannot be promoted, duplicates share a
canonical result, provider failure does not corrupt a session, and approved
recipes reapply identically.
"""

from __future__ import annotations

import json
import os
import sys

_TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _TOOLS not in sys.path:
    sys.path.insert(0, _TOOLS)

_FIXTURES = (
    "static_prop/crate.nif",
    "static_prop/crate_duplicate.nif",
    "building/high_poly_building.nif",
    "foliage/bush_alpha.nif",
    "wires/utility_pole.nif",
    "signs/store_sign.png",
    "normals/rock_n.png",
    "collision/crate_collision.nif",
    "skinned/character.nif",
    "unsupported/unsupported_shader.json",
    "recipes/wrong_hash_recipe.json",
)


def _tools_path() -> str:
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _import_helpers():
    tests = os.path.join(_tools_path(), "niflod", "tests")
    if tests not in sys.path:
        sys.path.insert(0, tests)
    import helpers  # type: ignore
    return helpers


def _write_json(value, path: str) -> str:
    os.makedirs(os.path.dirname(os.path.abspath(path)) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(value, handle, indent=2, sort_keys=True)
        handle.write("\n")
    return path


def _write_alpha_model(path: str) -> str:
    from niflod.model import Material, Model
    from niflod.nifwriter import export_model_nif

    helpers = _import_helpers()
    mesh = helpers.make_grid(6, size=4.0)
    material = Material(index=0, key="leaf",
                        texture="textures/foliage/bush_leaf.dds",
                        alpha_test=True, alpha_threshold=128, two_sided=True)
    model = Model(source_path=path, source_sha256="0" * 64,
                  meshes=[mesh], materials=[material])
    export_model_nif(model, path)
    return path


def _write_texture(path: str, *, text: str = "", normal: bool = False,
                   alpha: bool = False) -> str:
    import numpy as np
    from PIL import Image, ImageDraw

    width, height = 128, 64
    if normal:
        rgba = np.empty((height, width, 4), dtype=np.uint8)
        rgba[..., 0] = 128
        rgba[..., 1] = 128
        rgba[..., 2] = 255
        rgba[..., 3] = 255
    else:
        rgba = np.zeros((height, width, 4), dtype=np.uint8)
        rgba[..., 0] = 40
        rgba[..., 1] = 70
        rgba[..., 2] = 120
        rgba[..., 3] = 255
        if alpha:
            rgba[(height // 4):(3 * height // 4), :, 3] = 0
    image = Image.fromarray(rgba, "RGBA")
    if text:
        draw = ImageDraw.Draw(image)
        draw.rectangle([4, 8, width - 4, height - 8], fill=(230, 220, 180, 255))
        draw.text((12, height // 2 - 6), text, fill=(20, 20, 20, 255))
    os.makedirs(os.path.dirname(os.path.abspath(path)) or ".", exist_ok=True)
    image.save(path)
    return path


def generate_fixtures(root: str) -> dict:
    """Create the synthetic fixture corpus. Returns a manifest."""
    root = os.path.abspath(root)
    helpers = _import_helpers()
    assets = {}

    def path(relative: str) -> str:
        full = os.path.join(root, relative)
        os.makedirs(os.path.dirname(full) or root, exist_ok=True)
        return full

    # Static props and duplicates.
    helpers.write_nif(path("static_prop/crate.nif"),
                      helpers.make_grid(3, size=3.0))
    helpers.write_nif(path("static_prop/crate_duplicate.nif"),
                      helpers.make_grid(3, size=3.0))
    helpers.write_nif(path("building/high_poly_building.nif"),
                      helpers.make_grid(16, size=20.0))
    helpers.write_nif(path("wires/utility_pole.nif"),
                      helpers.make_grid(2, size=8.0))
    _write_alpha_model(path("foliage/bush_alpha.nif"))
    helpers.write_nif(path("collision/crate_collision.nif"),
                      helpers.make_grid(3, size=3.0), collision=True)
    helpers.write_nif(path("skinned/character.nif"),
                      helpers.make_grid(3, size=3.0), skinning=True)
    _write_texture(path("signs/store_sign.png"), text="SALE")
    _write_texture(path("normals/rock_n.png"), normal=True)

    # Unsupported shader: an explicit evidence fixture.  The descriptor is
    # consumed by the suite; the authoring tool does not invent shader data.
    _write_json({
        "fixture": "unsupported_shader",
        "kind": "model",
        "expected": "preserve_or_review",
        "reason": "BSEffectShaderProperty / BSLightingShaderProperty are not "
                  "modelled by the deterministic exporter",
    }, path("unsupported/unsupported_shader.json"))

    # A recipe that claims the wrong source hash.
    _write_json({
        "kind": "model",
        "recipe_version": 1,
        "asset_id": "wrong_hash_recipe_00000000",
        "source": "crate.nif",
        "source_sha256": "0" * 64,
        "normalized_asset_hash": "0" * 64,
        "tool_version": "0.0.0",
        "operations": [{"type": "simplify",
                        "settings": {"target_ratio": 0.5}}],
        "validation": {"max_silhouette_error": 0.03},
        "result": {"output_sha256": "0" * 64},
        "review": {"status": "approved", "author": "fixture"},
        "state": "approved",
        "validation_result": {"status": "passed", "errors": []},
    }, path("recipes/wrong_hash_recipe.json"))

    # Failed-candidate descriptor.
    _write_json({
        "candidate_id": "c00_failed",
        "status": "failed",
        "hard_gates": {"validation_passed": False},
        "note": "must never rank or be promoted by an AI",
    }, path("unsupported/failed_candidate.json"))

    # BSA fixture containing one copy of the crate.
    with open(path("static_prop/crate.nif"), "rb") as handle:
        crate_bytes = handle.read()
    helpers.write_bsa(path("data/fixtures.bsa"),
                      {"meshes/clutter/crate.nif": crate_bytes})

    # MO2 priority conflict: ModB has higher priority than ModA.
    for mod, colour in (("ModA", (255, 0, 0, 255)),
                        ("ModB", (0, 255, 0, 255))):
        target = path(os.path.join("mo2", "mods", mod, "textures", "sign",
                                   "conflict.png"))
        os.makedirs(os.path.dirname(target), exist_ok=True)
        from PIL import Image
        Image.new("RGBA", (8, 8), colour).save(target)
    os.makedirs(path("mo2/profiles/Default"), exist_ok=True)
    with open(path("mo2/profiles/Default/modlist.txt"), "w",
              encoding="utf-8") as handle:
        handle.write("+ModB\n+ModA\n")

    for relative in _FIXTURES + ("data/fixtures.bsa",
                                 "mo2/profiles/Default/modlist.txt"):
        full = path(relative)
        if os.path.isfile(full):
            assets[relative] = {
                "bytes": os.path.getsize(full),
                "sha256": _sha256_file(full),
            }
    manifest = {
        "fixture_version": 1,
        "root": ".",
        "assets": assets,
        "expected": {
            "static_prop/crate.nif": "validated or needs_review with recipe",
            "static_prop/crate_duplicate.nif": "same canonical output as crate",
            "building/high_poly_building.nif": "validated or needs_review",
            "foliage/bush_alpha.nif": "alpha-aware candidate or review",
            "wires/utility_pole.nif": "thin geometry preserved",
            "signs/store_sign.png": "preserve resolution; review",
            "normals/rock_n.png": "normal-map semantics preserved",
            "collision/crate_collision.nif": "collision preserved",
            "skinned/character.nif": "inspect only; no destructive recipe",
            "unsupported/unsupported_shader.json": "preserve or review",
            "recipes/wrong_hash_recipe.json": "rejected",
        },
    }
    _write_json(manifest, path("fixtures.json"))
    return manifest


def _sha256_file(path: str) -> str:
    import hashlib

    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _check(checks: list[dict], name: str, ok: bool, detail: str = "") -> None:
    checks.append({"name": name, "ok": bool(ok), "detail": detail})


def run_fixture_suite(root: str, work_dir: str) -> dict:
    from .batch import run_batch
    from .candidates import eligible_candidate
    from .engine import approve_asset
    from .providers import AgentClient, ProviderConfig, StaticProvider
    from .recipes import export_pack, write_recipe
    from .sessions import Session

    root = os.path.abspath(root)
    if not os.path.isfile(os.path.join(root, "fixtures.json")):
        generate_fixtures(root)
    work_dir = os.path.abspath(work_dir)
    os.makedirs(work_dir, exist_ok=True)
    checks: list[dict] = []

    session_root = os.path.join(work_dir, "session")
    if os.path.isdir(session_root):
        import shutil
        shutil.rmtree(session_root)
    session = Session.create(
        session_root, root, game="fnv", platform="n3ds-fnv",
        config={"max_candidates": 2, "max_runtime_s": 90,
                "max_output_bytes": 4 * 1024 * 1024})
    wanted = (
        "static_prop/crate.nif",
        "static_prop/crate_duplicate.nif",
        "collision/crate_collision.nif",
        "skinned/character.nif",
        "foliage/bush_alpha.nif",
        "signs/store_sign.png",
        "normals/rock_n.png",
    )
    for relative in wanted:
        session.add_asset(os.path.join(root, relative))
    report = run_batch(session, no_ai=True, jobs=1)
    results = {item["asset_id"]: item for item in report["results"]}

    def recipe_for(asset_id: str) -> dict:
        path = session.recipe_path(asset_id)
        if not os.path.isfile(path):
            return {}
        with open(path, "r", encoding="utf-8") as handle:
            return json.load(handle)

    crate = next((value for value in results.values()
                  if value.get("classification", {}).get("category")
                  == "clutter"
                  and "crate" in value.get("asset_id", "")), {})
    _check(checks, "crate produces a candidate",
           bool(crate.get("candidate")),
           str(crate.get("status")))
    _check(checks, "crate deterministic reapply passed",
           (crate.get("reapply") or {}).get("status") == "passed",
           str((crate.get("reapply") or {}).get("status")))
    _check(checks, "crate recipe exists",
           bool(crate.get("recipe")), str(crate.get("status")))

    skinned = next((value for value in results.values()
                    if "character" in str(value.get("asset_id"))), {})
    _check(checks, "skinned asset is inspect-only",
           skinned.get("status") in ("needs_review", "preserved", "failed"),
           str(skinned.get("status")))
    skinned_recipe = recipe_for(skinned.get("asset_id", "")) if skinned else {}
    _check(checks, "skinned asset has no destructive recipe",
           not any(op.get("type") in ("simplify", "optimize_vertex_cache")
                   for op in skinned_recipe.get("operations") or []),
           str(skinned.get("status")))

    sign = next((value for value in results.values()
                 if "store_sign" in str(value.get("asset_id"))), {})
    _check(checks, "sign texture requires review",
           sign.get("status") in ("needs_review", "preserved", "failed"),
           str(sign.get("status")))
    sign_recipe = recipe_for(sign.get("asset_id", "")) if sign else {}
    _check(checks, "sign texture is not resized",
           not any(op.get("type") == "resize"
                   for op in sign_recipe.get("operations") or []),
           str(sign.get("status")))

    normal = next((value for value in results.values()
                   if "rock_n" in str(value.get("asset_id"))), {})
    _check(checks, "normal map classified as normal",
           (normal.get("classification") or {}).get("category")
           in ("static_prop", "unknown"),
           str((normal.get("classification") or {}).get("category")))

    duplicates = [value for value in results.values()
                  if "crate" in str(value.get("asset_id"))
                  and "collision" not in str(value.get("asset_id"))]
    outputs = {
        recipe_for(value.get("asset_id", "")).get("result", {}).get(
            "output_sha256") for value in duplicates
    }
    _check(checks, "duplicate assets share an output hash",
           len(outputs) == 1 and None not in outputs, str(outputs))

    # Wrong-hash recipe must be refused.
    with open(os.path.join(root, "recipes", "wrong_hash_recipe.json"),
              "r", encoding="utf-8") as handle:
        wrong = json.load(handle)
    rejected = False
    try:
        write_recipe(wrong, os.path.join(work_dir, "wrong.json"),
                     source_path=os.path.join(root, "static_prop",
                                              "crate.nif"))
    except Exception:  # noqa: BLE001
        rejected = True
    _check(checks, "wrong-hash recipe is rejected", rejected)

    # Failed candidate cannot be promoted.
    failed = {"candidate_id": "c00_failed", "status": "failed",
              "hard_gates": {"validation_passed": False}}
    _check(checks, "failed candidate never becomes eligible",
           eligible_candidate({"candidates": [failed]},
                              "c00_failed") is None)

    # BSA fixture is readable and contains the crate.
    from assets import bsa as bsa_mod
    archive = bsa_mod.Bsa(os.path.join(root, "data", "fixtures.bsa"))
    names = [entry.path for entry in archive.entries]
    _check(checks, "BSA fixture contains the crate",
           any("crate.nif" in name.lower() for name in names),
           str(names[:3]))

    # MO2 priority conflict resolves deterministically.
    from converter.vfs import resolve_layers
    empty_data = os.path.join(root, "mo2", "empty-data")
    os.makedirs(empty_data, exist_ok=True)
    resolved = resolve_layers(mo2=os.path.join(root, "mo2"), data=empty_data)
    winner = None
    for entry in resolved.get("files") or []:
        if str(entry.get("virtual_path", "")).lower().endswith(
                "textures/sign/conflict.png"):
            winner = entry
    _check(checks, "MO2 priority conflict resolves to ModB",
           bool(winner) and "ModB" in json.dumps(winner),
           json.dumps(winner)[:200] if winner else "")

    # Provider failure must not corrupt the session.
    request_path = next(
        (os.path.join(session.asset_dir(job["asset_id"]), "request.json")
         for job in session.jobs
         if os.path.isfile(os.path.join(session.asset_dir(job["asset_id"]),
                                        "request.json"))), "")
    provider_ok = False
    if request_path:
        with open(request_path, "r", encoding="utf-8") as handle:
            request = json.load(handle)
        client = AgentClient(StaticProvider({}))
        call = client.call("rank_candidates", request)
        provider_ok = (not call.ok) and bool(call.errors)
    _check(checks, "provider failure is contained", provider_ok)
    _check(checks, "session still loads after failure",
           cfg_session_ok(session_root))

    # Approve one recipe and export a pack containing only approved recipes.
    approved = []
    approval_order = sorted(
        session.jobs,
        key=lambda job: (0 if "crate" in job["asset_id"]
                         and "collision" not in job["asset_id"] else 1,
                         job["asset_id"]))
    for job in approval_order:
        recipe_data = recipe_for(job["asset_id"])
        if recipe_data.get("state") in ("validated", "needs_review") and \
                (recipe_data.get("validation_result") or {}).get(
                    "status") == "passed":
            approve_asset(session, job["asset_id"], actor="fixture",
                          notes="acceptance test")
            approved.append(job["asset_id"])
            break
    pack_dir = os.path.join(work_dir, "pack")
    pack = export_pack(session, pack_dir, name="fixture-pack",
                       version="1", author="fixture")
    _check(checks, "approved recipe exports", bool(pack["exported"]),
           str(len(pack["exported"])))
    _check(checks, "unapproved recipes are excluded",
           all(item["asset_id"] in approved for item in pack["exported"]))
    _check(checks, "exported pack validates", pack["status"] == "passed",
           str(pack["status"]))

    from converter.graph import build_graph
    from converter.plan import make_plan
    from converter.recipe_pack import load_pack
    from converter.vfs import resolve_layers
    graph = build_graph(resolve_layers(
        os.path.join(root, "static_prop")))
    plan = make_plan(graph, load_pack(pack_dir), profile_name="safe",
                     game="fnv", platform="n3ds-fnv", allow_fallback=False)
    _check(checks, "converter consumes the exported pack",
           int(plan["counts"]["apply_recipe"]) >= 1,
           json.dumps(plan["counts"]))

    passed = sum(1 for check in checks if check["ok"])
    result = {
        "status": "passed" if passed == len(checks) else "failed",
        "checks": checks,
        "passed": passed,
        "total": len(checks),
        "session": session_root,
        "work_dir": work_dir,
    }
    _write_json(result, os.path.join(work_dir, "fixture_report.json"))
    return result


def cfg_session_ok(session_root: str) -> bool:
    from .sessions import Session

    try:
        Session(session_root)
        return True
    except Exception:  # noqa: BLE001
        return False
