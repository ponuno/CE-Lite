/* Runtime reader for the G5M1 game-data sidecar (see tools/assets/game_data.py). */

#include <3ds.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <math.h>

#include "plat.h"
#include "read_delay.h"
#include "game_data.h"
#include "event_log.h"
#include "physics_objects.h"
#include "physics_interaction.h"

/* The on-disk constants in game_data.h must stay identical to the runtime
 * ones; a mismatch would silently reinterpret saved bodies. */
_Static_assert(G5M_BODY_STATIC == PHYSICS_STATIC, "body type drift");
_Static_assert(G5M_BODY_DYNAMIC == PHYSICS_DYNAMIC, "body type drift");
_Static_assert(G5M_BODY_KINEMATIC == PHYSICS_KINEMATIC, "body type drift");
_Static_assert(G5M_BODY_TRIGGER == PHYSICS_TRIGGER, "body type drift");
_Static_assert(G5M_BODY_PROJECTILE == PHYSICS_PROJECTILE, "body type drift");
_Static_assert(G5M_FLAG_PICKUP == PHYSICS_FLAG_PICKUP, "flag drift");
_Static_assert(G5M_FLAG_PUSH == PHYSICS_FLAG_PUSH, "flag drift");
_Static_assert(G5M_FLAG_THROW == PHYSICS_FLAG_THROW, "flag drift");
_Static_assert(G5M_FLAG_ACTIVATE == PHYSICS_FLAG_ACTIVATE, "flag drift");
_Static_assert(G5M_FLAG_BREAKABLE == PHYSICS_FLAG_BREAKABLE, "flag drift");
_Static_assert(G5M_FLAG_PERSISTENT == PHYSICS_FLAG_PERSISTENT, "flag drift");
_Static_assert(G5M_FLAG_NO_PLAYER_COLLIDE == PHYSICS_FLAG_NO_PLAYER_COLLIDE,
               "flag drift");
_Static_assert(G5M_FLAG_APPROXIMATED == PHYSICS_FLAG_APPROXIMATED,
               "flag drift");
_Static_assert(G5M_FLAG_LOCKED == PHYSICS_FLAG_LOCKED, "flag drift");
_Static_assert(G5M_FLAG_DOOR == PHYSICS_FLAG_DOOR, "flag drift");
_Static_assert(G5M_FLAG_TRIGGER == PHYSICS_FLAG_TRIGGER, "flag drift");
_Static_assert(G5M_ACTION_PUSH == PHYSICS_ACTION_PUSH, "action drift");
_Static_assert(G5M_ACTION_PICKUP == PHYSICS_ACTION_PICKUP, "action drift");
_Static_assert(G5M_ACTION_DROP == PHYSICS_ACTION_DROP, "action drift");
_Static_assert(G5M_ACTION_THROW == PHYSICS_ACTION_THROW, "action drift");
_Static_assert(G5M_ACTION_ACTIVATE == PHYSICS_ACTION_ACTIVATE, "action drift");
_Static_assert(G5M_ACTION_OPEN == PHYSICS_ACTION_OPEN, "action drift");
_Static_assert(G5M_ACTION_TRIGGER == PHYSICS_ACTION_TRIGGER, "action drift");
_Static_assert(G5M_ACTION_DAMAGE == PHYSICS_ACTION_DAMAGE, "action drift");

static G5mScene* s_scenes;
static int s_scene_count;
static bool s_loaded;

/* Read a sidecar in one sequential pass and parse it from memory.  A G5M is
 * only ~250 KiB but the parser issues one fread per shape/field; on the 3DS
 * SD that turned into 1.1-1.4 s per cell.  The caller owns *buffer. */
static FILE* open_buffered(const char* path, void** buffer)
{
    *buffer = NULL;
    size_t size = 0;
    if (!read_file_delayed(path, buffer, &size) ||
        size == 0 || size > 64u * 1024u * 1024u)
    {
        free(*buffer);
        *buffer = NULL;
        return NULL;
    }
    FILE* f = fmemopen(*buffer, size, "rb");
    if (!f)
    {
        free(*buffer);
        *buffer = NULL;
        return NULL;
    }
    return f;
}

