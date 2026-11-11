/* Stage 5 fixed-step game loop.
 *
 * M4 adds door interaction and a two-world slice: exterior area.f3m and
 * interior.f3m.  The player activates a door with A; a short black fade hides
 * the streaming/scene reload, then the player is placed at the XTEL dest.
 */

#include <3ds.h>
#include <citro3d.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <math.h>

#include "plat.h"
#include "game.h"
#include "game_data.h"
#include "render_f3m.h"
#include "stream.h"
#include "collision.h"
#include "player.h"
#include "hud.h"
#include "interact.h"
#include "game_state.h"
#include "game_pause.h"
#include "save_game.h"
#include "save_debug.h"
#include "save_player.h"
#include "save_physics_bridge.h"
#include "pipboy.h"
#include "pipboy_theme.h"
#include "pipboy_settings.h"
#include "top_ui.h"
#include "physics.h"
#include "physics_interaction.h"
#include "physics_save.h"
#include "physics_debug.h"
#include "event_log.h"

#define FIXED_DT (1.0f / 60.0f)

/* Dynamic-object physics.  The world is rebuilt from the G5M dynamic section
 * on every world load; only the logical state survives in the save file. */
#define PHYSICS_SAVE_PATH "sdmc:/3ds/fnv/physics.sav"
#define PHYSICS_PLAYER_RADIUS 24.0f
#define PHYSICS_PLAYER_HEIGHT 72.0f
#define PHYSICS_REACH 128.0f
#define PHYSICS_HOLD_DISTANCE 96.0f
#define PHYSICS_THROW_SPEED 900.0f
#define PHYSICS_PUSH_IMPULSE 250.0f

static PhysicsWorld s_physics;
static bool s_physics_ready;
#define FADE_FRAMES 12
#define DOOR_COOLDOWN 30

typedef struct SaveRuntime
{
    Player* player;
    const G5mScene* scene;
    bool interior;
} SaveRuntime;

static SaveRuntime s_save_runtime;

#define EXTERIOR_SCENE "sdmc:/3ds/fnvviewer/area.f3m"
#define EXTERIOR_GAME  "sdmc:/3ds/fnvviewer/area.game"
#define INTERIOR_SCENE "sdmc:/3ds/fnvviewer/interior.f3m"
#define INTERIOR_GAME  "sdmc:/3ds/fnvviewer/interior.game"

static bool autoplay(void)
{
    static int v = -1;
    if (v < 0)
    {
        FILE* f = fopen("sdmc:/3ds/fnv/autoplay.txt", "rb");
        v = f != NULL;
        if (f) fclose(f);
    }
    return v != 0;
}

/* "turn" in autoplay.txt keeps the old circular path; an empty file walks
 * straight, which is what wall/door tests want. */
static bool autoplay_turn(void)
{
    static int v = -1;
    if (v < 0)
    {
        v = 0;
        FILE* f = fopen("sdmc:/3ds/fnv/autoplay.txt", "rb");
        if (f)
        {
            char buf[32] = {0};
            if (fgets(buf, sizeof buf, f) && strstr(buf, "turn"))
                v = 1;
            fclose(f);
        }
    }
    return v != 0;
}

static bool autoplay_look(void)
{
    static int v = -1;
    if (v < 0)
    {
        v = 0;
        FILE* f = fopen("sdmc:/3ds/fnv/autoplay.txt", "rb");
        if (f)
        {
            char buf[32] = {0};
            if (fgets(buf, sizeof buf, f) && strstr(buf, "look"))
                v = 1;
            fclose(f);
        }
    }
    return v != 0;
}

/* Feed the Pip-Boy snapshot with the current world location and door markers. */
static void update_pipboy_world(const G5mScene* scene, const Player* player,
                                bool interior)
{
    char name[48];
    int gx, gy, i, j;
    if (!scene || !player)
        return;
    gx = (int)floorf(player->pos[0] / 4096.0f);
    gy = (int)floorf(player->pos[1] / 4096.0f);
    {
        u32 cell_id = scene->form_id;
        if (interior && scene->cell_count > 0)
            cell_id = scene->cells[0].form_id;
        else
        {
            for (i = 0; i < scene->cell_count; ++i)
                if (scene->cells[i].gx == gx && scene->cells[i].gy == gy)
                {
                    cell_id = scene->cells[i].form_id;
                    break;
                }
        }
        game_state_set_world(scene->form_id, cell_id);
    }
    game_state_set_player_view(player->yaw, player->pitch);
    s_save_runtime.player = (Player*)player;
    s_save_runtime.scene = scene;
    s_save_runtime.interior = interior;
    if (interior)
        snprintf(name, sizeof name, "INTERIOR %08X", (unsigned)scene->form_id);
    else
        snprintf(name, sizeof name, "GOODSPRINGS");
    game_state_set_location(name, player->pos[0], player->pos[1],
                            player->pos[2], player->yaw, gx, gy);
    game_state_clear_markers();
    for (i = 0; i < scene->cell_count; ++i)
    {
        const G5mCell* cell = &scene->cells[i];
        for (j = 0; j < cell->door_count; ++j)
            game_state_add_marker(cell->doors[j].form_id,
                                  cell->doors[j].pos[0],
                                  cell->doors[j].pos[1], 1, "DOOR");
    }
}

static bool file_exists(const char* path)
{
    FILE* f = fopen(path, "rb");
    if (!f)
        return false;
    fclose(f);
    return true;
}

/* Door markers for the top screen.  The list is bounded and rebuilt only when
 * the loaded scene changes. */
