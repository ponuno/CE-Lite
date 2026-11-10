"""Internal normalized model shared by every niflod stage.

The model deliberately keeps game data the simplifier must not lose:
per-vertex UVs/normals/colours/tangents, the source material, the node path
and the index of the ``NiTriShapeData``/``NiTriStripsData`` block in the NIF.
Geometry is stored in the node's local space so an optimized mesh can be
written back into the original NIF without touching transforms.
"""

from __future__ import annotations

import hashlib
import json
import os
from dataclasses import dataclass, field

import numpy as np


def _tuple(value):
    if value is None:
        return None
    return tuple(float(v) for v in value)


def _mat4(value) -> np.ndarray:
    if value is None:
        return np.eye(4, dtype=np.float64)
    return np.asarray(value, dtype=np.float64).reshape(4, 4)


@dataclass
class Material:
    index: int
    key: str
    texture: str | None = None
    normal_texture: str | None = None
    alpha: float = 1.0
    color: tuple[float, float, float] = (1.0, 1.0, 1.0)
    emissive: tuple[float, float, float] = (0.0, 0.0, 0.0)
    alpha_blend: bool = False
    alpha_test: bool = False
    alpha_threshold: int = 128
    alpha_func: int = 4
    blend_src: int = 6
    blend_dst: int = 7
    two_sided: bool = False
    unlit: bool = False

    @classmethod
    def from_nif_mesh(cls, index: int, mesh) -> "Material":
        key = "|".join(str(v) for v in (
            (mesh.texture or "").replace("\\", "/").lower(),
            (mesh.normal_texture or "").replace("\\", "/").lower(),
            round(float(mesh.material_alpha), 6),
            tuple(round(float(c), 6) for c in mesh.material_color),
            bool(mesh.alpha_blend), bool(mesh.alpha_test),
            int(mesh.alpha_threshold), int(mesh.alpha_func),
            int(mesh.blend_src), int(mesh.blend_dst),
            bool(mesh.two_sided), bool(mesh.unlit),
        ))
        return cls(
            index=index, key=key, texture=mesh.texture,
            normal_texture=mesh.normal_texture,
            alpha=float(mesh.material_alpha),
            color=_tuple(mesh.material_color),
            emissive=_tuple(mesh.material_emissive),
            alpha_blend=bool(mesh.alpha_blend),
            alpha_test=bool(mesh.alpha_test),
            alpha_threshold=int(mesh.alpha_threshold),
            alpha_func=int(mesh.alpha_func),
            blend_src=int(mesh.blend_src),
            blend_dst=int(mesh.blend_dst),
            two_sided=bool(mesh.two_sided),
            unlit=bool(mesh.unlit),
        )

    def to_dict(self) -> dict:
        return {
            "index": self.index,
            "key": self.key,
            "texture": self.texture,
            "normal_texture": self.normal_texture,
            "alpha": self.alpha,
            "color": list(self.color),
            "emissive": list(self.emissive),
            "alpha_blend": self.alpha_blend,
            "alpha_test": self.alpha_test,
            "alpha_threshold": self.alpha_threshold,
            "alpha_func": self.alpha_func,
            "blend_src": self.blend_src,
            "blend_dst": self.blend_dst,
            "two_sided": self.two_sided,
            "unlit": self.unlit,
        }


