"""Character LOD policy planner (tooling only in v1).

The mesh optimizer does not yet edit NiSkinInstance/skin partitions. This module
produces the runtime policy the character pipeline should follow: bone and
partition budgets, animation update rates, facial/cloth detail and head LOD.
It is deliberately separate so static tooling cannot silently corrupt skinning.
"""

from __future__ import annotations

import json


def plan_character_lods(bones: int = 60, partitions: int = 6,
                        viewport_height: int = 240,
                        thresholds=(200, 100, 40),
                        base_animation_hz: float = 30.0,
                        allow_facial: bool = True,
                        allow_cloth: bool = True) -> dict:
    bones = max(1, int(bones))
    partitions = max(1, int(partitions))
    levels = [
        {
            "name": "LOD0",
            "enter_px": None,
            "exit_px": thresholds[0] * 1.25,
            "max_bones": bones,
            "max_partitions": partitions,
            "animation_hz": base_animation_hz,
            "facial_animation": bool(allow_facial),
            "cloth_simulation": bool(allow_cloth),
            "head_detail": 1.0,
            "geometry_ratio": 1.0,
        },
        {
            "name": "LOD1",
            "enter_px": thresholds[0],
            "exit_px": thresholds[0] * 1.25,
            "max_bones": max(8, int(bones * 0.7)),
            "max_partitions": max(2, int(partitions * 0.7)),
            "animation_hz": base_animation_hz,
            "facial_animation": bool(allow_facial),
            "cloth_simulation": bool(allow_cloth),
            "head_detail": 1.0,
            "geometry_ratio": 0.6,
        },
        {
            "name": "LOD2",
            "enter_px": thresholds[1],
            "exit_px": thresholds[1] * 1.25,
            "max_bones": max(4, int(bones * 0.4)),
            "max_partitions": max(1, int(partitions * 0.5)),
            "animation_hz": base_animation_hz * 0.5,
            "facial_animation": False,
            "cloth_simulation": False,
            "head_detail": 0.5,
            "geometry_ratio": 0.3,
        },
        {
            "name": "LOD3",
            "enter_px": thresholds[2],
            "exit_px": thresholds[2] * 1.25,
            "max_bones": max(2, int(bones * 0.2)),
            "max_partitions": max(1, int(partitions * 0.25)),
            "animation_hz": max(5.0, base_animation_hz * 0.33),
            "facial_animation": False,
            "cloth_simulation": False,
            "head_detail": 0.0,
            "geometry_ratio": 0.12,
        },
    ]
    return {
        "kind": "character_lod_policy",
        "viewport_height": viewport_height,
        "thresholds_px": list(thresholds),
        "hysteresis": 0.25,
        "lod_levels": levels,
        "rules": [
            "never merge vertices with different bone weights/partitions",
            "keep the head at a higher ratio than the body",
            "reduce animation update frequency before reducing bones",
            "disable cloth/facial systems at LOD2+",
        ],
        "status": "policy only: NiSkinInstance decimation is not enabled in v1",
    }


def write_character_policy(path: str, **kwargs) -> dict:
    policy = plan_character_lods(**kwargs)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(policy, f, indent=2)
    return policy
