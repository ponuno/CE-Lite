#!/usr/bin/env python3
"""Minimal Gamebryo NIF reader for Fallout: New Vegas static meshes.

Only the pieces needed to turn a static mesh into a flat vertex/index buffer
are implemented:

    BSFadeNode / NiNode          hierarchy and transforms
    NiTriShape / NiTriStrips     geometry nodes
    NiTriShapeData / NiTriStripsData
    BSShaderPPLightingProperty   diffuse + normal texture references
    BSShaderTextureSet
    NiMaterialProperty           alpha / colours
    NiAlphaProperty              blend / test / threshold
    BSShaderNoLightingProperty   unlit flag + glow map

Everything else (collision, animation, skinning, particles) is skipped by
block size, which the header provides.  The format is the Bethesda NIF
20.2.0.7 stream (BSVER 34); unsupported versions are rejected instead of
being guessed.

Usage as a module:

    nif = NifFile.from_bytes(data)
    scene = nif.scene()          # Scene(meshes=[Mesh...], textures=[...])

Usage from the command line (inspection):

    python tools/assets/nif.py mesh.nif
"""

from __future__ import annotations

import math
import struct
import sys

NIF_VERSION = 0x14020007          # 20.2.0.7
SUPPORTED_BSVER = {34}            # Fallout 3 / New Vegas
HAVOK_SCALE = 7.0                 # Gamebryo units per Havok unit (Bethesda)
# Fallout 3/NV Havok layers that must not become solid world collision.
# 15 is FOL_NONCOLLIDABLE, which is where grass, vines, agave, yucca and the
# other pass-through plants live (BUGS B-07).  The trigger/zone/camera layers
# are volumes, not scenery, and used to become invisible walls too.
NON_COLLIDING_LAYERS = frozenset({
    12,   # FOL_TRIGGER
    15,   # FOL_NONCOLLIDABLE
    16,   # FOL_CLOUD_TRAP
    18,   # FOL_PORTAL
    21,   # FOL_ACOUSTIC_SPACE
    22,   # FOL_ACTORZONE
    23,   # FOL_PROJECTILEZONE
    24,   # FOL_GASTRAP
    25,   # FOL_SHELLCASING
    27,   # FOL_INVISIBLE_WALL (authored invisible blockers)
    30,   # FOL_CHARCONTROLLER
    31,   # FOL_AVOIDBOX
    32,   # FOL_COLLISIONBOX
    33,   # FOL_CAMERASPHERE
    34,   # FOL_DOORDETECTION
    35,   # FOL_CAMERAPICK
    36,   # FOL_ITEMPICK
    37,   # FOL_LINEOFSIGHT
    38,   # FOL_PATHPICK
    39,   # FOL_CUSTOMPICK1
    40,   # FOL_CUSTOMPICK2
    41,   # FOL_SPELLEXPLOSION
    42,   # FOL_DROPPINGPICK
})

# Subclasses of NiNode: the inherited part (including the children array) is
# serialised first, so walking it is safe even when the trailing fields of the
# subclass are not decoded here.
NODE_TYPES = {
    "NiNode", "BSFadeNode", "BSMultiBoundNode", "BSMultiBoundRoom",
    "BSOrderedNode", "NiLODNode", "NiSwitchNode", "NiBillboardNode",
    "NiBSPNode", "NiSortAdjustNode",
}

# Shader property types that may appear in Fallout NV files but whose layout is
# not decoded yet.  They are counted and reported by the converter instead of
# being guessed.
UNSUPPORTED_SHADER_PROPERTIES = {
    "BSShaderProperty", "BSEffectShaderProperty", "BSLightingShaderProperty",
    "BSSkyShaderProperty", "BSWaterShaderProperty",
}



class NifError(Exception):
    pass


class Reader:
    __slots__ = ("d", "p")

    def __init__(self, data: bytes, pos: int = 0):
        self.d = data
        self.p = pos

    def u8(self) -> int:
        v = self.d[self.p]
        self.p += 1
        return v

    def i8(self) -> int:
        v = struct.unpack_from("<b", self.d, self.p)[0]
        self.p += 1
        return v

    def u16(self) -> int:
        v = struct.unpack_from("<H", self.d, self.p)[0]
        self.p += 2
        return v

    def i16(self) -> int:
        v = struct.unpack_from("<h", self.d, self.p)[0]
        self.p += 2
        return v

    def u32(self) -> int:
        v = struct.unpack_from("<I", self.d, self.p)[0]
        self.p += 4
        return v

    def i32(self) -> int:
        v = struct.unpack_from("<i", self.d, self.p)[0]
        self.p += 4
        return v

    def f32(self) -> float:
        v = struct.unpack_from("<f", self.d, self.p)[0]
        self.p += 4
        return v

    def raw(self, n: int) -> bytes:
        v = self.d[self.p:self.p + n]
        self.p += n
        return v

    def vec3(self) -> tuple[float, float, float]:
        return (self.f32(), self.f32(), self.f32())

    def bstring(self) -> str:
        n = self.u8()
        return self.raw(n).split(b"\0", 1)[0].decode("cp1252", "replace")

    def sized_string(self) -> str:
        n = self.u32()
        return self.raw(n).split(b"\0", 1)[0].decode("cp1252", "replace")


class GeometryData:
    """Decoded NiTriShapeData / NiTriStripsData arrays."""

    __slots__ = ("vertices", "normals", "uv_sets", "indices", "num_triangles",
                 "colors", "tangents", "bitangents", "bs_flags",
                 "consistency", "additional", "sphere_center", "sphere_radius")

    def __init__(self, vertices, normals, uv_sets, indices, num_triangles,
                 colors, tangents, bitangents, bs_flags, consistency,
                 additional, sphere_center, sphere_radius):
        self.vertices = vertices
        self.normals = normals
        self.uv_sets = uv_sets
        self.indices = indices
        self.num_triangles = num_triangles
        self.colors = colors
        self.tangents = tangents
        self.bitangents = bitangents
        self.bs_flags = bs_flags
        self.consistency = consistency
        self.additional = additional
        self.sphere_center = sphere_center
        self.sphere_radius = sphere_radius


class Block:
    __slots__ = ("type", "offset", "size")

    def __init__(self, type_: str, offset: int, size: int):
        self.type = type_
        self.offset = offset
        self.size = size

    def reader(self, data: bytes) -> Reader:
        return Reader(data, self.offset)


