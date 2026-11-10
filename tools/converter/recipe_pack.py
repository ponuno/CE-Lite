"""Portable recipe packs: manifest validation and hash-indexed lookup.

A pack is JSON only.  It must not contain source assets, absolute paths or
machine-specific data.  The loader accepts a plain legacy recipe directory as
well, but a pack with ``manifest.json`` is validated against its index hash.
"""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass, field

from . import CONVERTER_VERSION, RECIPE_PACK_VERSION
from .util import load_json, sha256_bytes, version_gte

_TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _TOOLS not in sys.path:
    sys.path.insert(0, _TOOLS)

from niflod.recipe_schema import (recipe_kind, validate_recipe)  # noqa: E402

MANIFEST_NAME = "manifest.json"
_REQUIRED_MANIFEST = ("name", "version", "target_game", "target_platform",
                      "min_converter_version", "recipe_count", "index_hash")
_GAME_ALIASES = {
    "fnv": ("fnv", "falloutnv", "fallout-new-vegas", "fallout new vegas",
            "newvegas", "new vegas"),
    "fo3": ("fo3", "fallout3", "fallout-3", "fallout 3"),
}


def normalize_game(value: str) -> str:
    text = str(value or "").strip().lower().replace("_", " ")
    for canonical, aliases in _GAME_ALIASES.items():
        if text == canonical or text in aliases:
            return canonical
    return text


def _platform_matches(recipe_platform: str, target_platform: str) -> bool:
    left = str(recipe_platform or "").strip().lower().replace("_", "-")
    left = left.replace(" ", "-")
    right = str(target_platform or "").strip().lower().replace("_", "-")
    right = right.replace(" ", "-")
    if not left or not right:
        return True
    if left == right:
        return True
    if left in ("3ds", "new-3ds", "new3ds") and right.startswith("n3ds"):
        return True
    return False


def _game_matches(recipe_game: str, target_game: str) -> bool:
    if not recipe_game:
        return True
    left = normalize_game(recipe_game)
    right = normalize_game(target_game)
    if left == right:
        return True
    known = ("fnv", "fo3")
    if left in known and right in known:
        return False
    # Older recipes store a local game root.  Do not reject a portable recipe
    # because its metadata is a path rather than a canonical game id.
    return True


@dataclass
class RecipeEntry:
    path: str
    relative_path: str
    recipe: dict
    kind: str
    content_sha256: str
    valid: bool = True
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def source_sha256(self) -> str:
        return str(self.recipe.get("source_sha256") or "")

    @property
    def source_name(self) -> str:
        return os.path.basename(str(self.recipe.get("source") or ""))

    @property
    def review_status(self) -> str:
        return str((self.recipe.get("review") or {}).get("status") or "pending")

    @property
    def output_sha256(self) -> str:
        return str((self.recipe.get("result") or {}).get("output_sha256") or "")

    @property
    def asset_id(self) -> str:
        return str(self.recipe.get("asset_id") or "")

    def to_dict(self) -> dict:
        return {
            "path": self.relative_path,
            "asset_id": self.asset_id,
            "kind": self.kind,
            "source": self.recipe.get("source"),
            "source_sha256": self.source_sha256,
            "normalized_asset_hash": self.recipe.get("normalized_asset_hash"),
            "review": self.review_status,
            "tool_version": self.recipe.get("tool_version"),
            "output_sha256": self.output_sha256,
            "valid": self.valid,
            "errors": list(self.errors),
            "warnings": list(self.warnings),
        }


