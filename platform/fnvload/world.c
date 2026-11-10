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
#include "collision.h"

#define WORLD_INDEX_MAGIC "W5M1"
#define WORLD_INDEX_VERSION 1
#define WORLD_CELL_SIZE 4096.0f
#define WORLD_LOD_CELLS 4

static WorldIndexCell* s_cells;
static int s_cell_count;
static WorldIndexLod* s_lods;
static int s_lod_count;
static WorldCellSlot s_resident[WORLD_MAX_RESIDENT];
static WorldLodSlot s_lod_resident[WORLD_MAX_LOD];
static char s_dir[512];
static char s_texture_root[512];
static char s_tex_root_full[640];
static char s_cell_dir[256];
static char s_lod_dir[256];
static float s_spawn[3];
static float s_spawn_yaw;
static int s_center_gx, s_center_gy;
static bool s_loaded;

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

static void cell_paths(int gx, int gy, char* scene, size_t scene_size,
                       char* game, size_t game_size)
{
    char rel[512];
    snprintf(rel, sizeof rel, "%s%d_%d.f3m", s_cell_dir, gx, gy);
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
        if ((s_resident[i].loaded || s_resident[i].failed) &&
            s_resident[i].gx == gx && s_resident[i].gy == gy)
            return &s_resident[i];
    return NULL;
}

static WorldCellSlot* free_slot(void)
{
    for (int i = 0; i < WORLD_MAX_RESIDENT; ++i)
        if (!s_resident[i].loaded && !s_resident[i].failed)
            return &s_resident[i];
    return NULL;
}

