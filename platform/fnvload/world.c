/* M5 world catalog and per-cell streaming.
 *
 * convert_world.py writes world.idx plus cells/<gx>_<gy>.f3m/.game and
 * lod/<bx>_<by>.f3m.  This module keeps a small ring of nearby cells and LOD
 * blocks resident, unloads the rest and shares textures through render_f3m's
 * path-keyed cache.
 */

#include <3ds.h>
#include <citro3d.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <math.h>

#include "plat.h"
#include "render_f3m.h"
#include "game_data.h"
#include "world.h"
#include "item_catalog.h"
#include "collision.h"
#include "interact.h"
#include "event_log.h"
#include "tex_pack.h"

#define WORLD_INDEX_MAGIC "W5M1"
#define WORLD_INDEX_VERSION 1
#define WORLD_CELL_SIZE 4096.0f
#define WORLD_LOD_CELLS 4
/* Keep the current ring until the camera is this far inside the next cell.
 * Without it a player standing on a grid line swaps 2 cells back and forth
 * every frame. */
#define WORLD_CELL_HYSTERESIS 512.0f
/* Mesh loads are spread over frames: stay under this much main-thread time
 * per world_update(), but always make progress on at least one mesh. */
#define WORLD_LOAD_BUDGET_US 4000
#define WORLD_LOAD_MAX_STEPS 8
/* The LOD carpet is a coarse heightfield built from the LOD heightmap, not
 * from the streamed cells' LAND records.  Measured against the real terrain
 * over the WastelandNV region it sits a median 63 units below it but reaches
 * 24 units above, so at the player's feet the carpet wins the depth test and
 * paints its 64x64 texture (256 units per texel) over the ground.  Sinking
 * every LOD block by this much keeps the carpet strictly below the cells; at
 * the ring edge (~8000 units) it subtends 0.4 degrees, well inside the LOD's
 * own error.  lodbias.txt overrides it, 0 disables the sink. */
#define WORLD_LOD_SINK 48.0f
/* How far ahead of the camera the next cells are prioritised, in seconds of
 * current motion. */
#define WORLD_PREFETCH_SECONDS 3.0f
/* The cell the camera is walking into is streamed as a full cell, not as its
 * LOD version, so crossing the boundary does not have to unload and reload
 * it.  It is chosen by direction of travel, not by distance to the boundary:
 * the ring fills the neighbours as LOD immediately, so a distance trigger
 * would always arrive too late and force an upgrade. */
/* Below this speed the camera counts as standing still and nothing is
 * prefetched. */
#define WORLD_PREFETCH_MIN_SPEED 20.0f
/* How much more dominant the other axis has to be before the prefetch target
 * switches to it.  Without this a diagonal walk flips the target between two
 * neighbours every few frames. */
#define WORLD_TARGET_AXIS_HYSTERESIS 1.5f
/* Full cells are ~3.4 MB each and the heap is 20 MiB, so at most this many
 * may be resident at once.  The centre and the prefetch target always are;
 * an older full cell is evicted to make room for a new one. */
#define WORLD_MAX_FULL 3

static WorldIndexCell* s_cells;
static int s_cell_count;
static WorldIndexLod* s_lods;
static int s_lod_count;
/* Dataset rectangle from world.idx.  Outside it there is no collision source:
 * movement must stop at the edge instead of falling into empty space. */
static int s_grid_min_gx, s_grid_min_gy;
static int s_grid_max_gx, s_grid_max_gy;
static int s_grid_valid;
static unsigned long long s_block_last_ticks;
static int s_block_reason;
static WorldCellSlot s_resident[WORLD_MAX_RESIDENT];
static WorldLodSlot s_lod_resident[WORLD_MAX_LOD];
static char s_dir[512];
static char s_texture_root[512];
static char s_tex_root_full[640];
static char s_cell_dir[256];
static char s_lod_dir[256];
/* Isolate a hardware GPU hang: frametrace.txt logs every draw pass and
 * syncs after it; nosky/nolod/nocells skip one part of the world. */
static bool s_dbg_ready;
static bool s_dbg_trace;
static bool s_dbg_no_sky;
static bool s_dbg_no_lod;
static bool s_dbg_no_cells;
static bool s_dbg_no_fog;
static bool s_dbg_trans_depth;
/* Fog is off by default: New Vegas uses a very light aerial haze, not a
 * fog wall.  sdmc:/3ds/fnv/fog.txt opts in (nofog.txt still forces it off). */
static bool s_dbg_fog;
/* lodfar.txt: drop LOD blocks whose nearest bounding-box point is beyond this
 * many world units.  Exponential fog (density 0.00006, gradient 1.4) leaves
 * under 5% of the surface colour past 25,000 units, so those blocks cost
 * triangles to paint a flat fog colour.  0 disables the cut. */
static float s_lod_far;
/* lodbias.txt: how far to sink the LOD carpet below the streamed cells. */
static float s_lod_sink = WORLD_LOD_SINK;
/* Free-fly only needs collision data when worldgame.txt is present; reading
 * every cell's .game costs ~80 ms and hundreds of KiB that the fly camera
 * never uses. */
static bool s_want_game;
static int s_game_override = -1;   /* -1 = worldgame.txt, 0/1 = forced */
/* Loading-screen mode: no gameplay is running, so the loader may spend a
 * larger slice of the frame and dip into the near-cell reserve to fill the
 * horizon before the player is admitted. */
static bool s_loading_mode;
/* Cell the camera is walking into, always Manhattan distance 1 from the
 * centre so it is inside the resident ring. */
static int s_target_gx;
static int s_target_gy;
static bool s_target_valid;
/* Cell the camera is actually standing in.  It can differ from the centre
 * while the hysteresis is waiting, and it must never be unloaded or evicted:
 * that is what made buildings vanish from under the player. */
static int s_eye_gx;
static int s_eye_gy;
static bool s_eye_valid;
/* Which axis the target was last chosen on, so a diagonal walk does not flip
 * it between two neighbours every few frames. */
static int s_target_axis;

static bool world_debug_file(const char* name)
{
    char path[128];
    snprintf(path, sizeof path, "sdmc:/3ds/fnv/%s", name);
    FILE* f = fopen(path, "rb");
    if (!f) return false;
    fclose(f);
    return true;
}

static void world_debug_flags(void)
{
    if (s_dbg_ready) return;
    s_dbg_ready = true;
    s_dbg_trace = world_debug_file("frametrace.txt");
    s_dbg_no_sky = world_debug_file("nosky.txt");
    s_dbg_no_lod = world_debug_file("nolod.txt");
    s_dbg_no_cells = world_debug_file("nocells.txt");
    s_dbg_no_fog = world_debug_file("nofog.txt");
    s_dbg_trans_depth = world_debug_file("transdepth.txt");
    s_dbg_fog = world_debug_file("fog.txt");
    {
        FILE* lf = fopen("sdmc:/3ds/fnv/lodfar.txt", "rb");
        if (lf)
        {
            float d = 0.0f;
            if (fscanf(lf, "%f", &d) == 1 && d > 0.0f)
                s_lod_far = d;
            fclose(lf);
        }
    }
    s_want_game = s_game_override >= 0 ? (s_game_override != 0)
                                      : world_debug_file("worldgame.txt");
    {
        FILE* bf = fopen("sdmc:/3ds/fnv/lodbias.txt", "rb");
        if (bf)
        {
            float d = 0.0f;
            if (fscanf(bf, "%f", &d) == 1 && d >= 0.0f)
                s_lod_sink = d;
            fclose(bf);
        }
    }
    if (s_dbg_trace || s_dbg_no_sky || s_dbg_no_lod || s_dbg_no_cells ||
        s_dbg_no_fog || s_dbg_fog || s_want_game || s_lod_far > 0.0f ||
        s_lod_sink != WORLD_LOD_SINK)
        plat_log("world: debug sky=%d lod=%d cells=%d fog=%d trace=%d "
                 "game=%d lodfar=%.0f lodbias=%.0f\n", !s_dbg_no_sky,
                 !s_dbg_no_lod, !s_dbg_no_cells, s_dbg_fog && !s_dbg_no_fog,
                 s_dbg_trace, s_want_game, (double)s_lod_far,
                 (double)s_lod_sink);
}

bool world_trace_enabled(void)
{
    world_debug_flags();
    return s_dbg_trace;
}

/* Free-fly keeps .game loading off while streaming, but the spawn needs the
 * terrain height once to place the camera above ground.  Forced on during the
 * warm-up frames, then off again. */
void world_set_game_data(bool enabled)
{
    s_game_override = enabled ? 1 : 0;
    s_want_game = enabled;
}

void world_set_loading_mode(bool enabled);

static void trace_sync(const char* label)
{
    if (!s_dbg_trace) return;
    C3D_FrameSync();
    plat_log("world: trace %s\n", label);
}

static float s_spawn[3];
static float s_spawn_yaw;
static int s_center_gx, s_center_gy;
static bool s_center_valid;
static float s_prev_eye[3];
static bool s_prev_eye_valid;
static float s_vel[2];
static bool s_loaded;

void world_set_loading_mode(bool enabled)
{
    s_loading_mode = enabled;
    if (enabled)
    {
        /* A teleport or door transition produces a huge apparent velocity on
         * the next update; do not let it steer the prefetch target. */
        s_prev_eye_valid = false;
        s_vel[0] = s_vel[1] = 0.0f;
        s_target_valid = false;
        s_target_axis = 0;
    }
}

typedef struct
{
    FILE* f;
    const char* path;
    bool error;
} WorldReader;

static bool rd(WorldReader* r, void* out, size_t size)
{
    if (r->error) return false;
    if (fread(out, 1, size, r->f) != size)
    {
        plat_log("world: %s: truncated at %ld\n", r->path, ftell(r->f));
        r->error = true;
        return false;
    }
    return true;
}

static u32 rd_u32(WorldReader* r)
{
    u32 value = 0;
    rd(r, &value, 4);
    return value;
}

static int rd_i32(WorldReader* r)
{
    int value = 0;
    rd(r, &value, 4);
    return value;
}

static float rd_f32(WorldReader* r)
{
    float value = 0.0f;
    rd(r, &value, 4);
    return value;
}

static bool rd_string(WorldReader* r, char* out, size_t size)
{
    u32 len = rd_u32(r);
    if (r->error || len >= size)
    {
        r->error = true;
        return false;
    }
    if (!rd(r, out, len)) return false;
    out[len] = 0;
    return true;
}

static void join_path(char* out, size_t size, const char* dir,
                      const char* rel)
{
    size_t n = strlen(dir);
    bool slash = n > 0 && dir[n - 1] == '/';
    snprintf(out, size, "%s%s%s", dir, slash ? "" : "/", rel);
}

