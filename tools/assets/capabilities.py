#!/usr/bin/env python3
"""Machine-readable capability report for skinned character assets.

The report is deliberately conservative.  It is safe to show in a GUI:
inspection and bind-pose C3M conversion are supported, an experimental
vertex-clustering mode exists, and verified deformation-preserving
simplification is **not** supported yet.
"""

from __future__ import annotations

import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import c3m


CAPABILITIES_VERSION = 1


def build_capabilities() -> dict:
    try:
        import character
        modes = list(character.BUILD_MODES)
        default_mode = character.BUILD_MODE_PRESERVE
    except Exception:  # noqa: BLE001 - report must work without nif.py
        modes = ["preserve", "experimental-cluster"]
        default_mode = "preserve"
    return {
        "schema_version": CAPABILITIES_VERSION,
        "tool": "assets",
        "skinned_inspection": {
            "supported": True,
            "read_only": True,
            "scope": "NIF skeleton, skin weights, bone partitions, textures and "
                     "material evidence",
            "note": "niflod refuses destructive edits to skinned geometry",
        },
        "c3m_conversion": {
            "supported": True,
            "scope": "bind-pose body/head/hands/eyes/hair conversion, bone "
                     "remapping, texture conversion, C3M write and read-back "
                     "validation",
            "default_mode": default_mode,
            "modes": {
                "preserve": {
                    "supported": True,
                    "status": "stable",
                    "description": "convert geometry and skinning without "
                                   "changing vertex or triangle counts",
                },
                "experimental-cluster": {
                    "supported": True,
                    "status": "experimental",
                    "description": "vertex clustering to a triangle budget; "
                                   "deformation preservation is not verified",
                },
            },
            "validation": [
                "bone count, parent indices and acyclic hierarchy",
                "finite bone transforms",
                "mesh/vertex/index/texture runtime limits",
                "triangle-aligned indices inside each mesh",
                "finite positions, UVs and normals",
                "bone indices reference the skeleton or are unused",
                "every vertex has an influence and weights sum to 255",
                "written file is read back and validated",
            ],
            "runtime_limits": dict(c3m.RUNTIME_LIMITS),
        },
        "deformation_preserving_simplification": {
            "supported": False,
            "reason": "There is no tested skin-aware edge-collapse or weight-"
                      "transfer path.  Experimental vertex clustering can change "
                      "joint deformation and is not claimed to preserve it.",
            "safe_default": "preserve",
            "next_step": "keep the asset in preserve mode or request review; "
                         "do not present clustering as verified optimization",
        },
        "dialogue_detail_tier": {
            "supported": True,
            "status": "host-verified, hardware pending",
            "writer": "character_hq.py",
            "manifest": "characters_hq.idx (CHQ1)",
            "variant": "same C3M key, separate asset root, max texture 512",
            "runtime": "one chunked load, adopted into the character cache as "
                       "hq:<key>, pinned for the conversation",
            "fallback": "world body on missing/corrupt/OOM/cancel",
            "outfit_invalidation": "hashes stored; NPC outfit editing is not "
                                   "implemented yet",
        },
        "limitations": [
            "an oversized asset in preserve mode is an error, not a silent "
            "downgrade",
            "experimental clustering is opt-in and still passes through the "
            "same C3M validation",
            "skinned NIF editing remains unsupported",
        ],
    }


def main(argv: list[str] | None = None) -> int:
    data = build_capabilities()
    print(json.dumps(data, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