class Mesh:
    def __init__(self):
        self.name = ""
        self.vertices: list[tuple[float, float, float]] = []
        self.normals: list[tuple[float, float, float]] = []
        self.uvs: list[tuple[float, float]] = []
        self.indices: list[int] = []
        # Local-space geometry and the source data block are kept for the
        # LOD tool, which rewrites NiTriShapeData/NiTriStripsData in place.
        self.local_vertices: list[tuple[float, float, float]] = []
        self.local_normals: list[tuple[float, float, float]] = []
        self.colors: list[tuple[float, float, float, float]] = []
        self.tangents: list[tuple[float, float, float]] = []
        self.bitangents: list[tuple[float, float, float]] = []
        self.data_index = -1
        self.data_type = ""
        self.node_path = ""
        self.bs_flags = 0
        self.uv_sets = 0
        self.has_vertex_colors = False
        self.texture: str | None = None
        self.normal_texture: str | None = None
        self.texture_slots: list[str] = []
        self.material_alpha = 1.0
        self.material_color = (1.0, 1.0, 1.0)
        self.material_emissive = (0.0, 0.0, 0.0)
        self.alpha_blend = False
        self.alpha_test = False
        self.alpha_threshold = 128
        self.alpha_func = 4              # Gamebryo test func, 4 = GREATER
        self.blend_src = 6               # Gamebryo AlphaFunction: SRC_ALPHA
        self.blend_dst = 7               # INV_SRC_ALPHA
        self.two_sided = False
        self.unlit = False
        self.terrain = False
        self.water = False
        self.lod = False
        self.transform = identity()
        # Skinning.  ``skin`` is the NiSkinData of this shape and
        # ``bone_slots[i]`` the skeleton bone that skin slot ``i`` drives.
        self.skin: "SkinData | None" = None
        self.bone_slots: list[int] = []


class Scene:
    def __init__(self):
        self.meshes: list[Mesh] = []
        self.textures: list[str] = []
        self.normal_textures: list[str] = []
        self.shader_textures: list[str] = []
        self.unsupported_properties: dict[str, int] = {}
        # The file's root node transform.  A placed reference replaces it; the
        # converter asks for a root-stripped scene and this is kept for the
        # provenance manifest.  Identity when the file has no node root.
        self.root_name: str | None = None
        self.root_transform = identity()
        self.root_stripped = False
        self.skeleton: "Skeleton | None" = None


class SkinBone:
    """One bone of a skinned mesh's skeleton.

    ``local`` is the bind-pose transform relative to the parent bone and
    ``world`` the same transform relative to the scene root.  ``block`` is the
    NiNode the bone came from, which is how a NiSkinInstance names it.
    """

    __slots__ = ("name", "parent", "local", "world", "block")

    def __init__(self, name, parent, local, world, block):
        self.name = name
        self.parent = parent
        self.local = local
        self.world = world
        self.block = block


class Skeleton:
    """The bone tree a skinned mesh is bound to, in depth-first order."""

    def __init__(self):
        self.bones: list[SkinBone] = []
        self.by_name: dict[str, int] = {}
        self.by_block: dict[int, int] = {}

    def add(self, name, parent, local, world, block) -> int:
        index = len(self.bones)
        self.bones.append(SkinBone(name, parent, local, world, block))
        if name and name not in self.by_name:
            self.by_name[name] = index
        self.by_block[block] = index
        return index


class SkinData:
    """NiSkinData: the bind pose and the per-vertex bone weights.

    ``bind[i]`` maps mesh space to bone slot ``i`` at bind time, so the runtime
    matrix for a slot is ``bone_to_mesh * bind[i]``.  ``weights[v]`` holds at
    most ``MAX_INFLUENCES`` ``(slot, weight)`` pairs, normalised to sum to 1.
    """

    MAX_INFLUENCES = 4

    def __init__(self):
        self.bones: list[int] = []       # NiNode block index per slot
        self.bind: list[list[list[float]]] = []
        self.weights: list[list[tuple[int, float]]] = []


class CollisionShape:
    """A static collision shape in NIF local space.

    ``type`` is ``"box"`` (oriented box: ``transform`` + half extents ``dims``)
    or ``"mesh"`` (triangle soup: ``transform`` + ``vertices`` + ``indices``).
    Convex/capsule/sphere shapes are approximated by their local AABB box in
    the converter; packed tri-strips stay as triangles.
    """

    __slots__ = ("type", "transform", "dims", "vertices", "indices", "layer")

    def __init__(self, type_: str, transform=None, dims=(0.0, 0.0, 0.0),
                 vertices=None, indices=None, layer: int = 1):
        self.type = type_
        self.transform = transform or identity()
        self.dims = tuple(float(v) for v in dims)
        self.vertices = list(vertices or ())
        self.indices = list(indices or ())
        self.layer = int(layer)

    def __repr__(self) -> str:
        return (f"CollisionShape({self.type!r}, dims={self.dims}, "
                f"layer={self.layer}, "
                f"{len(self.vertices)} verts, {len(self.indices)} indices)")



# ---- 4x4 row-major matrices -------------------------------------------------

def identity():
    return [[1.0, 0.0, 0.0, 0.0],
            [0.0, 1.0, 0.0, 0.0],
            [0.0, 0.0, 1.0, 0.0],
            [0.0, 0.0, 0.0, 1.0]]


def mat_mul(a, b):
    return [[sum(a[i][k] * b[k][j] for k in range(4)) for j in range(4)]
            for i in range(4)]


def mat_inverse(m):
    """Invert a 4x4 matrix by Gauss-Jordan elimination.

    Only the converter calls this, and only once per bone, so the cost does not
    matter.  A singular matrix returns the identity rather than raising: a
    broken bind transform should degrade to "no offset", not fail a build.
    """
    n = 4
    a = [list(m[i]) + [1.0 if i == j else 0.0 for j in range(n)]
         for i in range(n)]
    for column in range(n):
        pivot = max(range(column, n), key=lambda r: abs(a[r][column]))
        if abs(a[pivot][column]) < 1e-12:
            return identity()
        a[column], a[pivot] = a[pivot], a[column]
        divisor = a[column][column]
        a[column] = [value / divisor for value in a[column]]
        for row in range(n):
            if row == column:
                continue
            factor = a[row][column]
            if factor == 0.0:
                continue
            a[row] = [a[row][k] - factor * a[column][k] for k in range(2 * n)]
    return [row[n:] for row in a]


