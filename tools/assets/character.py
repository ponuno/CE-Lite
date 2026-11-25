#!/usr/bin/env python3
"""Turn a placed actor into a C3M character asset.

An actor's visible body is not in its ``NPC_``/``CREA`` record: that only names
the *skeleton*.  The mesh comes from the outfit the actor wears, which Fallout:
New Vegas stores as the ``ARMO`` entries of the actor's inventory.  This module
resolves that outfit, loads its skinned meshes, drops the dismemberment gore
parts and hands the result to :mod:`c3m`.

Assets are cached by outfit path, so the twenty Goodsprings settlers that share
``OutfitRepublican01`` produce one file and one texture set.

Run the unit tests with:
    python tools/assets/test_character.py
"""

from __future__ import annotations

import hashlib
import os

import c3m
import nif

# Meshes whose name starts with one of these are the gore caps the engine swaps
# in when a limb is blown off.  They are never visible on a living actor.
GORE_PREFIXES = ("meatcap", "neckmeatcap", "meathead", "meatneck")

# The name is not enough: ``powdergang02.nif`` also carries ``Object01:0`` and
# ``Object04:0``, which are gore caps with generic names.  Every one of them
# samples ``textures\gore\meatcapgore01.dds``, so the texture is the reliable
# signal.
GORE_TEXTURE_DIR = "gore"

# A character is drawn at 400x240, so the source meshes are far denser than the
# screen can show.  This is the triangle budget per actor after decimation.
#
# The budget has to stay well above the point where vertex clustering starts
# eating the silhouette.  A Goodsprings outfit is ~3700 triangles; at 900 the
# cluster grid is coarse enough to weld the gap between the legs and round the
# shoulders off, which is what made actors read as brown bells rather than
# people.  At 2600 the grid is fine enough to keep the limbs apart, and the
# runtime only skins the two or three actors that are actually on screen.
DEFAULT_TRIANGLE_BUDGET = 2600

# Mirrors CHARACTER_MAX_* in platform/fnvload/character.h.  The runtime refuses
# an asset that exceeds these and the actor then never appears, so the build
# checks them itself rather than leaving a silent hole in the world.
RUNTIME_MAX_VERTICES = c3m.RUNTIME_MAX_VERTICES
RUNTIME_MAX_INDICES = c3m.RUNTIME_MAX_INDICES
RUNTIME_MAX_MESHES = c3m.RUNTIME_MAX_MESHES
RUNTIME_MAX_BONES = c3m.RUNTIME_MAX_BONES

# Two explicit build modes.  ``preserve`` is the safe default: it only converts
# the bind pose and skin, and fails if the source does not fit the runtime.
# ``experimental-cluster`` opts into vertex clustering; it is not verified to
# preserve deformation.
BUILD_MODE_PRESERVE = "preserve"
BUILD_MODE_EXPERIMENTAL_CLUSTER = "experimental-cluster"
BUILD_MODES = (BUILD_MODE_PRESERVE, BUILD_MODE_EXPERIMENTAL_CLUSTER)


def normalise_mode(mode: str | None) -> str:
    value = str(mode or BUILD_MODE_PRESERVE).strip().lower()
    aliases = {
        "preserve": BUILD_MODE_PRESERVE,
        "geometry": BUILD_MODE_PRESERVE,
        "keep": BUILD_MODE_PRESERVE,
        "experimental": BUILD_MODE_EXPERIMENTAL_CLUSTER,
        "cluster": BUILD_MODE_EXPERIMENTAL_CLUSTER,
        "experimental-cluster": BUILD_MODE_EXPERIMENTAL_CLUSTER,
        "experimental_cluster": BUILD_MODE_EXPERIMENTAL_CLUSTER,
    }
    if value not in aliases:
        raise ValueError(
            f"unknown character build mode {mode!r}; expected one of "
            f"{', '.join(BUILD_MODES)}")
    return aliases[value]

# Outfits below this many triangles are left alone: decimating a hat or a
# bandana costs more detail than it saves.
DECIMATE_THRESHOLD = 1100

# An outfit NIF carries clothing only: the head and the hands live in separate
# models that the engine attaches at runtime.  Without a head an actor is a
# collar with a hole in it, which at gameplay distance reads as a bell-shaped
# robe rather than a person, so every character gets the shared human head.
HEAD_MODEL = "meshes\\characters\\head\\headhuman.nif"
HEAD_MODEL_FEMALE = "meshes\\characters\\head\\headfemale.nif"

# The head is the part the player actually looks at, so it keeps more of its
# source detail than the body does.  The source mesh is 2294 triangles; at 420
# the face collapsed into a featureless egg, which is the other half of why an
# actor did not read as a person.
HEAD_TRIANGLE_BUDGET = 1100

# Everything else the engine attaches at runtime.  The ``NPC_`` record names the
# hair (``HNAM``), the eye colour (``ENAM``) and the head parts (``PNAM``:
# eyebrows, beards); the eye and hand *meshes* are fixed models picked by
# gender, and the eye record only supplies the texture.
EYE_MODELS = ("meshes\\characters\\head\\eyelefthuman.nif",
              "meshes\\characters\\head\\eyerighthuman.nif")
