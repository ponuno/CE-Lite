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

import struct
import sys

NIF_VERSION = 0x14020007          # 20.2.0.7
SUPPORTED_BSVER = {34}            # Fallout 3 / New Vegas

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
        self.texture: str | None = None
        self.normal_texture: str | None = None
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


class Scene:
    def __init__(self):
        self.meshes: list[Mesh] = []
        self.textures: list[str] = []
        self.normal_textures: list[str] = []
        self.unsupported_properties: dict[str, int] = {}



# ---- 4x4 row-major matrices -------------------------------------------------

def identity():
    return [[1.0, 0.0, 0.0, 0.0],
            [0.0, 1.0, 0.0, 0.0],
            [0.0, 0.0, 1.0, 0.0],
            [0.0, 0.0, 0.0, 1.0]]


def mat_mul(a, b):
    return [[sum(a[i][k] * b[k][j] for k in range(4)) for j in range(4)]
            for i in range(4)]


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
        r.i32()                      # skin instance
        num_materials = r.u32()
        for _ in range(num_materials):
            r.u32()                  # material name (NiFixedString)
            r.i32()                  # material extra data
        r.i32()                      # active material
        r.u8()                       # material needs update
        return name, local_transform(translation, rotation, scale), props, data_index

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
        if bs_flags & 0x1000:        # tangents + bitangents
            for _ in range(2 * num_vertices):
                r.vec3()
        r.vec3()                     # bounding sphere center
        r.f32()                      # radius
        has_colors = r.u8() != 0
        if has_colors:
            for _ in range(num_vertices):
                r.f32(); r.f32(); r.f32(); r.f32()
        uv_sets = bs_flags & 1
        uvs = []
        for _ in range(uv_sets):
            uvs.append([(r.f32(), r.f32()) for _ in range(num_vertices)])
        r.u16()                      # consistency flags
        r.i32()                      # additional data
        num_triangles = r.u16()

        if block.type == "NiTriShapeData":
            num_points = r.u32()
            has_triangles = r.u8() != 0
            if has_triangles:
                indices = []
                for _ in range(num_points // 3):
                    indices.extend((r.u16(), r.u16(), r.u16()))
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
                        indices.extend((strip[i - 1], strip[i - 2], strip[i]))
                    else:
                        indices.extend((strip[i - 2], strip[i - 1], strip[i]))
        else:
            raise NifError(f"unsupported geometry data {block.type}")

        return vertices, normals, uvs[0] if uvs else [], indices, num_triangles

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
                r = block.reader(self.data)
                self._net(r)
                spec = r.vec3()
                emissive = tuple(min(1.0, max(0.0, c)) for c in r.vec3())
                r.f32()              # glossiness
                alpha = r.f32()
                color = (tuple(min(1.0, max(0.0, c)) for c in spec)
                         if any(spec) else (1.0, 1.0, 1.0))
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


    # ---- scene walk ----

    def scene(self) -> Scene:
        scene = Scene()
        visited = set()

        def walk(index: int, parent):
            if index < 0 or index >= len(self.blocks) or index in visited:
                return
            visited.add(index)
            block = self.blocks[index]
            r = block.reader(self.data)

            if block.type in NODE_TYPES:
                name, _ = self._net(r)
                translation, rotation, scale, props, _coll = self._av(r)
                local = mat_mul(parent, local_transform(translation, rotation, scale))
                num_children = r.u32()
                children = [r.i32() for _ in range(num_children)]
                num_effects = r.u32()
                for _ in range(num_effects):
                    r.i32()
                for child in children:
                    walk(child, local)
                return

            if block.type in ("NiTriShape", "NiTriStrips"):
                name, local, props, data_index = self._geometry_header(r)
                if not (0 <= data_index < len(self.blocks)):
                    return
                data_block = self.blocks[data_index]
                if data_block.type not in ("NiTriShapeData", "NiTriStripsData"):
                    return
                vertices, normals, uvs, indices, _ = self._geometry_data(data_block)
                if not vertices or not indices:
                    return
                mesh = Mesh()
                mesh.name = name or block.type
                mesh.transform = mat_mul(parent, local)
                mesh.texture, mesh.normal_texture = \
                    self._textures_for_shape(props)
                (mesh.material_alpha, mesh.material_color,
                 mesh.material_emissive, mesh.alpha_blend,
                 mesh.alpha_test, mesh.alpha_threshold, mesh.alpha_func,
                 mesh.blend_src, mesh.blend_dst,
                 mesh.two_sided, mesh.unlit) = self._material(props)
                for i, v in enumerate(vertices):
                    mesh.vertices.append(transform_point(mesh.transform, v))
                    n = normals[i] if i < len(normals) else (0.0, 0.0, 1.0)
                    mesh.normals.append(normalize(transform_normal(mesh.transform, n)))
                    mesh.uvs.append(uvs[i] if i < len(uvs) else (0.0, 0.0))
                mesh.indices = indices
                scene.meshes.append(mesh)
                if mesh.texture and mesh.texture not in scene.textures:
                    scene.textures.append(mesh.texture)
                if (mesh.normal_texture
                        and mesh.normal_texture not in scene.normal_textures):
                    scene.normal_textures.append(mesh.normal_texture)
                return

            # Unknown node type: do not guess its children.
            return

        if self.blocks:
            walk(0, identity())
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
