#!/usr/bin/env python3
"""Derive G5M v3 dynamic-object records from placed references.

The converter only emits bodies it can simulate cheaply: a reference whose
base object is a movable class and whose model carries a box (``bhkBoxShape``)
collision primitive.  Everything else stays static geometry, exactly as in
G5M v2.

Doors are emitted separately as kinematic bodies so the existing door
teleport flow keeps working while the leaf still blocks the player.

Run the unit tests with:
    python tools/assets/test_dynamic_objects.py
"""

from __future__ import annotations

import math

import game_data

# Base-object signatures that can become a movable body.  Anything not listed
# here (STAT, MSTT, FURN, TREE, LAND, ...) stays static.
MOVABLE_SIGNATURES = frozenset({
    "MISC",   # clutter: cans, bottles, tools
    "CONT",   # containers: crates, footlockers
    "WEAP",   # weapons
    "AMMO",   # ammunition boxes
    "ALCH",   # chems and drinks
    "INGR",   # ingredients
    "BOOK",   # books, notes
    "KEYM",   # keys and keycards
    "ARMO",   # armor pieces
    "CLOT",   # clothing
    "SLGM",   # soul gems
})

# ACTI is deliberately absent.  Fallout uses it for plants, signs, terminals
# and scripted activators; treating every ACTI as a rigid body turned the
# Goodsprings agave/cactus into 250 kg dynamic props.  A small activator that
# really should move needs an explicit override in the caller, not a class
# whitelist.

# Material classes.  Index 0 is the fallback.
MATERIAL_DEFAULT = 0
MATERIAL_METAL = 1
MATERIAL_WOOD = 2
MATERIAL_PLASTIC = 3
MATERIAL_GLASS = 4
MATERIAL_STONE = 5
MATERIAL_FABRIC = 6
MATERIAL_ORGANIC = 7

# density: kg per cubic world unit (1 unit ~ 1.43 cm).
# friction/restitution: 0..1, fed straight into the solver.
MATERIALS = {
    # Default covers MISC clutter: cans, bottles, tools.  The collision box is
    # a solid volume, while a bottle is a thin hollow shell, so the solid-glass
    # density made a 29-unit bottle weigh ~20 kg.  0.003 gives ~6 kg, which
    # still resists a body push but reacts to a bullet.
    MATERIAL_DEFAULT: (0.003, 0.60, 0.10),
    MATERIAL_METAL: (0.020, 0.45, 0.35),
    MATERIAL_WOOD: (0.008, 0.60, 0.15),
    MATERIAL_PLASTIC: (0.006, 0.50, 0.40),
    MATERIAL_GLASS: (0.005, 0.35, 0.25),
    MATERIAL_STONE: (0.030, 0.75, 0.05),
    MATERIAL_FABRIC: (0.003, 0.85, 0.02),
    MATERIAL_ORGANIC: (0.005, 0.70, 0.05),
}

SIGNATURE_MATERIAL = {
    "MISC": MATERIAL_DEFAULT,
    "CONT": MATERIAL_WOOD,
    "WEAP": MATERIAL_METAL,
    "AMMO": MATERIAL_METAL,
    "ALCH": MATERIAL_GLASS,
    "INGR": MATERIAL_ORGANIC,
    "BOOK": MATERIAL_FABRIC,
    "KEYM": MATERIAL_METAL,
    "ARMO": MATERIAL_FABRIC,
    "CLOT": MATERIAL_FABRIC,
    "SLGM": MATERIAL_PLASTIC,
    "ACTI": MATERIAL_METAL,
}

SIGNATURE_ACTIONS = {
    "MISC": (game_data.ACTION_PICKUP | game_data.ACTION_THROW |
             game_data.ACTION_PUSH),
    "CONT": game_data.ACTION_PUSH | game_data.ACTION_ACTIVATE,
    "WEAP": game_data.ACTION_PICKUP | game_data.ACTION_THROW,
    "AMMO": game_data.ACTION_PICKUP | game_data.ACTION_THROW,
    "ALCH": game_data.ACTION_PICKUP | game_data.ACTION_THROW,
    "INGR": game_data.ACTION_PICKUP | game_data.ACTION_THROW,
    "BOOK": game_data.ACTION_PICKUP | game_data.ACTION_THROW,
    "KEYM": game_data.ACTION_PICKUP,
    "ARMO": game_data.ACTION_PICKUP | game_data.ACTION_THROW,
    "CLOT": game_data.ACTION_PICKUP | game_data.ACTION_THROW,
    "SLGM": game_data.ACTION_PICKUP | game_data.ACTION_THROW,
    "ACTI": game_data.ACTION_ACTIVATE | game_data.ACTION_PUSH,
}