EYE_MODELS_FEMALE = ("meshes\\characters\\head\\eyelefthumanfemale.nif",
                     "meshes\\characters\\head\\eyerighthumanfemale.nif")
HAND_MODELS = ("meshes\\characters\\_male\\lefthand.nif",
               "meshes\\characters\\_male\\righthand.nif")
HAND_MODELS_FEMALE = ("meshes\\characters\\_male\\femalelefthand.nif",
                      "meshes\\characters\\_male\\femalerighthand.nif")
HAND_BONES = ("Bip01 L Hand", "Bip01 R Hand")

# Hair, beards and hands are dense for what they cover: a hair shell is 1552
# triangles and a hand 1312.  Vertex clustering is the wrong tool for hair: the
# shell is a stack of alpha-tested cards, and merging their vertices turns the
# strands into a solid helmet.  At 400 the hairline dropped onto the eyebrows
# and the whole head read as a grey block, so the hair keeps most of its source
# detail and the hands -- fifteen pixels across at 400x240 -- stay cheap.
HAIR_TRIANGLE_BUDGET = 1200
HEAD_PART_TRIANGLE_BUDGET = 200
EYE_TRIANGLE_BUDGET = 200
HAND_TRIANGLE_BUDGET = 400

# The eyeball dome is a shallow ellipsoid with a flat UV projection, so it shows
# a whole rectangular window of the eye texture rather than the front of a
# sphere.  The texture is laid out lid shadow (v 0.00..0.30), iris (0.30..0.62)
# and sclera (0.62..1.00), and the dome's own window is v 0.19..0.88.  Left
# alone that puts the iris against the upper rim and the sclera against the
# lower one, which reads as an eye rolled upwards.  Sliding the window up by
# 0.12 centres the iris and leaves sclera on both sides of it.
EYE_UV_OFFSET = (0.0, -0.12)


def is_gore_mesh(name: str, texture: str = "") -> bool:
    """True for a dismemberment cap, which a living actor never shows."""
    lowered = (name or "").lower()
    if any(lowered.startswith(prefix) for prefix in GORE_PREFIXES):
        return True
    parts = (texture or "").replace("\\", "/").lower().split("/")
    return GORE_TEXTURE_DIR in parts


# BMDT bit 2 is the "upper body" biped slot.  A hat sets bits 0/1/9/10/22-25
# instead, so this is what separates the outfit from the headgear.
BIPED_UPPER_BODY = 0x00000004


# A levelled list can nest, but never deeply: an outfit list points straight at
# the armour.  The bound stops a malformed file from looping.
LEVELED_DEPTH = 4


def _armor_models(esm, form, depth: int = 0):
    """Yield ``(model, biped)`` for every ``ARMO`` reachable from ``form``.

    An actor's inventory rarely names the armour directly: a Goodsprings
    settler carries ``CondOutfitRepublican02``, a ``LVLI`` whose entries are
    the real ``ARMO``.  Resolving the list is what turns "no body" into a
    body.
    """
    if form is None or depth > LEVELED_DEPTH:
        return
    if form.signature == "ARMO":
        if form.model:
            yield form.model, form.biped
        return
    if form.signature not in ("LVLI", "LVLN"):
        return
    for _level, entry_id, _count in getattr(form, "entries", ()):
        yield from _armor_models(esm, esm.forms.get(entry_id), depth + 1)


def worn_outfit(esm, npc_form) -> str | None:
    """The model path of the outfit an actor wears.

    Fallout: New Vegas keeps the worn armour in the actor's inventory, not in a
    dedicated subrecord, and the inventory is not ordered: Easy Pete carries
    ``CowboyHat02`` before ``OutfitRepublican02``.  The ``BMDT`` biped mask is
    what tells them apart -- the outfit claims the upper-body slot, the hat
    claims the head.  An actor with no upper-body armour (a creature in a
    collar, a naked raider) falls back to the first ``ARMO`` it carries.
    """
    if esm is None or npc_form is None:
        return None
    fallback = None
    for item_id, _count in getattr(npc_form, "items", ()):
        for model, biped in _armor_models(esm, esm.forms.get(item_id)):
            if biped & BIPED_UPPER_BODY:
                return model
            if fallback is None:
                fallback = model
    return fallback


def _template_chain(esm, form, depth: int = 4):
    """Yield the ``TPLT`` templates of ``form``, nearest first.

    A placed actor often has no model or outfit of its own: the base record
    inherits both from a template (``TPLT``).  The game resolves that chain at
    spawn time; the converter has to do the same or the actor ends up with no
    body asset even though the source has one.
    """
    if esm is None or form is None:
        return
    seen = set()
    current = int(getattr(form, "template_id", 0) or 0)
    while current and current not in seen and depth > 0:
        seen.add(current)
        template = esm.form(current)
        if template is None:
            return
        yield template
        current = int(getattr(template, "template_id", 0) or 0)
        depth -= 1


