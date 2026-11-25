#!/usr/bin/env python3
"""Minimal TES4/ESM reader for Fallout: New Vegas cell extraction.

The reader implements only what ``cell_probe.py`` and ``convert_cell.py``
need:

* TES4 record and GRUP headers, nested groups, compressed records (zlib) and
  the ``XXXX`` subrecord;
* CELL records with EDID/DATA;
* REFR/ACHR placement data (NAME, DATA, XSCL);
* MODL paths of object base forms (STAT, MISC, CONT, FURN, DOOR, ACTI, ...).

Unknown record types and unknown groups are skipped by their declared size, so
a newer/edited ESM cannot desynchronise the parser.  Localised string fields do
not need special treatment here: only EDID/MODL are read, and both are always
plain NUL-terminated strings.

Usage::

    from esm import EsmFile
    esm = EsmFile("Data/FalloutNV.esm")
    cell = esm.cell_by_edid("RanchHouseInterior03")
    for ref in esm.refs(cell):
        print(ref.base_id, esm.model_path(esm.form(ref.base_id)))
"""

from __future__ import annotations

import mmap
import os
import struct
import zlib

RECORD_HEADER = struct.Struct("<4sIIIIHH")    # sig, size, flags, formid, vc, fv, unk
GROUP_HEADER = struct.Struct("<4sIIiHHHH")   # sig, size, label, type, stamp, unk, ver, unk2
SUB_HEADER = struct.Struct("<4sH")

FLAG_COMPRESSED = 0x00040000

GROUP_TOP = 0
GROUP_WORLD_CHILDREN = 1
GROUP_INTERIOR_BLOCK = 2
GROUP_INTERIOR_SUBBLOCK = 3
GROUP_EXTERIOR_BLOCK = 4
GROUP_EXTERIOR_SUBBLOCK = 5
GROUP_CELL_CHILDREN = 6
GROUP_TOPIC_CHILDREN = 7
GROUP_CELL_PERSISTENT = 8
GROUP_CELL_TEMPORARY = 9
GROUP_CELL_VISIBLE = 10

CELL_GROUP_TYPES = {GROUP_CELL_CHILDREN, GROUP_CELL_PERSISTENT,
                    GROUP_CELL_TEMPORARY, GROUP_CELL_VISIBLE}

# Placed-actor references.  Fallout: New Vegas writes ACHR for actors that the
# engine created from a template and ACRE for the ones placed directly in the
# cell; exterior cells use ACRE almost exclusively (Goodsprings has three ACRE
# and no ACHR).  Both carry the same NAME/DATA/XSCL subrecords, so the reader
# treats them identically.
ACTOR_REF_TYPES = (b"ACHR", b"ACRE")

# Record types that can be the base object of a REFR and may carry a MODL.
# Actors are indexed too so the converter can report "actor, skipped" rather
# than "unknown form".
MODEL_RECORD_TYPES = {
    b"STAT", b"MISC", b"CONT", b"FURN", b"DOOR", b"ACTI", b"ALCH", b"AMMO",
    b"ARMO", b"BOOK", b"INGR", b"KEYM", b"LIGH", b"NOTE", b"PROB", b"WEAP",
    b"TREE", b"FLOR", b"GRAS", b"IDLM", b"MSTT", b"PWAT", b"SCOL", b"ADDN",
    b"CLUT", b"TXST", b"IMAD", b"LSCR", b"BPTD", b"COBJ", b"COMP", b"CCRD",
    b"CMNY", b"CHIP", b"MICN", b"MSET", b"EXPL", b"EFSH", b"REGN", b"WATR",
    b"NAVI", b"TERM", b"TACT", b"CREA", b"NPC_", b"LVLI", b"LVLN", b"LVLC",
    # NPC_ appearance parts.  A hair, eye or head-part record is the only place
    # the NIF path lives, so they have to be indexed like any other model.
    b"HAIR", b"EYES", b"HDPT",
}
# Leveled lists.  A container's CNTO usually points at one of these, not at a
# concrete item, so the converter has to expand them to know what a crate
# actually holds.  LVLN does the same for people and LVLC for creatures: a
# placed ACHR often points at a spawner CREA whose TPLT is a leveled list.
LEVELED_RECORD_TYPES = {b"LVLI", b"LVLN", b"LVLC"}
ACTOR_RECORD_TYPES = {b"CREA", b"NPC_"}
# Records the player can pick up or that hold other records.  Their DATA
# subrecord carries value/weight, and CONT/NPC_/CREA carry CNTO contents.
ITEM_RECORD_TYPES = {
    "WEAP", "ARMO", "AMMO", "ALCH", "MISC", "BOOK", "KEYM", "INGR", "NOTE",
    "CLUT", "SLGM", "CHIP", "CMNY", "CCRD", "IMOD", "MSET", "MSTT",
}
WORLD_RECORD_TYPES = {b"WRLD"}
LAND_RECORD_TYPES = {b"LAND"}
LAND_TEXTURE_TYPES = {b"LTEX"}
TEXTURE_SET_TYPES = {b"TXST"}
LAND_GRID = 33
LAND_DELTA_SCALE = 8.0
WATER_NONE = 3.0e38         # XCLW: +FLT_MAX means "no water in this cell"

CELL_FLAG_INTERIOR = 0x0001
CELL_SIZE = 4096.0          # Fallout 3/NV exterior cell size in game units


class EsmError(Exception):
    pass


def _localized_string(payload: bytes) -> str | None:
    """Decode a FULL subrecord.

    A non-localized master stores the text inline; a localized one stores a
    4-byte string-table index.  The two are told apart by whether the payload
    is printable ASCII ending in NUL, so a localized ESM simply yields None
    instead of a garbage name.
    """
    if len(payload) < 2 or payload[-1] != 0:
        return None
    body = payload[:-1]
    if not body:
        return None
    if any(byte < 0x20 or byte > 0x7E for byte in body):
        return None
    return body.decode("ascii")