typedef struct
{
    FILE* f;
    const char* path;
    bool error;
} G5mReader;

static bool rd_bytes(G5mReader* r, void* out, size_t size)
{
    if (r->error) return false;
    if (fread(out, 1, size, r->f) != size)
    {
        plat_log("game: %s: truncated at %ld\n", r->path, ftell(r->f));
        r->error = true;
        return false;
    }
    return true;
}

static u32 rd_u32(G5mReader* r)
{
    u32 v = 0;
    rd_bytes(r, &v, 4);
    return v;
}

static int rd_i32(G5mReader* r)
{
    int v = 0;
    rd_bytes(r, &v, 4);
    return v;
}

static float rd_f32(G5mReader* r)
{
    float v = 0.0f;
    rd_bytes(r, &v, 4);
    return v;
}

static void rd_vec(G5mReader* r, float* out, int count)
{
    rd_bytes(r, out, (size_t)count * sizeof(float));
}

static void free_scene(G5mScene* scene)
{
    for (int ci = 0; ci < scene->cell_count; ++ci)
    {
        G5mCell* cell = &scene->cells[ci];
        for (int si = 0; si < cell->shape_count; ++si)
        {
            free(cell->shapes[si].vertices);
            free(cell->shapes[si].indices);
        }
        free(cell->shapes);
        free(cell->doors);
        free(cell->dynamics);
        free(cell->npcs);
        free(cell->items);
        free(cell->containers);
    }
    free(scene->cells);
}

void game_data_free(void)
{
    if (s_scenes)
    {
        for (int i = 0; i < s_scene_count; ++i)
            free_scene(&s_scenes[i]);
        free(s_scenes);
    }
    s_scenes = NULL;
    s_scene_count = 0;
    s_loaded = false;
}