def _actor_candidates(esm, form, depth: int = 4):
    """Yield the actor and the records its body may live in.

    Order: the record itself, then its ``TPLT`` chain, then the entries of any
    leveled actor list on that chain.  A vanilla spawner such as
    ``VSpawnTier1CoyoteMed`` has no model of its own: its template is an
    ``LVLC`` whose entries are the concrete coyotes.  The first entry with a
    usable body wins, which is deterministic and gives the spawner a real
    creature instead of an invisible actor.
    """
    yield form
    for template in _template_chain(esm, form, depth):
        yield template
        if template.signature in ("LVLN", "LVLC"):
            for _level, entry_id, _count in getattr(template, "entries", ()):
                entry = esm.form(entry_id)
                if entry is not None:
                    yield entry


def body_model(esm, form) -> tuple[str | None, str | None]:
    r"""(body_nif, skeleton_nif) for an actor base object.

    A human's body is the outfit in its inventory and its skeleton is the
    ``MODL`` of the ``NPC_`` record.  A creature is the other way round: the
    ``MODL`` is the skeleton and ``NIFZ`` lists the body meshes, relative to the
    skeleton's directory (``Creatures\Dog\Skeleton.nif`` + ``Coyote.NIF`` gives
    ``Creatures\Dog\Coyote.NIF``).

    Both are looked up on the actor, its ``TPLT`` chain and the entries of a
    leveled actor list, because a spawner carries neither model nor outfit.
    """
    if form is None:
        return None, None
    skeleton = form.model
    candidates = list(_actor_candidates(esm, form))
    if form.signature == "NPC_":
        for candidate in candidates:
            if candidate.signature != "NPC_":
                continue
            outfit = worn_outfit(esm, candidate)
            if outfit:
                return outfit, (candidate.model or skeleton)
        return None, skeleton
    if form.signature == "CREA":
        for candidate in candidates:
            if candidate.signature != "CREA":
                continue
            sk = candidate.model or skeleton
            for name in getattr(candidate, "nifz", ()):
                if not name:
                    continue
                base = (sk or "").replace("/", "\\")
                base = base.rsplit("\\", 1)[0] if "\\" in base else ""
                body = base + "\\" + name if base else name
                return body.replace("/", "\\"), sk
        return None, skeleton
    return None, skeleton


def outfit_candidates(esm, npc_form) -> list[str]:
    """Every ``ARMO`` model the actor carries, body armour first."""
    if esm is None or npc_form is None:
        return []
    body = []
    other = []
    for item_id, _count in getattr(npc_form, "items", ()):
        for model, biped in _armor_models(esm, esm.forms.get(item_id)):
            (body if biped & BIPED_UPPER_BODY else other).append(model)
    return body + other


def _merge_by_texture(meshes) -> list:
    """Fold the skinned shapes of one NIF into one mesh per texture.

    A Fallout outfit is split into ``arms``, ``upperbody``, ``upperbody2`` and
    so on, all bound to the same skeleton.  Merging them by texture turns four
    draws per actor into one or two.
    """
    groups: dict[str, c3m.Mesh] = {}
    order: list[str] = []
    for source in meshes:
        if not source.skin or not source.bone_slots:
            continue
        if is_gore_mesh(source.name, source.texture):
            continue
        key = (source.texture or "").replace("\\", "/").lower()
        target = groups.get(key)
        if target is None:
            target = c3m.Mesh(source.name, key)
            groups[key] = target
            order.append(key)
        base = len(target.vertices)
        for index, vertex in enumerate(source.vertices):
            influences = source.skin.weights[index] \
                if index < len(source.skin.weights) else []
            pairs = []
            for bone_slot, weight in influences[:c3m.MAX_INFLUENCES]:
                bone = (source.bone_slots[bone_slot]
                        if bone_slot < len(source.bone_slots) else -1)
                if bone >= 0:
                    pairs.append((bone, float(weight) * 255.0))
            bones, weights = c3m.normalise_influences(pairs)
            normal = (source.normals[index] if index < len(source.normals)
                      else (0.0, 0.0, 1.0))
            uv = source.uvs[index] if index < len(source.uvs) else (0.0, 0.0)
            target.vertices.append((vertex, uv, normal, tuple(bones),
                                    tuple(weights)))
        target.indices.extend(base + i for i in source.indices)
        if source.alpha_blend:
            target.flags |= c3m.MESH_FLAG_ALPHA_BLEND
        if source.alpha_test:
            target.flags |= c3m.MESH_FLAG_ALPHA_TEST
        if source.two_sided:
            target.flags |= c3m.MESH_FLAG_TWO_SIDED
        if source.unlit:
            target.flags |= c3m.MESH_FLAG_UNLIT
    return [groups[key] for key in order]