def local_transform(translation, rotation, scale):
    m = identity()
    if rotation:
        for i in range(3):
            for j in range(3):
                m[i][j] = rotation[i][j] * scale
    else:
        m[0][0] = m[1][1] = m[2][2] = scale
    m[0][3], m[1][3], m[2][3] = translation
    return m


def transform_point(m, p):
    x, y, z = p
    return (m[0][0] * x + m[0][1] * y + m[0][2] * z + m[0][3],
            m[1][0] * x + m[1][1] * y + m[1][2] * z + m[1][3],
            m[2][0] * x + m[2][1] * y + m[2][2] * z + m[2][3])


def transform_normal(m, n):
    x, y, z = n
    # uniform scale only in NIF; the rotation part is enough
    return (m[0][0] * x + m[0][1] * y + m[0][2] * z,
            m[1][0] * x + m[1][1] * y + m[1][2] * z,
            m[2][0] * x + m[2][1] * y + m[2][2] * z)


def normalize(v):
    x, y, z = v
    n = (x * x + y * y + z * z) ** 0.5
    return (x / n, y / n, z / n) if n > 1e-20 else (0.0, 0.0, 0.0)


# ---- NIF --------------------------------------------------------------------

class NifFile:
    def __init__(self, data: bytes):
        self.data = data
        self.strings: list[str] = []
        self.blocks: list[Block] = []
        self.unsupported_properties: dict[str, int] = {}
        self.vertex_color_props: list[tuple[int, int]] = []
        self.vertex_color_min = 1.0
        self._parse_header()

    @classmethod
    def from_path(cls, path: str) -> "NifFile":
        with open(path, "rb") as f:
            return cls(f.read())

    def _parse_header(self):
        r = Reader(self.data)
        line = b""
        while True:
            c = r.raw(1)
            if not c:
                raise NifError("truncated header")
            line += c
            if c == b"\n":
                break
        if not line.startswith(b"Gamebryo File Format") and not line.startswith(b"NetImmerse File Format"):
            raise NifError("not a NIF file")
        version = r.u32()
        if version != NIF_VERSION:
            raise NifError(f"unsupported NIF version 0x{version:08x} (want 0x{NIF_VERSION:08x})")
        endian = r.u8()
        if endian != 1:
            raise NifError("big-endian NIF is not supported")
        user_version = r.u32()
        num_blocks = r.u32()
        bs_version = r.u32()
        if bs_version not in SUPPORTED_BSVER:
            raise NifError(f"unsupported Bethesda stream version {bs_version}")
        self.bs_version = bs_version
        self.user_version = user_version
        r.bstring()                  # author
        r.bstring()                  # process script
        r.bstring()                  # export script

        num_types = r.u16()
        types = []
        for _ in range(num_types):
            types.append(r.sized_string())
        type_index = [r.u16() for _ in range(num_blocks)]
        self.size_table_offset = r.p
        sizes = [r.u32() for _ in range(num_blocks)]
        num_strings = r.u32()
        r.u32()                      # max string length
        for _ in range(num_strings):
            self.strings.append(r.sized_string())
        num_groups = r.u32()
        for _ in range(num_groups):
            r.u32()

        offset = r.p
        for i in range(num_blocks):
            tidx = type_index[i] & 0x7FFF
            if tidx >= len(types):
                raise NifError(f"block {i}: bad type index {tidx}")
            self.blocks.append(Block(types[tidx], offset, sizes[i]))
            offset += sizes[i]
        if offset > len(self.data):
            raise NifError("block table extends past end of file")

    # ---- small helpers ----

    def _string(self, index: int) -> str:
        if 0 <= index < len(self.strings):
            return self.strings[index]
        return ""

    def _net(self, r: Reader):
        name = self._string(r.u32())
        num_extra = r.u32()
        for _ in range(num_extra):
            r.i32()
        controller = r.i32()
        return name, controller

    def _av(self, r: Reader):
        flags = r.u32()             # BSVER > 26 uses a full uint
        translation = r.vec3()
        rotation = [[r.f32() for _ in range(3)] for _ in range(3)]
        scale = r.f32()
        num_props = r.u32()
        props = [r.i32() for _ in range(num_props)]
        collision = r.i32()
        return translation, rotation, scale, props, collision

    def _geometry_header(self, r: Reader):
        name, _controller = self._net(r)
        translation, rotation, scale, props, _collision = self._av(r)
        data_index = r.i32()
        skin_index = r.i32()
        num_materials = r.u32()
        for _ in range(num_materials):
            r.u32()                  # material name (NiFixedString)
            r.i32()                  # material extra data
        r.i32()                      # active material
        r.u8()                       # material needs update
        return (name, local_transform(translation, rotation, scale), props,
                data_index, skin_index)

    # ---- geometry data ----

    def _geometry_data(self, block: Block):
        r = block.reader(self.data)
        r.i32()                      # group id
        num_vertices = r.u16()
        r.u8()                       # keep flags
        r.u8()                       # compress flags
        has_vertices = r.u8() != 0
        if not has_vertices:
            raise NifError(f"block {block.type}: no vertex array")
        vertices = [r.vec3() for _ in range(num_vertices)]
        bs_flags = r.u16()           # BSGeometryDataFlags (20.2.0.7 BS stream)
        has_normals = r.u8() != 0
        normals = [r.vec3() for _ in range(num_vertices)] if has_normals else []
        tangents = []
        bitangents = []
        if bs_flags & 0x1000:        # tangents + bitangents
            tangents = [r.vec3() for _ in range(num_vertices)]
            bitangents = [r.vec3() for _ in range(num_vertices)]
        sphere_center = r.vec3()     # bounding sphere center
        sphere_radius = r.f32()      # radius
        has_colors = r.u8() != 0
        colors = []
        if has_colors:
            for _ in range(num_vertices):
                colors.append((r.f32(), r.f32(), r.f32(), r.f32()))
            if colors:
                lum = min((c[0] + c[1] + c[2]) / 3.0 for c in colors)
                if lum < self.vertex_color_min:
                    self.vertex_color_min = lum
        uv_sets = bs_flags & 1
        uvs = []
        for _ in range(uv_sets):
            uvs.append([(r.f32(), r.f32()) for _ in range(num_vertices)])
        consistency = r.u16()
        additional = r.i32()
        num_triangles = r.u16()

        if block.type == "NiTriShapeData":
            num_points = r.u32()
            has_triangles = r.u8() != 0
            if has_triangles:
                indices = []
                for _ in range(num_points // 3):
                    tri = (r.u16(), r.u16(), r.u16())
                    if tri[0] == tri[1] or tri[1] == tri[2] or tri[0] == tri[2]:
                        continue
                    indices.extend(tri)
            else:
                indices = []
        elif block.type == "NiTriStripsData":
            num_strips = r.u16()
            lengths = [r.u16() for _ in range(num_strips)]
            has_points = r.u8() != 0
            points = [r.u16() for _ in range(sum(lengths))] if has_points else []
            indices = []
            pos = 0
            for n in lengths:
                strip = points[pos:pos + n]
                pos += n
                for i in range(2, len(strip)):
                    if i & 1:
                        tri = (strip[i - 1], strip[i - 2], strip[i])
                    else:
                        tri = (strip[i - 2], strip[i - 1], strip[i])
                    # Triangle strips use degenerate triangles to stitch
                    # strips together.  They are zero-area on the GPU and
                    # engines skip them; PICA200 still shades the stray
                    # pixels they cover (with an undefined normal), which
                    # showed up as black specks on the house walls.
                    if tri[0] == tri[1] or tri[1] == tri[2] or tri[0] == tri[2]:
                        continue
                    indices.extend(tri)
        else:
            raise NifError(f"unsupported geometry data {block.type}")

        return GeometryData(vertices, normals, uvs, indices, num_triangles,
                            colors, tangents, bitangents, bs_flags,
                            consistency, additional, sphere_center,
                            sphere_radius)

    # ---- materials ----

    def _shader_property(self, block: Block):
        """Return (diffuse, normal, unlit) for a known shader property block.

        ``BSShaderTextureSet`` slots are fixed for Bethesda shaders: 0 is the
        diffuse map, 1 the normal map.  Slot 1 is only present on PP-lighting
        materials; unlit materials carry a single glow-map name instead.
        """
        r = block.reader(self.data)
        if block.type == "BSShaderPPLightingProperty":
            self._net(r)         # name / extra / controller
            r.u16()              # shade flags
            r.u32()              # shader type
            r.u32()              # shader flags
            r.u32()              # shader flags 2
            r.f32()              # environment map scale
            r.u32()              # texture clamp mode
            tex_set = r.i32()
            if 0 <= tex_set < len(self.blocks) and self.blocks[tex_set].type == "BSShaderTextureSet":
                tr = self.blocks[tex_set].reader(self.data)
                count = tr.u32()
                textures = [tr.sized_string() for _ in range(count)]
                diffuse = textures[0] if textures and textures[0] else None
                normal = (textures[1] if len(textures) > 1 and textures[1]
                          else None)
                return diffuse, normal, False
            return None, None, False
        if block.type == "BSShaderNoLightingProperty":
            # BSShaderLightingProperty = BSShaderProperty (16 bytes for
            # BSVER <= 34) + clamp mode; the no-lighting variant then stores
            # a SizedString glow-map name and four falloff floats.
            self._net(r)         # name / extra / controller
            r.u16()              # shade flags
            r.u32()              # shader type
            r.u32()              # shader flags
            r.u32()              # shader flags 2
            r.f32()              # environment map scale
            r.u32()              # texture clamp mode
            name = r.sized_string()
            return (name or None), None, True
        return None, None, False

    def _shader_slots(self, block: Block) -> list[str]:
        """Return every texture path in a shader property's texture set."""
        r = block.reader(self.data)
        if block.type == "BSShaderPPLightingProperty":
            self._net(r)
            r.u16(); r.u32(); r.u32(); r.u32(); r.f32()
            r.u32()                      # clamp mode
            tex_set = r.i32()
            if 0 <= tex_set < len(self.blocks) and \
                    self.blocks[tex_set].type == "BSShaderTextureSet":
                tr = self.blocks[tex_set].reader(self.data)
                count = tr.u32()
                return [t for t in (tr.sized_string() for _ in range(count)) if t]
            return []
        if block.type == "BSShaderNoLightingProperty":
            self._net(r)
            r.u16(); r.u32(); r.u32(); r.u32(); r.f32()
            r.u32()
            name = r.sized_string()
            return [name] if name else []
        if block.type == "BSShaderTextureSet":
            count = r.u32()
            return [t for t in (r.sized_string() for _ in range(count)) if t]
        return []

    def _texture_slots_for_shape(self, props) -> list[str]:
        slots: list[str] = []
        for prop in props:
            if not (0 <= prop < len(self.blocks)):
                continue
            block = self.blocks[prop]
            if block.type in ("BSShaderPPLightingProperty",
                              "BSShaderNoLightingProperty",
                              "BSShaderTextureSet"):
                for path in self._shader_slots(block):
                    if path not in slots:
                        slots.append(path)
        return slots

    def _textures_for_shape(self, props):
        """Return (diffuse, normal) texture paths for a geometry node."""
        diffuse = None
        normal = None
        for prop in props:
            if not (0 <= prop < len(self.blocks)):
                continue
            block = self.blocks[prop]
            if block.type in ("BSShaderPPLightingProperty",
                              "BSShaderNoLightingProperty"):
                tex, nrm, _unlit = self._shader_property(block)
                if tex and not diffuse:
                    diffuse = tex
                if nrm and not normal:
                    normal = nrm
            elif block.type in UNSUPPORTED_SHADER_PROPERTIES:
                self.unsupported_properties[block.type] = \
                    self.unsupported_properties.get(block.type, 0) + 1
        return diffuse, normal

    def _material(self, props):
        alpha, color = 1.0, (1.0, 1.0, 1.0)
        emissive = (0.0, 0.0, 0.0)
        alpha_blend = False
        alpha_test = False
        alpha_threshold = 128
        alpha_func = 4
        blend_src = 6
        blend_dst = 7
        two_sided = False
        unlit = False
        for prop in props:
            if not (0 <= prop < len(self.blocks)):
                continue
            block = self.blocks[prop]
            if block.type == "NiMaterialProperty":
                # Bethesda (20.2.0.7) stores the stripped material:
                #   Ambient(3), Diffuse(3), Glossiness, Alpha, EmitMultiplier
                # (the full Gamebryo NIF also has Specular/Emissive colours,
                # which Bethesda omits).  Reading the fields in the nif.xml
                # order shifts everything after Diffuse.
                r = block.reader(self.data)
                self._net(r)
                ambient = r.vec3()
                diffuse = r.vec3()
                r.f32()              # glossiness
                alpha = r.f32()
                r.f32()              # emit multiplier
                color = (diffuse if any(diffuse) else (1.0, 1.0, 1.0))
                # Unlit materials (BSShaderNoLightingProperty) use the
                # material diffuse as their glow/tint, like the old parser
                # did by accident.
                emissive = tuple(min(1.0, max(0.0, c)) for c in diffuse)
            elif block.type == "NiVertexColorProperty":
                # Present on some meshes; OpenMW applies vertex colours when
                # this says so.  Keep the flags for diagnostics (F3M has no
                # vertex colour channel yet).
                r = block.reader(self.data)
                self._net(r)
                self.vertex_color_props.append((r.u16(), r.u16()))
            elif block.type == "NiAlphaProperty":
                r = block.reader(self.data)
                self._net(r)
                flags = r.u16()      # blend 0x1, test 0x0200, func bits 10-12
                alpha_threshold = r.u8()
                alpha_blend = bool(flags & 0x0001)
                alpha_test = bool(flags & 0x0200)
                alpha_func = (flags >> 10) & 0x7
                blend_src = (flags >> 1) & 0xF
                blend_dst = (flags >> 5) & 0xF
            elif block.type == "NiStencilProperty":
                r = block.reader(self.data)
                self._net(r)
                flags = r.u16()
                two_sided = ((flags >> 10) & 0x3) == 0x3
            elif block.type in ("BSShaderPPLightingProperty",
                                "BSShaderNoLightingProperty"):
                _tex, _nrm, prop_unlit = self._shader_property(block)
                unlit = unlit or prop_unlit
        return (alpha, color, emissive, alpha_blend, alpha_test,
                alpha_threshold, alpha_func, blend_src, blend_dst,
                two_sided, unlit)


    # ---- collision (bhk) ----------------------------------------------------

    @staticmethod
    def _quat_matrix(x: float, y: float, z: float, w: float):
        n = math.sqrt(x * x + y * y + z * z + w * w)
        if n > 1e-20:
            x, y, z, w = x / n, y / n, z / n, w / n
        else:
            x = y = z = 0.0
            w = 1.0
        xx, yy, zz = x * x, y * y, z * z
        xy, xz, yz = x * y, x * z, y * z
        wx, wy, wz = w * x, w * y, w * z
        return [[1.0 - 2.0 * (yy + zz), 2.0 * (xy - wz), 2.0 * (xz + wy), 0.0],
                [2.0 * (xy + wz), 1.0 - 2.0 * (xx + zz), 2.0 * (yz - wx), 0.0],
                [2.0 * (xz - wy), 2.0 * (yz + wx), 1.0 - 2.0 * (xx + yy), 0.0],
                [0.0, 0.0, 0.0, 1.0]]

    @staticmethod
    def _translation_matrix(x: float, y: float, z: float):
        m = identity()
        m[0][3], m[1][3], m[2][3] = x, y, z
        return m

    def _body_transform(self, block: Block):
        """bhkRigidBody translation (Vector4) + rotation (QuaternionXYZW)."""
        r = block.reader(self.data)
        r.p += 52
        tx, ty, tz, _tw = r.f32(), r.f32(), r.f32(), r.f32()
        qx, qy, qz, qw = r.f32(), r.f32(), r.f32(), r.f32()
        m = self._quat_matrix(qx, qy, qz, qw)
        m[0][3], m[1][3], m[2][3] = (tx * HAVOK_SCALE, ty * HAVOK_SCALE,
                                     tz * HAVOK_SCALE)
        return m

    def _collision_layer(self, block: Block) -> int:
        """Havok collision layer of a bhkRigidBody.

        Fallout 3/NV serialise ``bhkWorldObject`` (shape ref + Havok filter)
        and then a second Havok filter inside the body CInfo.  The CInfo
        filter is the one the engine applies; the world-object copy at +4 is
        the fallback for older layouts.  Layer is the first byte of the
        filter; see ``Fallout3Layer`` in nif.xml.
        """
        end = block.offset + block.size
        for offset in (36, 4):
            if block.offset + offset + 4 > end:
                continue
            r = block.reader(self.data)
            r.p = block.offset + offset
            try:
                layer = r.u8()
            except NifError:
                continue
            if 0 <= layer <= 0x3F:
                return layer
        return 1                       # FOL_STATIC

    @staticmethod
    def _box_from_points(points, transform, radius: float = 0.0):
        if not points:
            return None
        lo = [min(p[i] for p in points) - radius for i in range(3)]
        hi = [max(p[i] for p in points) + radius for i in range(3)]
        center = [(lo[i] + hi[i]) * 0.5 for i in range(3)]
        dims = [max((hi[i] - lo[i]) * 0.5, 1e-3) for i in range(3)]
        m = mat_mul(transform,
                    NifFile._translation_matrix(center[0], center[1], center[2]))
        return CollisionShape("box", m, dims)

    def _packed_tri_data(self, block: Block):
        """hkPackedNiTriStripsData -> (vertices, triangle indices)."""
        r = block.reader(self.data)
        key_count = r.u32()
        if key_count > 1 << 20:
            raise NifError(f"{block.type}: too many triangles ({key_count})")
        triangles = []
        for _ in range(key_count):
            p1, p2, p3 = r.u16(), r.u16(), r.u16()
            r.u16()                         # welding info
            triangles.extend((p1, p2, p3))
        num_verts = r.u32()
        if num_verts > 1 << 20:
            raise NifError(f"{block.type}: too many vertices ({num_verts})")
        r.u8()                              # compressed flag
        vertices = [r.vec3() for _ in range(num_verts)]
        # Sub-parts (filter, vertex count, material) are not needed for
        # collision; skip them if present.
        if r.p + 2 <= len(self.data):
            sub_count = r.u16()
            for _ in range(sub_count):
                r.u8(); r.u8(); r.u16(); r.u32(); r.u32()
        return vertices, triangles

    def _collect_shape(self, index: int, transform, out: list,
                       visited: set[int], depth: int = 0) -> None:
        if depth > 8 or index < 0 or index >= len(self.blocks):
            return
        if index in visited:
            return
        visited.add(index)
        block = self.blocks[index]

        if block.type == "bhkMoppBvTreeShape":
            r = block.reader(self.data)
            child = r.u32()
            self._collect_shape(child, transform, out, visited, depth + 1)
            return

        if block.type == "bhkPackedNiTriStripsShape":
            r = block.reader(self.data)
            r.p += 16
            sx, sy, sz, _sw = r.f32(), r.f32(), r.f32(), r.f32()
            r.p = block.offset + 52
            data_index = r.u32()
            if not (0 <= data_index < len(self.blocks)):
                return
            data_block = self.blocks[data_index]
            if data_block.type != "hkPackedNiTriStripsData":
                return
            vertices, indices = self._packed_tri_data(data_block)
            if sx != 1.0 or sy != 1.0 or sz != 1.0:
                vertices = [(x * sx, y * sy, z * sz) for x, y, z in vertices]
            vertices = [(x * HAVOK_SCALE, y * HAVOK_SCALE, z * HAVOK_SCALE)
                        for x, y, z in vertices]
            valid = [i for i in indices if i < len(vertices)]
            if vertices and valid:
                out.append(CollisionShape("mesh", transform,
                                          vertices=vertices,
                                          indices=valid))
            return

        if block.type == "bhkNiTriStripsShape":
            r = block.reader(self.data)
            r.p += 32
            sx, sy, sz, _sw = r.f32(), r.f32(), r.f32(), r.f32()
            r.p = block.offset + 48
            count = r.u32()
            parts = [r.u32() for _ in range(count)]
            for part in parts:
                if not (0 <= part < len(self.blocks)):
                    continue
                pb = self.blocks[part]
                if pb.type not in ("NiTriStripsData", "NiTriShapeData"):
                    continue
                geo = self._geometry_data(pb)
                verts = geo.vertices
                indices = geo.indices
                if sx != 1.0 or sy != 1.0 or sz != 1.0:
                    verts = [(x * sx, y * sy, z * sz) for x, y, z in verts]
                verts = [(x * HAVOK_SCALE, y * HAVOK_SCALE, z * HAVOK_SCALE)
                         for x, y, z in verts]
                if verts and indices:
                    out.append(CollisionShape("mesh", transform,
                                              vertices=verts,
                                              indices=indices))
            return

        if block.type == "bhkBoxShape":
            r = block.reader(self.data)
            r.p += 16
            dims = (r.f32() * HAVOK_SCALE, r.f32() * HAVOK_SCALE,
                    r.f32() * HAVOK_SCALE)
            if max(dims) > 1e-4:
                out.append(CollisionShape("box", transform, dims=dims))
            return

        if block.type == "bhkConvexVerticesShape":
            r = block.reader(self.data)
            r.p += 32
            count = r.u32()
            if count > 1 << 20:
                return
            verts = []
            for _ in range(count):
                x, y, z = r.f32(), r.f32(), r.f32()
                r.f32()                      # Vector4 w
                verts.append((x * HAVOK_SCALE, y * HAVOK_SCALE,
                              z * HAVOK_SCALE))
            normals = r.u32()
            if normals > 1 << 20:
                return
            for _ in range(normals):
                r.f32(); r.f32(); r.f32(); r.f32()
            shape = self._box_from_points(verts, transform)
            if shape:
                out.append(shape)
            return

        if block.type == "bhkCapsuleShape":
            r = block.reader(self.data)
            r.p += 16
            p1 = (r.f32() * HAVOK_SCALE, r.f32() * HAVOK_SCALE,
                  r.f32() * HAVOK_SCALE)
            r1 = r.f32() * HAVOK_SCALE
            p2 = (r.f32() * HAVOK_SCALE, r.f32() * HAVOK_SCALE,
                  r.f32() * HAVOK_SCALE)
            r2 = r.f32() * HAVOK_SCALE
            shape = self._box_from_points([p1, p2], transform,
                                          max(r1, r2))
            if shape:
                out.append(shape)
            return

        if block.type == "bhkSphereShape":
            r = block.reader(self.data)
            r.p += 4
            radius = r.f32() * HAVOK_SCALE
            if radius > 1e-4:
                out.append(CollisionShape("box", transform,
                                          dims=(radius, radius, radius)))
            return

        if block.type == "bhkCylinderShape":
            r = block.reader(self.data)
            r.p += 16
            a = (r.f32() * HAVOK_SCALE, r.f32() * HAVOK_SCALE,
                 r.f32() * HAVOK_SCALE)
            r.p = block.offset + 32
            b = (r.f32() * HAVOK_SCALE, r.f32() * HAVOK_SCALE,
                 r.f32() * HAVOK_SCALE)
            r.p = block.offset + 48
            radius = r.f32() * HAVOK_SCALE
            shape = self._box_from_points([a, b], transform, radius)
            if shape:
                out.append(shape)
            return

        if block.type == "bhkMultiSphereShape":
            r = block.reader(self.data)
            r.p += 12
            count = r.u32()
            if count > 1 << 16:
                return
            for _ in range(count):
                center = (r.f32() * HAVOK_SCALE, r.f32() * HAVOK_SCALE,
                          r.f32() * HAVOK_SCALE)
                radius = r.f32() * HAVOK_SCALE
                shape = self._box_from_points([center], transform, radius)
                if shape:
                    out.append(shape)
            return

        if block.type == "bhkListShape":
            r = block.reader(self.data)
            count = r.u32()
            refs = [r.u32() for _ in range(count)]
            for ref in refs:
                self._collect_shape(ref, transform, out, visited, depth + 1)
            return

        if block.type == "bhkTransformShape":
            r = block.reader(self.data)
            child = r.u32()
            r.p += 20
            xform = [[r.f32() for _ in range(4)] for _ in range(4)]
            xform[0][3] *= HAVOK_SCALE
            xform[1][3] *= HAVOK_SCALE
            xform[2][3] *= HAVOK_SCALE
            self._collect_shape(child, mat_mul(transform, xform), out,
                                visited, depth + 1)
            return

        # bhkPlaneShape/unknown shapes: counted, not guessed.
        key = "collision:" + block.type
        self.unsupported_properties[key] = \
            self.unsupported_properties.get(key, 0) + 1

    def collision_shapes(self, strip_root: bool = False) -> list[CollisionShape]:
        """All bhk collision shapes of this NIF, in NIF local space.

        ``strip_root=True`` mirrors ``scene(strip_root=True)``: a placed
        reference replaces the model root, so the root transform must not be
        baked into the collider geometry.  Fallout NIFs store the body
        transform in root-included model space; without this the collider of a
        model with a non-identity root (window/wall modules, clocks) ends up
        rotated or shifted relative to its own mesh while identity-root models
        look fine.
        """
        out: list[CollisionShape] = []
        visited: set[int] = set()
        root_inverse = None
        if strip_root:
            _name, root = self.root_transform()
            if not all(abs(root[i][j] - (1.0 if i == j else 0.0)) < 1e-6
                       for i in range(4) for j in range(4)):
                root_inverse = mat_inverse(root)
        for index, block in enumerate(self.blocks):
            if block.type not in ("bhkCollisionObject", "bhkPCollisionObject",
                                  "bhkSPCollisionObject",
                                  "bhkNPCollisionObject"):
                continue
            r = block.reader(self.data)
            r.p += 6                          # target u32 + flags u16
            body = r.u32()
            if not (0 <= body < len(self.blocks)):
                continue
            body_block = self.blocks[body]
            if body_block.type not in ("bhkRigidBody", "bhkRigidBodyT"):
                continue
            layer = self._collision_layer(body_block)
            if layer in NON_COLLIDING_LAYERS:
                # BUGS B-07: pass-through plants and trigger volumes used to
                # become solid walls.  Keep the visual geometry; only the
                # collider is omitted.
                key = "collision_layer:" + str(layer)
                self.unsupported_properties[key] = \
                    self.unsupported_properties.get(key, 0) + 1
                continue
            transform = self._body_transform(body_block)
            if root_inverse is not None:
                transform = mat_mul(root_inverse, transform)
            before = len(out)
            br = body_block.reader(self.data)
            shape = br.u32()
            self._collect_shape(shape, transform, out, visited)
            for collected in out[before:]:
                collected.layer = layer
        return out

    # ---- skinning ----

    def skeleton(self) -> Skeleton:
        """The bone tree of this file, in depth-first order.

        Every NiNode becomes a bone.  A static prop has a node tree too, so the
        result is only meaningful for a file whose shapes carry a
        NiSkinInstance; ``scene()`` attaches it to the meshes that need it.
        """
        skel = Skeleton()
        seen: set[int] = set()

        def walk(index: int, parent_bone: int, parent_world, depth: int):
            if depth > 32 or index < 0 or index >= len(self.blocks):
                return
            if index in seen:
                return
            seen.add(index)
            block = self.blocks[index]
            if block.type not in NODE_TYPES:
                return
            r = block.reader(self.data)
            name, _ = self._net(r)
            translation, rotation, scale, _props, _coll = self._av(r)
            local = local_transform(translation, rotation, scale)
            world = mat_mul(parent_world, local)
            bone = skel.add(name, parent_bone, local, world, index)
            num_children = r.u32()
            children = [r.i32() for _ in range(num_children)]
            for child in children:
                walk(child, bone, world, depth + 1)

        if self.blocks:
            walk(0, -1, identity(), 0)
        return skel

    def _skin_data(self, index: int) -> SkinData | None:
        """Parse a NiSkinData block into per-vertex bone weights.

        The layout is ``skin transform, bone count, has-weights byte`` and then
        one record per bone: bind transform, bounding sphere, vertex count and
        ``(vertex, weight)`` pairs.  The byte after the bone count is present in
        every Fallout: New Vegas file and is what makes the record sizes add up
        to the block size exactly.
        """
        if not (0 <= index < len(self.blocks)):
            return None
        block = self.blocks[index]
        if block.type != "NiSkinData":
            return None
        r = block.reader(self.data)
        skin = SkinData()
        r.p += 52                        # skin transform: vertices are already
                                         # in mesh space, so it is not needed
        num_bones = r.u32()
        r.p += 1                         # has-vertex-weights flag
        pairs: list[tuple[int, int, float]] = []
        for slot in range(num_bones):
            rotation = [[r.f32() for _ in range(3)] for _ in range(3)]
            translation = r.vec3()
            scale = r.f32()
            r.vec3()                     # bounding sphere centre
            r.f32()                      # bounding sphere radius
            count = r.u16()
            skin.bind.append(local_transform(translation, rotation, scale))
            for _ in range(count):
                vertex = r.u16()
                weight = r.f32()
                if weight > 0.0:
                    pairs.append((vertex, slot, weight))
        if not pairs:
            return None
        count = max(vertex for vertex, _slot, _w in pairs) + 1
        buckets: list[list[tuple[int, float]]] = [[] for _ in range(count)]
        for vertex, slot, weight in pairs:
            buckets[vertex].append((slot, weight))
        for influences in buckets:
            if len(influences) > SkinData.MAX_INFLUENCES:
                influences.sort(key=lambda item: item[1], reverse=True)
                del influences[SkinData.MAX_INFLUENCES:]
            total = sum(weight for _slot, weight in influences)
            if total > 0.0 and abs(total - 1.0) > 1e-4:
                influences[:] = [(slot, weight / total)
                                 for slot, weight in influences]
        skin.weights = buckets
        return skin

    def _skin_instance(self, index: int) -> tuple[list[int], int] | None:
        """``(bone block indices, skeleton root block)`` of a skin instance."""
        if not (0 <= index < len(self.blocks)):
            return None
        block = self.blocks[index]
        if block.type not in ("NiSkinInstance", "BSDismemberSkinInstance"):
            return None
        r = block.reader(self.data)
        r.i32()                          # skin data
        r.i32()                          # skin partition
        root = r.i32()
        num_bones = r.u32()
        bones = [r.i32() for _ in range(num_bones)]
        return bones, root

    def _attach_skin(self, mesh: Mesh, skin_index: int, scene: Scene) -> None:
        """Bind a shape to the file's skeleton, if it has one."""
        instance = self._skin_instance(skin_index)
        if not instance:
            return
        bones, _root = instance
        block = self.blocks[skin_index]
        r = block.reader(self.data)
        data_index = r.i32()             # NiSkinData
        r.i32()                          # NiSkinPartition, not needed: the
                                         # shape keeps its full vertex array
        skin = self._skin_data(data_index)
        if not skin or not skin.weights:
            return
        if scene.skeleton is None:
            scene.skeleton = self.skeleton()
        slots = [scene.skeleton.by_block.get(bone, -1) for bone in bones]
        if all(slot < 0 for slot in slots):
            return
        mesh.skin = skin
        mesh.bone_slots = slots

    def root_transform(self):
        """The root node's local transform, without parsing the whole scene.

        Block 0 is the root in every Fallout NIF this converter has seen.  A
        file whose first block is not a node has no root transform to replace.
        """
        if not self.blocks:
            return None, identity()
        block = self.blocks[0]
        if block.type not in NODE_TYPES:
            return None, identity()
        r = block.reader(self.data)
        name, _ = self._net(r)
        translation, rotation, scale, _props, _coll = self._av(r)
        return name, local_transform(translation, rotation, scale)

    def node_list(self) -> list[dict]:
        """Every scene node with its composed model-space transform.

        Used by the transform audit to compare a static collection's part
        records with the authored combined mesh.  The root is included with
        its own transform, so the caller can decide whether a part carries
        placement only or placement composed with the root.
        """
        out: list[dict] = []
        seen: set[int] = set()

        def walk(index: int, parent, path: str, depth: int):
            if depth > 64 or index < 0 or index >= len(self.blocks):
                return
            if index in seen:
                return
            seen.add(index)
            block = self.blocks[index]
            if block.type not in NODE_TYPES:
                return
            r = block.reader(self.data)
            name, _ = self._net(r)
            translation, rotation, scale, _props, _coll = self._av(r)
            local = local_transform(translation, rotation, scale)
            world = mat_mul(parent, local)
            node_path = f"{path}/{name}" if path else name
            out.append({"name": name, "path": node_path, "depth": depth,
                        "transform": world, "local": local,
                        "rotation": [[rotation[i][j] for j in range(3)]
                                     for i in range(3)],
                        "translation": translation, "scale": scale})
            n = r.u32()
            children = [r.i32() for _ in range(n)]
            effects = r.u32()
            for _ in range(effects):
                r.i32()
            for child in children:
                walk(child, world, node_path, depth + 1)

        if self.blocks:
            walk(0, identity(), "", 0)
        return out

    # ---- scene walk ----

    def scene(self, strip_root: bool = False) -> Scene:
        """Read visible meshes.

        ``strip_root=True`` implements the engine rule for a placed reference:
        the reference transform replaces the model's root transform, so the
        root must not be baked into the vertices.  Nodes below the root compose
        normally.  Without it the root is included (model-space inspection and
        the character/asset tools use this).
        """
        scene = Scene()
        visited = set()

        def walk(index: int, parent, path: str = "", is_root: bool = False):
            if index < 0 or index >= len(self.blocks) or index in visited:
                return
            visited.add(index)
            block = self.blocks[index]
            r = block.reader(self.data)

            if block.type in NODE_TYPES:
                name, _ = self._net(r)
                translation, rotation, scale, props, _coll = self._av(r)
                local_only = local_transform(translation, rotation, scale)
                if is_root and scene.root_name is None:
                    scene.root_name = name
                    scene.root_transform = local_only
                if is_root and strip_root:
                    local = identity()
                    scene.root_stripped = True
                else:
                    local = mat_mul(parent, local_only)
                node_path = f"{path}/{name}" if path else name
                num_children = r.u32()
                children = [r.i32() for _ in range(num_children)]
                num_effects = r.u32()
                for _ in range(num_effects):
                    r.i32()
                for child in children:
                    walk(child, local, node_path)
                return

            if block.type in ("NiTriShape", "NiTriStrips"):
                (name, local, props, data_index,
                 skin_index) = self._geometry_header(r)
                if not (0 <= data_index < len(self.blocks)):
                    return
                data_block = self.blocks[data_index]
                if data_block.type not in ("NiTriShapeData", "NiTriStripsData"):
                    return
                geo = self._geometry_data(data_block)
                vertices, normals, indices = (geo.vertices, geo.normals,
                                              geo.indices)
                if not vertices or not indices:
                    return
                uvs = geo.uv_sets[0] if geo.uv_sets else []
                mesh = Mesh()
                mesh.name = name or block.type
                mesh.node_path = f"{path}/{mesh.name}" if path else mesh.name
                mesh.transform = mat_mul(parent, local)
                mesh.texture, mesh.normal_texture = \
                    self._textures_for_shape(props)
                mesh.texture_slots = self._texture_slots_for_shape(props)
                (mesh.material_alpha, mesh.material_color,
                 mesh.material_emissive, mesh.alpha_blend,
                 mesh.alpha_test, mesh.alpha_threshold, mesh.alpha_func,
                 mesh.blend_src, mesh.blend_dst,
                 mesh.two_sided, mesh.unlit) = self._material(props)
                mesh.data_index = data_index
                mesh.data_type = data_block.type
                mesh.bs_flags = geo.bs_flags
                mesh.uv_sets = len(geo.uv_sets)
                mesh.has_vertex_colors = bool(geo.colors)
                for i, v in enumerate(vertices):
                    mesh.local_vertices.append(v)
                    mesh.vertices.append(transform_point(mesh.transform, v))
                    n = normals[i] if i < len(normals) else (0.0, 0.0, 1.0)
                    mesh.local_normals.append(normalize(n))
                    mesh.normals.append(normalize(transform_normal(mesh.transform, n)))
                    mesh.uvs.append(uvs[i] if i < len(uvs) else (0.0, 0.0))
                mesh.colors = list(geo.colors)
                if geo.tangents:
                    mesh.tangents = [normalize(transform_normal(mesh.transform, t))
                                     for t in geo.tangents]
                    mesh.bitangents = [normalize(transform_normal(mesh.transform, b))
                                       for b in geo.bitangents]
                mesh.indices = indices
                if skin_index >= 0:
                    self._attach_skin(mesh, skin_index, scene)
                scene.meshes.append(mesh)
                if mesh.texture and mesh.texture not in scene.textures:
                    scene.textures.append(mesh.texture)
                if (mesh.normal_texture
                        and mesh.normal_texture not in scene.normal_textures):
                    scene.normal_textures.append(mesh.normal_texture)
                for path in mesh.texture_slots:
                    if path not in scene.shader_textures:
                        scene.shader_textures.append(path)
                return

            # Unknown node type: do not guess its children.
            return

        if self.blocks:
            walk(0, identity(), is_root=True)
        scene.unsupported_properties = dict(self.unsupported_properties)
        return scene


def main(argv: list[str] | None = None) -> int:
    import argparse
    ap = argparse.ArgumentParser(description="Inspect a Fallout NV NIF.")
    ap.add_argument("nif")
    args = ap.parse_args(argv)
    nif = NifFile.from_path(args.nif)
    print(f"blocks: {len(nif.blocks)}, strings: {len(nif.strings)}, bsver: {nif.bs_version}")
    for i, b in enumerate(nif.blocks):
        print(f"  {i:3} {b.type:32} {b.size:6} @0x{b.offset:x}")
    scene = nif.scene()
    print(f"meshes: {len(scene.meshes)}")
    for m in scene.meshes:
        print(f"  {m.name!r}: {len(m.vertices)} vertices, {len(m.indices)//3} triangles, "
              f"uv={len(m.uvs)}, texture={m.texture!r}, normal={m.normal_texture!r}, "
              f"blend={m.alpha_blend}, test={m.alpha_test}@{m.alpha_threshold}, "
              f"unlit={m.unlit}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
