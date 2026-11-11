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

#define WORLD_NEAR_RADIUS 1
/* LOD blocks are 4x4 cells.  Radius 2 keeps a 20x20-cell carpet resident so
 * the horizon stays filled even without fog; the blocks are cheap (~25 KiB
 * each at 24 bytes/vertex). */
#define WORLD_LOD_RADIUS 2
#define WORLD_MAX_RESIDENT 32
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
    bool lod_file;      /* ring cell loaded from cells/<gx>_<gy>.lod.f3m */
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
const G5mCell* world_find_cell(int gx, int gy);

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