def _hierarchy(skeleton, skeleton_path) -> list[int]:
    """Parent index per bone, taken from the actor's real skeleton.

    An outfit NIF carries only the bones its mesh needs, all parented to
    ``Scene Root``: the tree is flat, so rotating a thigh would not move the
    calf.  The actor's skeleton NIF (``NPC_.MODL`` / ``CREA.MODL``) has the real
    tree, so the parent of each outfit bone is the nearest ancestor that the
    outfit also carries.
    """
    names = [bone.name for bone in skeleton.bones]
    index = {name: i for i, name in enumerate(names) if name}
    parents = [bone.parent for bone in skeleton.bones]
    if not skeleton_path:
        return parents
    try:
        reference = _load_nif(skeleton_path).skeleton()
    except Exception:
        return parents
    by_name = {bone.name: i for i, bone in enumerate(reference.bones)
               if bone.name}
    for i, name in enumerate(names):
        j = by_name.get(name)
        if j is None:
            continue
        for _ in range(64):
            j = reference.bones[j].parent
            if j < 0:
                break
            parent_name = reference.bones[j].name
            if parent_name in index and index[parent_name] != i:
                parents[i] = index[parent_name]
                break
    return parents


def _load_nif(source):
    """Parse a NIF from a path or from raw bytes."""
    if isinstance(source, (bytes, bytearray)):
        return nif.NifFile(bytes(source))
    return nif.NifFile.from_path(source)


def build_character(nif_path,
                    skeleton_path=None,
                    triangle_budget: int = DEFAULT_TRIANGLE_BUDGET,
                    flip_v: bool = True,
                    mode: str = BUILD_MODE_PRESERVE) -> c3m.Character:
    """Load ``nif_path`` and return a skinned character in an explicit mode.

    ``mode="preserve"`` never changes triangle or vertex counts.  If the source
    does not fit the runtime, the batch builder reports an error instead of
    silently clustering it.  ``mode="experimental-cluster"`` opts into the
    vertex-cluster path; its output is validated before it is written and it is
    not claimed to preserve deformation.
    """
    mode = normalise_mode(mode)
    parsed = _load_nif(nif_path)
    scene = parsed.scene()
    if scene.skeleton is None:
        raise c3m.C3mError("no skeleton")
    meshes = _merge_by_texture(scene.meshes)
    if not meshes:
        raise c3m.C3mError("no skinned meshes")

    parents = _hierarchy(scene.skeleton, skeleton_path)
    worlds = [bone.world for bone in scene.skeleton.bones]
    character = c3m.Character()
    for i, bone in enumerate(scene.skeleton.bones):
        parent = parents[i]
        if 0 <= parent < len(worlds) and parent != i:
            local = nif.mat_mul(nif.mat_inverse(worlds[parent]), worlds[i])
        else:
            parent = -1
            local = worlds[i]
        character.bones.append(c3m.Bone(bone.name, parent, local))

    total = sum(mesh.triangle_count for mesh in meshes)
    share = triangle_budget / total if total > triangle_budget else 1.0
    for mesh in meshes:
        if flip_v:
            mesh.vertices = [
                (pos, (uv[0], 1.0 - uv[1]), normal, bones, weights)
                for pos, uv, normal, bones, weights in mesh.vertices]
        if (mode == BUILD_MODE_EXPERIMENTAL_CLUSTER
                and total > DECIMATE_THRESHOLD and share < 1.0):
            mesh = c3m.decimate(
                mesh, max(64, int(mesh.triangle_count * share)))
        character.meshes.append(mesh)
    return character


def attach_head(character, head_source,
                triangle_budget: int = HEAD_TRIANGLE_BUDGET,
                flip_v: bool = True,
                mode: str = BUILD_MODE_PRESERVE):
    """Append the shared human head to ``character``.

    ``head_source`` is the raw ``headhuman.nif`` bytes.  That model carries its
    own six-bone skeleton (``Scene Root`` plus the spine, neck, head and both
    clavicles), so its bone slots are remapped onto the outfit's bones by name
    before the mesh is appended: the head then follows the same ``Bip01 Head``
    the body does, and the walk cycle moves it with the torso.

    Returns ``character`` so the caller can chain the call.
    """
    mode = normalise_mode(mode)
    parsed = _load_nif(head_source)
    scene = parsed.scene()
    if scene.skeleton is None:
        return character
    remap = {}
    for slot, bone in enumerate(scene.skeleton.bones):
        index = character.bone_index(bone.name)
        if index >= 0:
            remap[slot] = index
    # A head that cannot find its bone would be pinned to the feet, so fall back
    # to the head bone and, failing that, leave the actor headless.
    fallback = character.bone_index("Bip01 Head")
    if fallback < 0:
        return character

    for mesh in _merge_by_texture(scene.meshes):
        vertices = []
        for pos, uv, normal, bones, weights in mesh.vertices:
            # The head is a separate NIF, so it does not inherit the V flip
            # build_character() applies to the outfit.  Without this the face
            # is drawn upside down: eyes and mouth swap places.
            if flip_v:
                uv = (uv[0], 1.0 - uv[1])
            pairs = [(remap.get(bone, fallback), weight)
                     for bone, weight in zip(bones, weights) if weight > 0]
            if not pairs:
                pairs = [(fallback, 255)]
            # The head's own skin weights are already normalised, but the
            # remap can drop an influence whose bone the outfit does not have,
            # so renormalise rather than leave the vertex short of one.
            pairs = [(remap.get(bone, fallback), weight)
                     for bone, weight in zip(bones, weights) if weight > 0]
            if not pairs:
                pairs = [(fallback, 255)]
            merged_bones, merged_weights = c3m.normalise_influences(
                [(bone, float(weight)) for bone, weight in pairs])
            vertices.append((pos, uv, normal, tuple(merged_bones),
                             tuple(merged_weights)))
        mesh.vertices = vertices
        if (mode == BUILD_MODE_EXPERIMENTAL_CLUSTER
                and mesh.triangle_count > triangle_budget):
            mesh = c3m.decimate(mesh, triangle_budget)
        character.meshes.append(mesh)
    return character