def _cstring(data: bytes) -> str:
    return data.split(b"\0", 1)[0].decode("cp1252", "replace")


def _u32(data: bytes, off: int) -> int:
    return struct.unpack_from("<I", data, off)[0]


def parse_subrecords(data: bytes) -> list[tuple[bytes, bytes]]:
    """Split a record body into (type, payload) pairs.

    ``XXXX`` is a size-extension marker for the following subrecord.  None of
    the fields read by this module can exceed 65535 bytes, but skipping the
    marker keeps the loop in sync for edited files.
    """
    out: list[tuple[bytes, bytes]] = []
    p = 0
    n = len(data)
    while p + SUB_HEADER.size <= n:
        stype, size = SUB_HEADER.unpack_from(data, p)
        p += SUB_HEADER.size
        if stype == b"XXXX":
            if p + 4 > n:
                break
            real = struct.unpack_from("<I", data, p)[0]
            p += 4
            if p + SUB_HEADER.size > n:
                break
            # The following subrecord still carries its type and a 16-bit
            # size (normally zero); the real length lives in XXXX.
            stype, _size = SUB_HEADER.unpack_from(data, p)
            p += SUB_HEADER.size
            end = p + real
            if end > n:
                out.append((stype, data[p:n]))
                break
            out.append((stype, data[p:end]))
            p = end
            continue
        end = p + size
        if end > n:
            # Truncated/garbage tail: keep what is there instead of failing.
            out.append((stype, data[p:n]))
            break
        out.append((stype, data[p:end]))
        p = end
    return out


# ``DATA`` layout per item signature: ``(value_offset, weight_offset)``.
# The offsets are not uniform -- a weapon puts its health between value and
# weight, a book puts two flag bytes first, and ammo/alchemy records carry no
# value or weight at all.  Reading ``<if`` at offset 0 for every signature
# produced denormal weights (7e-44) and float bit patterns as cap values.
ITEM_DATA_LAYOUT = {
    "MISC": (0, 4),
    "INGR": (0, 4),
    "KEYM": (0, 4),
    "SLGM": (0, 4),
    "CMNY": (0, 4),
    "CCRD": (0, 4),
    "CHIP": (0, 4),
    "WEAP": (0, 8),
    "ARMO": (0, 8),
    "CLOT": (0, 8),
    "CLUT": (0, 8),
    "BOOK": (2, 6),
}


def _read_data_subrecord(info: "FormInfo", payload: bytes) -> None:
    """Decode the ``DATA`` subrecord for the record types that carry one.

    ``LIGH`` DATA is 16 bytes of time/radius/colour/flags followed by the
    falloff and FOV floats.  Item records use the per-signature offsets in
    :data:`ITEM_DATA_LAYOUT`; signatures absent from that table (``AMMO``,
    ``ALCH``, ``NOTE``) have no value or weight in ``DATA`` and keep the
    defaults.  Anything shorter than the layout needs is ignored rather than
    guessed at.
    """
    sig = info.signature
    if sig == "LIGH" and len(payload) >= 16:
        _time, radius, color, flags = struct.unpack_from("<IiIi", payload, 0)
        info.light = {
            "radius": int(radius),
            "color": int(color) & 0xFFFFFFFF,
            "flags": int(flags) & 0xFFFFFFFF,
            "time": int(_time),
        }
        return
    layout = ITEM_DATA_LAYOUT.get(sig)
    if layout is None:
        return
    value_at, weight_at = layout
    if len(payload) < weight_at + 4:
        return
    info.value = int(struct.unpack_from("<i", payload, value_at)[0])
    info.weight = float(struct.unpack_from("<f", payload, weight_at)[0])


class FormInfo:
    __slots__ = ("signature", "form_id", "model", "world_model", "edid",
                 "full", "bounds", "icon", "items", "light", "value",
                 "weight", "health", "flags", "entries", "chance_none",
                 "template_id", "nifz", "biped", "hair_id", "hair_length",
                 "eyes_id", "hair_color_id", "head_parts", "female", "parts")

    def __init__(self, signature: bytes, form_id: int):
        self.signature = signature.decode("ascii", "replace")
        self.form_id = form_id
        # MODL for most records.  For ARMO this is the worn (biped) model and
        # for WEAP the in-hand model; ``world_model`` is MOD2 / MOD4, the
        # ground object the game shows for a loose item.
        self.model: str | None = None
        self.world_model: str | None = None
        # SCOL parts: (base FormID, x, y, z, rx, ry, rz, scale).
        self.parts: list[tuple[int, float, float, float,
                               float, float, float, float]] = []
        self.edid: str | None = None
        # FULL: the in-game display name ("Varmint Rifle"), as opposed to the
        # editor ID ("WeapNVVarmintRifle").  None in a localized ESM, where the
        # subrecord holds a string-table index instead of the text.
        self.full: str | None = None
        # OBND: (x1, y1, z1, x2, y2, z2) local object bounds.
        self.bounds: tuple[int, int, int, int, int, int] | None = None
        self.icon: str | None = None
        # CNTO: [(base_form_id, count), ...] for CONT and NPC_/CREA records.
        self.items: list[tuple[int, int]] = []
        # LIGH DATA: {"radius", "color", "flags", "time"} or None.
        self.light: dict | None = None
        # DATA of an item record: value in caps, weight in pounds.
        self.value: int = 0
        self.weight: float = 0.0
        # NPC_/CREA ACBS health, and the record flags word.
        self.health: float = 0.0
        self.flags: int = 0
        # LVLI: [(level, form_id, count), ...] and the LVLD "chance none".
        self.entries: list[tuple[int, int, int]] = []
        self.chance_none: int = 0
        # TPLT: the template record an NPC_/CREA inherits from.  For a leveled
        # actor this points at an LVLN, which is how a placed "Powder Ganger"
        # ends up with no FULL of its own.
        self.template_id: int = 0
        # NIFZ: the body meshes of a CREA, relative to the MODL's directory.
        # A creature's MODL is only the skeleton; the visible body is here.
        self.nifz: list[str] = []
        # BMDT of an ARMO/CLOT: the biped slot mask.  Bit 2 is "upper body",
        # bits 0/1/9/22-25 are headgear.  An actor's inventory lists the hat
        # before the outfit, so this is what tells them apart.
        self.biped: int = 0
        # NPC_ appearance.  The record does not carry the meshes: HNAM points at
        # a HAIR record, ENAM at an EYES record and each PNAM at an HDPT head
        # part, and those are what name the NIF.  LNAM is the hair length as a
        # float and HCLR the hair colour, which the runtime does not use yet.
        self.hair_id: int = 0
        self.hair_length: float = 0.0
        self.eyes_id: int = 0
        self.hair_color_id: int = 0
        self.head_parts: list[int] = []
        # ACBS bit 0.  The female body uses its own hand and eye meshes.
        self.female: bool = False

    @property
    def is_actor(self) -> bool:
        return self.signature.encode("ascii") in ACTOR_RECORD_TYPES

    @property
    def render_model(self) -> str | None:
        """Model a placed reference draws.

        Loose ARMO/WEAP items show their world (ground) model: MOD2 for ARMO,
        MOD4 for WEAP.  Everything else uses MODL.  A missing/blank world model
        falls back to MODL, as the game does.
        """
        return self.world_model or self.model

    def __repr__(self) -> str:
        return (f"FormInfo({self.signature} 0x{self.form_id:08X}, "
                f"model={self.model!r})")


