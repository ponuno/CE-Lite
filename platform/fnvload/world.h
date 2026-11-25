#ifndef FNVLOAD_WORLD_H
#define FNVLOAD_WORLD_H

#include <3ds.h>
#include <citro3d.h>
#include <stdbool.h>
#include <stddef.h>

#include "render_f3m.h"
#include "game_data.h"

#ifdef __cplusplus
extern "C" {
#endif

/* Playable bubble: Manhattan radius 1 (5 cells) is loaded with full terrain
 * (.lod.f3m at worst) and collision.  BUGS B-06: the four diagonal cells are
 * one grid step away but are not in that plus shape, so walking across a cell
 * corner used to enter a horizon cell with no .game data and the capsule gate
 * stopped at "WAITING FOR CELL".  They are now part of the collision ring. */
#define WORLD_NEAR_RADIUS 1
/* Collision ring: Chebyshev radius 1 (the 3x3 block around the eye).  The
 * orthogonal cells use .lod geometry; the diagonals stay cheap .far geometry
 * plus their .game sidecar, which is all the movement gate needs. */
#define WORLD_COLLISION_RADIUS 1
/* Horizon ring: Chebyshev distance 2 around the centre, loaded from the
 * decimated cells/<gx>_<gy>.far.f3m so buildings and trees stay visible out
 * to ~12,000 units instead of popping in at the ring edge. */
#define WORLD_FAR_RADIUS 2
/* Keep this much linear memory free before starting a horizon cell, so the
 * near ring can always upgrade to a full cell.  While a loading screen is up
 * there is no gameplay to protect, so the reserve shrinks and the horizon is
 * filled before the player is allowed in (see world_set_loading_mode). */
#define WORLD_FAR_RESERVE (2u * 1024u * 1024u)
#define WORLD_FAR_RESERVE_LOADING (512u * 1024u)
/* LOD blocks are 4x4 cells.  Radius 1 keeps a 12x12-cell carpet resident,
 * which already reaches far past the 5x5-cell horizon ring.  Radius 2 (25
 * blocks, 20x20 cells) was pure heap pressure for scenery that the far ring
 * and fog already hide. */
#define WORLD_LOD_RADIUS 1
#define WORLD_MAX_RESIDENT 40
#define WORLD_MAX_LOD 32

/* Per-cell world catalog (W5M1, see tools/assets/world_index.py). */
typedef struct
{
    int gx, gy;
    float min[3], max[3];
    u32 flags;
} WorldIndexCell;

typedef struct
{
    int bx, by;
    float min[3], max[3];
    u32 flags;
} WorldIndexLod;

typedef struct
{
    bool loaded;
    bool failed;
    bool loading;       /* incremental load in progress; not drawn yet */
    bool collision;     /* horizon geometry also carries its .game sidecar */
    bool game_attempted;/* .game read already tried for a resident far cell */
    int tier;           /* 0 full, 1 ring LOD, 2 horizon (see world.c) */
    int gx, gy;
    F3mCell meta;
    F3mCell render;
    G5mScene* scene;
} WorldCellSlot;

typedef struct
{
    bool loaded;
    bool failed;
    int bx, by;
    F3mCell meta;
    F3mCell render;
} WorldLodSlot;

#define WORLD_CELL_SCENE 0x4
#define WORLD_CELL_GAME  0x8
#define WORLD_LOD_SCENE  0x1

bool world_load(const char* dir);
void world_free(void);
bool world_loaded(void);
int world_cell_count(void);
int world_lod_count(void);
int world_resident_count(void);
/* How much of the near ring around ``eye`` is resident.  ``wanted`` counts the
 * index cells inside WORLD_NEAR_RADIUS, ``ready`` how many of those are
 * loaded.  The loading screen drives world_update() until they match. */
void world_progress(const float eye[3], int* wanted, int* ready);
/* Full admission window: the 3x3 collision ring, the Chebyshev-2 horizon ring
 * and the LOD carpet blocks around ``eye``.  The loading screen keeps the
 * player out until every one of them is resident, so a transition never drops
 * them into a half-built world. */
void world_window_progress(const float eye[3], int* cells_wanted,
                           int* cells_ready, int* lod_wanted, int* lod_ready);
bool world_window_ready(const float eye[3]);
/* Smaller admission test used when the capsule gate stops at a cell border:
 * the 3x3 collision ring around the eye, without waiting for the horizon and
 * the LOD carpet. */
void world_collision_progress(const float eye[3], int* wanted, int* ready);
bool world_collision_ready(const float eye[3]);
/* 0 full, 1 ring LOD, 2 horizon (.far, collision-only for diagonals), -1 when
 * no variant of this grid cell is resident. */
int world_cell_tier(int gx, int gy);
/* Fast mode while a loading screen is up: larger per-update budgets and a
 * smaller horizon reserve.  No effect on gameplay once switched off. */
void world_set_loading_mode(bool enabled);
/* Nearest living actor across the resident cells; false when none is loaded.
 * ``out_pos`` receives its feet position, ``out_form_id`` its form id. */
bool world_nearest_npc(const float eye[3], float out_pos[3], u32* out_form_id);
/* Same walk, but only actors whose base form the caller accepts.  Used by the
 * autoplay talk mode so it walks to someone with an imported conversation
 * instead of the nearest raven. */
typedef bool (*WorldNpcFilter)(u32 base_form_id, void* user);
bool world_nearest_npc_filtered(const float eye[3], float out_pos[3],
                                u32* out_form_id, WorldNpcFilter accept,
                                void* user);
int world_resident_lod_count(void);
/* Vertex + index bytes owned by the resident cells and LOD blocks. */
size_t world_resident_gpu_bytes(void);
const WorldIndexCell* world_index_cell(int index);
const WorldIndexCell* world_index_cell_at(int gx, int gy);
const float* world_spawn(void);
float world_spawn_yaw(void);
int world_center_gx(void);
int world_center_gy(void);

/* Streaming: unload far cells and load at most one new cell per call. */
void world_update(const float eye[3]);
/* frametrace.txt enables per-pass GPU syncs/lines for hardware hang triage. */
bool world_trace_enabled(void);
void world_draw(C3D_RenderTarget* target, const float eye[3],
                float yaw_deg, float pitch_deg);

/* Collision source over resident cells (see collision_set_cell_source). */
/* Capsule admission gate: false when the next step would leave the loaded
 * collision set.  ``world_block_reason`` is 0 when clear, 1 when a neighbour
 * cell is not resident yet, 2 at the edge of the dataset. */
bool world_move_allowed(float x, float y);
int world_block_reason(void);

const G5mCell* world_find_cell(int gx, int gy);

/* Authored loot records, searched across the resident cells.  NULL when the
 * reference is not resident (or the cell was built without item data). */
const G5mContainer* world_find_container(u32 form_id);
const G5mNpc* world_find_npc(u32 form_id);

/* Door interaction across resident (non-LOD) cells.  ``out_cell`` receives the
 * cell that owns the door, which is needed to resolve same-cell links. */
const G5mDoor* world_find_door(const float eye[3], float yaw, float pitch,
                               float max_dist, float* out_distance,
                               const G5mCell** out_cell);

/* Interior catalog: convert_world writes interiors/<formid>.f3m + .game. */
bool world_interior_paths(u32 form_id, char* scene, size_t scene_size,
                          char* game, size_t game_size);
/* Drop every resident cell/LOD block but keep the index (used when entering an
 * interior so the two scenes never compete for linear memory). */
void world_release_cells(void);
/* Draw one interior cell without sky/LOD (opaque, then transparent). */
void world_draw_interior(C3D_RenderTarget* target, F3mCell* cell,
                         const float eye[3], float yaw_deg, float pitch_deg);

/* Free-fly mode for assets/streaming tests (worldonly.txt). */
int world_run(const char* dir, int max_frames);

/* Force .game collision loading on/off.  Free-fly keeps it off while
 * streaming and turns it on only to snap the spawn onto the terrain. */
void world_set_game_data(bool enabled);

#ifdef __cplusplus
}
#endif

#endif
