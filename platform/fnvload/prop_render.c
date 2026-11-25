/* Visible instances for dynamic props.  See prop_render.h. */

#include <stdio.h>
#include <string.h>
#include <math.h>

#include "prop_render.h"
#include "render_f3m.h"
#include "plat.h"

#define PROP_ASSET_MAX 64

typedef struct
{
    u32 base_form_id;
    F3mCell cell;
    bool loaded;
    bool failed;
} PropAsset;

static PropAsset s_assets[PROP_ASSET_MAX];
static int s_asset_count;
static int s_failed_count;
static int s_drawn;
static char s_root[512];

void prop_render_init(const char* asset_root)
{
    const char* src = asset_root ? asset_root : "";
    size_t n;
    prop_render_shutdown();
    snprintf(s_root, sizeof s_root, "%s", src);
    /* The world directory arrives with a trailing slash.  Building
     * "%s/props/..." then produced "world-prop//props/..." and the console's
     * FAT driver refused to open it (Azahar tolerates the double slash). */
    n = strlen(s_root);
    while (n > 0 && (s_root[n - 1] == '/' || s_root[n - 1] == '\\'))
        s_root[--n] = 0;
    s_asset_count = 0;
    s_failed_count = 0;
    s_drawn = 0;
}

void prop_render_shutdown(void)
{
    for (int i = 0; i < s_asset_count; ++i)
    {
        if (s_assets[i].loaded)
            f3m_unload_cell(&s_assets[i].cell);
    }
    memset(s_assets, 0, sizeof s_assets);
    s_asset_count = 0;
    s_failed_count = 0;
    s_drawn = 0;
}

static PropAsset* find_asset(u32 base_form_id)
{
    for (int i = 0; i < s_asset_count; ++i)
        if (s_assets[i].base_form_id == base_form_id)
            return &s_assets[i];
    return NULL;
}

static PropAsset* load_asset(u32 base_form_id)
{
    PropAsset* a;
    char path[640];
    char tex_root[640];
    if (s_asset_count >= PROP_ASSET_MAX)
        return NULL;
    a = &s_assets[s_asset_count++];
    memset(a, 0, sizeof *a);
    a->base_form_id = base_form_id;
    snprintf(path, sizeof path, "%s/props/%08X.f3m", s_root,
             (unsigned)base_form_id);
    /* f3m_load_cell_file() stores the asset root and load_texture()
     * concatenates it with the stored "textures/..." path, so this argument
     * must keep its trailing slash even though the prop file path above does
     * not. */
    snprintf(tex_root, sizeof tex_root, "%s/", s_root);
    if (!f3m_load_model_file(path, tex_root, &a->cell))
    {
        a->failed = true;
        ++s_failed_count;
        plat_log("prop: no visual asset %s\n", path);
        return a;
    }
    a->loaded = true;
    return a;
}

void prop_render_prepare(PhysicsWorld* world)
{
    if (!world) return;
    /* Importing a prop mesh uses the same synchronous F3M loader as a cell's
     * incremental load.  Wait for the streamer instead of resetting its
     * in-flight mesh state (the corruption path behind the free() crash). */
    if (f3m_cell_load_busy()) return;
    for (int i = 0; i < world->pool.capacity; ++i)
    {
        const PhysicsBodyRuntime* rt = &world->pool.runtime[i];
        const PhysicsBody* body = &world->pool.bodies[i];
        if (!rt->used || !body->enabled) continue;
        if (body->type != PHYSICS_DYNAMIC) continue;
        if (body->base_form_id == 0) continue;
        if (rt->state == PHYSICS_STATE_REMOVED ||
            rt->state == PHYSICS_STATE_DISABLED)
            continue;
        PropAsset* a = find_asset(body->base_form_id);
        if (!a)
            a = load_asset(body->base_form_id);
        (void)a;
    }
}

static void draw_pass(PhysicsWorld* world, const float eye[3], float max_dist,
                      bool transparent)
{
    if (!world) return;
    float max2 = max_dist * max_dist;
    for (int i = 0; i < world->pool.capacity; ++i)
    {
        const PhysicsBodyRuntime* rt = &world->pool.runtime[i];
        const PhysicsBody* body = &world->pool.bodies[i];
        if (!rt->used || !body->enabled) continue;
        if (body->type != PHYSICS_DYNAMIC) continue;
        if (body->base_form_id == 0) continue;
        if (rt->state == PHYSICS_STATE_REMOVED ||
            rt->state == PHYSICS_STATE_DISABLED ||
            rt->state == PHYSICS_STATE_HELD)
            continue;
        float dx = body->position[0] - eye[0];
        float dy = body->position[1] - eye[1];
        float dz = body->position[2] - eye[2];
        if (dx * dx + dy * dy + dz * dz > max2) continue;
        PropAsset* a = find_asset(body->base_form_id);
        if (!a || !a->loaded) continue;
        f3m_draw_model(&a->cell, body->position, body->rotation, transparent);
        if (!transparent) ++s_drawn;
    }
}

void prop_render_draw(PhysicsWorld* world, const float eye[3], float max_dist)
{
    s_drawn = 0;
    draw_pass(world, eye, max_dist, false);
    draw_pass(world, eye, max_dist, true);
}

int prop_render_asset_count(void) { return s_asset_count; }
int prop_render_failed_count(void) { return s_failed_count; }
int prop_render_drawn_count(void) { return s_drawn; }