# Solver limits: a body lighter than this jitters, a heavier one is a prop the
# player should not be able to shove.
MIN_MASS = 0.5
MAX_MASS = 250.0
# Half extents below this are treated as a degenerate collision box.
MIN_HALF_EXTENT = 0.5


def material_for(signature: str) -> int:
    return SIGNATURE_MATERIAL.get(signature, MATERIAL_DEFAULT)


def material_properties(material: int):
    """Return ``(density, friction, restitution)`` for a material class."""
    return MATERIALS.get(material, MATERIALS[MATERIAL_DEFAULT])


def actions_for(signature: str) -> int:
    return SIGNATURE_ACTIONS.get(signature, 0)


def matrix_to_quaternion(m):
    """Rotation part of a row-major 4x4 matrix as ``(x, y, z, w)``."""
    m00, m01, m02 = m[0][0], m[0][1], m[0][2]
    m10, m11, m12 = m[1][0], m[1][1], m[1][2]
    m20, m21, m22 = m[2][0], m[2][1], m[2][2]
    trace = m00 + m11 + m22
    if trace > 0.0:
        s = math.sqrt(trace + 1.0) * 2.0
        w = 0.25 * s
        x = (m21 - m12) / s
        y = (m02 - m20) / s
        z = (m10 - m01) / s
    elif m00 > m11 and m00 > m22:
        s = math.sqrt(1.0 + m00 - m11 - m22) * 2.0
        w = (m21 - m12) / s
        x = 0.25 * s
        y = (m01 + m10) / s
        z = (m02 + m20) / s
    elif m11 > m22:
        s = math.sqrt(1.0 + m11 - m00 - m22) * 2.0
        w = (m02 - m20) / s
        x = (m01 + m10) / s
        y = 0.25 * s
        z = (m12 + m21) / s
    else:
        s = math.sqrt(1.0 + m22 - m00 - m11) * 2.0
        w = (m10 - m01) / s
        x = (m02 + m20) / s
        y = (m12 + m21) / s
        z = 0.25 * s
    length = math.sqrt(x * x + y * y + z * z + w * w)
    if length < 1e-9:
        return (0.0, 0.0, 0.0, 1.0)
    return (x / length, y / length, z / length, w / length)


def _normalized_axes(m):
    """Unit-length rows of the 3x3 part plus the scale each row carried."""
    axes = []
    scales = []
    for r in range(3):
        ax = [m[r][0], m[r][1], m[r][2]]
        length = math.sqrt(sum(v * v for v in ax))
        if length < 1e-9:
            axes.append([1.0 if i == r else 0.0 for i in range(3)])
            scales.append(1.0)
        else:
            axes.append([v / length for v in ax])
            scales.append(length)
    return axes, scales


def box_body(world_m, dims):
    """World-space ``(position, rotation, half_extents)`` for a box shape.

    ``world_m`` is the shape transform already multiplied by the reference
    matrix, so its rows carry the reference scale.  The half extents absorb
    that scale and the axes are renormalized, matching what
    ``convert_area.append_collision_shapes`` does for static boxes.
    """
    axes, scales = _normalized_axes(world_m)
    half = [max(dims[i] * scales[i], MIN_HALF_EXTENT) for i in range(3)]
    position = (world_m[0][3], world_m[1][3], world_m[2][3])
    rotation_m = [[axes[0][0], axes[0][1], axes[0][2], 0.0],
                  [axes[1][0], axes[1][1], axes[1][2], 0.0],
                  [axes[2][0], axes[2][1], axes[2][2], 0.0],
                  [0.0, 0.0, 0.0, 1.0]]
    return position, matrix_to_quaternion(rotation_m), half


def pick_body_shape(shapes):
    """Largest box collision shape, or ``None`` when the model has none.

    Triangle-mesh shapes are ignored: G5M v3 has no dynamic mesh support, and
    a mesh body would cost far more than the object is worth.
    """
    best = None
    best_volume = 0.0
    for shape in shapes:
        if shape.type != "box":
            continue
        volume = shape.dims[0] * shape.dims[1] * shape.dims[2]
        if volume > best_volume:
            best = shape
            best_volume = volume
    return best


def mass_for(half_extents, density: float) -> float:
    volume = 8.0 * half_extents[0] * half_extents[1] * half_extents[2]
    mass = volume * density
    return min(max(mass, MIN_MASS), MAX_MASS)