bool game_data_load(const char* path)
{
    game_data_free();
    void* buffer = NULL;
    FILE* f = open_buffered(path, &buffer);
    if (!f)
    {
        plat_log("game: cannot open %s\n", path);
        return false;
    }
#define G5M_CLOSE() do { fclose(f); free(buffer); } while (0)
    G5mReader r = { f, path, false };
    char magic[4];
    if (!rd_bytes(&r, magic, 4) || memcmp(magic, "G5M1", 4) != 0)
    {
        plat_log("game: %s is not a G5M1 file\n", path);
        G5M_CLOSE();
        return false;
    }
    u32 version = rd_u32(&r);
    if (version < G5M_VERSION_MIN || version > G5M_VERSION_MAX)
    {
        plat_log("game: %s: unsupported G5M version %u\n", path,
                 (unsigned)version);
        G5M_CLOSE();
        return false;
    }
    u32 scene_count = rd_u32(&r);
    if (r.error || scene_count == 0 || scene_count > G5M_MAX_SCENES)
    {
        plat_log("game: %s: bad scene count %u\n", path, (unsigned)scene_count);
        G5M_CLOSE();
        return false;
    }
    s_scenes = (G5mScene*)calloc(scene_count, sizeof(G5mScene));
    if (!s_scenes)
    {
        plat_log("game: out of memory for scenes\n");
        G5M_CLOSE();
        return false;
    }
    s_scene_count = (int)scene_count;

    for (u32 si = 0; si < scene_count; ++si)
    {
        G5mScene* scene = &s_scenes[si];
        scene->form_id = rd_u32(&r);
        scene->grid_x = rd_i32(&r);
        scene->grid_y = rd_i32(&r);
        scene->flags = rd_u32(&r);
        scene->water_height = rd_f32(&r);
        rd_vec(&r, scene->spawn, 3);
        scene->spawn_yaw = rd_f32(&r);
        u32 cell_count = rd_u32(&r);
        if (r.error || cell_count > 4096)
        {
            plat_log("game: %s: bad cell count %u\n", path, (unsigned)cell_count);
            r.error = true;
            break;
        }
        scene->cell_count = (int)cell_count;
        scene->cells = (G5mCell*)calloc(cell_count ? cell_count : 1,
                                        sizeof(G5mCell));
        if (!scene->cells)
        {
            scene->cell_count = 0;
            r.error = true;
            break;
        }
        for (u32 ci = 0; ci < cell_count; ++ci)
        {
            G5mCell* cell = &scene->cells[ci];
            cell->form_id = rd_u32(&r);
            cell->gx = rd_i32(&r);
            cell->gy = rd_i32(&r);
            cell->flags = rd_u32(&r);
            rd_vec(&r, cell->terrain, G5M_TERRAIN_POINTS);
            u32 door_count = rd_u32(&r);
            if (r.error || door_count > 65536)
            {
                r.error = true;
                break;
            }
            cell->door_count = (int)door_count;
            cell->doors = (G5mDoor*)calloc(door_count ? door_count : 1,
                                           sizeof(G5mDoor));
            if (!cell->doors)
            {
                cell->door_count = 0;
                r.error = true;
                break;
            }
            for (u32 di = 0; di < door_count; ++di)
            {
                G5mDoor* door = &cell->doors[di];
                door->form_id = rd_u32(&r);
                rd_vec(&r, door->pos, 3);
                door->yaw = rd_f32(&r);
                rd_vec(&r, door->aabb, 6);
                door->dest_scene = rd_i32(&r);
                door->dest_cell = rd_i32(&r);
                rd_vec(&r, door->dest_pos, 3);
                door->dest_yaw = rd_f32(&r);
                door->locked = rd_u32(&r) != 0;
            }
            u32 shape_count = rd_u32(&r);
            if (r.error || shape_count > 65536)
            {
                r.error = true;
                break;
            }
            cell->shape_count = (int)shape_count;
            cell->shapes = (G5mShape*)calloc(shape_count ? shape_count : 1,
                                             sizeof(G5mShape));
            if (!cell->shapes)
            {
                cell->shape_count = 0;
                r.error = true;
                break;
            }
            for (u32 shi = 0; shi < shape_count; ++shi)
            {
                G5mShape* shape = &cell->shapes[shi];
                shape->type = rd_u32(&r);
                rd_vec(&r, shape->transform, 16);
                rd_vec(&r, shape->dims, 3);
                rd_vec(&r, shape->bounds, 6);
                u32 vcount = rd_u32(&r);
                if (r.error || vcount > (1u << 20))
                {
                    r.error = true;
                    break;
                }
                shape->vertex_count = vcount;
                if (vcount)
                {
                    shape->vertices = (float*)malloc(vcount * 3 * sizeof(float));
                    if (!shape->vertices)
                    {
                        r.error = true;
                        break;
                    }
                    rd_vec(&r, shape->vertices, (int)(vcount * 3));
                }
                u32 icount = rd_u32(&r);
                if (r.error || icount > (1u << 21))
                {
                    r.error = true;
                    break;
                }
                shape->index_count = icount;
                if (icount)
                {
                    shape->indices = (u16*)malloc(icount * sizeof(u16));
                    if (!shape->indices)
                    {
                        r.error = true;
                        break;
                    }
                    rd_bytes(&r, shape->indices, icount * sizeof(u16));
                }
            }
            if (r.error) break;
            if (version >= 3)
            {
                u32 dynamic_count = rd_u32(&r);
                if (r.error || dynamic_count > 65536)
                {
                    r.error = true;
                    break;
                }
                cell->dynamic_count = (int)dynamic_count;
                cell->dynamics = (G5mDynamic*)calloc(
                    dynamic_count ? dynamic_count : 1, sizeof(G5mDynamic));
                if (!cell->dynamics)
                {
                    cell->dynamic_count = 0;
                    r.error = true;
                    break;
                }
                for (u32 dyi = 0; dyi < dynamic_count; ++dyi)
                {
                    G5mDynamic* dyn = &cell->dynamics[dyi];
                    dyn->form_id = rd_u32(&r);
                    dyn->base_form_id = rd_u32(&r);
                    dyn->flags = rd_u32(&r);
                    dyn->body_type = rd_u32(&r);
                    dyn->shape_type = rd_u32(&r);
                    rd_vec(&r, dyn->position, 3);
                    rd_vec(&r, dyn->rotation, 4);
                    rd_vec(&r, dyn->shape_data, 8);
                    dyn->mass = rd_f32(&r);
                    dyn->friction = rd_f32(&r);
                    dyn->restitution = rd_f32(&r);
                    dyn->material = rd_u32(&r);
                    dyn->interaction_flags = rd_u32(&r);
                    dyn->breakable_id = rd_u32(&r);
                    dyn->linked_reference = rd_u32(&r);
                    if (r.error) break;
                    if (dyn->body_type > G5M_BODY_PROJECTILE)
                    {
                        plat_log("game: 0x%08X: bad body type %u, using "
                                 "dynamic\n", (unsigned)dyn->form_id,
                                 (unsigned)dyn->body_type);
                        dyn->body_type = G5M_BODY_DYNAMIC;
                    }
                    if (dyn->shape_type == G5M_SHAPE_CONVEX ||
                        dyn->shape_type == G5M_SHAPE_TRIANGLE_MESH)
                    {
                        /* v3 has no dynamic mesh support: fall back to the
                         * bounding box the converter should have written. */
                        plat_log("game: 0x%08X: shape type %u approximated "
                                 "as a box\n", (unsigned)dyn->form_id,
                                 (unsigned)dyn->shape_type);
                        dyn->shape_type = G5M_SHAPE_BOX;
                        dyn->flags |= G5M_FLAG_APPROXIMATED;
                    }
                    if (dyn->body_type == G5M_BODY_DYNAMIC && dyn->mass <= 0.0f)
                    {
                        plat_log("game: 0x%08X: dynamic body with mass %.3f, "
                                 "clamping to 1.0\n", (unsigned)dyn->form_id,
                                 (double)dyn->mass);
                        dyn->mass = 1.0f;
                    }
                }
            }
            if (r.error) break;
            if (version >= 4)
            {
                u32 npc_count = rd_u32(&r);
                if (r.error || npc_count > 65536)
                {
                    r.error = true;
                    break;
                }
                cell->npc_count = (int)npc_count;
                cell->npcs = (G5mNpc*)calloc(npc_count ? npc_count : 1,
                                             sizeof(G5mNpc));
                if (!cell->npcs)
                {
                    cell->npc_count = 0;
                    r.error = true;
                    break;
                }
                for (u32 ni = 0; ni < npc_count; ++ni)
                {
                    G5mNpc* npc = &cell->npcs[ni];
                    npc->form_id = rd_u32(&r);
                    npc->base_form_id = rd_u32(&r);
                    npc->flags = rd_u32(&r);
                    rd_vec(&r, npc->pos, 3);
                    npc->yaw = rd_f32(&r);
                    npc->health = rd_f32(&r);
                    npc->radius = rd_f32(&r);
                    npc->height = rd_f32(&r);
                    rd_bytes(&r, npc->name, G5M_NPC_NAME_MAX);
                    if (r.error) break;
                    /* A record without a NUL inside the field is corrupt; the
                     * name is the only string in the file. */
                    npc->name[G5M_NPC_NAME_MAX - 1] = '\0';
                    if (npc->radius <= 0.0f || npc->height <= 0.0f)
                    {
                        plat_log("game: npc 0x%08X: degenerate capsule "
                                 "(%.1f x %.1f), using defaults\n",
                                 (unsigned)npc->form_id, (double)npc->radius,
                                 (double)npc->height);
                        npc->radius = 16.0f;
                        npc->height = 72.0f;
                    }
                    if (npc->health <= 0.0f)
                        npc->health = 1.0f;
                }
            }
            if (r.error) break;
            if (version >= 5)
            {
                u32 item_count = rd_u32(&r);
                if (r.error || item_count > 65536)
                {
                    r.error = true;
                    break;
                }
                cell->item_count = (int)item_count;
                cell->items = (G5mItem*)calloc(item_count ? item_count : 1,
                                               sizeof(G5mItem));
                if (!cell->items)
                {
                    cell->item_count = 0;
                    r.error = true;
                    break;
                }
                for (u32 ii = 0; ii < item_count; ++ii)
                {
                    G5mItem* item = &cell->items[ii];
                    item->form_id = rd_u32(&r);
                    item->base_form_id = rd_u32(&r);
                    item->flags = rd_u32(&r);
                    rd_vec(&r, item->pos, 3);
                    rd_vec(&r, item->rot, 3);
                    item->count = (int)rd_u32(&r);
                    item->value = (int)rd_u32(&r);
                    item->weight = rd_f32(&r);
                    if (r.error) break;
                    if (item->count <= 0)
                        item->count = 1;
                }
                if (r.error) break;

                u32 container_count = rd_u32(&r);
                if (r.error || container_count > 65536)
                {
                    r.error = true;
                    break;
                }
                cell->container_count = (int)container_count;
                cell->containers = (G5mContainer*)calloc(
                    container_count ? container_count : 1,
                    sizeof(G5mContainer));
                if (!cell->containers)
                {
                    cell->container_count = 0;
                    r.error = true;
                    break;
                }
                for (u32 bi = 0; bi < container_count; ++bi)
                {
                    G5mContainer* cont = &cell->containers[bi];
                    u32 stacks;
                    cont->form_id = rd_u32(&r);
                    cont->base_form_id = rd_u32(&r);
                    stacks = rd_u32(&r);
                    if (r.error) break;
                    if (stacks > G5M_MAX_STACKS)
                    {
                        plat_log("game: container 0x%08X: %u stacks, "
                                 "clamping to %d\n",
                                 (unsigned)cont->form_id, (unsigned)stacks,
                                 G5M_MAX_STACKS);
                        stacks = G5M_MAX_STACKS;
                    }
                    cont->item_count = (int)stacks;
                    for (u32 si2 = 0; si2 < stacks; ++si2)
                    {
                        cont->items[si2].base_form_id = rd_u32(&r);
                        cont->items[si2].count = (int)rd_u32(&r);
                        if (r.error) break;
                    }
                    if (r.error) break;
                }
                if (r.error) break;

                u32 holder_count = rd_u32(&r);
                if (r.error || holder_count > 65536)
                {
                    r.error = true;
                    break;
                }
                for (u32 hi = 0; hi < holder_count; ++hi)
                {
                    u32 npc_id = rd_u32(&r);
                    u32 stacks = rd_u32(&r);
                    G5mNpc* owner = NULL;
                    if (r.error) break;
                    if (stacks > G5M_MAX_STACKS)
                        stacks = G5M_MAX_STACKS;
                    for (int ni = 0; ni < cell->npc_count; ++ni)
                    {
                        if (cell->npcs[ni].form_id == npc_id)
                        {
                            owner = &cell->npcs[ni];
                            break;
                        }
                    }
                    for (u32 si2 = 0; si2 < stacks; ++si2)
                    {
                        u32 base_id = rd_u32(&r);
                        int count = (int)rd_u32(&r);
                        if (r.error) break;
                        if (!owner || owner->item_count >= G5M_MAX_STACKS)
                            continue;
                        owner->items[owner->item_count].base_form_id = base_id;
                        owner->items[owner->item_count].count = count;
                        ++owner->item_count;
                    }
                    if (r.error) break;
                }
            }
            if (r.error) break;
        }
        if (r.error) break;
        rd_vec(&r, scene->lod_aabb, 6);
    }
    if (!r.error)
    {
        int trailing = fgetc(f);
        if (trailing != EOF)
        {
            plat_log("game: %s: trailing data\n", path);
            r.error = true;
        }
    }
    G5M_CLOSE();
#undef G5M_CLOSE
    if (r.error)
    {
        game_data_free();
        return false;
    }
    s_loaded = true;
    plat_log("game: %s: %d scenes\n", path, s_scene_count);
    for (int si = 0; si < s_scene_count; ++si)
    {
        G5mScene* scene = &s_scenes[si];
        int doors = 0, shapes = 0, dynamics = 0, npcs = 0;
        int items = 0, containers = 0;
        size_t est_bytes = sizeof(G5mScene) +
                           (size_t)scene->cell_count * sizeof(G5mCell);
        for (int ci = 0; ci < scene->cell_count; ++ci)
        {
            doors += scene->cells[ci].door_count;
            shapes += scene->cells[ci].shape_count;
            dynamics += scene->cells[ci].dynamic_count;
            npcs += scene->cells[ci].npc_count;
            items += scene->cells[ci].item_count;
            containers += scene->cells[ci].container_count;
            est_bytes += (size_t)scene->cells[ci].shape_count * sizeof(G5mShape);
            est_bytes += (size_t)scene->cells[ci].dynamic_count * sizeof(G5mDynamic);
            est_bytes += (size_t)scene->cells[ci].npc_count * sizeof(G5mNpc);
            est_bytes += (size_t)scene->cells[ci].item_count * sizeof(G5mItem);
            est_bytes += (size_t)scene->cells[ci].container_count *
                         sizeof(G5mContainer);
            for (int shi = 0; shi < scene->cells[ci].shape_count; ++shi)
            {
                const G5mShape* shape = &scene->cells[ci].shapes[shi];
                est_bytes += (size_t)shape->vertex_count * 3u * sizeof(float);
                est_bytes += (size_t)shape->index_count * sizeof(u16);
            }
        }
        plat_log("game: scene %d: 0x%08X grid %d,%d, %d cells, %d doors, "
                 "%d shapes, %d dynamic, %d npcs, %d items, %d containers, "
                 "spawn %.1f %.1f %.1f yaw %.3f\n",
                 si, (unsigned)scene->form_id, scene->grid_x, scene->grid_y,
                 scene->cell_count, doors, shapes, dynamics, npcs,
                 items, containers,
                 scene->spawn[0], scene->spawn[1], scene->spawn[2],
                 scene->spawn_yaw);
        event_log_write(EVT_STREAM,
                        "event=game_data_scene index=%d form=0x%08X "
                        "grid=%d,%d cells=%d doors=%d shapes=%d dynamics=%d "
                        "npcs=%d spawn=%.1f,%.1f,%.1f yaw=%.3f est_bytes=%u",
                        si, (unsigned)scene->form_id, scene->grid_x,
                        scene->grid_y, scene->cell_count, doors, shapes,
                        dynamics, npcs, scene->spawn[0], scene->spawn[1],
                        scene->spawn[2], scene->spawn_yaw,
                        (unsigned)est_bytes);
        for (int ci = 0; ci < scene->cell_count; ++ci)
        {
            G5mCell* cell = &scene->cells[ci];
            int boxes = 0, meshes = 0, verts = 0, tris = 0;
            for (int shi = 0; shi < cell->shape_count; ++shi)
            {
                G5mShape* shape = &cell->shapes[shi];
                if (shape->type == G5M_SHAPE_BOX) ++boxes;
                else if (shape->type == G5M_SHAPE_TRIANGLE_MESH)
                {
                    ++meshes;
                    verts += shape->vertex_count;
                    tris += shape->index_count / 3;
                }
            }
            plat_log("game: cell %d,%d: %d shapes (%d box, %d mesh, "
                     "%d verts, %d tris)\n", cell->gx, cell->gy,
                     cell->shape_count, boxes, meshes, verts, tris);
            if (cell->dynamic_count)
            {
                int movable = 0, kinematic = 0, breakable = 0;
                for (int dyi = 0; dyi < cell->dynamic_count; ++dyi)
                {
                    const G5mDynamic* dyn = &cell->dynamics[dyi];
                    if (dyn->body_type == G5M_BODY_DYNAMIC) ++movable;
                    else if (dyn->body_type == G5M_BODY_KINEMATIC) ++kinematic;
                    if (dyn->breakable_id) ++breakable;
                }
                plat_log("game: cell %d,%d: %d dynamic (%d movable, "
                         "%d kinematic, %d breakable)\n", cell->gx, cell->gy,
                         cell->dynamic_count, movable, kinematic, breakable);
            }
            if (cell->npc_count)
            {
                int hostile = 0;
                for (int ni = 0; ni < cell->npc_count; ++ni)
                    if (cell->npcs[ni].flags & G5M_NPC_HOSTILE) ++hostile;
                plat_log("game: cell %d,%d: %d npcs (%d hostile)\n",
                         cell->gx, cell->gy, cell->npc_count, hostile);
            }
        }
    }
    return true;
}