static void update_top_markers(const G5mScene* scene)
{
    WorldMarker markers[TOP_UI_MARKER_MAX];
    const TopUiTheme* th = top_ui_theme_current();
    int n = 0, i, j;
    if (!scene)
    {
        top_ui_clear_markers();
        return;
    }
    for (i = 0; i < scene->cell_count && n < TOP_UI_MARKER_MAX; ++i)
    {
        const G5mCell* cell = &scene->cells[i];
        for (j = 0; j < cell->door_count && n < TOP_UI_MARKER_MAX; ++j)
        {
            const G5mDoor* door = &cell->doors[j];
            WorldMarker* m = &markers[n++];
            bool locked = door->locked &&
                          !game_state_world_has_flag(door->form_id,
                                                     SAVE_REF_UNLOCKED);
            memset(m, 0, sizeof *m);
            m->id = door->form_id;
            m->world_position[0] = door->pos[0];
            m->world_position[1] = door->pos[1];
            m->world_position[2] = door->pos[2];
            m->kind = TOP_MARKER_DOOR;
            m->color = locked ? th->warning : 0;
            m->show_distance = true;
            snprintf(m->label, sizeof m->label, "%s",
                     locked ? "LOCKED" : "DOOR");
        }
    }
    top_ui_set_markers(markers, n);
}

static void snap_to_ground(float pos[3])
{
    float ground;
    if (collision_terrain_height(pos[0], pos[1], &ground))
        pos[2] = ground + 32.0f;
}

/* ---- save/load bridge ---------------------------------------------------- */

static void save_log_line(const char* line)
{
    plat_log("save: %s\n", line);
}

static void save_notify_cb(void* user, const char* text, bool error)
{
    const PipBoyTheme* pth = pipboy_theme_current();
    const TopUiTheme* tth = top_ui_theme_current();
    (void)user;
    if (!text)
        return;
    pipboy_notify(text, error ? pth->critical : pth->primary_bright, 180);
    top_ui_notify(text, error ? tth->warning : tth->primary_bright, 180);
}

static bool save_prepare_world(void* user, u32 world_id, u32 cell_id)
{
    SaveRuntime* rt = (SaveRuntime*)user;
    (void)cell_id;
    if (world_id == 0)
        return true;
    if (rt && rt->scene && rt->scene->form_id == world_id)
        return true;
    plat_log("save: world 0x%08X is not the loaded scene\n",
             (unsigned)world_id);
    return false;
}

static void save_apply_player(void* user, const SavePlayerState* save)
{
    SaveRuntime* rt = (SaveRuntime*)user;
    float yaw = 0.0f, pitch = 0.0f, ground = 0.0f;
    bool has_ground;
    if (!rt || !rt->player || !save)
        return;
    save_player_yaw_pitch_from_rotation(save->rotation, &yaw, &pitch);
    rt->player->pos[0] = save->position[0];
    rt->player->pos[1] = save->position[1];
    rt->player->pos[2] = save->position[2];
    rt->player->yaw = yaw;
    rt->player->pitch = pitch;
    rt->player->vel[0] = 0.0f;
    rt->player->vel[1] = 0.0f;
    rt->player->vel[2] = 0.0f;
    rt->player->grounded = false;
    rt->player->crouched = (save->flags & SAVE_PLAYER_FLAG_CROUCHED) != 0;
    rt->player->running = (save->flags & SAVE_PLAYER_FLAG_RUNNING) != 0;

    /* A position below the world or far under the local terrain is repaired
     * instead of letting the capsule fall through on the next step. */
    has_ground = collision_terrain_height(save->position[0],
                                          save->position[1], &ground);
    if (save->position[2] < -100000.0f ||
        (has_ground && save->position[2] < ground - 128.0f))
    {
        snap_to_ground(rt->player->pos);
        top_ui_notify("SPAWN CORRECTED", top_ui_theme_current()->warning, 120);
    }
}

static void save_apply_inventory(void* user, int count)
{
    (void)user;
    (void)count;
}

static void save_apply_world(void* user, int count)
{
    SaveRuntime* rt = (SaveRuntime*)user;
    (void)count;
    if (rt && rt->scene && rt->player)
    {
        update_pipboy_world(rt->scene, rt->player, rt->interior);
        update_top_markers(rt->scene);
    }
}

static void save_restore_dynamic(void* user, const PersistentObjectState* object)
{
    (void)user;
    if (!s_physics_ready || !object)
        return;
    if (!save_physics_restore_object(&s_physics, object))
        save_debug_log("dynamic 0x%08X has no matching body",
                       (unsigned)object->form_id);
}

static void setup_save_runtime(void)
{
    SaveGameHooks hooks;
    memset(&hooks, 0, sizeof hooks);
    hooks.user = &s_save_runtime;
    hooks.prepare_world = save_prepare_world;
    hooks.apply_player = save_apply_player;
    hooks.apply_inventory = save_apply_inventory;
    hooks.apply_world = save_apply_world;
    hooks.restore_dynamic = save_restore_dynamic;
    hooks.notify = save_notify_cb;
    save_game_set_hooks(&hooks);
    save_debug_set_log(save_log_line);
}

/* A one-shot debug command, used by automated runs and by the hardware soak:
 * sdmc:/3ds/fnv/savecmd.txt = "save 0" | "load 0" | "delete 0" | "save auto".
 * The Pip-Boy save/load screen will call the same API directly later. */