/* Cell file variants: 0 = full cell, 1 = ring LOD (.lod.f3m, authored
 * *_lod.nif props plus the full terrain), 2 = horizon (.far.f3m, decimated
 * props only, no terrain). */
#define WORLD_TIER_FULL 0
#define WORLD_TIER_LOD 1
#define WORLD_TIER_FAR 2

static const char* tier_suffix(int tier)
{
    if (tier == WORLD_TIER_LOD) return ".lod";
    if (tier == WORLD_TIER_FAR) return ".far";
    return "";
}

static void cell_paths(int gx, int gy, int tier, char* scene, size_t scene_size,
                       char* game, size_t game_size)
{
    char rel[512];
    snprintf(rel, sizeof rel, "%s%d_%d%s.f3m", s_cell_dir, gx, gy,
             tier_suffix(tier));
    join_path(scene, scene_size, s_dir, rel);
    snprintf(rel, sizeof rel, "%s%d_%d.game", s_cell_dir, gx, gy);
    join_path(game, game_size, s_dir, rel);
}

static void lod_path(int bx, int by, char* out, size_t size)
{
    char rel[512];
    snprintf(rel, sizeof rel, "%s%d_%d.f3m", s_lod_dir, bx, by);
    join_path(out, size, s_dir, rel);
}

static WorldCellSlot* find_slot(int gx, int gy)
{
    for (int i = 0; i < WORLD_MAX_RESIDENT; ++i)
        if ((s_resident[i].loaded || s_resident[i].failed ||
             s_resident[i].loading) &&
            s_resident[i].gx == gx && s_resident[i].gy == gy)
            return &s_resident[i];
    return NULL;
}

static WorldCellSlot* find_loading_slot(void)
{
    for (int i = 0; i < WORLD_MAX_RESIDENT; ++i)
        if (s_resident[i].loading) return &s_resident[i];
    return NULL;
}

/* A slot of a specific tier for this grid cell (loaded or currently loading). */
static WorldCellSlot* find_tier_slot(int gx, int gy, int tier)
{
    for (int i = 0; i < WORLD_MAX_RESIDENT; ++i)
    {
        WorldCellSlot* slot = &s_resident[i];
        if ((slot->loaded || slot->loading) && slot->tier == tier &&
            slot->gx == gx && slot->gy == gy)
            return slot;
    }
    return NULL;
}

/* True when a full-detail variant of this cell is resident or arriving. */
static bool full_slot_pending(int gx, int gy)
{
    return find_tier_slot(gx, gy, WORLD_TIER_FULL) != NULL;
}

static WorldCellSlot* free_slot(void)
{
    for (int i = 0; i < WORLD_MAX_RESIDENT; ++i)
        if (!s_resident[i].loaded && !s_resident[i].failed &&
            !s_resident[i].loading)
            return &s_resident[i];
    return NULL;
}

static void unload_slot(WorldCellSlot* slot)
{
    if (!slot) return;
    if (slot->loading)
    {
        plat_log("world: abort load %d,%d (linear free %u)\n",
                 slot->gx, slot->gy, (unsigned)linearSpaceFree());
        event_log_write(EVT_STREAM, "event=stream_abort gx=%d gy=%d",
                        slot->gx, slot->gy);
        f3m_cell_load_abort(&slot->render);
    }
    else if (slot->loaded)
    {
        plat_log("world: unload %d,%d (linear free %u)\n", slot->gx, slot->gy,
                 (unsigned)linearSpaceFree());
        event_log_write(EVT_STREAM,
                        "event=stream_unload gx=%d gy=%d lod=%d linear_free=%u",
                        slot->gx, slot->gy, slot->tier,
                        (unsigned)linearSpaceFree());
        f3m_unload_cell(&slot->render);
    }
    if (slot->scene) game_data_scene_free(slot->scene);
    memset(slot, 0, sizeof *slot);
}

static WorldLodSlot* find_lod_slot(int bx, int by)
{
    for (int i = 0; i < WORLD_MAX_LOD; ++i)
        if ((s_lod_resident[i].loaded || s_lod_resident[i].failed) &&
            s_lod_resident[i].bx == bx && s_lod_resident[i].by == by)
            return &s_lod_resident[i];
    return NULL;
}

static WorldLodSlot* free_lod_slot(void)
{
    for (int i = 0; i < WORLD_MAX_LOD; ++i)
        if (!s_lod_resident[i].loaded && !s_lod_resident[i].failed)
            return &s_lod_resident[i];
    return NULL;
}

static void unload_lod_slot(WorldLodSlot* slot)
{
    if (!slot) return;
    if (slot->loaded) f3m_unload_cell(&slot->render);
    memset(slot, 0, sizeof *slot);
}

static int count_full_slots(void);
static bool make_room_for(size_t need);
static int floor_div(int value, int divisor);
static bool is_center_cell(int gx, int gy);
static bool is_eye_cell(int gx, int gy);
static bool is_target_cell(int gx, int gy);

/* Distance from the camera to a cell's square, 0 when inside it. */
static float eye_cell_distance(const float eye[3], int gx, int gy)
{
    float x0 = (float)gx * WORLD_CELL_SIZE;
    float y0 = (float)gy * WORLD_CELL_SIZE;
    float x1 = x0 + WORLD_CELL_SIZE;
    float y1 = y0 + WORLD_CELL_SIZE;
    float dx = 0.0f, dy = 0.0f;
    if (eye[0] < x0) dx = x0 - eye[0];
    else if (eye[0] > x1) dx = eye[0] - x1;
    if (eye[1] < y0) dy = y0 - eye[1];
    else if (eye[1] > y1) dy = eye[1] - y1;
    return sqrtf(dx * dx + dy * dy);
}

/* Chebyshev distance between a cell and the camera/centre cell. */
static int cheb_from(int gx, int gy, int cx, int cy)
{
    int dx = gx - cx;
    int dy = gy - cy;
    if (dx < 0) dx = -dx;
    if (dy < 0) dy = -dy;
    return dx > dy ? dx : dy;
}

/* True when this grid cell is inside the movement-collision bubble: the
 * orthogonal plus shape always is, and the four diagonals are too (they are
 * cheap .far geometry and need their .game sidecar for the capsule gate). */
static bool in_collision_ring(int gx, int gy)
{
    int cx = s_eye_valid ? s_eye_gx : s_center_gx;
    int cy = s_eye_valid ? s_eye_gy : s_center_gy;
    if (cheb_from(gx, gy, cx, cy) <= WORLD_COLLISION_RADIUS)
        return true;
    return s_center_valid &&
           cheb_from(gx, gy, s_center_gx, s_center_gy) <= WORLD_COLLISION_RADIUS;
}

/* Begin streaming one cell.  Only the F3M header (and its bounds) is read
 * here; meshes arrive in step_load_slot() over the next frames, so a boundary
 * crossing does not stall the render thread for a whole cell. */
static bool start_load_slot(WorldCellSlot* slot, int gx, int gy, int tier)
{
    char scene_path[640], game_path[640];
    cell_paths(gx, gy, tier, scene_path, sizeof scene_path,
               game_path, sizeof game_path);
    slot->gx = gx;
    slot->gy = gy;
    slot->loading = false;
    slot->tier = tier;
    /* A diagonal neighbour is rendered from the decimated horizon mesh, but
     * the capsule must still stand on its .game collision. */
    slot->collision = (tier == WORLD_TIER_FAR) && in_collision_ring(gx, gy);
    if (!f3m_load_cell_file(scene_path, s_dir, &slot->meta))
    {
        if (tier != WORLD_TIER_FULL)
        {
            /* Variant missing: fall back to the full cell, but keep the ring
             * role flag so world_update does not reload it every frame. */
            cell_paths(gx, gy, WORLD_TIER_FULL, scene_path, sizeof scene_path,
                       game_path, sizeof game_path);
            if (!f3m_load_cell_file(scene_path, s_dir, &slot->meta))
            {
                slot->failed = true;
                return false;
            }
            /* Full geometry as the fallback for a missing ring variant keeps
             * its collision role; clearing it here left diagonal neighbours
             * without .game data. */
            slot->collision = in_collision_ring(gx, gy);
        }
        else
        {
            slot->failed = true;
            return false;
        }
    }
    size_t need = (size_t)slot->meta.size + 512u * 1024u;
    /* Only the cell under the player (eye/centre) may evict the loaded
     * horizon/LOD window to become full.  A prefetch target that merely fits
     * is welcome; one that would push the window out waits until the player
     * actually crosses into it.  Optional horizon/LOD loads never evict. */
    bool essential;
    if (tier == WORLD_TIER_FULL)
        essential = is_eye_cell(gx, gy) || is_center_cell(gx, gy);
    else
        essential = in_collision_ring(gx, gy);
    /* A prefetched target that is already within ~700 units of the camera is
     * the house the player is walking up to.  Let it become full even if that
     * costs horizon/LOD residency; otherwise the close-up building stays at
     * LOD and looks broken. */
    if (!essential && tier == WORLD_TIER_FULL && is_target_cell(gx, gy) &&
        s_prev_eye_valid && eye_cell_distance(s_prev_eye, gx, gy) < 700.0f)
        essential = true;
    if (linearSpaceFree() < need && essential)
    {
        /* The full cell under the player is more important than horizon
         * scenery.  BUGS B-06: this used to defer forever while 25 resident
         * cells held the heap, so the eye/target cell stayed at LOD and the
         * gate stopped the player. */
        make_room_for(need);
    }
    if (linearSpaceFree() < need)
    {
        if (tier == WORLD_TIER_FULL && !essential)
        {
            /* Optional target prefetch: keep the window intact and try again
             * later.  Log rarely; do not flood events.log every frame. */
            static unsigned long long last_optional;
            unsigned long long now = os_ticks();
            unsigned long long freq = os_tick_freq();
            if (!freq) freq = SYSCLOCK_ARM11;
            if (now - last_optional > freq * 10u)
            {
                last_optional = now;
                plat_log("world: hold full %d,%d (%ld bytes, linear free %u)\n",
                         gx, gy, slot->meta.size,
                         (unsigned)linearSpaceFree());
            }
            return false;
        }
        static unsigned long long last_defer;
        unsigned long long now = os_ticks();
        unsigned long long freq = os_tick_freq();
        if (!freq) freq = SYSCLOCK_ARM11;
        if (now - last_defer > freq * 2u)   /* at most one line per 2 s */
        {
            last_defer = now;
            plat_log("world: defer %d,%d (%ld bytes, linear free %u)\n",
                     gx, gy, slot->meta.size, (unsigned)linearSpaceFree());
        }
        event_log_write(EVT_STREAM,
                        "event=stream_defer gx=%d gy=%d lod=%d bytes=%ld "
                        "linear_free=%u",
                        gx, gy, tier, slot->meta.size,
                        (unsigned)linearSpaceFree());
        return false;
    }
    /* The worker may already be filling this exact slice; that is cheap to
     * overlap, so retry next frame instead of reading it synchronously now. */
    if (f3m_cell_prefetch_pending(slot->meta.path, (long)slot->meta.offset,
                                  (size_t)slot->meta.size))
        return false;
    if (!f3m_cell_load_begin(&slot->meta, &slot->render))
    {
        slot->failed = true;
        event_log_write(EVT_ERROR,
                        "event=stream_begin_failed gx=%d gy=%d lod=%d "
                        "linear_free=%u",
                        gx, gy, tier, (unsigned)linearSpaceFree());
        return false;
    }
    slot->loading = true;
    slot->render.grid_x = gx;
    slot->render.grid_y = gy;
    plat_log("world: stream %d,%d: %d meshes, resident %d, linear free %u\n",
             gx, gy, slot->render.mesh_count, world_resident_count(),
             (unsigned)linearSpaceFree());
    event_log_write(EVT_STREAM,
                    "event=stream_begin gx=%d gy=%d lod=%d meshes=%d "
                    "file_bytes=%ld linear_free=%u resident=%d "
                    "center=%d,%d target=%d,%d full=%d",
                    gx, gy, tier, slot->render.mesh_count,
                    slot->meta.size, (unsigned)linearSpaceFree(),
                    world_resident_count(),
                    s_center_gx, s_center_gy,
                    s_target_valid ? s_target_gx : 9999,
                    s_target_valid ? s_target_gy : 9999,
                    count_full_slots());
    return true;
}