G5mScene* game_data_read_scene(const char* path)
{
    if (!game_data_load(path)) return NULL;
    if (s_scene_count != 1)
    {
        plat_log("game: %s: expected 1 scene, got %d\n", path, s_scene_count);
        game_data_free();
        return NULL;
    }
    G5mScene* scene = s_scenes;
    s_scenes = NULL;
    s_scene_count = 0;
    s_loaded = false;
    return scene;
}

void game_data_scene_free(G5mScene* scene)
{
    if (!scene) return;
    free_scene(scene);
    free(scene);
}

int game_data_scene_count(void)
{
    return s_loaded ? s_scene_count : 0;
}const G5mScene* game_data_scene(int index)
{
    if (!s_loaded || index < 0 || index >= s_scene_count) return NULL;
    return &s_scenes[index];
}

const G5mCell* game_data_find_cell(int gx, int gy)
{
    if (!s_loaded) return NULL;
    for (int si = 0; si < s_scene_count; ++si)
        for (int ci = 0; ci < s_scenes[si].cell_count; ++ci)
        {
            G5mCell* cell = &s_scenes[si].cells[ci];
            if (cell->gx == gx && cell->gy == gy) return cell;
        }
    return NULL;
}

const G5mCell* game_data_cell_by_formid(u32 form_id)
{
    if (!s_loaded) return NULL;
    for (int si = 0; si < s_scene_count; ++si)
        for (int ci = 0; ci < s_scenes[si].cell_count; ++ci)
            if (s_scenes[si].cells[ci].form_id == form_id)
                return &s_scenes[si].cells[ci];
    return NULL;
}