@dataclass
class RecipePack:
    root: str
    manifest: dict
    manifest_errors: list[str] = field(default_factory=list)
    manifest_warnings: list[str] = field(default_factory=list)
    entries: list[RecipeEntry] = field(default_factory=list)
    legacy: bool = False
    computed_index_hash: str = ""
    warnings: list[str] = field(default_factory=list)

    @property
    def by_sha(self) -> dict[str, list[RecipeEntry]]:
        index: dict[str, list[RecipeEntry]] = {}
        for entry in self.entries:
            if entry.source_sha256:
                index.setdefault(entry.source_sha256, []).append(entry)
        return index

    @property
    def by_name(self) -> dict[str, list[RecipeEntry]]:
        index: dict[str, list[RecipeEntry]] = {}
        for entry in self.entries:
            name = entry.source_name.lower()
            if name:
                index.setdefault(name, []).append(entry)
        return index

    @property
    def by_output_sha(self) -> dict[str, list[RecipeEntry]]:
        index: dict[str, list[RecipeEntry]] = {}
        for entry in self.entries:
            if entry.output_sha256:
                index.setdefault(entry.output_sha256, []).append(entry)
        return index

    @property
    def invalid(self) -> list[RecipeEntry]:
        return [entry for entry in self.entries if not entry.valid]

    @property
    def status(self) -> str:
        if self.manifest_errors:
            return "failed"
        if self.invalid or self.manifest_warnings:
            return "needs_review"
        return "passed"

    def auto_candidates(self, source_sha256: str, kind: str,
                        game: str = "", platform: str = "") -> list[RecipeEntry]:
        result = []
        for entry in self.by_sha.get(source_sha256, []):
            if entry.kind != kind:
                continue
            if not entry.valid or entry.review_status != "approved":
                continue
            if not entry.output_sha256:
                continue
            if not _game_matches(str(entry.recipe.get("game") or ""), game):
                continue
            if not _platform_matches(
                    str(entry.recipe.get("platform") or ""), platform):
                continue
            result.append(entry)
        return sorted(result, key=lambda item: item.relative_path.lower())

    def target_compatible(self, game: str, platform: str) -> tuple[bool, str]:
        if self.legacy or not self.manifest:
            return True, ""
        manifest_game = str(self.manifest.get("target_game") or "")
        manifest_platform = str(self.manifest.get("target_platform") or "")
        if manifest_game and game and not _game_matches(manifest_game, game):
            return False, (f"pack target game {manifest_game!r} does not match "
                           f"{game!r}")
        if manifest_platform and platform and not _platform_matches(
                manifest_platform, platform):
            return False, (f"pack target platform {manifest_platform!r} does "
                           f"not match {platform!r}")
        return True, ""

    def select(self, source_sha256: str, kind: str, game: str = "",
               platform: str = "") -> tuple[RecipeEntry | None, str]:
        compatible, why = self.target_compatible(game, platform)
        if not compatible:
            return None, why
        candidates = self.auto_candidates(source_sha256, kind, game, platform)
        if not candidates:
            return None, "no approved recipe"
        hashes = {entry.content_sha256 for entry in candidates}
        if len(hashes) > 1:
            return None, "conflicting approved recipes for the same source hash"
        return candidates[0], "approved"

    def entries_for_name(self, name: str, kind: str | None = None
                         ) -> list[RecipeEntry]:
        items = self.by_name.get(os.path.basename(name).lower(), [])
        if kind:
            items = [entry for entry in items if entry.kind == kind]
        return sorted(items, key=lambda item: item.relative_path.lower())

    def review_entries(self, source_sha256: str, kind: str
                       ) -> list[RecipeEntry]:
        return [entry for entry in self.by_sha.get(source_sha256, [])
                if entry.kind == kind and entry.valid
                and entry.review_status != "approved"]

    def stale(self, source_hashes: set[str]) -> list[dict]:
        stale = []
        for entry in self.entries:
            if entry.source_sha256 and entry.source_sha256 not in source_hashes:
                stale.append({
                    "recipe": entry.relative_path,
                    "asset_id": entry.asset_id,
                    "source": entry.recipe.get("source"),
                    "source_sha256": entry.source_sha256,
                    "reason": "source asset not found in the resolved VFS",
                })
        return sorted(stale, key=lambda item: str(item["recipe"]).lower())

    def to_dict(self) -> dict:
        return {
            "root": self.root,
            "manifest": self.manifest,
            "legacy": self.legacy,
            "status": self.status,
            "manifest_errors": list(self.manifest_errors),
            "manifest_warnings": list(self.manifest_warnings),
            "warnings": list(self.warnings),
            "computed_index_hash": self.computed_index_hash,
            "recipe_count": len(self.entries),
            "valid": sum(1 for entry in self.entries if entry.valid),
            "invalid": len(self.invalid),
            "approved": sum(1 for entry in self.entries if entry.valid
                            and entry.review_status == "approved"),
            "entries": [entry.to_dict() for entry in self.entries],
        }