static void process_save_command(void)
{
    FILE* f = fopen("sdmc:/3ds/fnv/savecmd.txt", "rb");
    char line[64] = {0};
    char action[16] = {0};
    char argument[16] = {0};
    int slot;
    if (!f)
        return;
    if (!fgets(line, sizeof line, f))
    {
        fclose(f);
        remove("sdmc:/3ds/fnv/savecmd.txt");
        return;
    }
    fclose(f);
    remove("sdmc:/3ds/fnv/savecmd.txt");
    if (sscanf(line, "%15s %15s", action, argument) != 2)
        return;
    if (!strcmp(argument, "auto"))
        slot = SAVE_SLOT_AUTOSAVE;
    else
        slot = atoi(argument);
    if (!strcmp(action, "save"))
    {
        if (s_physics_ready)
            save_physics_export_world(&s_physics);
        event_log_write(EVT_SAVE, "event=save slot=%d begin", slot);
        save_game_write(slot);
    }
    else if (!strcmp(action, "load"))
    {
        event_log_write(EVT_SAVE, "event=load slot=%d begin", slot);
        save_game_load(slot);
    }
    else if (!strcmp(action, "delete"))
    {
        event_log_write(EVT_SAVE, "event=delete slot=%d", slot);
        save_game_delete(slot);
    }
    else
    {
        plat_log("save: unknown command '%s'\n", action);
        event_log_write(EVT_ERROR, "event=save_bad_command name=%s", action);
    }
}

/* Debug override: sdmc:/3ds/fnv/spawn.txt = "x y z yaw_deg". */
static bool read_spawn_override(float pos[3], float* yaw_rad)
{
    FILE* f = fopen("sdmc:/3ds/fnv/spawn.txt", "rb");
    if (!f) return false;
    float x, y, z, yaw_deg;
    int n = fscanf(f, "%f %f %f %f", &x, &y, &z, &yaw_deg);
    fclose(f);
    if (n != 4) return false;
    pos[0] = x; pos[1] = y; pos[2] = z;
    *yaw_rad = yaw_deg * (3.14159265f / 180.0f);
    plat_log("game: spawn.txt override %.1f %.1f %.1f yaw %.1f\n",
             x, y, z, yaw_deg);
    return true;
}

static void setup_screens(void)
{
    /* consoleInit(GFX_TOP) selected RGB565 during start-up.  The render target
     * transfers RGB8, so restore the matching LCD format too. */
    unsigned old_top_format = (unsigned)gfxGetScreenFormat(GFX_TOP);
    gfxSetScreenFormat(GFX_TOP, GSP_BGR8_OES);
    gfxSetDoubleBuffering(GFX_TOP, true);
    gfxScreenSwapBuffers(GFX_TOP, false);
    gspWaitForVBlank();
    /* Both LCDs are owned by the renderer from here on.  Leaving the console
     * on GFX_TOP meant every plat_log() wrote RGB565 text into the BGR8
     * framebuffer, which flashed log lines over the 3D view and could crash
     * the GPU; keep logging to the file only.  Clear the old console frame
     * before the (possibly slow) scene load. */
    os_log_console(0);
    os_clear_top_lcd();
    plat_log("game: top framebuffer format %u -> %u (BGR8), transfer RGB8\n",
             old_top_format, (unsigned)gfxGetScreenFormat(GFX_TOP));
}

/* ---- dynamic-object physics ---------------------------------------------- */

static void view_dir(float yaw, float pitch, float dir[3])
{
    float cp = cosf(pitch);
    dir[0] = cp * cosf(yaw);
    dir[1] = cp * sinf(yaw);
    dir[2] = sinf(pitch);
}

/* G5M shape values -> runtime shapes.  Convex and mesh bodies are rejected by
 * the reader, so only the three primitives reach this point. */
static bool dynamic_shape(const G5mDynamic* dyn, PhysicsShape* shape)
{
    memset(shape, 0, sizeof *shape);
    switch (dyn->shape_type)
    {
        case G5M_SHAPE_BOX:
            shape->type = PHYSICS_SHAPE_BOX;
            shape->half_extents[0] = dyn->shape_data[0];
            shape->half_extents[1] = dyn->shape_data[1];
            shape->half_extents[2] = dyn->shape_data[2];
            return true;
        case G5M_SHAPE_SPHERE:
            shape->type = PHYSICS_SHAPE_SPHERE;
            shape->radius = dyn->shape_data[0];
            return true;
        case G5M_SHAPE_CAPSULE:
            shape->type = PHYSICS_SHAPE_CAPSULE;
            shape->radius = dyn->shape_data[0];
            shape->half_height = dyn->shape_data[1];
            return true;
        default:
            return false;
    }
}

static void physics_load_scene(const G5mScene* scene)
{
    if (!s_physics_ready || !scene) return;
    physics_world_clear(&s_physics);
    int added = 0, skipped = 0;
    for (int ci = 0; ci < scene->cell_count; ++ci)
    {
        const G5mCell* cell = &scene->cells[ci];
        for (int di = 0; di < cell->dynamic_count; ++di)
        {
            const G5mDynamic* dyn = &cell->dynamics[di];
            PhysicsShape shape;
            if (!dynamic_shape(dyn, &shape))
            {
                ++skipped;
                continue;
            }
            PhysicsBodyDesc desc;
            memset(&desc, 0, sizeof desc);
            desc.form_id = dyn->form_id;
            desc.base_form_id = dyn->base_form_id;
            desc.type = (PhysicsBodyType)dyn->body_type;
            desc.shape = shape;
            memcpy(desc.position, dyn->position, sizeof desc.position);
            memcpy(desc.rotation, dyn->rotation, sizeof desc.rotation);
            desc.mass = dyn->mass;
            desc.friction = dyn->friction;
            desc.restitution = dyn->restitution;
            desc.flags = dyn->flags;
            desc.material = dyn->material;
            desc.interaction_flags = dyn->interaction_flags;
            desc.breakable_id = dyn->breakable_id;
            desc.linked_reference = dyn->linked_reference;
            desc.cell_id = cell->form_id;
            desc.priority = (dyn->flags & G5M_FLAG_PERSISTENT) ? 1 : 0;
            if (physics_world_add(&s_physics, &desc) < 0) ++skipped;
            else ++added;
        }
    }
    plat_log("physics: %d bodies from %d cells (%d skipped)\n", added,
             scene->cell_count, skipped);
    event_log_write(EVT_PHYSICS,
                    "event=physics_scene bodies=%d cells=%d skipped=%d "
                    "linear_free=%u",
                    added, scene->cell_count, skipped,
                    (unsigned)linearSpaceFree());
}