@dataclass
class MeshData:
    name: str
    positions: np.ndarray
    triangles: np.ndarray
    material: int = 0
    normals: np.ndarray | None = None
    uvs: np.ndarray | None = None
    colors: np.ndarray | None = None
    tangents: np.ndarray | None = None
    bitangents: np.ndarray | None = None
    transform: np.ndarray = field(default_factory=lambda: np.eye(4))
    node_path: str = ""
    data_index: int = -1
    data_type: str = "NiTriShapeData"
    bs_flags: int = 0
    uv_sets: int = 0

    def __post_init__(self):
        self.positions = np.asarray(self.positions, dtype=np.float64)
        self.triangles = np.asarray(self.triangles, dtype=np.int32).reshape(-1, 3)
        self.normals = (None if self.normals is None
                        else np.asarray(self.normals, dtype=np.float64))
        self.uvs = (None if self.uvs is None
                    else np.asarray(self.uvs, dtype=np.float64))
        self.colors = (None if self.colors is None
                       else np.asarray(self.colors, dtype=np.float64))
        self.tangents = (None if self.tangents is None
                         else np.asarray(self.tangents, dtype=np.float64))
        self.bitangents = (None if self.bitangents is None
                           else np.asarray(self.bitangents, dtype=np.float64))
        self.transform = _mat4(self.transform)

    # -- basic info -----------------------------------------------------
    @property
    def vertex_count(self) -> int:
        return int(self.positions.shape[0])

    @property
    def triangle_count(self) -> int:
        return int(self.triangles.shape[0])

    def bounds(self):
        if self.positions.size == 0:
            return np.zeros(3), np.zeros(3)
        return self.positions.min(axis=0), self.positions.max(axis=0)

    def world_bounds(self):
        lo, hi = self.bounds()
        if self.positions.size == 0:
            return lo, hi
        corners = np.array([[x, y, z, 1.0] for x in (lo[0], hi[0])
                            for y in (lo[1], hi[1]) for z in (lo[2], hi[2])])
        world = (self.transform @ corners.T).T[:, :3]
        return world.min(axis=0), world.max(axis=0)

    def clone(self) -> "MeshData":
        return MeshData(
            name=self.name,
            positions=self.positions.copy(),
            triangles=self.triangles.copy(),
            material=self.material,
            normals=None if self.normals is None else self.normals.copy(),
            uvs=None if self.uvs is None else self.uvs.copy(),
            colors=None if self.colors is None else self.colors.copy(),
            tangents=None if self.tangents is None else self.tangents.copy(),
            bitangents=None if self.bitangents is None else self.bitangents.copy(),
            transform=self.transform.copy(),
            node_path=self.node_path,
            data_index=self.data_index,
            data_type=self.data_type,
            bs_flags=self.bs_flags,
            uv_sets=self.uv_sets,
        )

    def to_dict(self, arrays: bool = False) -> dict:
        data = {
            "name": self.name,
            "node_path": self.node_path,
            "material": self.material,
            "vertices": self.vertex_count,
            "triangles": self.triangle_count,
            "data_index": self.data_index,
            "data_type": self.data_type,
            "bs_flags": self.bs_flags,
            "uv_sets": self.uv_sets,
            "bounds_min": [float(v) for v in self.bounds()[0]],
            "bounds_max": [float(v) for v in self.bounds()[1]],
        }
        if arrays:
            data.update({
                "positions": self.positions.tolist(),
                "indices": self.triangles.reshape(-1).tolist(),
                "normals": (None if self.normals is None
                            else self.normals.tolist()),
                "uvs": None if self.uvs is None else self.uvs.tolist(),
                "colors": None if self.colors is None else self.colors.tolist(),
                "tangents": (None if self.tangents is None
                             else self.tangents.tolist()),
                "transform": self.transform.tolist(),
            })
        return data

    def degenerate_triangles(self) -> int:
        if self.triangles.size == 0:
            return 0
        t = self.triangles
        repeated = ((t[:, 0] == t[:, 1]) | (t[:, 1] == t[:, 2])
                    | (t[:, 0] == t[:, 2]))
        return int(repeated.sum())