def _recipe_files(root: str, manifest: bool) -> list[str]:
    result: list[str] = []
    preferred = [os.path.join(root, "models"), os.path.join(root, "textures")]
    roots = [path for path in preferred if os.path.isdir(path)]
    if not roots or not manifest:
        roots = [root]
    for base in roots:
        for directory, dirs, names in os.walk(base):
            dirs.sort(key=str.lower)
            names.sort(key=str.lower)
            for name in names:
                if not name.lower().endswith(".json"):
                    continue
                path = os.path.join(directory, name)
                relative = os.path.relpath(path, root).replace("\\", "/")
                if relative == MANIFEST_NAME:
                    continue
                if relative.startswith("profiles/"):
                    continue
                result.append(path)
    return sorted(set(result), key=lambda item: item.lower())


def compute_index_hash(root: str, recipe_files: list[str] | None = None,
                       manifest: bool = True) -> str:
    files = recipe_files if recipe_files is not None else _recipe_files(
        root, manifest=manifest)
    lines = []
    for path in files:
        relative = os.path.relpath(path, root).replace("\\", "/")
        with open(path, "rb") as handle:
            digest = sha256_bytes(handle.read())
        lines.append(f"{relative}\0{digest}")
    return sha256_bytes("\n".join(sorted(lines)).encode("utf-8"))


def _validate_manifest(manifest: dict) -> tuple[list[str], list[str]]:
    errors: list[str] = []
    warnings: list[str] = []
    if not isinstance(manifest, dict):
        return ["manifest.json is not an object"], []
    for key in _REQUIRED_MANIFEST:
        if key not in manifest:
            errors.append(f"manifest is missing {key!r}")
    if not str(manifest.get("name") or "").strip():
        errors.append("manifest name must be non-empty")
    version = manifest.get("version")
    if not isinstance(version, (str, int)) or \
            not str(version).strip():
        errors.append("manifest version must be a non-empty string or integer")
    game = normalize_game(str(manifest.get("target_game") or ""))
    if not game:
        errors.append("manifest target_game must be non-empty")
    platform = str(manifest.get("target_platform") or "").strip()
    if not platform:
        errors.append("manifest target_platform must be non-empty")
    minimum = str(manifest.get("min_converter_version") or "")
    if minimum and not version_gte(CONVERTER_VERSION, minimum):
        errors.append(
            f"pack requires converter {minimum}, current is {CONVERTER_VERSION}")
    count = manifest.get("recipe_count")
    if not isinstance(count, int) or isinstance(count, bool) or count < 0:
        errors.append("manifest recipe_count must be a non-negative integer")
    index_hash = str(manifest.get("index_hash") or "")
    if index_hash and len(index_hash) != 64:
        errors.append("manifest index_hash must be a SHA-256 string")
    if "created" not in manifest:
        warnings.append("manifest has no created timestamp")
    if "license" not in manifest:
        warnings.append("manifest has no license")
    if "author" not in manifest:
        warnings.append("manifest has no author")
    return errors, warnings