/* Advance the active load by one mesh, or finish it.  Returns false while
 * more meshes remain. */
static bool step_load_slot(WorldCellSlot* slot)
{
    int result = f3m_cell_load_step(&slot->render);
    if (result < 0)
    {
        slot->loading = false;
        slot->failed = true;
        return false;
    }
    if (result == 0) return false;
    slot->loading = false;
    char scene_path[640], game_path[640];
    cell_paths(slot->gx, slot->gy, slot->tier, scene_path,
               sizeof scene_path, game_path, sizeof game_path);
    /* Horizon cells are scenery only, except the diagonal members of the
     * collision ring: they are rendered from .far but still need their
     * .game sidecar so the capsule can step across a cell corner. */
    if (s_want_game && (slot->tier != WORLD_TIER_FAR || slot->collision))
    {
        unsigned long long scene_start = os_ticks();
        slot->scene = game_data_read_scene(game_path);
        slot->game_attempted = true;
        unsigned long long freq = os_tick_freq();
        if (freq)
        {
            float ms = (float)((double)(os_ticks() - scene_start) * 1000.0 /
                               (double)freq);
            if (ms >= 40.0f)
                plat_log("world: slow collision %d,%d: %.0f ms\n",
                         slot->gx, slot->gy, ms);
            event_log_write(EVT_PHYSICS,
                            "event=collision_scene gx=%d gy=%d ms=%.1f "
                            "shapes=%d doors=%d dynamics=%d linear_free=%u",
                            slot->gx, slot->gy, ms,
                            slot->scene && slot->scene->cell_count > 0
                                ? slot->scene->cells[0].shape_count : 0,
                            slot->scene && slot->scene->cell_count > 0
                                ? slot->scene->cells[0].door_count : 0,
                            slot->scene && slot->scene->cell_count > 0
                                ? slot->scene->cells[0].dynamic_count : 0,
                            (unsigned)linearSpaceFree());
        }
    }
    slot->loaded = true;
    plat_log("world: load %d,%d: %d meshes%s, resident %d, linear free %u\n",
             slot->gx, slot->gy, slot->render.mesh_count,
             slot->scene ? ", collision" : ", no game data",
             world_resident_count(), (unsigned)linearSpaceFree());
    return true;
}

static bool load_lod_slot(WorldLodSlot* slot, int bx, int by)
{
    char path[640];
    /* A synchronous LOD load shares the incremental loader's mesh state and
     * slice counter.  Let it wait for the streaming cell to finish; the LOD
     * ring is one frame behind at worst. */
    if (f3m_cell_load_busy()) return false;
    lod_path(bx, by, path, sizeof path);
    slot->bx = bx;
    slot->by = by;
    if (!f3m_load_cell_file(path, s_dir, &slot->meta))
    {
        slot->failed = true;
        return false;
    }
    if (linearSpaceFree() < (size_t)slot->meta.size + 256 * 1024)
    {
        plat_log("world: defer lod %d,%d (%ld bytes)\n", bx, by,
                 slot->meta.size);
        return false;
    }
    if (!f3m_reload_cell_file(&slot->meta, &slot->render))
    {
        slot->failed = true;
        return false;
    }
    slot->loaded = true;
    slot->render.grid_x = bx;
    slot->render.grid_y = by;
    f3m_cell_sink(&slot->render, s_lod_sink);
    plat_log("world: load lod %d,%d: %d meshes, linear free %u\n",
             bx, by, slot->render.mesh_count, (unsigned)linearSpaceFree());
    return true;
}

bool world_load(const char* dir)
{
    world_free();
    snprintf(s_dir, sizeof s_dir, "%s", dir);
    /* One handle for every .t3x in this world; a missing pack just leaves the
     * per-file read path in place. */
    tex_pack_open(s_dir);
    char path[640];
    /* Optional: names/values for the base objects the cells reference.  A
     * missing file is not an error, the built-in item table stays in charge. */
    join_path(path, sizeof path, s_dir, "items.idx");
    item_catalog_load(path);
    join_path(path, sizeof path, s_dir, "world.idx");
    FILE* f = fopen(path, "rb");
    if (!f)
    {
        plat_log("world: cannot open %s\n", path);
        return false;
    }
    WorldReader r = { f, path, false };
    char magic[4];
    if (!rd(&r, magic, 4) || memcmp(magic, WORLD_INDEX_MAGIC, 4) != 0)
    {
        plat_log("world: %s is not a W5M1 index\n", path);
        fclose(f);
        return false;
    }
    u32 version = rd_u32(&r);
    if (version != WORLD_INDEX_VERSION)
    {
        plat_log("world: %s: unsupported version %u\n", path, (unsigned)version);
        fclose(f);
        return false;
    }
    u32 world_id = rd_u32(&r);
    s_grid_min_gx = rd_i32(&r);
    s_grid_min_gy = rd_i32(&r);
    s_grid_max_gx = rd_i32(&r);
    s_grid_max_gy = rd_i32(&r);
    s_grid_valid = !r.error;
    u32 cell_count = rd_u32(&r);
    if (r.error || cell_count > 200000)
    {
        plat_log("world: %s: bad cell count %u\n", path, (unsigned)cell_count);
        fclose(f);
        return false;
    }
    s_cells = (WorldIndexCell*)calloc(cell_count ? cell_count : 1,
                                      sizeof(WorldIndexCell));
    if (!s_cells)
    {
        plat_log("world: out of memory for %u cells\n", (unsigned)cell_count);
        fclose(f);
        return false;
    }
    s_cell_count = (int)cell_count;
    for (u32 i = 0; i < cell_count; ++i)
    {
        WorldIndexCell* cell = &s_cells[i];
        cell->gx = rd_i32(&r);
        cell->gy = rd_i32(&r);
        for (int k = 0; k < 3; ++k) cell->min[k] = rd_f32(&r);
        for (int k = 0; k < 3; ++k) cell->max[k] = rd_f32(&r);
        cell->flags = rd_u32(&r);
    }
    u32 lod_count = rd_u32(&r);
    if (r.error || lod_count > 40000)
    {
        plat_log("world: %s: bad LOD count %u\n", path, (unsigned)lod_count);
        fclose(f);
        return false;
    }
    s_lods = (WorldIndexLod*)calloc(lod_count ? lod_count : 1,
                                    sizeof(WorldIndexLod));
    if (!s_lods)
    {
        fclose(f);
        return false;
    }
    s_lod_count = (int)lod_count;
    for (u32 i = 0; i < lod_count; ++i)
    {
        WorldIndexLod* lod = &s_lods[i];
        lod->bx = rd_i32(&r);
        lod->by = rd_i32(&r);
        for (int k = 0; k < 3; ++k) lod->min[k] = rd_f32(&r);
        for (int k = 0; k < 3; ++k) lod->max[k] = rd_f32(&r);
        lod->flags = rd_u32(&r);
    }
    for (int k = 0; k < 3; ++k) s_spawn[k] = rd_f32(&r);
    s_spawn_yaw = rd_f32(&r);
    if (!rd_string(&r, s_texture_root, sizeof s_texture_root) ||
        !rd_string(&r, s_cell_dir, sizeof s_cell_dir) ||
        !rd_string(&r, s_lod_dir, sizeof s_lod_dir))
    {
        r.error = true;
    }
    int trailing = fgetc(f);
    if (!r.error && trailing != EOF)
    {
        plat_log("world: %s: trailing data\n", path);
        r.error = true;
    }
    fclose(f);
    if (r.error)
    {
        world_free();
        return false;
    }
    s_loaded = true;
    /* F3M texture names already include "textures/"; the asset root is the
     * world directory itself (index.texture_root documents the subdirectory). */
    snprintf(s_tex_root_full, sizeof s_tex_root_full, "%s", s_dir);
    {
        char sky_path[640];
        join_path(sky_path, sizeof sky_path, s_dir,
                  "textures/sky/nv_wastelanduppersky.t3x");
        f3m_sky_texture_load(sky_path);
    }
    collision_set_cell_source(world_find_cell);
    collision_set_move_gate(world_move_allowed);
    plat_log("world: %s: world 0x%08X, %d cells, %d LOD blocks, spawn "
             "%.1f %.1f %.1f yaw %.3f, textures %s\n", path,
             (unsigned)world_id, s_cell_count, s_lod_count,
             s_spawn[0], s_spawn[1], s_spawn[2], s_spawn_yaw,
             s_texture_root);
    return true;
}

void world_free(void)
{
    item_catalog_free();
    plat_log("world: free begin (resident %d, lod %d, textures %d)\n",
             world_resident_count(), world_resident_lod_count(),
             f3m_texture_cache_count());
    for (int i = 0; i < WORLD_MAX_RESIDENT; ++i)
        unload_slot(&s_resident[i]);
    for (int i = 0; i < WORLD_MAX_LOD; ++i)
        unload_lod_slot(&s_lod_resident[i]);
    free(s_cells);
    free(s_lods);
    s_cells = NULL;
    s_lods = NULL;
    s_cell_count = 0;
    s_lod_count = 0;
    s_center_valid = false;
    s_prev_eye_valid = false;
    s_target_valid = false;
    s_eye_valid = false;
    s_target_axis = 0;
    s_vel[0] = s_vel[1] = 0.0f;
    s_loading_mode = false;
    s_loaded = false;
    tex_pack_close();
    f3m_texture_cache_clear();
    collision_set_cell_source(NULL);
    collision_set_move_gate(NULL);
    s_block_reason = 0;
    plat_log("world: free done\n");
}