/* The save holds the last world's dynamic state.  Bodies are matched by form
 * ID, so a section written for another world simply applies nothing. */
static void physics_save_state(void)
{
    if (!s_physics_ready) return;
    int size = physics_save_size(&s_physics);
    if (size <= 0) return;
    u8* buffer = (u8*)malloc((size_t)size);
    if (!buffer) return;
    int written = physics_save_write(&s_physics, buffer, size);
    if (written > 0)
    {
        FILE* f = fopen(PHYSICS_SAVE_PATH, "wb");
        if (f)
        {
            fwrite(buffer, 1, (size_t)written, f);
            fclose(f);
            plat_log("physics: saved %d bytes to %s\n", written,
                     PHYSICS_SAVE_PATH);
            event_log_write(EVT_SAVE, "event=physics_save bytes=%d path=%s",
                            written, PHYSICS_SAVE_PATH);
        }
    }
    free(buffer);
}

static void physics_restore_state(void)
{
    if (!s_physics_ready) return;
    FILE* f = fopen(PHYSICS_SAVE_PATH, "rb");
    if (!f) return;
    fseek(f, 0, SEEK_END);
    long size = ftell(f);
    fseek(f, 0, SEEK_SET);
    if (size <= 0 || size > (1 << 20))
    {
        fclose(f);
        return;
    }
    u8* buffer = (u8*)malloc((size_t)size);
    if (!buffer)
    {
        fclose(f);
        return;
    }
    size_t got = fread(buffer, 1, (size_t)size, f);
    fclose(f);
    int applied = physics_save_read(&s_physics, buffer, (int)got);
    free(buffer);
    plat_log("physics: restored %d bodies from %s\n", applied,
             PHYSICS_SAVE_PATH);
}

static int physics_probe_body(const float eye[3], float yaw, float pitch,
                              float max_dist, float* out_dist)
{
    if (!s_physics_ready) return -1;
    float dir[3];
    view_dir(yaw, pitch, dir);
    return physics_world_raycast(&s_physics, eye, dir, max_dist, out_dist);
}

static void physics_debug_box(void* user, const float centre[3],
                              const float half[3], const float rotation[4],
                              u32 rgba)
{
    (void)user;
    f3m_draw_debug_box(centre, half, rotation, rgba);
}

static bool load_world(const char* scene_path, const char* game_path,
                       const char* asset_root, bool interior,
                       bool use_spawn_file, const float* override_pos,
                       float override_yaw, Player* player,
                       const G5mScene** out_scene)
{
    (void)interior;
    stream_free();
    f3m_free_scene();
    /* Both only queue their GPU buffers because the previous frame may still
     * be reading them.  Wait for it before loading the next world so the
     * transition does not need old and new geometry in the linear heap at
     * the same time. */
    C3D_FrameSync();
    f3m_texture_cache_flush();
    game_data_free();
    if (!game_data_load(game_path))
        return false;
    if (game_data_scene_count() == 0)
    {
        plat_log("game: no scenes in %s\n", game_path);
        game_data_free();
        return false;
    }
    if (!f3m_load_scene(scene_path, asset_root))
    {
        f3m_free_scene();
        game_data_free();
        return false;
    }
    stream_init();
    const G5mScene* scene = game_data_scene(0);
    float spawn[3] = { scene->spawn[0], scene->spawn[1], scene->spawn[2] };
    float yaw = scene->spawn_yaw;
    if (override_pos)
    {
        spawn[0] = override_pos[0];
        spawn[1] = override_pos[1];
        spawn[2] = override_pos[2];
        yaw = override_yaw;
    }
    else if (use_spawn_file)
        read_spawn_override(spawn, &yaw);
    if (spawn[2] <= 0.0f)
        snap_to_ground(spawn);
    player_init(player, spawn, yaw);
    physics_load_scene(scene);
    physics_restore_state();
    float eye[3];
    player_eye(player, eye);
    stream_update(eye);
    if (stream_resident_count() == 0)
    {
        plat_log("game: no resident cells in %s\n", scene_path);
        stream_free();
        f3m_free_scene();
        game_data_free();
        return false;
    }
    plat_log("game: world %s: spawn %.1f %.1f %.1f yaw %.3f, resident %d, "
             "linear free %u\n", scene_path, spawn[0], spawn[1], spawn[2],
             yaw, stream_resident_count(), (unsigned)linearSpaceFree());
    event_log_write(EVT_STREAM,
                    "event=game_world_loaded scene=%s data=%s resident=%d "
                    "spawn=%.1f,%.1f,%.1f linear_free=%u",
                    scene_path, game_path, stream_resident_count(),
                    spawn[0], spawn[1], spawn[2],
                    (unsigned)linearSpaceFree());
    event_log_memory("game_world_loaded");
    *out_scene = scene;
    return true;
}

static void draw_transition(C3D_RenderTarget* target, u32 frame)
{
    C3D_FrameBegin(C3D_FRAME_SYNCDRAW);
    C3D_RenderTargetClear(target, C3D_CLEAR_ALL, 0x000000FF, 0);
    C3D_FrameDrawOn(target);
    top_ui_draw_transition(frame);
    C3D_FrameEnd(0);
}