class TeleportInfo:
    """REFR.XTEL: the door destination (another REFR plus placement)."""

    __slots__ = ("dest_id", "x", "y", "z", "rx", "ry", "rz", "flags")

    def __init__(self, dest_id: int, x: float, y: float, z: float,
                 rx: float, ry: float, rz: float, flags: int):
        self.dest_id = dest_id
        self.x = x
        self.y = y
        self.z = z
        self.rx = rx
        self.ry = ry
        self.rz = rz
        self.flags = flags

    def __repr__(self) -> str:
        return (f"TeleportInfo(-> 0x{self.dest_id:08X} at "
                f"{self.x:.1f},{self.y:.1f},{self.z:.1f})")


class PrimitiveInfo:
    """REFR.XPRM: editor primitive bounds, colour and type.

    Layout (32 bytes): half extents x/y/z, RGBA, type u32 (1 box, 2 sphere,
    3 portal box).  A reference with XPRM never draws its base model in game.
    """

    __slots__ = ("x", "y", "z", "r", "g", "b", "a", "kind")

    def __init__(self, payload: bytes):
        self.x, self.y, self.z, self.r, self.g, self.b, self.a = \
            struct.unpack_from("<7f", payload, 0)
        self.kind = struct.unpack_from("<I", payload, 28)[0]

    def __repr__(self) -> str:
        return (f"PrimitiveInfo(type={self.kind}, half=({self.x:.1f},"
                f"{self.y:.1f},{self.z:.1f}))")


class RefInfo:
    __slots__ = ("signature", "form_id", "base_id", "cell_id", "flags", "data",
                 "scale", "x", "y", "z", "rx", "ry", "rz", "teleport",
                 "enable_parent", "enable_parent_flags", "deleted", "primitive",
                 "collision_layer")

    def __init__(self, signature: bytes, form_id: int, base_id: int,
                 cell_id: int, flags: int, data: bytes, scale: float):
        self.signature = signature.decode("ascii", "replace")
        self.form_id = form_id
        self.base_id = base_id
        self.cell_id = cell_id
        self.flags = flags
        self.data = data
        self.scale = scale
        self.x = self.y = self.z = 0.0
        self.rx = self.ry = self.rz = 0.0
        self.teleport: TeleportInfo | None = None
        # XESP: the reference's enable parent and its "opposite state" bit.
        # Without this a reference that the game starts disabled was rendered
        # (and collided) unconditionally.
        self.enable_parent: int | None = None
        self.enable_parent_flags = 0
        # Header flags: 0x20 deleted.  It is not a visible object at any time.
        self.deleted = bool(flags & 0x20)
        # REFR.XPRM editor primitive (trigger, room/portal, CollisionMarker).
        self.primitive: PrimitiveInfo | None = None
        # REFR.XTRI collision layer, when stored.
        self.collision_layer: int | None = None
        if len(data) >= 24:
            self.x, self.y, self.z, self.rx, self.ry, self.rz = struct.unpack_from(
                "<6f", data, 0)

    def __repr__(self) -> str:
        return (f"RefInfo({self.signature} 0x{self.form_id:08X} -> "
                f"0x{self.base_id:08X} cell 0x{self.cell_id:08X})")


class CellInfo:
    __slots__ = ("form_id", "edid", "flags", "data", "refs", "actors",
                 "achr_count", "grid_x", "grid_y", "xclc_flags", "world_id",
                 "water_height", "water_type")

    def __init__(self, form_id: int):
        self.form_id = form_id
        self.edid = ""
        self.flags = 0
        self.data = b""
        self.refs: list[RefInfo] = []
        # ACHR placements.  They are kept apart from ``refs`` because the
        # geometry converter must not treat an actor as static geometry.
        self.actors: list[RefInfo] = []
        self.achr_count = 0
        self.grid_x: int | None = None
        self.grid_y: int | None = None
        self.xclc_flags = 0
        self.world_id: int | None = None
        self.water_height: float | None = None   # XCLW, None = no water
        self.water_type: int | None = None       # XCWT form ID

    @property
    def is_interior(self) -> bool:
        return bool(self.flags & CELL_FLAG_INTERIOR)

    @property
    def has_grid(self) -> bool:
        return self.grid_x is not None and self.grid_y is not None

    def center(self) -> tuple[float, float]:
        if not self.has_grid:
            return (0.0, 0.0)
        return ((self.grid_x + 0.5) * CELL_SIZE,
                (self.grid_y + 0.5) * CELL_SIZE)

    def bounds(self) -> tuple[float, float, float, float]:
        if not self.has_grid:
            return (0.0, 0.0, 0.0, 0.0)
        x0 = self.grid_x * CELL_SIZE
        y0 = self.grid_y * CELL_SIZE
        return (x0, y0, x0 + CELL_SIZE, y0 + CELL_SIZE)

    def __repr__(self) -> str:
        grid = (f", grid {self.grid_x},{self.grid_y}"
                if self.has_grid else "")
        return f"CellInfo({self.edid!r}, 0x{self.form_id:08X}{grid})"