bool world_loaded(void)
{
    return s_loaded;
}

int world_cell_count(void) { return s_cell_count; }
int world_lod_count(void) { return s_lod_count; }

int world_resident_count(void)
{
    int n = 0;
    for (int i = 0; i < WORLD_MAX_RESIDENT; ++i)
        if (s_resident[i].loaded) ++n;
    return n;
}

void world_progress(const float eye[3], int* wanted, int* ready)
{
    int cgx = (int)floorf(eye[0] / WORLD_CELL_SIZE);
    int cgy = (int)floorf(eye[1] / WORLD_CELL_SIZE);
    int want = 0, have = 0;
    for (int i = 0; i < s_cell_count; ++i)
    {
        const WorldIndexCell* cell = &s_cells[i];
        if (!(cell->flags & WORLD_CELL_SCENE)) continue;
        int dx = cell->gx - cgx;
        int dy = cell->gy - cgy;
        if (dx < 0) dx = -dx;
        if (dy < 0) dy = -dy;
        if (dx + dy > WORLD_NEAR_RADIUS) continue;
        ++want;
        for (int j = 0; j < WORLD_MAX_RESIDENT; ++j)
            if (s_resident[j].loaded && s_resident[j].gx == cell->gx &&
                s_resident[j].gy == cell->gy)
            {
                ++have;
                break;
            }
    }
    if (wanted) *wanted = want;
    if (ready) *ready = have;
}

int world_cell_tier(int gx, int gy)
{
    int best = -1;
    for (int i = 0; i < WORLD_MAX_RESIDENT; ++i)
    {
        WorldCellSlot* slot = &s_resident[i];
        if (!slot->loaded || slot->gx != gx || slot->gy != gy) continue;
        if (best < 0 || slot->tier < best) best = slot->tier;
    }
    return best;
}

/* A resident slot of any tier (loaded or failed).  A failed load counts as
 * ready: retrying it forever would hang the loading screen, and the failure is
 * already in the event log. */
static bool cell_present(int gx, int gy)
{
    for (int i = 0; i < WORLD_MAX_RESIDENT; ++i)
    {
        WorldCellSlot* slot = &s_resident[i];
        if ((slot->loaded || slot->failed) &&
            slot->gx == gx && slot->gy == gy)
            return true;
    }
    return false;
}

/* A slot that can supply collision and interaction for this grid cell. */
static bool cell_has_game(int gx, int gy)
{
    for (int i = 0; i < WORLD_MAX_RESIDENT; ++i)
    {
        WorldCellSlot* slot = &s_resident[i];
        if (slot->gx != gx || slot->gy != gy) continue;
        if (slot->failed) return true;   /* terminal error: do not hang */
        if (!slot->loaded) continue;
        if (slot->scene) return true;
    }
    return false;
}

void world_window_progress(const float eye[3], int* cells_wanted,
                           int* cells_ready, int* lod_wanted, int* lod_ready)
{
    int cgx = (int)floorf(eye[0] / WORLD_CELL_SIZE);
    int cgy = (int)floorf(eye[1] / WORLD_CELL_SIZE);
    int cwant = 0, chave = 0;
    for (int i = 0; i < s_cell_count; ++i)
    {
        const WorldIndexCell* cell = &s_cells[i];
        if (!(cell->flags & WORLD_CELL_SCENE)) continue;
        int cheb = cheb_from(cell->gx, cell->gy, cgx, cgy);
        if (cheb > WORLD_FAR_RADIUS) continue;
        ++cwant;
        bool ready = cell_present(cell->gx, cell->gy);
        if (ready && cheb <= WORLD_COLLISION_RADIUS && s_want_game)
            ready = cell_has_game(cell->gx, cell->gy);
        if (ready && cheb == 0 &&
            world_cell_tier(cell->gx, cell->gy) > WORLD_TIER_LOD)
            ready = false;             /* never stand on a horizon mesh */
        if (ready) ++chave;
    }
    int cbx = floor_div(cgx, WORLD_LOD_CELLS) * WORLD_LOD_CELLS;
    int cby = floor_div(cgy, WORLD_LOD_CELLS) * WORLD_LOD_CELLS;
    int lwant = 0, lhave = 0;
    for (int i = 0; i < s_lod_count; ++i)
    {
        const WorldIndexLod* lod = &s_lods[i];
        if (!(lod->flags & WORLD_LOD_SCENE)) continue;
        int dx = floor_div(lod->bx, WORLD_LOD_CELLS) -
                 floor_div(cbx, WORLD_LOD_CELLS);
        int dy = floor_div(lod->by, WORLD_LOD_CELLS) -
                 floor_div(cby, WORLD_LOD_CELLS);
        if (dx < 0) dx = -dx;
        if (dy < 0) dy = -dy;
        if (dx > WORLD_LOD_RADIUS || dy > WORLD_LOD_RADIUS) continue;
        ++lwant;
        if (find_lod_slot(lod->bx, lod->by)) ++lhave;
    }
    if (cells_wanted) *cells_wanted = cwant;
    if (cells_ready) *cells_ready = chave;
    if (lod_wanted) *lod_wanted = lwant;
    if (lod_ready) *lod_ready = lhave;
}

bool world_window_ready(const float eye[3])
{
    int cw = 0, cr = 0, lw = 0, lr = 0;
    world_window_progress(eye, &cw, &cr, &lw, &lr);
    return cw == cr && lw == lr;
}

void world_collision_progress(const float eye[3], int* wanted, int* ready)
{
    int cgx = (int)floorf(eye[0] / WORLD_CELL_SIZE);
    int cgy = (int)floorf(eye[1] / WORLD_CELL_SIZE);
    int want = 0, have = 0;
    for (int i = 0; i < s_cell_count; ++i)
    {
        const WorldIndexCell* cell = &s_cells[i];
        if (!(cell->flags & WORLD_CELL_SCENE)) continue;
        if (cheb_from(cell->gx, cell->gy, cgx, cgy) >
            WORLD_COLLISION_RADIUS)
            continue;
        ++want;
        bool ok = cell_present(cell->gx, cell->gy);
        if (ok && s_want_game)
            ok = cell_has_game(cell->gx, cell->gy);
        if (ok && cheb_from(cell->gx, cell->gy, cgx, cgy) == 0 &&
            world_cell_tier(cell->gx, cell->gy) > WORLD_TIER_LOD)
            ok = false;
        if (ok) ++have;
    }
    if (wanted) *wanted = want;
    if (ready) *ready = have;
}

bool world_collision_ready(const float eye[3])
{
    int want = 0, have = 0;
    world_collision_progress(eye, &want, &have);
    return want == have;
}

/* Nearest living actor across the resident cells.  The autoplay scripts use
 * it to walk up to somebody and open a conversation; the game itself finds
 * actors through the look-at probe. */
bool world_nearest_npc(const float eye[3], float out_pos[3], u32* out_form_id)
{
    bool found = false;
    float best = 0.0f;
    for (int i = 0; i < WORLD_MAX_RESIDENT; ++i)
    {
        WorldCellSlot* slot = &s_resident[i];
        if (!slot->loaded || !slot->scene) continue;
        for (u32 c = 0; c < slot->scene->cell_count; ++c)
        {
            const G5mCell* cell = &slot->scene->cells[c];
            for (u32 n = 0; n < cell->npc_count; ++n)
            {
                const G5mNpc* npc = &cell->npcs[n];
                if (npc->flags & G5M_NPC_DEAD) continue;
                float dx = npc->pos[0] - eye[0];
                float dy = npc->pos[1] - eye[1];
                float d2 = dx * dx + dy * dy;
                if (found && d2 >= best) continue;
                found = true;
                best = d2;
                if (out_pos)
                {
                    out_pos[0] = npc->pos[0];
                    out_pos[1] = npc->pos[1];
                    out_pos[2] = npc->pos[2];
                }
                if (out_form_id) *out_form_id = npc->form_id;
            }
        }
    }
    return found;
}

bool world_nearest_npc_filtered(const float eye[3], float out_pos[3],
                                u32* out_form_id, WorldNpcFilter accept,
                                void* user)
{
    bool found = false;
    float best = 0.0f;
    for (int i = 0; i < WORLD_MAX_RESIDENT; ++i)
    {
        WorldCellSlot* slot = &s_resident[i];
        if (!slot->loaded || !slot->scene) continue;
        for (u32 c = 0; c < slot->scene->cell_count; ++c)
        {
            const G5mCell* cell = &slot->scene->cells[c];
            for (u32 n = 0; n < cell->npc_count; ++n)
            {
                const G5mNpc* npc = &cell->npcs[n];
                if (npc->flags & G5M_NPC_DEAD) continue;
                if (accept && !accept(npc->base_form_id, user)) continue;
                float dx = npc->pos[0] - eye[0];
                float dy = npc->pos[1] - eye[1];
                float d2 = dx * dx + dy * dy;
                if (found && d2 >= best) continue;
                found = true;
                best = d2;
                if (out_pos)
                {
                    out_pos[0] = npc->pos[0];
                    out_pos[1] = npc->pos[1];
                    out_pos[2] = npc->pos[2];
                }
                if (out_form_id) *out_form_id = npc->form_id;
            }
        }
    }
    return found;
}

int world_resident_lod_count(void){
    int n = 0;
    for (int i = 0; i < WORLD_MAX_LOD; ++i)
        if (s_lod_resident[i].loaded) ++n;
    return n;
}

size_t world_resident_gpu_bytes(void)
{
    size_t bytes = 0;
    for (int i = 0; i < WORLD_MAX_RESIDENT; ++i)
        if (s_resident[i].loaded)
            bytes += f3m_cell_gpu_bytes(&s_resident[i].render);
    for (int i = 0; i < WORLD_MAX_LOD; ++i)
        if (s_lod_resident[i].loaded)
            bytes += f3m_cell_gpu_bytes(&s_lod_resident[i].render);
    return bytes;
}

const WorldIndexCell* world_index_cell(int index)
{
    if (index < 0 || index >= s_cell_count) return NULL;
    return &s_cells[index];
}

const WorldIndexCell* world_index_cell_at(int gx, int gy)
{
    for (int i = 0; i < s_cell_count; ++i)
        if (s_cells[i].gx == gx && s_cells[i].gy == gy)
            return &s_cells[i];
    return NULL;
}