def _bind_world(character, index: int):
    """The bind-pose world matrix of bone ``index``, composed from its locals.

    ``c3m.Bone.local`` is relative to the parent, so the head's position in body
    space is the product down the chain.  The head accessories are authored
    around the origin and need exactly that translation to sit on the skull.
    """
    chain = []
    i = index
    while 0 <= i < len(character.bones) and i not in chain:
        chain.append(i)
        i = character.bones[i].parent
    m = nif.identity()
    for i in reversed(chain):
        local = character.bones[i].local
        m = nif.mat_mul(m, [local[0:4], local[4:8], local[8:12],
                            [0.0, 0.0, 0.0, 1.0]])
    return m


def _rigid_parts(character, source, bone_name, offset=(0.0, 0.0, 0.0),
                 triangle_budget: int = 0, flip_v: bool = True,
                 texture: str | None = None, only=None,
                 use_local: bool = False, uv_offset=(0.0, 0.0),
                 tint: int = 0,
                 mode: str = BUILD_MODE_PRESERVE) -> int:
    """Append the meshes of ``source`` rigidly bound to ``bone_name``.

    Hair, eyes, beards and hands are not skinned: each rides a single bone, so
    every vertex gets that bone at full weight and the part follows the head or
    the forearm exactly.  ``offset`` moves a model that is authored around the
    origin onto the head; ``use_local`` reads the pre-node-transform vertices,
    which is what the eye models need (their node rotation is an authoring
    artefact, not a placement).

    ``uv_offset`` slides the texture under the mesh.  The eyeball dome is a
    shallow ellipsoid with a flat UV projection, so it shows a rectangular
    window of the eye texture instead of the front of a sphere; the offset
    moves that window onto the iris so the eye does not read as rolled up.

    ``tint`` is an ``0xRRGGBB`` colour baked into the texture, which is how the
    ``HCLR`` hair colour reaches the screen.

    Returns the number of meshes appended.
    """
    bone = character.bone_index(bone_name)
    if bone < 0:
        return 0
    mode = normalise_mode(mode)
    scene = _load_nif(source).scene()
    added = 0
    for mesh in scene.meshes:
        if only is not None and mesh.name not in only:
            continue
        positions = mesh.local_vertices if use_local else mesh.vertices
        normals = mesh.local_normals if use_local else mesh.normals
        if not positions or not mesh.indices:
            continue
        path = (texture or mesh.texture or "").replace("\\", "/").lower()
        if tint:
            # ``HCLR`` is stored as R,G,B,A bytes, so the little-endian word is
            # R | G<<8 | B<<16.  The suffix is written in the usual #rrggbb
            # order, which means the low byte is red, not blue.
            path = (f"{path}#{tint & 0xFF:02x}"
                    f"{(tint >> 8) & 0xFF:02x}{(tint >> 16) & 0xFF:02x}")
        target = c3m.Mesh(mesh.name, path)
        for index, pos in enumerate(positions):
            uv = mesh.uvs[index] if index < len(mesh.uvs) else (0.0, 0.0)
            if flip_v:
                uv = (uv[0], 1.0 - uv[1])
            if uv_offset != (0.0, 0.0):
                uv = (uv[0] + uv_offset[0], uv[1] + uv_offset[1])
                uv = (uv[0] % 1.0, min(1.0, max(0.0, uv[1])))
            normal = (normals[index] if index < len(normals)
                      else (0.0, 0.0, 1.0))
            target.vertices.append((
                (pos[0] + offset[0], pos[1] + offset[1], pos[2] + offset[2]),
                uv, normal,
                (bone, c3m.UNUSED_BONE, c3m.UNUSED_BONE, c3m.UNUSED_BONE),
                (255, 0, 0, 0)))
        target.indices.extend(mesh.indices)
        if mesh.alpha_blend:
            target.flags |= c3m.MESH_FLAG_ALPHA_BLEND
        if mesh.alpha_test:
            target.flags |= c3m.MESH_FLAG_ALPHA_TEST
        if mesh.two_sided:
            target.flags |= c3m.MESH_FLAG_TWO_SIDED
        if mesh.unlit:
            target.flags |= c3m.MESH_FLAG_UNLIT
        if (mode == BUILD_MODE_EXPERIMENTAL_CLUSTER
                and triangle_budget
                and target.triangle_count > triangle_budget):
            target = c3m.decimate(target, triangle_budget)
        character.meshes.append(target)
        added += 1
    return added