def load_pack(path: str, *, allow_legacy: bool = True) -> RecipePack:
    root = os.path.abspath(path)
    manifest_path = root if os.path.isfile(root) else os.path.join(
        root, MANIFEST_NAME)
    manifest: dict = {}
    legacy = not os.path.isfile(manifest_path)
    if os.path.isfile(manifest_path):
        if os.path.isfile(root):
            root = os.path.dirname(root)
            manifest_path = os.path.join(root, MANIFEST_NAME)
        manifest = load_json(manifest_path)
        if not isinstance(manifest, dict):
            manifest = {"__invalid__": manifest}
        manifest_errors, manifest_warnings = _validate_manifest(manifest)
    else:
        if not allow_legacy:
            raise ValueError(f"recipe pack has no {MANIFEST_NAME}: {path}")
        manifest_errors = []
        manifest_warnings = ["legacy recipe directory has no manifest.json"]
    if not os.path.isdir(root):
        raise ValueError(f"recipe pack is not a directory: {path}")

    files = _recipe_files(root, manifest=not legacy)
    computed = compute_index_hash(root, files, manifest=not legacy)
    pack = RecipePack(root=root, manifest=manifest,
                      manifest_errors=manifest_errors,
                      manifest_warnings=manifest_warnings, legacy=legacy,
                      computed_index_hash=computed)
    if manifest:
        expected = str(manifest.get("index_hash") or "")
        if expected and expected != computed:
            pack.manifest_errors.append(
                "manifest index_hash does not match the recipe files")
        count = manifest.get("recipe_count")
        if isinstance(count, int) and not isinstance(count, bool) and \
                count != len(files):
            pack.manifest_errors.append(
                f"manifest recipe_count is {count}, found {len(files)}")
        if manifest.get("pack_version") not in (None, RECIPE_PACK_VERSION):
            pack.manifest_warnings.append(
                f"pack_version {manifest.get('pack_version')} differs from "
                f"current {RECIPE_PACK_VERSION}")

    expected_kinds = {
        os.path.join(root, "models"): "model",
        os.path.join(root, "textures"): "texture",
    }
    for path in files:
        relative = os.path.relpath(path, root).replace("\\", "/")
        try:
            recipe = load_json(path)
        except Exception as exc:  # noqa: BLE001
            pack.entries.append(RecipeEntry(
                path=path, relative_path=relative, recipe={}, kind="unknown",
                content_sha256="", valid=False, errors=[f"cannot read: {exc}"]))
            continue
        with open(path, "rb") as handle:
            content_sha = sha256_bytes(handle.read())
        kind = recipe_kind(recipe) if isinstance(recipe, dict) else "unknown"
        schema = validate_recipe(recipe)
        errors = list(schema.get("errors") or [])
        warnings = list(schema.get("warnings") or [])
        for base, expected in expected_kinds.items():
            if os.path.abspath(path).startswith(os.path.abspath(base) + os.sep
                                                ) and kind != expected:
                errors.append(
                    f"recipe lives under {os.path.basename(base)}/ but kind is "
                    f"{kind!r}")
        entry = RecipeEntry(
            path=path, relative_path=relative, recipe=recipe, kind=kind,
            content_sha256=content_sha, valid=not errors, errors=errors,
            warnings=warnings)
        pack.entries.append(entry)
    pack.entries.sort(key=lambda item: item.relative_path.lower())
    if not files:
        pack.manifest_warnings.append("recipe pack contains no recipes")
    return pack


def write_manifest_index(path: str, *, name: str, version: str,
                         target_game: str, target_platform: str,
                         min_converter_version: str = CONVERTER_VERSION,
                         author: str = "", license: str = "",
                         created: str = "") -> dict:
    """Create or refresh ``manifest.json`` for an existing pack directory."""
    root = os.path.abspath(path)
    if not os.path.isdir(root):
        raise ValueError(f"recipe pack is not a directory: {path}")
    files = _recipe_files(root, manifest=True)
    manifest = {
        "name": name,
        "version": version,
        "pack_version": RECIPE_PACK_VERSION,
        "target_game": normalize_game(target_game),
        "target_platform": target_platform,
        "min_converter_version": min_converter_version,
        "supported_source_formats": ["nif", "dds", "png", "tga"],
        "recipe_count": len(files),
        "index_hash": compute_index_hash(root, files, manifest=True),
        "created": created or "1970-01-01T00:00:00Z",
        "author": author,
        "license": license,
    }
    return manifest


def write_json_pack_manifest(root: str, manifest: dict) -> str:
    from .util import dump_json
    return dump_json(manifest, os.path.join(root, MANIFEST_NAME),
                     sort_keys=True)