const float* world_spawn(void) { return s_spawn; }
float world_spawn_yaw(void) { return s_spawn_yaw; }
int world_center_gx(void) { return s_center_gx; }
int world_center_gy(void) { return s_center_gy; }

const G5mCell* world_find_cell(int gx, int gy)
{
    /* During a staged LOD -> full upgrade both variants can be resident for a
     * few frames.  Collision and interaction must use the full cell; returning
     * the ring approximation because it happened to occupy a lower slot made
     * the player collide with distant-tier geometry underfoot. */
    const G5mCell* fallback = NULL;
    for (int i = 0; i < WORLD_MAX_RESIDENT; ++i)
    {
        WorldCellSlot* slot = &s_resident[i];
        if (!slot->loaded || !slot->scene || slot->scene->cell_count == 0)
            continue;
        if (slot->scene->cells[0].gx != gx || slot->scene->cells[0].gy != gy)
            continue;
        if (slot->tier == WORLD_TIER_FULL)
            return &slot->scene->cells[0];
        if (!fallback) fallback = &slot->scene->cells[0];
    }
    return fallback;
}

/* Capsule admission gate (installed into collision.c).  False means the next
 * horizontal step would leave the loaded collision set: either the dataset
 * rectangle ends here or the neighbouring cell has not finished loading yet.
 * A short, rate-limited diagnostic explains which, so the player sees a stop
 * instead of falling through the world. */
bool world_move_allowed(float x, float y)
{
    if (!s_loaded) return true;
    int gx = (int)floorf(x / WORLD_CELL_SIZE);
    int gy = (int)floorf(y / WORLD_CELL_SIZE);
    bool inside = !s_grid_valid ||
                  (gx >= s_grid_min_gx && gx <= s_grid_max_gx &&
                   gy >= s_grid_min_gy && gy <= s_grid_max_gy);
    if (inside && world_find_cell(gx, gy))
    {
        s_block_reason = 0;
        return true;
    }
    s_block_reason = inside ? 1 : 2;
    unsigned long long now = os_ticks();
    unsigned long long freq = os_tick_freq();
    if (!freq) freq = SYSCLOCK_ARM11;
    if (now - s_block_last_ticks > freq)   /* at most one line per second */
    {
        s_block_last_ticks = now;
        plat_log("world: move blocked at %.1f %.1f (%s)\n", x, y,
                 inside ? "neighbour collision not resident" : "dataset edge");
        event_log_write(EVT_STREAM,
                        "event=move_blocked gx=%d gy=%d reason=%s "
                        "resident=%d linear_free=%u",
                        gx, gy, inside ? "loading" : "edge",
                        world_resident_count(), (unsigned)linearSpaceFree());
    }
    return false;
}

int world_block_reason(void)
{
    return s_block_reason;
}

const G5mContainer* world_find_container(u32 form_id)
{
    if (form_id == 0)
        return NULL;
    for (int i = 0; i < WORLD_MAX_RESIDENT; ++i)
    {
        WorldCellSlot* slot = &s_resident[i];
        if (!slot->loaded || !slot->scene)
            continue;
        for (int ci = 0; ci < slot->scene->cell_count; ++ci)
        {
            const G5mCell* cell = &slot->scene->cells[ci];
            for (int bi = 0; bi < cell->container_count; ++bi)
                if (cell->containers[bi].form_id == form_id)
                    return &cell->containers[bi];
        }
    }
    return NULL;
}

const G5mNpc* world_find_npc(u32 form_id)
{
    if (form_id == 0)
        return NULL;
    for (int i = 0; i < WORLD_MAX_RESIDENT; ++i)
    {
        WorldCellSlot* slot = &s_resident[i];
        if (!slot->loaded || !slot->scene)
            continue;
        for (int ci = 0; ci < slot->scene->cell_count; ++ci)
        {
            const G5mCell* cell = &slot->scene->cells[ci];
            for (int ni = 0; ni < cell->npc_count; ++ni)
                if (cell->npcs[ni].form_id == form_id)
                    return &cell->npcs[ni];
        }
    }
    return NULL;
}

bool world_interior_paths(u32 form_id, char* scene, size_t scene_size,
                          char* game, size_t game_size)
{
    char rel[64];
    snprintf(rel, sizeof rel, "interiors/%08X.f3m", (unsigned)form_id);
    join_path(scene, scene_size, s_dir, rel);
    snprintf(rel, sizeof rel, "interiors/%08X.game", (unsigned)form_id);
    join_path(game, game_size, s_dir, rel);
    return true;
}

const G5mDoor* world_find_door(const float eye[3], float yaw, float pitch,
                               float max_dist, float* out_distance,
                               const G5mCell** out_cell)
{
    const G5mDoor* best = NULL;
    const G5mCell* best_cell = NULL;
    float best_t = max_dist;
    for (int i = 0; i < WORLD_MAX_RESIDENT; ++i)
    {
        WorldCellSlot* slot = &s_resident[i];
        if (!slot->loaded || slot->tier != WORLD_TIER_FULL || !slot->scene ||
            slot->scene->cell_count == 0)
            continue;
        float t;
        const G5mDoor* door = interact_find_door_cell(
            &slot->scene->cells[0], eye, yaw, pitch, best_t, &t);
        if (door)
        {
            best_t = t;
            best = door;
            best_cell = &slot->scene->cells[0];
        }
    }
    if (out_distance) *out_distance = best_t;
    if (out_cell) *out_cell = best_cell;
    return best;
}

void world_release_cells(void)
{
    for (int i = 0; i < WORLD_MAX_RESIDENT; ++i)
        unload_slot(&s_resident[i]);
    for (int i = 0; i < WORLD_MAX_LOD; ++i)
        unload_lod_slot(&s_lod_resident[i]);
    s_center_valid = false;
    s_prev_eye_valid = false;
    s_target_valid = false;
    s_eye_valid = false;
    s_target_axis = 0;
    s_vel[0] = s_vel[1] = 0.0f;
}

/* Floor division: C truncates toward zero, which maps -17/4 to -4 but the
 * LOD block containing cell -17 starts at -20.  The whole Goodsprings region
 * is at negative grid coordinates, so this used to select the wrong block. */
static int floor_div(int value, int divisor)
{
    int q = value / divisor;
    if ((value % divisor) != 0 && ((value < 0) != (divisor < 0))) --q;
    return q;
}

/* Keep the current cell until the camera is clearly inside the next one.
 * Standing on a grid line otherwise swaps cells (and two full loads) every
 * frame. */
static void update_center(const float eye[3])
{
    int gx = (int)floorf(eye[0] / WORLD_CELL_SIZE);
    int gy = (int)floorf(eye[1] / WORLD_CELL_SIZE);
    int old_gx = s_center_gx;
    int old_gy = s_center_gy;
    /* During admission the scheduler and world_window_progress() must agree
     * on the window centre.  Hysteresis is a gameplay device; while a loading
     * screen is up, follow the eye exactly. */
    if (s_loading_mode)
    {
        s_center_gx = gx;
        s_center_gy = gy;
        s_center_valid = true;
        if (s_center_gx != old_gx || s_center_gy != old_gy)
            event_log_write(EVT_STREAM,
                            "event=stream_center gx=%d gy=%d from=%d,%d "
                            "loading=1 linear_free=%u",
                            gx, gy, old_gx, old_gy,
                            (unsigned)linearSpaceFree());
        return;
    }
    if (!s_center_valid)
    {
        s_center_gx = gx;
        s_center_gy = gy;
        s_center_valid = true;
        event_log_write(EVT_STREAM, "event=stream_center gx=%d gy=%d",
                        gx, gy);
        return;
    }
    if (gx != s_center_gx)
    {
        float edge = (gx > s_center_gx)
                   ? (float)(s_center_gx + 1) * WORLD_CELL_SIZE
                   : (float)s_center_gx * WORLD_CELL_SIZE;
        if (fabsf(eye[0] - edge) >= WORLD_CELL_HYSTERESIS)
            s_center_gx = gx;
    }
    if (gy != s_center_gy)
    {
        float edge = (gy > s_center_gy)
                   ? (float)(s_center_gy + 1) * WORLD_CELL_SIZE
                   : (float)s_center_gy * WORLD_CELL_SIZE;
        if (fabsf(eye[1] - edge) >= WORLD_CELL_HYSTERESIS)
            s_center_gy = gy;
    }
    if (s_center_gx != old_gx || s_center_gy != old_gy)
        event_log_write(EVT_STREAM,
                        "event=stream_center gx=%d gy=%d from=%d,%d "
                        "eye=%.1f,%.1f linear_free=%u",
                        s_center_gx, s_center_gy, old_gx, old_gy,
                        eye[0], eye[1], (unsigned)linearSpaceFree());
}

/* Smoothed camera velocity, used only to order cell prefetch. */
static void update_velocity(const float eye[3])
{
    static unsigned long long last_tick;
    unsigned long long now = os_ticks();
    unsigned long long freq = os_tick_freq();
    if (!s_prev_eye_valid)
    {
        s_prev_eye[0] = eye[0];
        s_prev_eye[1] = eye[1];
        s_prev_eye_valid = true;
        last_tick = now;
        return;
    }
    float dt = freq ? (float)((double)(now - last_tick) / (double)freq) : 0.0f;
    last_tick = now;
    if (dt > 1e-3f)
    {
        float vx = (eye[0] - s_prev_eye[0]) / dt;
        float vy = (eye[1] - s_prev_eye[1]) / dt;
        /* Blend so a single long frame does not slam the prefetch direction. */
        s_vel[0] = s_vel[0] * 0.75f + vx * 0.25f;
        s_vel[1] = s_vel[1] * 0.75f + vy * 0.25f;
    }
    s_prev_eye[0] = eye[0];
    s_prev_eye[1] = eye[1];
}

/* Pick the cell the camera will enter next: the neighbour in the dominant
 * direction of travel.
 *
 * Distance to the boundary is deliberately not used.  The ring fills every
 * neighbour as LOD the moment the centre changes, so waiting until the camera
 * is close enough would always mean an LOD -> full upgrade, and an upgrade is
 * a full unload and reload of the cell.  Measured on hardware that cost four
 * loads of the same cell in a row.  Choosing by direction means the forward
 * neighbour is streamed as a full cell from the start and the crossing is
 * free. */