static void unload_slot(WorldCellSlot* slot)
{
    if (!slot) return;
    if (slot->loaded)
    {
        plat_log("world: unload %d,%d (linear free %u)\n", slot->gx, slot->gy,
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

static bool load_slot(WorldCellSlot* slot, int gx, int gy)
{
    char scene_path[640], game_path[640];
    cell_paths(gx, gy, scene_path, sizeof scene_path,
               game_path, sizeof game_path);
    slot->gx = gx;
    slot->gy = gy;
    if (!f3m_load_cell_file(scene_path, s_dir, &slot->meta))
    {
        slot->failed = true;
        return false;
    }
    if (linearSpaceFree() < (size_t)slot->meta.size + 512 * 1024)
    {
        static unsigned defer_tick;
        if ((defer_tick++ % 300) == 0)
            plat_log("world: defer %d,%d (%ld bytes, linear free %u)\n",
                     gx, gy, slot->meta.size, (unsigned)linearSpaceFree());
        return false;
    }
    if (!f3m_reload_cell_file(&slot->meta, &slot->render))
    {
        slot->failed = true;
        return false;
    }
    slot->scene = game_data_read_scene(game_path);
    slot->loaded = true;
    plat_log("world: load %d,%d: %d meshes%s, resident %d, linear free %u\n",
             gx, gy, slot->render.mesh_count,
             slot->scene ? ", collision" : ", no game data",
             world_resident_count(), (unsigned)linearSpaceFree());
    return true;
}

static bool load_lod_slot(WorldLodSlot* slot, int bx, int by)
{
    char path[640];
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
    plat_log("world: load lod %d,%d: %d meshes, linear free %u\n",
             bx, by, slot->render.mesh_count, (unsigned)linearSpaceFree());
    return true;
}

bool world_load(const char* dir)
{
    world_free();
    snprintf(s_dir, sizeof s_dir, "%s", dir);
    char path[640];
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
    rd_i32(&r); rd_i32(&r);              /* grid min */
    rd_i32(&r); rd_i32(&r);              /* grid max */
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
    plat_log("world: %s: world 0x%08X, %d cells, %d LOD blocks, spawn "
             "%.1f %.1f %.1f yaw %.3f, textures %s\n", path,
             (unsigned)world_id, s_cell_count, s_lod_count,
             s_spawn[0], s_spawn[1], s_spawn[2], s_spawn_yaw,
             s_texture_root);
    return true;
}

void world_free(void)
{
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
    s_loaded = false;
    f3m_texture_cache_clear();
    collision_set_cell_source(NULL);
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

int world_resident_lod_count(void)
{
    int n = 0;
    for (int i = 0; i < WORLD_MAX_LOD; ++i)
        if (s_lod_resident[i].loaded) ++n;
    return n;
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
    for (int i = 0; i < WORLD_MAX_RESIDENT; ++i)
    {
        WorldCellSlot* slot = &s_resident[i];
        if (!slot->loaded || !slot->scene || slot->scene->cell_count == 0)
            continue;
        if (slot->scene->cells[0].gx == gx && slot->scene->cells[0].gy == gy)
            return &slot->scene->cells[0];
    }
    return NULL;
}

void world_update(const float eye[3])
{
    if (!s_loaded) return;
    s_center_gx = (int)floorf(eye[0] / WORLD_CELL_SIZE);
    s_center_gy = (int)floorf(eye[1] / WORLD_CELL_SIZE);

    /* Unload far cells first; this keeps a ring swap under the heap limit. */
    for (int i = 0; i < WORLD_MAX_RESIDENT; ++i)
    {
        WorldCellSlot* slot = &s_resident[i];
        if (!slot->loaded && !slot->failed) continue;
        int dx = slot->gx - s_center_gx;
        int dy = slot->gy - s_center_gy;
        if (dx < 0) dx = -dx;
        if (dy < 0) dy = -dy;
        if (dx + dy > WORLD_NEAR_RADIUS)
            unload_slot(slot);
    }
    for (int i = 0; i < WORLD_MAX_LOD; ++i)
    {
        WorldLodSlot* slot = &s_lod_resident[i];
        if (!slot->loaded && !slot->failed) continue;
        int dx = (slot->bx / WORLD_LOD_CELLS) -
                 (s_center_gx / WORLD_LOD_CELLS);
        int dy = (slot->by / WORLD_LOD_CELLS) -
                 (s_center_gy / WORLD_LOD_CELLS);
        if (dx < 0) dx = -dx;
        if (dy < 0) dy = -dy;
        if (dx > WORLD_LOD_RADIUS || dy > WORLD_LOD_RADIUS)
            unload_lod_slot(slot);
    }

    /* Load at most one near cell and one LOD block per update. */
    const WorldIndexCell* best = NULL;
    int best_distance = 0;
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
        int distance = dx * dx + dy * dy;
        if (!best || distance < best_distance)
        {
            best = cell;
            best_distance = distance;
        }
    }
    if (best)
    {
        WorldCellSlot* slot = free_slot();
        if (slot) load_slot(slot, best->gx, best->gy);
    }

    const WorldIndexLod* best_lod = NULL;
    int best_lod_distance = 0;
    int center_bx = (s_center_gx / WORLD_LOD_CELLS) * WORLD_LOD_CELLS;
    int center_by = (s_center_gy / WORLD_LOD_CELLS) * WORLD_LOD_CELLS;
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
    if (best_lod)
    {
        WorldLodSlot* slot = free_lod_slot();
        if (slot) load_lod_slot(slot, best_lod->bx, best_lod->by);
    }
}

void world_draw(C3D_RenderTarget* target, const float eye[3],
                float yaw_deg, float pitch_deg)
{
    (void)target;
    f3m_draw_sky(eye, yaw_deg, pitch_deg, 60000.0f);
    f3m_fog_begin(1.0f, 60000.0f, 0.00009f, 1.4f, 0xB9B4A6);
    f3m_camera_begin(eye, yaw_deg, pitch_deg, 60000.0f);

    C3D_AlphaBlend(GPU_BLEND_ADD, GPU_BLEND_ADD,
                   GPU_ONE, GPU_ZERO, GPU_ONE, GPU_ZERO);
    C3D_DepthTest(true, GPU_GEQUAL, GPU_WRITE_ALL);
    for (int i = 0; i < WORLD_MAX_RESIDENT; ++i)
        if (s_resident[i].loaded &&
            f3m_cell_visible(&s_resident[i].render, eye, yaw_deg, pitch_deg))
            f3m_draw_cell_pass(&s_resident[i].render, false, -1);
    for (int i = 0; i < WORLD_MAX_LOD; ++i)
        if (s_lod_resident[i].loaded &&
            f3m_cell_visible(&s_lod_resident[i].render, eye, yaw_deg, pitch_deg))
            f3m_draw_cell_pass(&s_lod_resident[i].render, false, -1);

    C3D_AlphaBlend(GPU_BLEND_ADD, GPU_BLEND_ADD,
                   GPU_SRC_ALPHA, GPU_ONE_MINUS_SRC_ALPHA,
                   GPU_SRC_ALPHA, GPU_ONE_MINUS_SRC_ALPHA);
    C3D_DepthTest(true, GPU_GEQUAL, GPU_WRITE_COLOR);
    for (int i = 0; i < WORLD_MAX_RESIDENT; ++i)
        if (s_resident[i].loaded &&
            f3m_cell_visible(&s_resident[i].render, eye, yaw_deg, pitch_deg))
            f3m_draw_cell_pass(&s_resident[i].render, true, 1);
    for (int i = 0; i < WORLD_MAX_RESIDENT; ++i)
        if (s_resident[i].loaded &&
            f3m_cell_visible(&s_resident[i].render, eye, yaw_deg, pitch_deg))
            f3m_draw_cell_pass(&s_resident[i].render, true, 0);
    f3m_fog_end();
}
