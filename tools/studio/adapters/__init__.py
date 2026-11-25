"""Adapters around the existing deterministic tools.

The studio imports the same modules the CLIs use.  It never parses CLI stdout as
its protocol and never forks a second implementation of a parser.
"""

from __future__ import annotations

import os
import sys

_TOOLS = os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))


def ensure_tools_path() -> str:
    if _TOOLS not in sys.path:
        sys.path.insert(0, _TOOLS)
    return _TOOLS


ensure_tools_path()


def niflod():
    import niflod  # noqa: PLC0415
    return niflod


def tool_versions() -> dict:
    import niflod
    versions = {
        "studio": _studio_version(),
        "niflod": getattr(niflod, "TOOL_VERSION", "unknown"),
        "python": sys.version.split()[0],
    }
    try:
        import numpy
        versions["numpy"] = numpy.__version__
    except Exception:  # noqa: BLE001
        pass
    try:
        import PIL
        versions["pillow"] = PIL.__version__
    except Exception:  # noqa: BLE001
        pass
    return versions


def _studio_version() -> str:
    from .. import __version__
    return __version__


def profiles() -> list[str]:
    from niflod.recipes import list_profiles
    return list_profiles()


def virtual_path(path: str) -> str | None:
    """Return a game-relative path when the source is under a ``Data`` root."""
    parts = os.path.abspath(path).replace("\\", "/").split("/")
    lowered = [part.lower() for part in parts]
    if "data" not in lowered:
        return None
    index = len(lowered) - 1 - lowered[::-1].index("data")
    rest = parts[index + 1:]
    return "/".join(rest) if rest else None


def inspect_source(path: str) -> dict:
    """Return deterministic metadata and compatibility diagnostics."""
    from niflod.validator import nif_health
    from niflod.recipes import asset_id

    absolute = os.path.abspath(path)
    health = nif_health(absolute)
    extension = os.path.splitext(absolute)[1].lower()
    relative = virtual_path(absolute)
    supported = (extension == ".nif" and health.get("ok", False)
                 and health.get("meshes", 0) > 0
                 and not health.get("skinned"))
    warnings: list[str] = []
    blocking: list[str] = []
    if extension != ".nif":
        blocking.append(f"unsupported source type {extension or '<none>'}; "
                        f"M1 accepts NIF static meshes")
    if not health.get("ok"):
        blocking.append(f"NIF could not be read: {health.get('error')}")
    if health.get("ok") and not health.get("meshes"):
        blocking.append("NIF contains no static triangle geometry")
    if health.get("skinned"):
        blocking.append("skinned meshes are analysed but not optimised in M1")
    for name in health.get("unsupported_properties") or []:
        warnings.append(f"unsupported shader property: {name}")
    if health.get("collision", {}).get("error"):
        warnings.append("collision data could not be inspected: "
                        + str(health["collision"]["error"]))
    return {
        "path": absolute,
        "basename": os.path.basename(absolute),
        "extension": extension,
        "virtual_path": relative,
        "supported": supported,
        "blocking": blocking,
        "warnings": warnings,
        "health": health,
        "asset_id": (asset_id(absolute, health["sha256"])
                     if health.get("sha256") else None),
        "reader_versions": tool_versions(),
    }


def source_snapshot(path: str) -> dict:
    """Portable input snapshot for one asset."""
    from ..util import sha256_file
    info = inspect_source(path)
    return {
        "schema_version": 1,
        "kind": "single_asset",
        "source": {
            "basename": os.path.basename(os.path.abspath(path)),
            "extension": info["extension"],
            "sha256": sha256_file(os.path.abspath(path)),
            "size": os.path.getsize(os.path.abspath(path)),
            "virtual_path": info["virtual_path"],
        },
        "asset_id": info["asset_id"],
        "supported": info["supported"],
        "blocking": info["blocking"],
        "warnings": info["warnings"],
        "reader_versions": info["reader_versions"],
        "target": "new3ds",
    }