static void update_target(void)
{
    if (!s_target_valid)
    {
        s_target_gx = s_center_gx;
        s_target_gy = s_center_gy;
        s_target_valid = true;
    }
    /* A target that fell out of the ring is useless: the loader only walks
     * ring cells, so nothing would ever be prefetched. */
    int tdx = s_target_gx - s_center_gx;
    int tdy = s_target_gy - s_center_gy;
    if (tdx < 0) tdx = -tdx;
    if (tdy < 0) tdy = -tdy;
    if (tdx + tdy > WORLD_NEAR_RADIUS)
    {
        s_target_gx = s_center_gx;
        s_target_gy = s_center_gy;
    }

    float ax = fabsf(s_vel[0]);
    float ay = fabsf(s_vel[1]);
    /* Standing still keeps the last target.  Resetting it to the centre made
     * a brief stop evict the cell that had just been prefetched, and the next
     * step reloaded it. */
    if (ax < WORLD_PREFETCH_MIN_SPEED && ay < WORLD_PREFETCH_MIN_SPEED)
        return;

    /* Keep the current axis unless the other one is clearly dominant.  A
     * diagonal walk otherwise flips the target between two neighbours, and
     * every flip is an unload plus a reload. */
    if (s_target_axis == 0)
    {
        if (ay > ax * WORLD_TARGET_AXIS_HYSTERESIS) s_target_axis = 1;
    }
    else
    {
        if (ax > ay * WORLD_TARGET_AXIS_HYSTERESIS) s_target_axis = 0;
    }
    if (s_target_axis == 0)
        s_target_gx = s_center_gx + (s_vel[0] >= 0.0f ? 1 : -1);
    else
        s_target_gy = s_center_gy + (s_vel[1] >= 0.0f ? 1 : -1);
}

static bool is_center_cell(int gx, int gy)
{
    return gx == s_center_gx && gy == s_center_gy;
}

static bool is_target_cell(int gx, int gy)
{
    return s_target_valid && gx == s_target_gx && gy == s_target_gy;
}

/* The cell the camera is standing in.  Never unload or evict it: the centre
 * lags the camera by WORLD_CELL_HYSTERESIS, so for a moment after crossing a
 * boundary the camera is in a cell that is neither the centre nor the target,
 * and dropping it makes the buildings around the player disappear. */
static bool is_eye_cell(int gx, int gy)
{
    return s_eye_valid && gx == s_eye_gx && gy == s_eye_gy;
}

static int count_full_slots(void)
{
    int n = 0;
    for (int i = 0; i < WORLD_MAX_RESIDENT; ++i)
        if (s_resident[i].loaded && s_resident[i].tier == WORLD_TIER_FULL)
            ++n;
    return n;
}

/* Make room for one more full cell by dropping a full cell that is neither
 * the centre nor the prefetch target.  Returns false when every full cell is
 * one of those two. */
static bool evict_full_slot(void)
{
    for (int i = 0; i < WORLD_MAX_RESIDENT; ++i)
    {
        WorldCellSlot* slot = &s_resident[i];
        if (!slot->loaded || slot->tier != WORLD_TIER_FULL) continue;
        if (is_center_cell(slot->gx, slot->gy)) continue;
        if (is_target_cell(slot->gx, slot->gy)) continue;
        if (is_eye_cell(slot->gx, slot->gy)) continue;
        plat_log("world: evict full %d,%d for prefetch (linear free %u)\n",
                 slot->gx, slot->gy, (unsigned)linearSpaceFree());
        event_log_write(EVT_STREAM,
                        "event=stream_evict gx=%d gy=%d linear_free=%u",
                        slot->gx, slot->gy, (unsigned)linearSpaceFree());
        unload_slot(slot);
        return true;
    }
    return false;
}

/* Free one resident thing that is not the cell the player stands in.  Returns
 * false when nothing evictable is left.  Ordering is deliberate: distant
 * .far scenery first, then the LOD carpet, then the remaining far/collision
 * cells, then non-essential full cells, then the ring approximations. */
static bool unload_one_for_room(void)
{
    for (int pass = 0; pass < 6; ++pass)
    {
        int best = -1;
        float best_score = -1.0f;
        for (int i = 0; i < WORLD_MAX_RESIDENT; ++i)
        {
            WorldCellSlot* slot = &s_resident[i];
            if (!slot->loaded) continue;
            if (is_eye_cell(slot->gx, slot->gy)) continue;
            if (is_center_cell(slot->gx, slot->gy)) continue;
            if (is_target_cell(slot->gx, slot->gy)) continue;
            bool wanted = false;
            if (pass == 0)
                wanted = slot->tier == WORLD_TIER_FAR &&
                         !in_collision_ring(slot->gx, slot->gy);
            else if (pass == 2)
                wanted = slot->tier == WORLD_TIER_FAR;
            else if (pass == 3)
                wanted = slot->tier == WORLD_TIER_FULL;
            else if (pass == 4)
                wanted = slot->tier == WORLD_TIER_LOD;
            if (!wanted) continue;
            /* Farthest from the eye first within each class. */
            float dx = (float)(slot->gx - s_center_gx);
            float dy = (float)(slot->gy - s_center_gy);
            float score = dx * dx + dy * dy;
            if (score > best_score)
            {
                best_score = score;
                best = i;
            }
        }
        if (pass == 1)
        {
            /* LOD carpet blocks: drop the farthest block first.  They are pure
             * ground cover and reload in a few frames. */
            int cbx = floor_div(s_center_gx, WORLD_LOD_CELLS);
            int cby = floor_div(s_center_gy, WORLD_LOD_CELLS);
            for (int i = 0; i < WORLD_MAX_LOD; ++i)
            {
                WorldLodSlot* lod = &s_lod_resident[i];
                if (!lod->loaded) continue;
                int dx = floor_div(lod->bx, WORLD_LOD_CELLS) - cbx;
                int dy = floor_div(lod->by, WORLD_LOD_CELLS) - cby;
                float score = (float)(dx * dx + dy * dy);
                if (score > best_score)
                {
                    best_score = score;
                    best = WORLD_MAX_RESIDENT + i;
                }
            }
            if (best >= WORLD_MAX_RESIDENT)
            {
                WorldLodSlot* lod = &s_lod_resident[best - WORLD_MAX_RESIDENT];
                plat_log("world: evict lod %d,%d for memory (linear free %u)\n",
                         lod->bx, lod->by, (unsigned)linearSpaceFree());
                unload_lod_slot(lod);
                return true;
            }
            continue;
        }
        if (best >= 0)
        {
            WorldCellSlot* slot = &s_resident[best];
            plat_log("world: evict %d,%d tier %d for memory (linear free %u)\n",
                     slot->gx, slot->gy, slot->tier,
                     (unsigned)linearSpaceFree());
            event_log_write(EVT_STREAM,
                            "event=stream_evict gx=%d gy=%d tier=%d "
                            "linear_free=%u",
                            slot->gx, slot->gy, slot->tier,
                            (unsigned)linearSpaceFree());
            unload_slot(slot);
            return true;
        }
    }
    return false;
}

/* Make room for a load that needs ``need`` bytes of linear memory.  This is
 * the admission policy behind B-06: the cell under the player must be allowed
 * to upgrade to full detail even when the horizon ring and LOD carpet are
 * already resident. */
static bool make_room_for(size_t need)
{
    while (linearSpaceFree() < need)
    {
        if (!unload_one_for_room())
            break;
        /* Unloading only queues the GPU buffers.  Reclaim them now, or
         * linearSpaceFree() never rises and the loop evicts the whole world
         * while still believing there is no room. */
        f3m_memory_reclaim();
    }
    return linearSpaceFree() >= need;
}

/* Make room for a staged upgrade without touching the cell under the player.
 * Horizon cells go first, then ring LOD cells that are not the eye/centre. */
static void evict_for_staging(void)
{
    for (int pass = 0; pass < 2; ++pass)
    {
        for (int i = 0; i < WORLD_MAX_RESIDENT; ++i)
        {
            WorldCellSlot* slot = &s_resident[i];
            if (!slot->loaded) continue;
            if (pass == 0 && slot->tier != WORLD_TIER_FAR) continue;
            if (pass == 1 && slot->tier != WORLD_TIER_LOD) continue;
            if (is_eye_cell(slot->gx, slot->gy)) continue;
            if (is_center_cell(slot->gx, slot->gy)) continue;
            if (is_target_cell(slot->gx, slot->gy)) continue;
            unload_slot(slot);
            return;
        }
    }
}

/* Publish a full cell before retiring its ring approximation.  Called every
 * update: once the full render/scene is loaded, the LOD duplicate is removed;
 * the camera never sees an empty frame because the LOD stays until then. */
static void finish_staged_upgrades(void)
{
    for (int i = 0; i < WORLD_MAX_RESIDENT; ++i)
    {
        WorldCellSlot* full = &s_resident[i];
        if (!full->loaded || full->tier != WORLD_TIER_FULL) continue;
        for (int j = 0; j < WORLD_MAX_RESIDENT; ++j)
        {
            WorldCellSlot* lod = &s_resident[j];
            if (lod == full || !lod->loaded || lod->tier == WORLD_TIER_FULL)
                continue;
            if (lod->gx != full->gx || lod->gy != full->gy) continue;
            event_log_write(EVT_STREAM,
                            "event=stream_upgrade_done gx=%d gy=%d "
                            "linear_free=%u",
                            full->gx, full->gy,
                            (unsigned)linearSpaceFree());
            unload_slot(lod);
        }
    }
}

/* Start a full load for every ring approximation that is now the eye, centre
 * or target.  Diagonals arrive first as .far scenery and are upgraded the same
 * way, so a camera that crosses a cell corner never keeps a horizon mesh under
 * its feet.  Returns true when a load was started (the caller yields). */
static bool begin_staged_upgrades(void)
{
    for (int i = 0; i < WORLD_MAX_RESIDENT; ++i)
    {
        WorldCellSlot* lod = &s_resident[i];
        if (!lod->loaded || lod->tier == WORLD_TIER_FULL) continue;
        bool wanted = is_eye_cell(lod->gx, lod->gy) ||
                      is_center_cell(lod->gx, lod->gy) ||
                      is_target_cell(lod->gx, lod->gy);
        if (!wanted) continue;
        if (full_slot_pending(lod->gx, lod->gy)) continue;
        WorldCellSlot* target = free_slot();
        if (!target)
        {
            evict_for_staging();
            target = free_slot();
        }
        if (!target) return false;
        if (!start_load_slot(target, lod->gx, lod->gy, WORLD_TIER_FULL))
            return false;
        event_log_write(EVT_STREAM,
                        "event=stream_upgrade_begin gx=%d gy=%d "
                        "resident=%d linear_free=%u",
                        lod->gx, lod->gy, world_resident_count(),
                        (unsigned)linearSpaceFree());
        return true;
    }
    return false;
}

/* A horizon cell can become part of the collision ring after it was loaded as
 * scenery (the ring moves with the camera).  find_slot() would then skip it
 * forever, so its .game sidecar is loaded here on the transition. */