class LandLayer:
    """One LAND texture layer (BTXT base or ATXT alpha layer).

    ``quadrant`` is Gamebryo's 2x2 cell quadrant (0 = bottom left, 1 = bottom
    right, 2 = top left, 3 = top right).  Base layers cover their whole
    quadrant; alpha layers additionally carry a 17x17 grid of opacities
    (``points``: ``(x, y, opacity)`` with x/y in 0..16 local to the quadrant).
    """

    __slots__ = ("quadrant", "texture_id", "texture", "layer", "points")

    def __init__(self, quadrant: int, texture_id: int, layer: int = -1,
                 points=None):
        self.quadrant = int(quadrant) & 3
        self.texture_id = texture_id
        self.texture: str | None = None
        self.layer = layer
        self.points = points


class LandInfo:
    __slots__ = ("cell_id", "flags", "heights", "normals", "colors",
                 "base_texture_id", "texture_set_id", "texture",
                 "base_layers", "alpha_layers")

    def __init__(self, cell_id: int):
        self.cell_id = cell_id
        self.flags = 0
        self.heights: list[float] = []
        self.normals: list[tuple[float, float, float]] | None = None
        self.colors: list[tuple[int, int, int]] | None = None
        # Layer order is the order in the record: base layers (BTXT) are
        # followed by alpha layers (ATXT + VTXT) for the same quadrant.
        self.base_layers: list[LandLayer] = []
        self.alpha_layers: list[LandLayer] = []
        self.base_texture_id: int | None = None   # LTEX form
        self.texture_set_id: int | None = None    # LTEX.TNAM -> TXST
        self.texture: str | None = None

    @property
    def has_heights(self) -> bool:
        return len(self.heights) == LAND_GRID * LAND_GRID

    def min_height(self) -> float:
        return min(self.heights) if self.heights else 0.0

    def max_height(self) -> float:
        return max(self.heights) if self.heights else 0.0

    def __repr__(self) -> str:
        return (f"LandInfo(cell 0x{self.cell_id:08X}, "
                f"heights={len(self.heights)}, texture={self.texture!r})")


class WaterInfo:
    """A WATR base form (water type).

    Only the fields needed by the offline converter are kept: the surface
    texture (``NNAM``) and the opacity byte (``ANAM``).  A cell selects a
    water type with ``XCWT``; cells without one use the default type
    (``NVCleanWater`` in vanilla FalloutNV.esm).
    """

    __slots__ = ("form_id", "edid", "texture", "opacity",
                 "shallow_color", "deep_color", "reflection_color")

    def __init__(self, form_id: int):
        self.form_id = form_id
        self.edid = ""
        self.texture: str | None = None       # NNAM: ripple normal/noise map
        self.opacity = 0
        self.shallow_color = (0, 0, 0)        # DNAM bytes 40..42
        self.deep_color = (0, 0, 0)           # DNAM bytes 44..46
        self.reflection_color = (0, 0, 0)     # DNAM bytes 48..50

    def __repr__(self) -> str:
        return (f"WaterInfo(0x{self.form_id:08X}, {self.edid!r}, "
                f"normal={self.texture!r}, opacity={self.opacity}, "
                f"shallow={self.shallow_color})")


def decode_vhgt(payload: bytes) -> list[float]:
    """Decode the 33x33 VHGT deltas into world-space heights.

    The byte deltas are relative to the previous vertex in the same row, but
    the first vertex of every row is relative to the **first** vertex of the
    previous row (not its last one).  Accumulating the bytes as one flat
    array warps every row and makes neighbouring cells disagree wildly.

    Every delta is in units of ``LAND_DELTA_SCALE`` (8): the same factor as
    the float offset.  Forgetting it (adding the raw bytes) compresses the
    relief eightfold and leaves each cell on its own vertical anchor, so
    shared edges of adjacent cells disagree by hundreds of units.  Verified
    against placed REFR Z coordinates (median error 0 instead of ~90..190)
    and against the shared edges of four neighbouring cells in WastelandNV
    (exactly 0 difference with the scale applied).
    """
    if len(payload) < 4 + LAND_GRID * LAND_GRID:
        raise EsmError("VHGT is shorter than 33x33 deltas")
    offset = struct.unpack_from("<f", payload, 0)[0]
    deltas = struct.unpack_from(f"<{LAND_GRID * LAND_GRID}b", payload, 4)
    heights = [0.0] * (LAND_GRID * LAND_GRID)
    previous_row_first = offset * LAND_DELTA_SCALE
    p = 0
    for iy in range(LAND_GRID):
        value = previous_row_first
        for _ix in range(LAND_GRID):
            value += deltas[p] * LAND_DELTA_SCALE
            heights[p] = value
            p += 1
        previous_row_first = heights[iy * LAND_GRID]
    return heights