int game_run(const char* scene_path, const char* game_path,
             const char* asset_root, int max_frames)
{
    size_t linear_before = linearSpaceFree();
    plat_log("game: stage 5 scene %s, data %s\n", scene_path, game_path);
    setup_screens();

    C3D_RenderTarget* target = NULL;
    if (!f3m_gpu_init(&target))
        return -1;
    game_state_init();
    setup_save_runtime();
    if (!pipboy_init(target))
    {
        plat_log("game: pipboy init failed; continuing without lower screen\n");
    }
    top_ui_init();
    top_ui_set_debug(pipboy_debug_hud());

    {
        PhysicsConfig pcfg;
        PhysicsWorldQuery pquery = collision_physics_query();
        physics_config_default(&pcfg);
        physics_world_init(&s_physics, &pcfg, &pquery);
        s_physics_ready = true;
    }

    Player player;
    const G5mScene* scene = NULL;
    bool interior = false;
    if (!load_world(scene_path, game_path, asset_root, false, true, NULL, 0.0f,
                    &player, &scene))
    {
        pipboy_shutdown();
        f3m_gpu_shutdown(target);
        return -1;
    }
    update_pipboy_world(scene, &player, interior);
    update_top_markers(scene);
    pipboy_notify("PIP-BOY ONLINE", pipboy_theme_current()->primary_bright, 150);
    top_ui_notify("GOODSPRINGS", top_ui_theme_current()->primary_bright, 150);
    /* Opt-in test hooks: a demo dialogue and periodic damage feedback. */
    if (file_exists("sdmc:/3ds/fnv/dialogue.txt"))
        top_ui_open_demo_dialogue();
    bool damage_test = file_exists("sdmc:/3ds/fnv/damage.txt");
    bool skip_topui = file_exists("sdmc:/3ds/fnv/notopui.txt");
    bool skip_pipboy = file_exists("sdmc:/3ds/fnv/nopipboy.txt");

    int frames = 0;
    bool auto_play = autoplay();
    bool auto_turn = autoplay_turn();
    bool auto_look = autoplay_look();
    if (auto_play && max_frames <= 0) max_frames = 1800;
    if (auto_play) plat_log("game: autoplay.txt found: walking forward (max %d frames)\n", max_frames);
    unsigned long long freq = os_tick_freq();
    unsigned long long last = os_ticks();
    float accum = 0.0f;
    float fps = 0.0f;
    int transition = 0;
    int transition_frames = 0;
    int door_cooldown = DOOR_COOLDOWN;
    int settle_frames = 0;
    float pending_pos[3] = { 0.0f, 0.0f, 0.0f };
    float pending_yaw = 0.0f;
    bool was_paused = false;

    while (aptMainLoop())
    {
        hidScanInput();
        u32 held = hidKeysHeld();
        u32 down = hidKeysDown();
        event_log_set_frame((uint32_t)frames);
        if (down & KEY_SELECT)
            break;
        bool modal_before = game_is_paused();
        {
            bool dialogue_was_active = top_ui_dialogue_active();
            top_ui_update_input(down, held);
            /* A modal dialogue owns A/B and the D-pad; the lower screen may
             * keep rendering but must not act on the same key press. */
            if (dialogue_was_active || top_ui_dialogue_active())
                pipboy_update_input(0, 0);
            else
                pipboy_update_input(down, held);
        }

        bool paused = game_is_paused();
        /* The key that closes a modal must not leak into gameplay (B would
         * otherwise jump on the same frame the dialogue/Pip-Boy closes). */
        if (modal_before && !paused)
        {
            down = 0;
            held = 0;
        }
        if (paused != was_paused)
        {
            last = os_ticks();
            accum = 0.0f;
            was_paused = paused;
            event_log_write(EVT_INPUT, "event=pause active=%d reason=%d",
                            paused ? 1 : 0, (int)game_pause_reason());
        }
        if (max_frames > 0 && frames >= max_frames) break;

        if (!paused && (frames % 60) == 0)
            process_save_command();

        if (damage_test && !paused && (frames % 180) == 0)
        {
            float angle = player.yaw + (float)((frames / 180) % 4) * 1.5707963f;
            if ((frames % 720) == 0)
                top_ui_damage(5, angle, false, true);
            else
                top_ui_damage(10, angle, (frames % 360) == 0, false);
        }

        if (auto_play)
        {
            if (auto_look)
                held |= KEY_CSTICK_RIGHT;
            else
            {
                held |= KEY_CPAD_UP;
                if (auto_turn && (frames % 240) < 120)
                    held |= KEY_CSTICK_RIGHT;
            }
            if ((frames % 120) == 0)
                down |= KEY_A;
        }

        unsigned long long now = os_ticks();
        float dt = freq ? (float)((double)(now - last) / (double)freq) : 0.0f;
        last = now;
        if (dt > 0.25f) dt = 0.25f;

        float eye[3];
        char prompt[64] = {0};
        const G5mDoor* current_door = NULL;
        int current_body = -1;

        if (!paused)
        {
            if (transition == 1)
            {
                draw_transition(target, (u32)frames);
                ++frames;
                ++transition_frames;
                if (transition_frames >= FADE_FRAMES)
                {
                    bool to_interior = !interior;
                    const char* next_scene = to_interior ? INTERIOR_SCENE
                                                         : EXTERIOR_SCENE;
                    const char* next_game = to_interior ? INTERIOR_GAME
                                                        : EXTERIOR_GAME;
                    plat_log("game: door -> %s (%.1f %.1f %.1f yaw %.3f)\n",
                             next_scene, pending_pos[0], pending_pos[1],
                             pending_pos[2], pending_yaw);
                    event_log_write(EVT_STREAM,
                                    "event=door_enter target=%s "
                                    "pos=%.1f,%.1f,%.1f yaw=%.3f "
                                    "linear_free=%u",
                                    next_scene, pending_pos[0], pending_pos[1],
                                    pending_pos[2], pending_yaw,
                                    (unsigned)linearSpaceFree());
                    char prev_scene[512], prev_game[512];
                    snprintf(prev_scene, sizeof prev_scene, "%s", interior
                             ? INTERIOR_SCENE : EXTERIOR_SCENE);
                    snprintf(prev_game, sizeof prev_game, "%s", interior
                             ? INTERIOR_GAME : EXTERIOR_GAME);
                    float prev_pos[3] = { player.pos[0], player.pos[1],
                                          player.pos[2] };
                    float prev_yaw = player.yaw;
                    const G5mScene* next_scene_data = NULL;
                    physics_save_state();
                    if (load_world(next_scene, next_game, asset_root, to_interior,
                                   false, pending_pos, pending_yaw, &player,
                                   &next_scene_data))
                    {
                        scene = next_scene_data;
                        interior = to_interior;
                        door_cooldown = DOOR_COOLDOWN;
                        settle_frames = 30;
                        plat_log("game: transition complete, resident %d\n",
                                 stream_resident_count());
                    }
                    else
                    {
                        plat_log("game: transition failed, reloading previous world\n");
                        event_log_write(EVT_ERROR,
                                        "event=door_enter_failed target=%s",
                                        next_scene);
                        const G5mScene* prev_data = NULL;
                        if (!load_world(prev_scene, prev_game, asset_root, interior,
                                        false, prev_pos, prev_yaw, &player,
                                        &prev_data))
                        {
                            plat_log("game: could not reload previous world\n");
                            break;
                        }
                        scene = prev_data;
                    }
                    update_pipboy_world(scene, &player, interior);
                    update_top_markers(scene);
                    top_ui_notify(interior ? "ENTERING INTERIOR"
                                           : "ENTERING WASTELAND",
                                  top_ui_theme_current()->primary_bright, 120);
                    transition = 0;
                    transition_frames = 0;
                }
                continue;
            }

            accum += dt;
            if (settle_frames > 0)
            {
                held = 0;
                down = 0;
                --settle_frames;
            }
            circlePosition pad;
            hidCircleRead(&pad);
            float pad_x = (float)pad.dx / 156.0f;
            float pad_y = (float)pad.dy / 156.0f;
            int steps = 0;
            player_set_look(pipboy_settings()->sensitivity,
                            pipboy_settings()->invert_y);
            while (accum >= FIXED_DT && steps < 4)
            {
                player_update(&player, FIXED_DT, held, down, pad_x, pad_y);
                if (s_physics_ready)
                {
                    physics_world_set_player(&s_physics, player.pos,
                                             PHYSICS_PLAYER_RADIUS,
                                             PHYSICS_PLAYER_HEIGHT,
                                             player.vel);
                    physics_world_step(&s_physics, FIXED_DT);
                }
                accum -= FIXED_DT;
                ++steps;
            }
            if (steps == 4 && accum >= FIXED_DT)
                accum = 0.0f;
            if (player.pos[2] < -100000.0f)
            {
                plat_log("game: fell out of the world\n");
                break;
            }
            if (door_cooldown > 0) --door_cooldown;

            player_eye(&player, eye);
            float door_dist = 0.0f;
            const G5mDoor* door = NULL;
            if (door_cooldown == 0)
                door = interact_find_door(scene, eye, player.yaw, player.pitch,
                                          128.0f, &door_dist);
            /* Dynamic bodies share the same view ray; the nearer hit wins so
             * a crate in front of a door does not make the door unreachable. */
            float body_dist = 0.0f;
            int body = physics_probe_body(eye, player.yaw, player.pitch,
                                          PHYSICS_REACH, &body_dist);
            if (body >= 0 && door && body_dist >= door_dist)
                body = -1;
            if (body >= 0)
                door = NULL;
            current_body = body;
            current_door = door;
            {
                bool door_locked = door && door->locked &&
                    !game_state_world_has_flag(door->form_id,
                                               SAVE_REF_UNLOCKED);
                if (door)
                    snprintf(prompt, sizeof prompt, "%s",
                             door_locked ? "Locked" : "A: open");
                if (door_locked && (down & KEY_A))
                    top_ui_notify("DOOR LOCKED",
                                  top_ui_theme_current()->warning, 90);
                if (door && !door_locked && (down & KEY_A))
                {
                    SaveWorldReference ref;
                    pending_pos[0] = door->dest_pos[0];
                    pending_pos[1] = door->dest_pos[1];
                    pending_pos[2] = door->dest_pos[2];
                    pending_yaw = door->dest_yaw + 3.14159265f;
                    transition = 1;
                    transition_frames = 0;
                    memset(&ref, 0, sizeof ref);
                    ref.form_id = door->form_id;
                    ref.cell_id = game_state()->cell_id;
                    ref.flags = SAVE_REF_OPEN | SAVE_REF_UNLOCKED;
                    game_state_world_set(&ref);
                    update_top_markers(scene);
                    game_state_note_door();
                    plat_log("game: activate door 0x%08X -> %.1f %.1f %.1f yaw %.3f\n",
                             (unsigned)door->form_id, pending_pos[0],
                             pending_pos[1], pending_pos[2], pending_yaw);
                    event_log_write(EVT_STREAM,
                                    "event=door_activate id=0x%08X "
                                    "dest=%.1f,%.1f,%.1f yaw=%.3f",
                                    (unsigned)door->form_id, pending_pos[0],
                                    pending_pos[1], pending_pos[2],
                                    pending_yaw);
                    continue;
                }
            }
            if (body >= 0)
            {
                PhysicsInteraction pi;
                if (physics_interaction_describe(&s_physics, body, &pi))
                {
                    snprintf(prompt, sizeof prompt, "%s", pi.label);
                    float dir[3];
                    view_dir(player.yaw, player.pitch, dir);
                    if (down & KEY_A)
                    {
                        if (pi.can_pickup)
                        {
                            if (physics_interaction_pickup(&s_physics, body))
                                pipboy_notify(
                                    pi.label,
                                    pipboy_theme_current()->primary_bright, 90);
                        }
                        else if (pi.can_activate)
                            physics_interaction_activate(&s_physics, body);
                    }
                    if (down & KEY_R)
                    {
                        int thrown = s_physics.held >= 0 ? s_physics.held : body;
                        physics_interaction_throw(&s_physics, thrown, eye, dir,
                                                  PHYSICS_THROW_SPEED);
                    }
                    if (down & KEY_L)
                        physics_interaction_push(&s_physics, body, dir,
                                                 PHYSICS_PUSH_IMPULSE);
                }
            }

            /* Keep a held body in front of the player. */
            if (s_physics_ready && s_physics.held >= 0)
            {
                float dir[3];
                view_dir(player.yaw, player.pitch, dir);
                physics_interaction_hold(&s_physics, s_physics.held, eye, dir,
                                         PHYSICS_HOLD_DISTANCE);
            }

            stream_update(eye);
        }
        else
        {
            player_eye(&player, eye);
        }

        game_state_tick(paused ? 0.0f : dt);
        {
            int gx = (int)floorf(player.pos[0] / 4096.0f);
            int gy = (int)floorf(player.pos[1] / 4096.0f);
            PipBoySnapshot snap;
            TopInteraction interaction;
            TopUiSnapshot top;
            game_state_set_position(player.pos[0], player.pos[1], player.pos[2],
                                    player.yaw, gx, gy);
            game_state_set_player_view(player.yaw, player.pitch);
            game_state()->crouched = player.crouched;
            game_state()->running = player.running;
            game_state_build_snapshot(&snap);
            pipboy_set_snapshot(&snap);

            memset(&interaction, 0, sizeof interaction);
            if (current_door)
            {
                interaction.kind = TOP_INTERACT_DOOR;
                interaction.reference_id = current_door->form_id;
                interaction.available = true;
                interaction.locked = current_door->locked &&
                    !game_state_world_has_flag(current_door->form_id,
                                               SAVE_REF_UNLOCKED);
                snprintf(interaction.label, sizeof interaction.label, "DOOR");
                snprintf(interaction.action, sizeof interaction.action, "OPEN");
            }
            else if (current_body >= 0)
            {
                PhysicsInteraction pi;
                if (physics_interaction_describe(&s_physics, current_body, &pi))
                {
                    interaction.kind = pi.can_pickup ? TOP_INTERACT_ITEM
                                                     : TOP_INTERACT_CONTAINER;
                    interaction.reference_id = pi.form_id;
                    interaction.available = true;
                    interaction.locked = pi.locked;
                    snprintf(interaction.label, sizeof interaction.label, "%s",
                             pi.label);
                    snprintf(interaction.action, sizeof interaction.action,
                             "%s", pi.can_pickup ? "TAKE" : "USE");
                }
            }
            top_ui_set_interaction(&interaction);

            memset(&top, 0, sizeof top);
            top.hp = snap.hp;
            top.max_hp = snap.max_hp;
            top.ap = snap.ap;
            top.max_ap = snap.max_ap;
            top.ammo_current = snap.ammo_current;
            top.ammo_reserve = snap.ammo_reserve;
            top.radiation = snap.radiation;
            top.weapon_condition = snap.weapon_condition;
            top.game_hours = snap.game_hours;
            top.location = snap.location;
            top.weapon_name = snap.weapon_name;
            top.ammo_type = snap.ammo_type;
            top.crouched = player.crouched;
            top.running = player.running;
            top.has_effect = snap.effect_count > 0;
            top.effect_name = top.has_effect ? snap.effects[0].name : NULL;
            top.eye[0] = eye[0];
            top.eye[1] = eye[1];
            top.eye[2] = eye[2];
            top.camera_yaw = player.yaw;
            top.camera_pitch = player.pitch;
            top.interaction = &interaction;
            top_ui_set_snapshot(&top);
        }
        top_ui_update(paused ? 0.0f : dt, (u32)frames);
        top_ui_check_warnings(top_ui_snapshot(), (u32)frames);
        top_ui_set_debug(pipboy_debug_hud());
        game_state_check_warnings((u32)frames);

        float yaw_deg = player.yaw * (180.0f / 3.14159265f);
        float pitch_deg = player.pitch * (180.0f / 3.14159265f);
        C3D_FrameBegin(C3D_FRAME_SYNCDRAW);
        C3D_RenderTargetClear(target, C3D_CLEAR_ALL, 0x1A1A24FF, 0);
        C3D_FrameDrawOn(target);
        f3m_gpu_begin_frame();
        if (!interior)
        {
            f3m_draw_sky(eye, yaw_deg, pitch_deg, 60000.0f);
            f3m_fog_begin(1.0f, 60000.0f, 0.00006f, 1.4f, 0xB9B4A6FF);
        }
        else
            f3m_fog_end();
        stream_draw(target, eye, yaw_deg, pitch_deg);
        if (!interior) f3m_fog_end();
        /* Debug overlay: awake bodies only, so a settled cell costs nothing. */
        if (s_physics_ready && pipboy_debug_hud())
            physics_debug_draw(&s_physics, physics_debug_box, NULL, true);
        if (!skip_topui)
            top_ui_draw();
        C3D_FrameEnd(0);
        if (!skip_pipboy)
            pipboy_draw();
        ++frames;

        if (dt > 0.0f)
            fps = fps * 0.9f + (1.0f / dt) * 0.1f;
        if ((frames % 60) == 0)
        {
            EventFrameStats st;
            const F3mStats* fs = f3m_stats();
            const TopUiMetrics* tm = top_ui_metrics();
            const PhysicsMetrics* pm = s_physics_ready
                                     ? physics_world_metrics(&s_physics) : NULL;
            size_t tex_vram = 0, tex_linear = 0;
            memset(&st, 0, sizeof st);
            st.fps = fps;
            st.update_ms = dt * 1000.0f;
            st.draw_ms = -1.0f;
            st.gpu_ms = -1.0f;
            st.draws = fs->draws;
            st.triangles = fs->triangles;
            st.meshes = fs->meshes;
            st.culled = fs->culled;
            st.resident_cells = stream_resident_count();
            st.resident_lod = 0;
            st.textures = f3m_texture_cache_count();
            st.ui_quads = (int)tm->quads;
            st.ui_glyphs = (int)tm->text_glyphs;
            st.physics_bodies = pm ? pm->bodies : -1;
            st.physics_awake = pm ? pm->awake : -1;
            event_log_frame_stats(&st);
            f3m_texture_cache_bytes(&tex_vram, &tex_linear);
            event_log_write(EVT_MEM,
                            "event=texture_cache count=%d vram_bytes=%u "
                            "linear_bytes=%u deferred=%d",
                            f3m_texture_cache_count(),
                            (unsigned)tex_vram, (unsigned)tex_linear,
                            f3m_deferred_free_count());
        }
        if ((frames % 60) == 0)
            hud_update(player.pos, player.yaw * (180.0f / 3.14159265f),
                       player.grounded, player.crouched, player.running,
                       stream_resident_count(), frames, fps,
                       (unsigned)linearSpaceFree(),
                       prompt[0] ? prompt : NULL);
        if ((frames % 300) == 0)
        {
            const PipBoyMetrics* m = pipboy_metrics();
            plat_log("game: frame %d pos %.1f %.1f %.1f, grounded %d, "
                     "resident %d, interior %d, linear free %u\n",
                     frames, player.pos[0], player.pos[1], player.pos[2],
                     player.grounded ? 1 : 0, stream_resident_count(),
                     interior ? 1 : 0, (unsigned)linearSpaceFree());
            if (s_physics_ready)
            {
                char line[192];
                physics_debug_format(physics_world_metrics(&s_physics), line,
                                     (int)sizeof line);
                plat_log("physics: %s\n", line);
            }
            plat_log("pipboy: tab %d mode %d paused %d update %lu us draw %lu us "
                     "glyphs %lu rects %lu notify %lu\n",
                     m->tab, m->mode, game_is_paused() ? 1 : 0,
                     (unsigned long)m->update_us, (unsigned long)m->draw_us,
                     (unsigned long)m->text_glyphs, (unsigned long)m->draw_rects,
                     (unsigned long)m->notifications);
            {
                const TopUiMetrics* tm = top_ui_metrics();
                plat_log("topui: overlay %d update %lu us draw %lu us "
                         "quads %lu glyphs %lu markers %lu/%lu notify %lu "
                         "alloc %lu\n",
                         tm->overlay, (unsigned long)tm->update_us,
                         (unsigned long)tm->draw_us, (unsigned long)tm->quads,
                         (unsigned long)tm->text_glyphs,
                         (unsigned long)tm->markers,
                         (unsigned long)tm->markers_skipped,
                         (unsigned long)tm->notifications,
                         (unsigned long)tm->allocations);
                event_log_write(EVT_UI,
                                "event=ui topui_overlay=%d topui_update_us=%lu "
                                "topui_draw_us=%lu topui_quads=%lu "
                                "topui_glyphs=%lu markers=%lu/%lu "
                                "pipboy_tab=%d pipboy_mode=%d "
                                "pipboy_update_us=%lu pipboy_draw_us=%lu "
                                "pipboy_glyphs=%lu pipboy_rects=%lu "
                                "pipboy_notify=%lu",
                                tm->overlay,
                                (unsigned long)tm->update_us,
                                (unsigned long)tm->draw_us,
                                (unsigned long)tm->quads,
                                (unsigned long)tm->text_glyphs,
                                (unsigned long)tm->markers,
                                (unsigned long)tm->markers_skipped,
                                m->tab, m->mode,
                                (unsigned long)m->update_us,
                                (unsigned long)m->draw_us,
                                (unsigned long)m->text_glyphs,
                                (unsigned long)m->draw_rects,
                                (unsigned long)m->notifications);
            }
        }
    }

    plat_log("game: %d frames, pos %.1f %.1f %.1f, linear free %u -> %u\n",
             frames, player.pos[0], player.pos[1], player.pos[2],
             (unsigned)linear_before, (unsigned)linearSpaceFree());
    top_ui_shutdown();
    pipboy_shutdown();
    physics_save_state();
    physics_world_shutdown(&s_physics);
    s_physics_ready = false;
    stream_free();
    f3m_free_scene();
    f3m_gpu_shutdown(target);
    game_data_free();
    return frames;
}