def appearance_key(form) -> str:
    """The parts of an ``NPC_`` that change its face, as a stable string.

    Two settlers can wear the same outfit and still need different assets, so
    the asset key carries this alongside the body model.
    """
    parts = [str(form.hair_id), str(form.eyes_id), str(form.hair_color_id),
             "1" if form.female else "0"]
    parts.extend(str(part) for part in form.head_parts)
    return "|".join(parts)


def attach_head_parts(character, esm, npc_form, game, flip_v: bool = True,
                      stats: dict | None = None,
                      mode: str = BUILD_MODE_PRESERVE):
    """Append the hair, eyes, eyebrows/beards and hands of one actor.

    An outfit NIF carries clothing only; the head comes from
    :func:`attach_head` and everything else is named by the ``NPC_`` record.
    Returns ``character`` so the caller can chain the call.
    """
    mode = normalise_mode(mode)
    head = character.bone_index("Bip01 Head")
    if head < 0 or npc_form is None:
        return character
    world = _bind_world(character, head)
    offset = (world[0][3], world[1][3], world[2][3])
    female = bool(getattr(npc_form, "female", False))

    def model_of(form_id: int) -> str | None:
        form = esm.form(form_id) if form_id else None
        return form.model if form is not None else None

    def read(path: str):
        try:
            data, _archive, _resolved = game.read_model(path)
            return data
        except Exception as exc:
            if stats is not None:
                stats.setdefault("errors", []).append(
                    f"character part: {path}: {exc}")
            return None

    # Hair.  The NIF carries a "NoHat" and a "Hat" shell; the hat one is only
    # shown under headgear, which the runtime does not draw.  The texture is
    # neutral grey and the record's HCLR supplies the colour.
    hair = model_of(npc_form.hair_id)
    if hair:
        data = read(hair)
        if data:
            _rigid_parts(character, data, "Bip01 Head", offset,
                         HAIR_TRIANGLE_BUDGET, flip_v, only=("NoHat",),
                         tint=npc_form.hair_color_id, mode=mode)

    # Eyebrows and beards.
    for part_id in npc_form.head_parts:
        part = model_of(part_id)
        if not part:
            continue
        data = read(part)
        if data:
            _rigid_parts(character, data, "Bip01 Head", offset,
                         HEAD_PART_TRIANGLE_BUDGET, flip_v,
                         tint=npc_form.hair_color_id, mode=mode)

    # Eyes: the record only supplies the colour texture, the mesh is fixed.
    # The eye NIFs are the one part authored with the opposite V convention to
    # the head, so they must not be flipped: flipped, the sclera lands on top
    # and the upper-lid shadow on the bottom, which reads as a closed eye.
    eyes = esm.form(npc_form.eyes_id) if npc_form.eyes_id else None
    eye_texture = eyes.icon if eyes is not None else None
    for path in (EYE_MODELS_FEMALE if female else EYE_MODELS):
        data = read(path)
        if data:
            _rigid_parts(character, data, "Bip01 Head", offset,
                         EYE_TRIANGLE_BUDGET, False, texture=eye_texture,
                         use_local=True, uv_offset=EYE_UV_OFFSET, mode=mode)

    # Hands: authored in the same T-pose space as the outfit, so they need no
    # offset -- only the bone that carries them.
    for bone_name, path in zip(HAND_BONES,
                               HAND_MODELS_FEMALE if female else HAND_MODELS):
        data = read(path)
        if data:
            _rigid_parts(character, data, bone_name, (0.0, 0.0, 0.0),
                         HAND_TRIANGLE_BUDGET, flip_v, mode=mode)
    return character


def merge_meshes(character):
    """Fold meshes that share a texture into one draw.

    The head parts arrive as separate models, so an actor ends up with two eye
    meshes and sometimes two beard meshes that sample the same texture.  Every
    mesh is a draw call on the PICA200, so they are merged before the asset is
    written.  Returns ``character``.
    """
    groups: dict[str, c3m.Mesh] = {}
    order: list[str] = []
    for mesh in character.meshes:
        key = mesh.texture
        target = groups.get(key)
        if target is None:
            target = c3m.Mesh(mesh.name, key)
            groups[key] = target
            order.append(key)
        base = len(target.vertices)
        target.vertices.extend(mesh.vertices)
        target.indices.extend(base + i for i in mesh.indices)
        target.flags |= mesh.flags
    character.meshes = [groups[key] for key in order]
    return character