static void ensure_slot_collision(WorldCellSlot* slot)
{
    if (!s_want_game || !slot->loaded || slot->loading ||
        slot->tier != WORLD_TIER_FAR)
        return;
    bool needed = in_collision_ring(slot->gx, slot->gy);
    slot->collision = needed;
    if (!needed || slot->scene || slot->game_attempted)
        return;
    char scene_path[640], game_path[640];
    cell_paths(slot->gx, slot->gy, WORLD_TIER_FAR, scene_path,
               sizeof scene_path, game_path, sizeof game_path);
    unsigned long long start = os_ticks();
    slot->scene = game_data_read_scene(game_path);
    slot->game_attempted = true;
    unsigned long long freq = os_tick_freq();
    float ms = freq ? (float)((double)(os_ticks() - start) * 1000.0 /
                              (double)freq) : -1.0f;
    plat_log("world: collision late %d,%d: %.0f ms%s\n", slot->gx, slot->gy,
             (double)ms, slot->scene ? "" : " (no game data)");
    event_log_write(EVT_STREAM,
                    "event=collision_late gx=%d gy=%d ms=%.1f game=%d "
                    "linear_free=%u",
                    slot->gx, slot->gy, (double)ms, slot->scene ? 1 : 0,
                    (unsigned)linearSpaceFree());
}

void world_update(const float eye[3])
{
    if (!s_loaded) return;
    /* The LOD sink is applied at load time, so the switches have to be read
     * before the first block streams in, not on the first draw. */
    world_debug_flags();
    /* Loading screens draw no world geometry, so the renderer's deferred-free
     * pass never runs.  Drain queued GPU buffers here or the admission loop
     * keeps evicting cells that still look allocated. */
    if (s_loading_mode && f3m_deferred_free_count() > 0)
        f3m_memory_reclaim();
    update_center(eye);
    update_velocity(eye);
    s_eye_gx = (int)floorf(eye[0] / WORLD_CELL_SIZE);
    s_eye_gy = (int)floorf(eye[1] / WORLD_CELL_SIZE);
    s_eye_valid = true;
    update_target();

    /* The collision ring moves with the camera: turn any resident horizon
     * cell that entered it into a collidable cell before the unload pass. */
    if (s_want_game)
        for (int i = 0; i < WORLD_MAX_RESIDENT; ++i)
            if (s_resident[i].loaded)
                ensure_slot_collision(&s_resident[i]);

    /* Where the camera will be in a few seconds: prefetch that cell first so
     * it is resident before the boundary is crossed. */
    float ahead[2] = {
        eye[0] + s_vel[0] * WORLD_PREFETCH_SECONDS,
        eye[1] + s_vel[1] * WORLD_PREFETCH_SECONDS,
    };
    float ahead_len = sqrtf((ahead[0] - eye[0]) * (ahead[0] - eye[0]) +
                            (ahead[1] - eye[1]) * (ahead[1] - eye[1]));
    if (ahead_len > WORLD_CELL_SIZE)
    {
        ahead[0] = eye[0] + (ahead[0] - eye[0]) *
                   (WORLD_CELL_SIZE / ahead_len);
        ahead[1] = eye[1] + (ahead[1] - eye[1]) *
                   (WORLD_CELL_SIZE / ahead_len);
    }

    /* Unload far cells first; this keeps a ring swap under the heap limit. */
    for (int i = 0; i < WORLD_MAX_RESIDENT; ++i)
    {
        WorldCellSlot* slot = &s_resident[i];
        if (!slot->loaded && !slot->failed && !slot->loading) continue;
        int dx = slot->gx - s_center_gx;
        int dy = slot->gy - s_center_gy;
        if (dx < 0) dx = -dx;
        if (dy < 0) dy = -dy;
        bool want_full = is_center_cell(slot->gx, slot->gy) ||
                         is_target_cell(slot->gx, slot->gy) ||
                         is_eye_cell(slot->gx, slot->gy);
        /* Never downgrade or drop a cell that is still inside the near ring.
         * An LOD cell that became the centre/target is not unloaded here: that
         * would remove the ground and the collision from under the player for
         * the whole reload.  It is replaced by a staged full load instead. */
        int cheb = dx > dy ? dx : dy;
        if (cheb > WORLD_FAR_RADIUS && !is_eye_cell(slot->gx, slot->gy))
            unload_slot(slot);
        else if (slot->loaded && slot->tier == WORLD_TIER_LOD && !want_full &&
                 cheb > WORLD_NEAR_RADIUS &&
                 !is_eye_cell(slot->gx, slot->gy))
            unload_slot(slot);
    }
    /* The full variant may have finished last frame: retire its LOD twin
     * before deciding what to load next. */
    finish_staged_upgrades();

    int center_bx = floor_div(s_center_gx, WORLD_LOD_CELLS) * WORLD_LOD_CELLS;
    int center_by = floor_div(s_center_gy, WORLD_LOD_CELLS) * WORLD_LOD_CELLS;
    for (int i = 0; i < WORLD_MAX_LOD; ++i)
    {
        WorldLodSlot* slot = &s_lod_resident[i];
        if (!slot->loaded && !slot->failed) continue;
        int dx = floor_div(slot->bx, WORLD_LOD_CELLS) -
                 floor_div(center_bx, WORLD_LOD_CELLS);
        int dy = floor_div(slot->by, WORLD_LOD_CELLS) -
                 floor_div(center_by, WORLD_LOD_CELLS);
        if (dx < 0) dx = -dx;
        if (dy < 0) dy = -dy;
        if (dx > WORLD_LOD_RADIUS || dy > WORLD_LOD_RADIUS)
            unload_lod_slot(slot);
    }

    /* Finish the cell already streaming before starting another one.  Each
     * step loads one mesh, so the frame cost is bounded by the largest mesh
     * instead of the whole cell. */
    WorldCellSlot* loading = find_loading_slot();
    if (loading)
    {
        unsigned long long freq = os_tick_freq();
        unsigned long long budget =
            (freq * (s_loading_mode ? 16000ULL : WORLD_LOAD_BUDGET_US)) /
            1000000ULL;
        if (!budget) budget = 1;
        unsigned long long start = os_ticks();
        int steps = 0;
        int max_steps = s_loading_mode ? 64 : WORLD_LOAD_MAX_STEPS;
        while (loading->loading)
        {
            unsigned long long mesh_start = os_ticks();
            step_load_slot(loading);
            if (freq)
            {
                float ms = (float)((double)(os_ticks() - mesh_start) *
                                   1000.0 / (double)freq);
                if (ms >= 40.0f)
                    plat_log("world: slow mesh %d,%d: %.0f ms\n",
                             loading->gx, loading->gy, ms);
            }
            if (++steps >= max_steps) break;
            if (os_ticks() - start >= budget) break;
        }
        if (loading->loading) return;
    }

    /* Promote a ring LOD that became the eye/centre/target by loading the full
     * cell into a second slot.  Wait for that load before starting anything
     * else: the incremental loader owns one cell at a time. */
    if (begin_staged_upgrades()) return;

    /* Pick the nearest missing cell, biased toward where the camera is going. */
    const WorldIndexCell* best = NULL;
    float best_distance = 0.0f;
    for (int i = 0; i < s_cell_count; ++i)
    {
        const WorldIndexCell* cell = &s_cells[i];
        if (!(cell->flags & WORLD_CELL_SCENE)) continue;
        int dx = cell->gx - s_center_gx;
        int dy = cell->gy - s_center_gy;
        if (dx < 0) dx = -dx;
        if (dy < 0) dy = -dy;
        if (dx + dy > WORLD_NEAR_RADIUS) continue;
        if (find_slot(cell->gx, cell->gy)) continue;
        float cx = ((float)cell->gx + 0.5f) * WORLD_CELL_SIZE;
        float cy = ((float)cell->gy + 0.5f) * WORLD_CELL_SIZE;
        float ddx = cx - ahead[0];
        float ddy = cy - ahead[1];
        float distance = ddx * ddx + ddy * ddy;
        if (!best || distance < best_distance)
        {
            best = cell;
            best_distance = distance;
        }
    }
    if (best)
    {
        WorldCellSlot* slot = free_slot();
        if (slot)
        {
            int tier = (!is_center_cell(best->gx, best->gy) &&
                        !is_target_cell(best->gx, best->gy))
                     ? WORLD_TIER_LOD : WORLD_TIER_FULL;
            if (tier == WORLD_TIER_FULL &&
                count_full_slots() >= WORLD_MAX_FULL && !evict_full_slot())
                tier = WORLD_TIER_LOD;
            if (!start_load_slot(slot, best->gx, best->gy, tier))
            {
                /* Not started: ask the worker for the slice so the next frame
                 * can take the finished buffer instead of reading it here.
                 * The header read is cheap and gives the offset and size. */
                /* F3mCell is ~17 KiB; the main-thread stack is 32 KiB and
                 * world_run() already holds one.  Keep this one static. */
                static F3mCell meta;
                static char scene_path[640], game_path[640];
                cell_paths(best->gx, best->gy, tier, scene_path,
                           sizeof scene_path, game_path, sizeof game_path);
                if (f3m_load_cell_file(scene_path, s_dir, &meta))
                    f3m_cell_prefetch(scene_path, (long)meta.offset,
                                      (size_t)meta.size);
            }
        }
    }

    /* Diagonal members of the collision ring are not in the Manhattan near
     * shape, but they are required for the movement gate.  Schedule them
     * before the optional horizon and without the far-memory reserve. */
    const WorldIndexCell* ring_best = NULL;
    float ring_distance = 0.0f;
    if (!best)
    {
        for (int i = 0; i < s_cell_count; ++i)
        {
            const WorldIndexCell* cell = &s_cells[i];
            if (!(cell->flags & WORLD_CELL_SCENE)) continue;
            int dx = cell->gx - s_center_gx;
            int dy = cell->gy - s_center_gy;
            if (dx < 0) dx = -dx;
            if (dy < 0) dy = -dy;
            if (cheb_from(cell->gx, cell->gy, s_center_gx, s_center_gy) >
                WORLD_COLLISION_RADIUS)
                continue;
            if (dx + dy <= WORLD_NEAR_RADIUS) continue;
            if (find_slot(cell->gx, cell->gy)) continue;
            float cx = ((float)cell->gx + 0.5f) * WORLD_CELL_SIZE;
            float cy = ((float)cell->gy + 0.5f) * WORLD_CELL_SIZE;
            float ddx = cx - ahead[0];
            float ddy = cy - ahead[1];
            float distance = ddx * ddx + ddy * ddy;
            if (!ring_best || distance < ring_distance)
            {
                ring_best = cell;
                ring_distance = distance;
            }
        }
        if (ring_best)
        {
            WorldCellSlot* slot = free_slot();
            if (slot)
                start_load_slot(slot, ring_best->gx, ring_best->gy,
                                WORLD_TIER_FAR);
        }
    }

    /* Horizon ring: the cells at Chebyshev distance 2 that the near ring does
     * not cover.  They come from the decimated .far.f3m, which carries the
     * buildings and trees but no terrain (the LOD carpet paints the ground),
     * so a whole ring costs a fraction of one full cell.  Only started while
     * there is memory to spare: a full near ring always wins.  While a loading
     * screen runs the reserve is smaller, so the player is not let in before
     * the horizon is actually filled. */
    size_t reserve = s_loading_mode ? WORLD_FAR_RESERVE_LOADING
                                    : WORLD_FAR_RESERVE;
    if (!best && !ring_best && linearSpaceFree() > reserve)
    {
        const WorldIndexCell* far_best = NULL;
        float far_distance = 0.0f;
        for (int i = 0; i < s_cell_count; ++i)
        {
            const WorldIndexCell* cell = &s_cells[i];
            if (!(cell->flags & WORLD_CELL_SCENE)) continue;
            int dx = cell->gx - s_center_gx;
            int dy = cell->gy - s_center_gy;
            if (dx < 0) dx = -dx;
            if (dy < 0) dy = -dy;
            int cheb = dx > dy ? dx : dy;
            if (cheb > WORLD_FAR_RADIUS) continue;
            if (dx + dy <= WORLD_NEAR_RADIUS) continue;
            if (find_slot(cell->gx, cell->gy)) continue;
            float cx = ((float)cell->gx + 0.5f) * WORLD_CELL_SIZE;
            float cy = ((float)cell->gy + 0.5f) * WORLD_CELL_SIZE;
            float ddx = cx - ahead[0];
            float ddy = cy - ahead[1];
            float distance = ddx * ddx + ddy * ddy;
            if (!far_best || distance < far_distance)
            {
                far_best = cell;
                far_distance = distance;
            }
        }
        if (far_best)
        {
            WorldCellSlot* slot = free_slot();
            if (slot)
                start_load_slot(slot, far_best->gx, far_best->gy,
                                WORLD_TIER_FAR);
        }
    }

    /* LOD carpet: blocks are small (~50 KiB), so fill a few per update until
     * the whole ring is present.  A loading screen may fill eight at once. */
    int lod_budget = s_loading_mode ? 8 : 2;
    for (int lod_loads = 0; lod_loads < lod_budget; ++lod_loads)
    {
        const WorldIndexLod* best_lod = NULL;
        int best_lod_distance = 0;
        for (int i = 0; i < s_lod_count; ++i)
        {
            const WorldIndexLod* lod = &s_lods[i];
            if (!(lod->flags & WORLD_LOD_SCENE)) continue;
            int dx = lod->bx - center_bx;
            int dy = lod->by - center_by;
            if (dx < 0) dx = -dx;
            if (dy < 0) dy = -dy;
            if (dx > WORLD_LOD_RADIUS * WORLD_LOD_CELLS ||
                dy > WORLD_LOD_RADIUS * WORLD_LOD_CELLS)
                continue;
            if (find_lod_slot(lod->bx, lod->by)) continue;
            int distance = dx * dx + dy * dy;
            if (!best_lod || distance < best_lod_distance)
            {
                best_lod = lod;
                best_lod_distance = distance;
            }
        }
        if (!best_lod) break;
        WorldLodSlot* slot = free_lod_slot();
        if (!slot) break;
        if (!load_lod_slot(slot, best_lod->bx, best_lod->by))
        {
            /* Deferred (memory) or failed; do not spin on it this frame. */
            break;
        }
    }
}