@dataclass
class Model:
    source_path: str
    source_sha256: str = ""
    game: str = ""
    meshes: list[MeshData] = field(default_factory=list)
    materials: list[Material] = field(default_factory=list)
    metadata: dict = field(default_factory=dict)

    @property
    def triangle_count(self) -> int:
        return sum(m.triangle_count for m in self.meshes)

    @property
    def vertex_count(self) -> int:
        return sum(m.vertex_count for m in self.meshes)

    @property
    def material_count(self) -> int:
        return len(self.materials)

    def bounds(self):
        if not self.meshes:
            return np.zeros(3), np.zeros(3)
        los, his = zip(*(m.world_bounds() for m in self.meshes))
        return np.min(los, axis=0), np.max(his, axis=0)

    def clone(self) -> "Model":
        return Model(
            source_path=self.source_path,
            source_sha256=self.source_sha256,
            game=self.game,
            meshes=[m.clone() for m in self.meshes],
            materials=list(self.materials),
            metadata=json.loads(json.dumps(self.metadata)),
        )

    def hash_normalized(self) -> str:
        """Stable hash of geometry/attributes, independent of file order."""
        h = hashlib.sha256()
        for mesh in self.meshes:
            h.update(mesh.name.encode("utf-8", "replace"))
            h.update(b"\0")
            h.update(np.round(mesh.positions, 6).astype("<f8").tobytes())
            h.update(np.round(mesh.triangles, 0).astype("<i4").tobytes())
            if mesh.uvs is not None:
                h.update(np.round(mesh.uvs, 6).astype("<f8").tobytes())
            if mesh.normals is not None:
                h.update(np.round(mesh.normals, 6).astype("<f8").tobytes())
            if mesh.colors is not None:
                h.update(np.round(mesh.colors, 5).astype("<f8").tobytes())
            h.update(str(mesh.material).encode())
        return h.hexdigest()

    def to_dict(self, arrays: bool = False) -> dict:
        return {
            "source": os.path.basename(self.source_path),
            "source_sha256": self.source_sha256,
            "game": self.game,
            "vertices": self.vertex_count,
            "triangles": self.triangle_count,
            "materials": [m.to_dict() for m in self.materials],
            "meshes": [m.to_dict(arrays=arrays) for m in self.meshes],
            "metadata": self.metadata,
            "normalized_mesh_hash": self.hash_normalized(),
        }

    def save_npz(self, path: str) -> None:
        """Cache the normalized geometry (one array set per mesh)."""
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        arrays = {
            "meta": np.array(json.dumps({
                "source_path": self.source_path,
                "source_sha256": self.source_sha256,
                "game": self.game,
                "metadata": self.metadata,
                "materials": [m.to_dict() for m in self.materials],
                "meshes": [{
                    k: v for k, v in m.to_dict().items()
                    if k not in ("bounds_min", "bounds_max")
                } for m in self.meshes],
            })),
        }
        for i, mesh in enumerate(self.meshes):
            arrays[f"m{i}_positions"] = mesh.positions
            arrays[f"m{i}_triangles"] = mesh.triangles
            arrays[f"m{i}_transform"] = mesh.transform
            for name in ("normals", "uvs", "colors", "tangents", "bitangents"):
                value = getattr(mesh, name)
                if value is not None:
                    arrays[f"m{i}_{name}"] = value
        np.savez_compressed(path, **arrays)

    @classmethod
    def load_npz(cls, path: str) -> "Model":
        data = np.load(path, allow_pickle=False)
        meta = json.loads(str(data["meta"]))
        model = cls(source_path=meta["source_path"],
                    source_sha256=meta.get("source_sha256", ""),
                    game=meta.get("game", ""),
                    materials=[Material(**m) for m in meta["materials"]],
                    metadata=meta.get("metadata", {}))
        for i, info in enumerate(meta["meshes"]):
            mesh = MeshData(
                name=info["name"],
                positions=data[f"m{i}_positions"],
                triangles=data[f"m{i}_triangles"],
                material=info.get("material", 0),
                normals=data.get(f"m{i}_normals") if f"m{i}_normals" in data else None,
                uvs=data.get(f"m{i}_uvs") if f"m{i}_uvs" in data else None,
                colors=data.get(f"m{i}_colors") if f"m{i}_colors" in data else None,
                tangents=data.get(f"m{i}_tangents") if f"m{i}_tangents" in data else None,
                bitangents=(data.get(f"m{i}_bitangents")
                            if f"m{i}_bitangents" in data else None),
                transform=data[f"m{i}_transform"],
                node_path=info.get("node_path", ""),
                data_index=info.get("data_index", -1),
                data_type=info.get("data_type", "NiTriShapeData"),
                bs_flags=info.get("bs_flags", 0),
                uv_sets=info.get("uv_sets", 0),
            )
            model.meshes.append(mesh)
        return model


def sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()