def is_dynamic_form(form, shapes) -> bool:
    """True when ``form`` + its collision shapes can become a dynamic body.

    This is the single predicate the converter uses for both the G5M record and
    the visual/static-duplicate decision.  Keeping it here means a reference
    cannot be dynamic in the game data but static in the render batch.
    """
    if form is None or form.signature not in MOVABLE_SIGNATURES:
        return False
    if getattr(form, "is_actor", False):
        return False
    return pick_body_shape(shapes) is not None


def build_dynamic(ref, form, shapes, ref_matrix, persistent: bool = False):
    """Build one ``GameDynamic`` for a placed reference, or ``None``.

    ``ref_matrix`` is ``convert_cell.ref_matrix(ref)``; it is passed in so this
    module does not depend on the converter.
    """
    if not is_dynamic_form(form, shapes):
        return None
    shape = pick_body_shape(shapes)
    world_m = _mat_mul(ref_matrix, shape.transform)
    position, rotation, half = box_body(world_m, shape.dims)
    material = material_for(form.signature)
    density, friction, restitution = material_properties(material)
    actions = actions_for(form.signature)
    flags = 0
    if actions & game_data.ACTION_PICKUP:
        flags |= game_data.FLAG_PICKUP
    if actions & game_data.ACTION_PUSH:
        flags |= game_data.FLAG_PUSH
    if actions & game_data.ACTION_THROW:
        flags |= game_data.FLAG_THROW
    if actions & game_data.ACTION_ACTIVATE:
        flags |= game_data.FLAG_ACTIVATE
    if persistent:
        flags |= game_data.FLAG_PERSISTENT
    return game_data.GameDynamic(
        form_id=ref.form_id,
        base_form_id=ref.base_id,
        flags=flags,
        body_type=game_data.BODY_DYNAMIC,
        shape_type=game_data.SHAPE_BOX,
        position=position,
        rotation=rotation,
        shape_data=(half[0], half[1], half[2], 0.0, 0.0, 0.0, 0.0, 0.0),
        mass=mass_for(half, density),
        friction=friction,
        restitution=restitution,
        material=material,
        interaction_flags=actions,
        breakable_id=0,
        linked_reference=ref.form_id,
    )


def append_dynamic(game_cell, ref, form, shapes, ref_matrix,
                   persistent: bool = False, stats: dict | None = None) -> bool:
    """Append a dynamic body for ``ref`` to ``game_cell``.  Returns True if added."""
    body = build_dynamic(ref, form, shapes, ref_matrix, persistent)
    if body is None:
        return False
    game_cell.dynamics.append(body)
    if stats is not None:
        stats["dynamic"] = stats.get("dynamic", 0) + 1
    return True


def door_body(door) -> game_data.GameDynamic:
    """Kinematic body for one door leaf, derived from its G5M door record."""
    lo = door.aabb[0:3]
    hi = door.aabb[3:6]
    centre = tuple((lo[i] + hi[i]) * 0.5 for i in range(3))
    half = tuple(max((hi[i] - lo[i]) * 0.5, MIN_HALF_EXTENT) for i in range(3))
    half_yaw = door.yaw * 0.5
    rotation = (0.0, 0.0, math.sin(half_yaw), math.cos(half_yaw))
    flags = (game_data.FLAG_DOOR | game_data.FLAG_NO_PLAYER_COLLIDE |
             game_data.FLAG_ACTIVATE)
    if door.locked:
        flags |= game_data.FLAG_LOCKED
    return game_data.GameDynamic(
        form_id=door.form_id,
        base_form_id=0,
        flags=flags,
        body_type=game_data.BODY_KINEMATIC,
        shape_type=game_data.SHAPE_BOX,
        position=centre,
        rotation=rotation,
        shape_data=(half[0], half[1], half[2], 0.0, 0.0, 0.0, 0.0, 0.0),
        mass=0.0,
        friction=0.5,
        restitution=0.0,
        material=MATERIAL_WOOD,
        interaction_flags=game_data.ACTION_OPEN | game_data.ACTION_ACTIVATE,
        breakable_id=0,
        linked_reference=door.form_id,
    )


def append_door_bodies(game_cell, stats: dict | None = None) -> int:
    """Append one kinematic body per door record already in ``game_cell``."""
    existing = {body.form_id for body in game_cell.dynamics}
    added = 0
    for door in game_cell.doors:
        if door.form_id in existing:
            continue
        game_cell.dynamics.append(door_body(door))
        existing.add(door.form_id)
        added += 1
    if stats is not None and added:
        stats["doors"] = stats.get("doors", 0) + added
    return added


def _mat_mul(a, b):
    return [[sum(a[i][k] * b[k][j] for k in range(4)) for j in range(4)]
            for i in range(4)]