bool game_data_terrain_height(const G5mCell* cell, float x, float y,
                              float* out_height)
{
    if (!cell || !(cell->flags & G5M_CELL_HAS_TERRAIN))
        return false;
    const float cell_size = 4096.0f;
    const float step = cell_size / (G5M_TERRAIN_GRID - 1);
    float fx = (x - cell->gx * cell_size) / step;
    float fy = (y - cell->gy * cell_size) / step;
    if (fx < 0.0f) fx = 0.0f;
    if (fy < 0.0f) fy = 0.0f;
    if (fx > G5M_TERRAIN_GRID - 1) fx = G5M_TERRAIN_GRID - 1;
    if (fy > G5M_TERRAIN_GRID - 1) fy = G5M_TERRAIN_GRID - 1;
    int ix = (int)floorf(fx);
    int iy = (int)floorf(fy);
    if (ix > G5M_TERRAIN_GRID - 2) ix = G5M_TERRAIN_GRID - 2;
    if (iy > G5M_TERRAIN_GRID - 2) iy = G5M_TERRAIN_GRID - 2;
    float u = fx - ix;
    float v = fy - iy;
    const float* h = cell->terrain;
    float h00 = h[iy * G5M_TERRAIN_GRID + ix];
    float h10 = h[iy * G5M_TERRAIN_GRID + ix + 1];
    float h01 = h[(iy + 1) * G5M_TERRAIN_GRID + ix];
    float h11 = h[(iy + 1) * G5M_TERRAIN_GRID + ix + 1];
    if (u + v <= 1.0f)
        *out_height = h00 + (h10 - h00) * u + (h01 - h00) * v;
    else
        *out_height = h10 * u + h01 * v + h11 * (1.0f - u - v);
    return true;
}