def convert_texture(game, raw: str, out_dir: str, max_size: int = 256,
                    tex3ds: str | None = None) -> str | None:
    """Convert one outfit texture and return its path relative to ``out_dir``.

    A ``#rrggbb`` suffix on ``raw`` asks for a tinted copy: the hair NIFs are
    authored neutral and the ``NPC_`` record colours them, so the same
    ``HairBase.dds`` has to land on disk once per hair colour.  The suffix
    becomes part of the output name, which keeps the copies apart.

    Returns ``None`` when the source is missing, which lets the caller fall back
    to an untextured character instead of failing the whole build.
    """
    import convert_textures

    normalised = (raw or "").replace("\\", "/").lower()
    if not normalised:
        return None
    tint = None
    if "#" in normalised:
        normalised, _, hexcode = normalised.partition("#")
        try:
            value = int(hexcode[:6], 16)
        except ValueError:
            value = 0
        if value:
            tint = ((value >> 16) & 0xFF, (value >> 8) & 0xFF, value & 0xFF)
    source = game.read_texture_source(normalised)
    if source is None:
        return None
    if tint is not None:
        stem, ext = os.path.splitext(source.path)
        source = convert_textures.Source(
            f"{stem}_{tint[0]:02x}{tint[1]:02x}{tint[2]:02x}{ext}",
            source.size, source.archive, source.entry, source.loose,
            source.bsa_obj)
    if tex3ds is None:
        tex3ds = convert_textures.find_tex3ds()
    # ``auto-etc1`` picks ETC1A4 for the hair, eyebrow and bandana sheets and
    # plain ETC1 for the opaque body, head and eye textures.  Forcing ETC1
    # everywhere drops the alpha channel, and the transparent border of a hair
    # sheet is black, so the whole card renders as a solid black slab.
    info = convert_textures.convert_one(
        source, out_dir, max_size, "auto-etc1", True, False, tex3ds, [],
        force_opaque=False, dilate=True, fill_padding=True, tint=tint)
    return info.get("output")


def character_key(model: str, appearance: str = "") -> str:
    """A stable, filesystem-safe name for an outfit model path.

    ``appearance`` separates two actors that wear the same outfit but have
    different hair, eyes or head parts: without it every settler in Goodsprings
    would share one face.
    """
    base = os.path.basename((model or "").replace("\\", "/")).lower()
    stem = os.path.splitext(base)[0]
    cleaned = "".join(ch if ch.isalnum() or ch in "-_" else "_"
                      for ch in stem)
    cleaned = cleaned or "character"
    if appearance:
        digest = hashlib.sha1(appearance.encode("utf-8")).hexdigest()[:4]
        cleaned = f"{cleaned}_{digest}"
    return cleaned


# ---- batch conversion -------------------------------------------------------

def collect_actor_ids(esm, cells) -> list[int]:
    """Every ``NPC_``/``CREA`` base FormID the given cells place.

    Accepts both the converter's ``Cell`` (``.actors`` of ``Ref`` with
    ``.base_id``) and the runtime's ``GameCell`` (``.npcs`` of ``GameNpc`` with
    ``.base_form_id``), so the same helper serves both pipelines.
    """
    seen: list[int] = []
    known: set[int] = set()
    for cell in cells:
        refs = getattr(cell, "actors", None)
        if refs is None:
            refs = getattr(cell, "npcs", ())
        for ref in refs:
            base_id = getattr(ref, "base_id", None)
            if base_id is None:
                base_id = getattr(ref, "base_form_id", 0)
            if not base_id or base_id in known:
                continue
            form = esm.form(base_id)
            if form is None or not form.is_actor:
                continue
            known.add(base_id)
            seen.append(base_id)
    return seen