class EsmFile:
    def __init__(self, path: str):
        self.path = path
        self.header_flags = 0
        self.cells_by_id: dict[int, CellInfo] = {}
        self.cells_by_edid: dict[str, CellInfo] = {}
        self.forms: dict[int, FormInfo] = {}
        self.worlds: dict[int, str] = {}
        self.worlds_by_edid: dict[str, int] = {}
        self.lands: dict[int, LandInfo] = {}
        self.land_textures: dict[int, int] = {}     # LTEX -> TXST
        self.texture_sets: dict[int, str] = {}      # TXST -> TX00 path
        self.waters: dict[int, WaterInfo] = {}      # WATR
        self.default_water_id: int | None = None
        self.bad_records: list[str] = []
        self._refs_by_cell: dict[int, list[RefInfo]] = {}
        self.refs_by_id: dict[int, RefInfo] = {}
        self._unknown_ref_cells = 0
        self._scan()

    # ---- scanning -------------------------------------------------------

    def _scan(self) -> None:
        with open(self.path, "rb") as f:
            size = os.fstat(f.fileno()).st_size
            if size < RECORD_HEADER.size:
                raise EsmError(f"{self.path}: file is too short")
            with mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as mm:
                self._scan_range(mm, 0, size, None, top=True)
        self._assign_actors_to_grid()
        self._resolve_land_textures()
        self._resolve_default_water()

    def _assign_actors_to_grid(self) -> None:
        """Moves actors that stand outside their cell's grid into the right one.

        Fallout: New Vegas keeps every world-persistent actor in a single
        pseudo-cell (0x000846EA in the base game) whatever its position, so
        Goodsprings' Easy Pete is filed under grid 0,0.  The runtime streams
        cells by grid, so an actor has to live in the cell that contains it.
        Interior cells have no grid and are left alone.
        """
        exterior: dict[tuple[int, int, int], CellInfo] = {}
        for cell in self.cells_by_id.values():
            if cell.grid_x is None or cell.grid_y is None:
                continue
            # Grids repeat across worldspaces, so the world is part of the key.
            exterior.setdefault((cell.world_id or 0, cell.grid_x, cell.grid_y),
                                cell)
        if not exterior:
            return
        for cell in list(self.cells_by_id.values()):
            if cell.grid_x is None or not cell.actors:
                continue
            keep: list[RefInfo] = []
            for ref in cell.actors:
                grid = (int(ref.x // CELL_SIZE), int(ref.y // CELL_SIZE))
                target = exterior.get((cell.world_id or 0, grid[0], grid[1]))
                if grid == (cell.grid_x, cell.grid_y) or target is None:
                    keep.append(ref)
                    continue
                target.actors.append(ref)
                target.achr_count += 1
            if len(keep) != len(cell.actors):
                cell.actors = keep
                cell.achr_count = len(keep)

    def _scan_range(self, buf, start: int, end: int, cell_id: int | None,
                    top: bool = False, world_id: int | None = None) -> None:
        p = start
        while p + 4 <= end:
            sig = bytes(buf[p:p + 4])
            if sig == b"GRUP":
                if p + GROUP_HEADER.size > end:
                    return
                (_sig, gsize, label, gtype, _stamp, _unk, _ver,
                 _unk2) = GROUP_HEADER.unpack_from(buf, p)
                if gsize < GROUP_HEADER.size or p + gsize > end:
                    return
                child_cell = cell_id
                child_world = world_id
                if gtype in CELL_GROUP_TYPES:
                    child_cell = label or cell_id
                elif gtype == GROUP_WORLD_CHILDREN:
                    # The label is the WRLD form ID; exterior cells in this
                    # subtree belong to that worldspace.
                    child_world = label or world_id
                self._scan_range(buf, p + GROUP_HEADER.size, p + gsize,
                                 child_cell, world_id=child_world)
                p += gsize
                continue

            if p + RECORD_HEADER.size > end:
                return
            (_sig, rsize, flags, form_id, _vc, _fv,
             _unk) = RECORD_HEADER.unpack_from(buf, p)
            body = p + RECORD_HEADER.size
            if body + rsize > end:
                return
            if top and form_id == 0 and sig == b"TES4":
                self.header_flags = flags
            if (sig in (b"CELL", b"REFR") or sig in ACTOR_REF_TYPES
                    or sig in MODEL_RECORD_TYPES or sig in WORLD_RECORD_TYPES
                    or sig in LAND_RECORD_TYPES or sig in LAND_TEXTURE_TYPES
                    or sig in TEXTURE_SET_TYPES):
                try:
                    data = self._record_data(buf, body, rsize, flags)
                except EsmError as exc:
                    # One corrupt compressed record must not kill the whole
                    # file scan (seen in vanilla FalloutNV.esm: LAND 0x150FC0).
                    self.bad_records.append(
                        f"{sig.decode('ascii', 'replace')} "
                        f"0x{form_id:08X}: {exc}")
                    p = body + rsize
                    continue
                if sig == b"CELL":
                    self._handle_cell(form_id, data, world_id)
                elif sig in (b"REFR",) + ACTOR_REF_TYPES:
                    self._handle_ref(sig, form_id, flags, data, cell_id)
                elif sig == b"WRLD":
                    self._handle_world(form_id, data)
                elif sig == b"LAND":
                    self._handle_land(form_id, data, cell_id)
                elif sig == b"LTEX":
                    self._handle_land_texture(form_id, data)
                elif sig == b"TXST":
                    self._handle_texture_set(form_id, data)
                elif sig == b"WATR":
                    self._handle_water(form_id, data)
                else:
                    self._handle_form(sig, form_id, data)
            p = body + rsize

    def land_texture_path(self, ltex_id: int | None) -> str | None:
        """Resolve LTEX -> TXST.TX00 for a landscape layer."""
        if not ltex_id:
            return None
        txst = self.land_textures.get(ltex_id)
        return self.texture_sets.get(txst) if txst is not None else None

    def _resolve_land_textures(self) -> None:
        for land in self.lands.values():
            for layer in land.base_layers + land.alpha_layers:
                layer.texture = self.land_texture_path(layer.texture_id)
            txst = self.land_textures.get(land.base_texture_id or 0)
            land.texture_set_id = txst
            if txst is not None:
                land.texture = self.texture_sets.get(txst)

    def _resolve_default_water(self) -> None:
        # Vanilla cells without XCWT use this record; fall back to any WATR
        # that has a surface texture so trimmed/edited masters still work.
        for form_id, water in self.waters.items():
            if water.edid.lower() == "nvcleanwater":
                self.default_water_id = form_id
                return
        for form_id, water in self.waters.items():
            if water.texture:
                self.default_water_id = form_id
                return
        if self.waters:
            self.default_water_id = next(iter(self.waters))

    @staticmethod
    def _record_data(buf, body: int, rsize: int, flags: int) -> bytes:
        raw = bytes(buf[body:body + rsize])
        if flags & FLAG_COMPRESSED:
            if len(raw) < 4:
                raise EsmError("compressed record is shorter than 4 bytes")
            uncompressed = struct.unpack_from("<I", raw, 0)[0]
            try:
                out = zlib.decompress(raw[4:])
            except zlib.error as exc:
                raise EsmError(f"compressed record: {exc}") from exc
            if len(out) != uncompressed:
                raise EsmError(
                    f"compressed record: expected {uncompressed} bytes, "
                    f"got {len(out)}")
            return out
        return raw

    def _handle_cell(self, form_id: int, data: bytes,
                     world_id: int | None = None) -> None:
        if form_id == 0:
            return
        cell = self.cells_by_id.get(form_id)
        if cell is None:
            cell = CellInfo(form_id)
            self.cells_by_id[form_id] = cell
        if world_id is not None:
            cell.world_id = world_id
        for stype, payload in parse_subrecords(data):
            if stype == b"EDID":
                cell.edid = _cstring(payload)
            elif stype == b"DATA":
                cell.data = payload
                if payload:
                    cell.flags = payload[0]
            elif stype == b"XCLC" and len(payload) >= 8:
                cell.grid_x, cell.grid_y = struct.unpack_from("<ii", payload, 0)
                if len(payload) >= 12:
                    cell.xclc_flags = struct.unpack_from("<I", payload, 8)[0]
            elif stype == b"XCLW" and len(payload) >= 4:
                value = struct.unpack_from("<f", payload, 0)[0]
                # Fallout stores +FLT_MAX in cells that have no water plane.
                cell.water_height = value if value < WATER_NONE else None
            elif stype == b"XCWT" and len(payload) >= 4:
                cell.water_type = _u32(payload, 0)
        if cell.edid:
            self.cells_by_edid[cell.edid.lower()] = cell

    def _handle_ref(self, sig: bytes, form_id: int, flags: int, data: bytes,
                    cell_id: int | None) -> None:
        base_id = 0
        data_rec = b""
        scale = 1.0
        teleport = None
        enable_parent = None
        enable_parent_flags = 0
        primitive = None
        collision_layer = None
        for stype, payload in parse_subrecords(data):
            if stype == b"NAME" and len(payload) >= 4:
                base_id = _u32(payload, 0)
            elif stype == b"DATA" and len(payload) >= 24:
                data_rec = payload
            elif stype == b"XSCL" and len(payload) >= 4:
                scale = struct.unpack_from("<f", payload, 0)[0]
            elif stype == b"XESP" and len(payload) >= 8:
                enable_parent = _u32(payload, 0)
                enable_parent_flags = _u32(payload, 4)
            elif stype == b"XPRM" and len(payload) >= 32:
                primitive = PrimitiveInfo(payload)
            elif stype == b"XTRI" and len(payload) >= 4:
                collision_layer = payload[0]
            elif stype == b"XTEL" and len(payload) >= 28:
                # formID, position, rotation (Z-up, radians), flags.  Vanilla
                # FalloutNV.esm writes 32 bytes; older tools sometimes omit
                # the trailing flags word.
                dest = _u32(payload, 0)
                x, y, z, rx, ry, rz = struct.unpack_from("<6f", payload, 4)
                tel_flags = _u32(payload, 28) if len(payload) >= 32 else 0
                teleport = TeleportInfo(dest, x, y, z, rx, ry, rz, tel_flags)
        ref = RefInfo(sig, form_id, base_id, cell_id or 0, flags, data_rec, scale)
        ref.teleport = teleport
        ref.enable_parent = enable_parent
        ref.enable_parent_flags = enable_parent_flags
        ref.primitive = primitive
        ref.collision_layer = collision_layer
        self.refs_by_id[form_id] = ref
        if sig in ACTOR_REF_TYPES:
            cell = self.cells_by_id.get(cell_id or 0)
            if cell is not None:
                cell.achr_count += 1
                cell.actors.append(ref)
            return
        if cell_id is None:
            self._unknown_ref_cells += 1
            return
        self._refs_by_cell.setdefault(cell_id, []).append(ref)

    def _handle_world(self, form_id: int, data: bytes) -> None:
        if form_id == 0:
            return
        edid = ""
        for stype, payload in parse_subrecords(data):
            if stype == b"EDID":
                edid = _cstring(payload)
                break
        if edid:
            self.worlds[form_id] = edid
            self.worlds_by_edid[edid.lower()] = form_id

    def _handle_land_texture(self, form_id: int, data: bytes) -> None:
        if form_id == 0:
            return
        # LTEX.TNAM is the form ID of the TXST texture set, not a file name.
        for stype, payload in parse_subrecords(data):
            if stype == b"TNAM" and len(payload) >= 4:
                self.land_textures[form_id] = _u32(payload, 0)
                break

    def _handle_texture_set(self, form_id: int, data: bytes) -> None:
        if form_id == 0:
            return
        for stype, payload in parse_subrecords(data):
            if stype in (b"TX00", b"MODL"):
                path = _cstring(payload)
                if path:
                    self.texture_sets[form_id] = path
                    break

    def _handle_water(self, form_id: int, data: bytes) -> None:
        if form_id == 0:
            return
        water = WaterInfo(form_id)
        for stype, payload in parse_subrecords(data):
            if stype == b"EDID":
                water.edid = _cstring(payload)
            elif stype == b"NNAM":
                # Water surface/noise texture, e.g.
                # "Data\\Textures\\Water\\WastelandWaterPotomac.dds".
                path = _cstring(payload)
                if path:
                    water.texture = path
            elif stype == b"ANAM" and payload:
                water.opacity = payload[0]
            elif stype == b"DNAM" and len(payload) >= 51:
                # FO3/FNV pack three RGB colours at 40/44/48; the float
                # section starts at 56 (unlike Skyrim, where colours are
                # floats after ten floats).
                water.shallow_color = tuple(payload[40:43])
                water.deep_color = tuple(payload[44:47])
                water.reflection_color = tuple(payload[48:51])
        self.waters[form_id] = water

    def _handle_land(self, form_id: int, data: bytes,
                     cell_id: int | None) -> None:
        if cell_id is None:
            return
        land = LandInfo(cell_id)
        pending_alpha: LandLayer | None = None
        for stype, payload in parse_subrecords(data):
            if stype == b"DATA" and len(payload) >= 4:
                land.flags = _u32(payload, 0)
            elif stype == b"VHGT":
                if len(payload) >= 4 + LAND_GRID * LAND_GRID:
                    land.heights = decode_vhgt(payload)
            elif stype == b"VNML":
                count = LAND_GRID * LAND_GRID
                if len(payload) >= count * 3:
                    normals = []
                    p = 0
                    for _ in range(count):
                        x = struct.unpack_from("<b", payload, p)[0] / 127.0
                        y = struct.unpack_from("<b", payload, p + 1)[0] / 127.0
                        z = struct.unpack_from("<b", payload, p + 2)[0] / 127.0
                        normals.append((x, y, z))
                        p += 3
                    land.normals = normals
            elif stype == b"VCLR":
                count = LAND_GRID * LAND_GRID
                if len(payload) >= count * 3:
                    land.colors = [
                        (payload[p], payload[p + 1], payload[p + 2])
                        for p in range(0, count * 3, 3)]
            elif stype == b"BTXT":
                # BTXT: 8 bytes per entry (texture, quadrant, unused, layer).
                for p in range(0, len(payload) - 7, 8):
                    texture_id, quadrant, _unused, layer = \
                        struct.unpack_from("<IBBh", payload, p)
                    land.base_layers.append(
                        LandLayer(quadrant, texture_id, layer))
                    if land.base_texture_id is None:
                        land.base_texture_id = texture_id
            elif stype == b"ATXT":
                # ATXT: header of the alpha layer that the next VTXT fills.
                if len(payload) >= 8:
                    texture_id, quadrant, _unused, layer = \
                        struct.unpack_from("<IBBh", payload, 0)
                    pending_alpha = LandLayer(quadrant, texture_id, layer, [])
                    land.alpha_layers.append(pending_alpha)
            elif stype == b"VTXT" and pending_alpha is not None:
                # VTXT: u16 position (17x17 grid, local to the quadrant),
                # two unused bytes, f32 opacity.
                for p in range(0, len(payload) - 7, 8):
                    position, opacity = struct.unpack_from("<Hxxf", payload, p)
                    pending_alpha.points.append(
                        (position % 17, position // 17, float(opacity)))
                pending_alpha = None
        if land.has_heights:
            self.lands[cell_id] = land

    def _handle_form(self, sig: bytes, form_id: int, data: bytes) -> None:
        if form_id == 0:
            return
        info = FormInfo(sig, form_id)
        scol_base = 0
        for stype, payload in parse_subrecords(data):
            if stype == b"EDID":
                info.edid = _cstring(payload)
            elif stype == b"FULL":
                text = _localized_string(payload)
                if text:
                    info.full = text
            elif stype == b"MODL":
                info.model = _cstring(payload)
            elif stype == b"MOD2" and sig == b"ARMO":
                info.world_model = _cstring(payload)
            elif stype == b"MOD4" and sig == b"WEAP":
                info.world_model = _cstring(payload)
            elif stype in (b"MOD2", b"MOD3", b"MOD4") and not info.model:
                # Legacy fallback for records whose only model is a variant.
                info.model = _cstring(payload)
            elif stype == b"ONAM" and sig == b"SCOL" and len(payload) >= 4:
                scol_base = _u32(payload, 0)
            elif stype == b"DATA" and sig == b"SCOL":
                # SCOL.DATA is a repeating 28-byte part: position, rotation
                # (radians) and uniform scale.  ONAM names the part's base.
                for p in range(0, len(payload) - 27, 28):
                    values = struct.unpack_from("<7f", payload, p)
                    info.parts.append((scol_base, *values))
            elif stype == b"OBND" and len(payload) >= 12:
                info.bounds = struct.unpack_from("<6h", payload, 0)
            elif stype == b"ICON":
                info.icon = _cstring(payload)
            elif stype == b"CNTO" and len(payload) >= 8:
                item_id, count = struct.unpack_from("<Ii", payload, 0)
                if item_id and count > 0:
                    info.items.append((item_id, count))
            elif stype == b"DATA":
                _read_data_subrecord(info, payload)
            elif stype == b"LVLD" and payload:
                info.chance_none = payload[0]
            elif stype == b"LVLF" and payload:
                info.flags = payload[0]
            elif stype == b"LVLO" and len(payload) >= 12:
                level, _unused, entry_id, count, _unused2 = \
                    struct.unpack_from("<hhIhh", payload, 0)
                if entry_id and count > 0:
                    info.entries.append((int(level), int(entry_id),
                                         int(count)))
            elif stype == b"NIFZ":
                text = _cstring(payload)
                if text:
                    info.nifz.append(text)
            elif stype == b"TPLT" and len(payload) >= 4:
                info.template_id = _u32(payload, 0)
            elif stype == b"BMDT" and len(payload) >= 4:
                info.biped = _u32(payload, 0)
            elif stype == b"HNAM" and len(payload) >= 4:
                info.hair_id = _u32(payload, 0)
            elif stype == b"LNAM" and len(payload) >= 4:
                info.hair_length = struct.unpack_from("<f", payload, 0)[0]
            elif stype == b"ENAM" and len(payload) >= 4:
                info.eyes_id = _u32(payload, 0)
            elif stype == b"HCLR" and len(payload) >= 4:
                info.hair_color_id = _u32(payload, 0)
            elif stype == b"PNAM" and len(payload) >= 4:
                part = _u32(payload, 0)
                if part:
                    info.head_parts.append(part)
            elif stype == b"ACBS" and len(payload) >= 4:
                info.female = bool(_u32(payload, 0) & 0x00000001)
        self.forms[form_id] = info

    # ---- public API -----------------------------------------------------

    def cells(self) -> list[CellInfo]:
        return list(self.cells_by_id.values())

    def exterior_cells(self, world_id: int | None = None) -> list[CellInfo]:
        return [c for c in self.cells_by_id.values()
                if not c.is_interior and c.has_grid
                and (world_id is None or c.world_id == world_id)]

    def exterior_cell_at(self, world_id: int | None, gx: int, gy: int):
        """The exterior cell whose ``XCLC`` grid is ``(gx, gy)``.

        A REFR's owning cell is not always the cell the object stands in:
        Fallout: New Vegas files persistent references (doors, quest actors,
        some markers) in the worldspace's persistent pseudo-cell, whose group
        label is not a grid cell at all.  Resolving a teleport destination by
        the *position* of the target reference is therefore the only correct
        way to find the cell the player lands in.  The grid index is built once
        and cached; interiors have no grid and never match.
        """
        index = getattr(self, "_exterior_grid_index", None)
        if index is None:
            index = {}
            for cell in self.cells_by_id.values():
                if cell.is_interior or not cell.has_grid:
                    continue
                index[(cell.world_id or 0, cell.grid_x, cell.grid_y)] = cell
            self._exterior_grid_index = index
        return index.get((world_id or 0, gx, gy))

    def grid_cell_of_ref(self, ref: RefInfo) -> CellInfo | None:
        """The exterior cell containing ``ref``'s position, if it has one."""
        cell = self.cell_of_ref(ref)
        if cell is None or cell.is_interior:
            return cell
        gx = int(ref.x // CELL_SIZE)
        gy = int(ref.y // CELL_SIZE)
        return self.exterior_cell_at(cell.world_id, gx, gy)

    def world_by_edid(self, edid: str) -> int | None:
        return self.worlds_by_edid.get(edid.lower())

    def find_world(self, value: str) -> int | None:
        value = value.strip()
        try:
            world_id = int(value, 0)
        except ValueError:
            return self.world_by_edid(value)
        return world_id if world_id in self.worlds else None

    def cells_near(self, x: float, y: float, radius: float,
                   world_id: int | None = None,
                   exterior_only: bool = True) -> list[CellInfo]:
        """Exterior cells whose 4096-unit square intersects the circle.

        The result is sorted by distance from the point to the cell centre.
        ``exterior_only`` is accepted for callers that pass it explicitly
        (tools/locopt does); interiors have no grid, so they never match here
        either way.
        """
        del exterior_only
        result = []
        for cell in self.exterior_cells(world_id):
            x0, y0, x1, y1 = cell.bounds()
            dx = max(x0 - x, 0.0, x - x1)
            dy = max(y0 - y, 0.0, y - y1)
            if dx * dx + dy * dy < radius * radius:
                cx, cy = cell.center()
                result.append(((cx - x) ** 2 + (cy - y) ** 2, cell))
        result.sort(key=lambda item: item[0])
        return [cell for _dist, cell in result]

    def cell_by_edid(self, edid: str) -> CellInfo | None:
        return self.cells_by_edid.get(edid.lower())

    def cell_by_formid(self, form_id: int) -> CellInfo | None:
        return self.cells_by_id.get(form_id)

    def find_cell(self, value: str) -> CellInfo | None:
        value = value.strip()
        try:
            return self.cell_by_formid(int(value, 0))
        except ValueError:
            return self.cell_by_edid(value)

    def land(self, cell: CellInfo | int) -> LandInfo | None:
        cell_id = cell.form_id if isinstance(cell, CellInfo) else cell
        return self.lands.get(cell_id)

    def water_type(self, cell: CellInfo) -> WaterInfo | None:
        """Resolve CELL.XCWT, falling back to the cells' default water type."""
        if cell.water_height is None:
            return None
        if cell.water_type is not None:
            water = self.waters.get(cell.water_type)
            if water is not None:
                return water
        if self.default_water_id is not None:
            return self.waters.get(self.default_water_id)
        return None

    def refs(self, cell: CellInfo | int) -> list[RefInfo]:
        cell_id = cell.form_id if isinstance(cell, CellInfo) else cell
        return list(self._refs_by_cell.get(cell_id, ()))

    def ref(self, form_id: int) -> RefInfo | None:
        return self.refs_by_id.get(form_id)

    def cell_of_ref(self, ref: RefInfo) -> CellInfo | None:
        return self.cells_by_id.get(ref.cell_id)

    def form(self, form_id: int) -> FormInfo | None:
        return self.forms.get(form_id)

    def model_path(self, form: FormInfo | int | None) -> str | None:
        if isinstance(form, int):
            form = self.form(form)
        return form.model if form else None

    def stats(self) -> dict:
        return {
            "cells": len(self.cells_by_id),
            "forms_with_models": len(self.forms),
            "refs": sum(len(v) for v in self._refs_by_cell.values()),
            "refs_without_cell": self._unknown_ref_cells,
        }