/* Distance from ``eye`` to the nearest point of a block's bounding box.
 * The nearest point rather than the centre keeps a block that reaches towards
 * the camera from being dropped while it still covers the screen. */
static float lod_near_distance(const F3mCell* cell, const float eye[3])
{
    float d2 = 0.0f;
    for (int k = 0; k < 3; ++k)
    {
        float lo = cell->min[k], hi = cell->max[k];
        float t = 0.0f;
        if (eye[k] < lo) t = lo - eye[k];
        else if (eye[k] > hi) t = eye[k] - hi;
        d2 += t * t;
    }
    return sqrtf(d2);
}

void world_draw(C3D_RenderTarget* target, const float eye[3],
                float yaw_deg, float pitch_deg)
{
    (void)target;
    world_debug_flags();
    f3m_lighting_interior(false);
    f3m_stats_reset();
    /* world_draw() calls f3m_draw_cell_pass() without stream_prepare(), so the
     * pass falls back to inline culling and appends to the shared draw list.
     * Without this reset the list (2048 entries) and the prepared-pass table
     * fill after a few dozen frames; every later pass then returns early and
     * the world disappears while the cell is still resident. */
    f3m_draw_list_reset();
    if (s_dbg_trace) plat_log("world: trace begin\n");
    /* Looking more than a vertical half-FOV below the horizon puts the whole
     * dome outside the frustum; skipping it saves a full-screen blended pass. */
    if (!s_dbg_no_sky && pitch_deg > -32.0f)
    {
        f3m_draw_sky(eye, yaw_deg, pitch_deg, 60000.0f);
        trace_sync("sky");
    }
    if (s_dbg_fog && !s_dbg_no_fog)
        f3m_fog_begin(1.0f, 60000.0f, 0.00006f, 1.4f, 0xB9B4A6FF);
    f3m_camera_begin(eye, yaw_deg, pitch_deg, 60000.0f);

    /* Occlusion pre-pass over the resident cells.  The LOD carpet is not an
     * occluder: it is a coarse heightfield that sits under the real terrain,
     * so rasterising it would only add fill. */
    f3m_occlusion_begin();
    if (!s_dbg_no_cells)
        for (int i = 0; i < WORLD_MAX_RESIDENT; ++i)
            if (s_resident[i].loaded &&
                f3m_cell_visible(&s_resident[i].render, eye, yaw_deg,
                                 pitch_deg))
                f3m_occlusion_add_cell(&s_resident[i].render);
    f3m_occlusion_build();

    C3D_AlphaBlend(GPU_BLEND_ADD, GPU_BLEND_ADD,
                   GPU_ONE, GPU_ZERO, GPU_ONE, GPU_ZERO);
    C3D_DepthTest(true, GPU_GEQUAL, GPU_WRITE_ALL);
    /* Resident cells first: they write depth for their whole footprint, so
     * the LOD carpet below them fails the depth test instead of shading the
     * same pixels twice.  Where no cell is resident (diagonals, cells still
     * streaming) the LOD is still drawn and covers the horizon. */
    if (!s_dbg_no_cells)
    {
        for (int i = 0; i < WORLD_MAX_RESIDENT; ++i)
            if (s_resident[i].loaded &&
                f3m_cell_visible(&s_resident[i].render, eye, yaw_deg,
                                 pitch_deg))
                f3m_draw_cell_pass(&s_resident[i].render, false, -1);
        trace_sync("cells opaque");
    }
    if (!s_dbg_no_lod)
    {
        for (int i = 0; i < WORLD_MAX_LOD; ++i)
            if (s_lod_resident[i].loaded &&
                f3m_cell_visible(&s_lod_resident[i].render, eye, yaw_deg,
                                 pitch_deg) &&
                (s_lod_far <= 0.0f ||
                 lod_near_distance(&s_lod_resident[i].render, eye) <=
                     s_lod_far))
                f3m_draw_cell_pass(&s_lod_resident[i].render, false, -1);
        trace_sync("lod");
    }

    C3D_AlphaBlend(GPU_BLEND_ADD, GPU_BLEND_ADD,
                   GPU_SRC_ALPHA, GPU_ONE_MINUS_SRC_ALPHA,
                   GPU_SRC_ALPHA, GPU_ONE_MINUS_SRC_ALPHA);
    C3D_DepthTest(true, GPU_GEQUAL,
                  s_dbg_trans_depth ? GPU_WRITE_ALL : GPU_WRITE_COLOR);
    if (!s_dbg_no_cells)
    {
        for (int i = 0; i < WORLD_MAX_RESIDENT; ++i)
            if (s_resident[i].loaded &&
                s_resident[i].tier == WORLD_TIER_FULL &&
                f3m_cell_visible(&s_resident[i].render, eye, yaw_deg,
                                 pitch_deg))
                f3m_draw_cell_pass(&s_resident[i].render, true, 1);
        for (int i = 0; i < WORLD_MAX_RESIDENT; ++i)
            if (s_resident[i].loaded &&
                s_resident[i].tier == WORLD_TIER_FULL &&
                f3m_cell_visible(&s_resident[i].render, eye, yaw_deg,
                                 pitch_deg))
                f3m_draw_cell_pass(&s_resident[i].render, true, 0);
        trace_sync("cells transparent");
    }
    if (s_dbg_fog && !s_dbg_no_fog) f3m_fog_end();
    trace_sync("end");
}

void world_draw_interior(C3D_RenderTarget* target, F3mCell* cell,
                         const float eye[3], float yaw_deg, float pitch_deg)
{
    (void)target;
    if (!cell) return;
    f3m_lighting_interior(true);
    f3m_stats_reset();
    /* Same reason as world_draw(): the prepared-pass table and the shared
     * draw list are appended to by every f3m_draw_cell_pass().  An interior
     * has ~156 meshes, so without this reset the 2048-entry list fills after
     * a dozen frames and every later pass returns early — the room is drawn
     * for a second and then "disappears" while its geometry is still
     * resident. */
    f3m_draw_list_reset();
    f3m_camera_begin(eye, yaw_deg, pitch_deg, 60000.0f);

    C3D_AlphaBlend(GPU_BLEND_ADD, GPU_BLEND_ADD,
                   GPU_ONE, GPU_ZERO, GPU_ONE, GPU_ZERO);
    C3D_DepthTest(true, GPU_GEQUAL, GPU_WRITE_ALL);
    f3m_draw_cell_pass(cell, false, -1);

    C3D_AlphaBlend(GPU_BLEND_ADD, GPU_BLEND_ADD,
                   GPU_SRC_ALPHA, GPU_ONE_MINUS_SRC_ALPHA,
                   GPU_SRC_ALPHA, GPU_ONE_MINUS_SRC_ALPHA);
    C3D_DepthTest(true, GPU_GEQUAL,
                  s_dbg_trans_depth ? GPU_WRITE_ALL : GPU_WRITE_COLOR);
    f3m_draw_cell_pass(cell, true, 1);
    f3m_draw_cell_pass(cell, true, 0);
}