def build_all(esm, game, out: str, base_ids, max_texture: int = 128,
              triangle_budget: int = DEFAULT_TRIANGLE_BUDGET,
              tex3ds: str | None = None,
              stats: dict | None = None,
              mode: str = BUILD_MODE_PRESERVE) -> list[tuple[int, str]]:
    """Write ``characters/<key>.c3m`` for every actor body plus the index.

    ``mode="preserve"`` is the default and never decimates.  An asset that is
    too large for the runtime is reported as an error and not written.
    ``mode="experimental-cluster"`` opts into the vertex-cluster path; every
    output is validated before it is indexed, and a failure is an error rather
    than a silent fallback to the source mesh.
    """
    import character_index

    mode = normalise_mode(mode)
    if stats is not None:
        stats["mode"] = mode
        stats["deformation_preserving_simplification"] = False
        stats["capabilities"] = {
            "skinned_inspection": True,
            "c3m_conversion": True,
            "deformation_preserving_simplification": False,
        }
        stats.setdefault("validated", 0)
        stats.setdefault("review", [])
        stats["triangle_budget"] = (triangle_budget
                                    if mode == BUILD_MODE_EXPERIMENTAL_CLUSTER
                                    else None)
        if (mode == BUILD_MODE_PRESERVE
                and triangle_budget != DEFAULT_TRIANGLE_BUDGET):
            stats.setdefault("warnings", []).append(
                "character triangle budget is ignored in preserve mode")

    bodies: dict[str, tuple[str, str | None, bool, int]] = {}
    links: list[tuple[int, str]] = []
    for base_id in base_ids:
        form = esm.form(base_id)
        if form is None or not form.is_actor:
            continue
        body, skeleton = body_model(esm, form)
        if not body:
            continue
        # Only a humanoid gets the shared human head; a raven or a bighorner
        # already carries its own skull in its body mesh.
        humanoid = form.signature == "NPC_"
        key = character_key(body, appearance_key(form) if humanoid else "")
        bodies.setdefault(key, (body, skeleton, humanoid, base_id))
        links.append((base_id, key))
    if not bodies:
        return []

    char_dir = os.path.join(out, "characters")
    os.makedirs(char_dir, exist_ok=True)
    # One head model per gender serves every actor, so each is read once.
    head_data = {}
    for female, path in ((False, HEAD_MODEL), (True, HEAD_MODEL_FEMALE)):
        try:
            head_data[female] = game.read_model(path)[0]
        except Exception as exc:
            if stats is not None:
                stats.setdefault("errors", []).append(
                    f"character head: {path}: {exc}")
    written = 0
    ready: set[str] = set()
    for key, (body, skeleton, humanoid, base_id) in sorted(bodies.items()):
        try:
            body_data, _archive, _resolved = game.read_model(body)
        except Exception as exc:
            if stats is not None:
                stats.setdefault("errors", []).append(
                    f"character {key}: {body}: {exc}")
            continue
        skeleton_data = None
        if skeleton:
            try:
                skeleton_data, _a, _r = game.read_model(skeleton)
            except Exception:
                skeleton_data = None
        try:
            built = build_character(body_data, skeleton_data,
                                    triangle_budget=triangle_budget,
                                    mode=mode)
        except Exception as exc:
            if stats is not None:
                stats.setdefault("errors", []).append(
                    f"character {key}: {type(exc).__name__}: {exc}")
            continue
        npc_form = esm.form(base_id)
        female = bool(getattr(npc_form, "female", False))
        if humanoid and head_data.get(female):
            try:
                attach_head(built, head_data[female], mode=mode)
            except Exception as exc:
                if stats is not None:
                    stats.setdefault("errors", []).append(
                        f"character {key}: head: {type(exc).__name__}: {exc}")
        if humanoid:
            try:
                attach_head_parts(built, esm, npc_form, game, stats=stats,
                                  mode=mode)
            except Exception as exc:
                if stats is not None:
                    stats.setdefault("errors", []).append(
                        f"character {key}: parts: {type(exc).__name__}: {exc}")
        for mesh in built.meshes:
            try:
                rel = convert_texture(game, mesh.texture, out, max_texture,
                                      tex3ds)
            except Exception:
                rel = None
            if rel:
                mesh.texture = rel.replace("\\", "/")
        merge_meshes(built)
        # Validate the object before writing, then read the written file back
        # and validate that too.  The runtime rejects the whole asset on any of
        # these failures, so this is a hard error, never a silent skip.
        validation = c3m.validate_character(built)
        if validation["status"] != "passed":
            if stats is not None:
                stats.setdefault("errors", []).append(
                    f"character {key}: invalid C3M ({mode}): "
                    + "; ".join(validation["errors"][:6]))
                stats.setdefault("review", []).append({
                    "key": key,
                    "mode": mode,
                    "reason": "C3M validation failed before write",
                    "errors": validation["errors"],
                })
            continue
        path = os.path.join(char_dir, key + ".c3m")
        try:
            c3m.write_c3m(path, built)
        except Exception as exc:
            if stats is not None:
                stats.setdefault("errors", []).append(
                    f"character {key}: write: {exc}")
            continue
        written_validation = c3m.validate_c3m_file(path)
        if written_validation["status"] != "passed":
            try:
                os.remove(path)
            except OSError:
                pass
            if stats is not None:
                stats.setdefault("errors", []).append(
                    f"character {key}: written C3M failed validation: "
                    + "; ".join(written_validation["errors"][:6]))
                stats.setdefault("review", []).append({
                    "key": key,
                    "mode": mode,
                    "reason": "written C3M failed validation",
                    "errors": written_validation["errors"],
                })
            continue
        written += 1
        ready.add(key)
        if stats is not None:
            stats["triangles"] = stats.get("triangles", 0) + built.triangle_count
            stats["vertices"] = stats.get("vertices", 0) + built.vertex_count
            stats["validated"] = stats.get("validated", 0) + 1
    # Only index the assets that actually landed on disk.  A row pointing at a
    # missing file would make the runtime retry the SD read every frame.
    links = [(base_id, key) for base_id, key in links if key in ready]
    character_index.write(os.path.join(out, "characters.idx"), links)
    if stats is not None:
        stats["assets"] = written
        stats["actors"] = len(links)
    print(f"characters: {written} assets for {len(links)} actors")
    return links
