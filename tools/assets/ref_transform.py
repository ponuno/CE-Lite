"""Versioned reference transform resolver.

The placement of a REFR is position, three Euler angles (radians) and a uniform
``XSCL`` scale.  The rotation convention is not obvious: the angles are not
applied as a plain XYZ/RzRyRx product.  The convention accepted here is the one
measured from the game data by comparing static-collection part records with the
nodes of their authored combined meshes (``tools/assets/transform_lab.py``):

    M = Rx(-x) * Ry(-y) * Rz(-z)

for column vectors, i.e. clockwise rotations about the fixed world axes, z
first, then y, then x.  It is the transpose of ``Rz(z) * Ry(y) * Rx(x)``.

A reference transform **replaces the root node transform of its model**.  The
root's own translation/rotation/scale are not applied; every node below the root
composes normally.  ``convert_cell`` strips the root before applying this matrix,
and ``NifFile.root_transform`` exposes it for the manifest.

This module deliberately has no dependency on the ESM reader: the lab can create
plain objects with ``x``/``y``/``z``/``rx``/``ry``/``rz``/``scale`` fields.
"""

from __future__ import annotations

import math

RESOLVER_VERSION = "ref-transform/2"

# Candidate order/sign conventions.  The names match the NVForever parity lab
# so reports can be compared without translation.
_ALL_ORDERS = ((0, 1, 2), (0, 2, 1), (1, 0, 2),
               (1, 2, 0), (2, 0, 1), (2, 1, 0))


class Euler:
    __slots__ = ("order", "clockwise")

    def __init__(self, order, clockwise: bool):
        self.order = tuple(order)
        self.clockwise = bool(clockwise)

    def name(self) -> str:
        axes = "xyz"
        return "".join(axes[i] for i in self.order) + (
            " cw" if self.clockwise else " ccw")

    def __repr__(self) -> str:
        return f"Euler({self.name()})"


ALL = tuple(Euler(order, clockwise)
            for order in _ALL_ORDERS
            for clockwise in (False, True))

# The convention measured on the data and accepted by the converter.
ENGINE = Euler((0, 1, 2), True)


def axis(index: int, angle: float):
    """Counter-clockwise rotation by ``angle`` about axis 0=x, 1=y, 2=z."""
    s, c = math.sin(angle), math.cos(angle)
    if index == 0:
        return [[1.0, 0.0, 0.0], [0.0, c, -s], [0.0, s, c]]
    if index == 1:
        return [[c, 0.0, s], [0.0, 1.0, 0.0], [-s, 0.0, c]]
    return [[c, -s, 0.0], [s, c, 0.0], [0.0, 0.0, 1.0]]


def mat3_mul(a, b):
    return [[sum(a[i][k] * b[k][j] for k in range(3)) for j in range(3)]
            for i in range(3)]


def mat3_transpose(a):
    return [[a[j][i] for j in range(3)] for i in range(3)]


def euler_matrix(candidate: Euler, angles):
    sign = -1.0 if candidate.clockwise else 1.0
    a = [sign * float(v) for v in angles]
    mats = [axis(candidate.order[i], a[candidate.order[i]]) for i in range(3)]
    return mat3_mul(mats[0], mat3_mul(mats[1], mats[2]))


def rotation_matrix(angles):
    """Accepted engine rotation for stored ``(x, y, z)`` radians."""
    return euler_matrix(ENGINE, angles)


def ref_matrix(ref) -> list[list[float]]:
    """4x4 row-major placement ``T * R_engine * S`` (column vectors)."""
    rotation = rotation_matrix((ref.rx, ref.ry, ref.rz))
    scale = float(ref.scale) if getattr(ref, "scale", None) else 1.0
    m = [[rotation[i][j] * scale for j in range(3)] + [0.0]
         for i in range(3)]
    m.append([0.0, 0.0, 0.0, 1.0])
    m[0][3], m[1][3], m[2][3] = float(ref.x), float(ref.y), float(ref.z)
    return m


def rotation_max_diff(a, b) -> float:
    return max(abs(float(a[i][j]) - float(b[i][j]))
               for i in range(3) for j in range(3))


__all__ = ["ALL", "ENGINE", "Euler", "RESOLVER_VERSION", "axis",
           "euler_matrix", "mat3_mul", "mat3_transpose", "ref_matrix",
           "rotation_matrix", "rotation_max_diff"]
