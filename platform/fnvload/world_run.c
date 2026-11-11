/* Free-fly viewer for the M5 per-cell world (worldonly.txt). */

#include <3ds.h>
#include <citro3d.h>
#include <stdio.h>
#include <string.h>
#include <math.h>

#include "plat.h"
#include "world.h"
#include "hud.h"
#include "collision.h"
#include "player.h"
#include "interact.h"
#include "game_state.h"
#include "game_pause.h"
#include "pipboy.h"
#include "pipboy_theme.h"
#include "pipboy_settings.h"
#include "top_ui.h"
#include "event_log.h"

#define WORLD_LOOK_SPEED 1.7f
#define WORLD_MOVE_SPEED 600.0f
#define WORLD_DOOR_DIST 128.0f
#define WORLD_DOOR_COOLDOWN 30
#define WORLD_PI 3.14159265f
#define WORLD_FIXED_DT (1.0f / 60.0f)

/* Collision source while an interior is loaded: one cell, no grid. */
static const G5mCell* s_interior_cell;
static const G5mCell* interior_cell_source(int gx, int gy)
{
    (void)gx;
    (void)gy;
    return s_interior_cell;
}

/* Optional frame cap for automated shutdown/perf runs:
 * sdmc:/3ds/fnv/maxframes.txt = N. */
static int read_max_frames(void)
{
    FILE* f = fopen("sdmc:/3ds/fnv/maxframes.txt", "rb");
    if (!f) return 0;
    int n = 0;
    int got = fscanf(f, "%d", &n);
    fclose(f);
    return got == 1 && n > 0 ? n : 0;
}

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

static bool world_game_enabled(void)
{
    static int v = -1;
    if (v < 0)
    {
        FILE* f = fopen("sdmc:/3ds/fnv/worldgame.txt", "rb");
        v = f != NULL;
        if (f) fclose(f);
    }
    return v != 0;
}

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

/* "pan": stay put and turn slowly.  Gives every 300-frame window the same
 * representative mix of near architecture, trees and open terrain instead of
 * a camera that happens to face a wall. */
static bool autoplay_pan(void)
{
    static int v = -1;
    if (v < 0)
    {
        v = 0;
        FILE* f = fopen("sdmc:/3ds/fnv/autoplay.txt", "rb");
        if (f)
        {
            char buf[32] = {0};
            if (fgets(buf, sizeof buf, f) && strstr(buf, "pan"))
                v = 1;
            fclose(f);
        }
    }
    return v != 0;
}

/* "doors": stand still, rotate slowly and press A every 30 frames.  Used to
 * verify the exterior -> interior -> exterior cycle without a human. */
static bool autoplay_doors(void)
{
    static int v = -1;
    if (v < 0)
    {
        v = 0;
        FILE* f = fopen("sdmc:/3ds/fnv/autoplay.txt", "rb");
        if (f)
        {
            char buf[32] = {0};
            if (fgets(buf, sizeof buf, f) && strstr(buf, "doors"))
                v = 1;
            fclose(f);
        }
    }
    return v != 0;
}

static bool debug_switch(const char* name)
{
    char path[128];
    FILE* f;
    snprintf(path, sizeof path, "sdmc:/3ds/fnv/%s", name);
    f = fopen(path, "rb");
    if (!f)
        return false;
    fclose(f);
    return true;
}

/* Crosshair is on by default now that the world path is stable; the debug
 * file keeps the old opt-out for A/B runs. */
static bool crosshair_enabled(void)
{
    static int v = -1;
    if (v < 0)
    {
        v = 1;
        FILE* f = fopen("sdmc:/3ds/fnv/nocrosshair.txt", "rb");
        if (f)
        {
            v = 0;
            fclose(f);
        }
    }
    return v != 0;
}

static bool enter_interior(const char* dir, u32 form_id, const float pos[3],
                           float yaw, F3mCell* cell, G5mScene** scene)
{
    char scene_path[640], game_path[640];
    world_interior_paths(form_id, scene_path, sizeof scene_path,
                         game_path, sizeof game_path);
    plat_log("world: enter interior 0x%08X at %.1f %.1f %.1f yaw %.3f\n",
             (unsigned)form_id, pos[0], pos[1], pos[2], yaw);
    event_log_write(EVT_STREAM,
                    "event=interior_enter id=0x%08X pos=%.1f,%.1f,%.1f yaw=%.3f "
                    "linear_free=%u",
                    (unsigned)form_id, pos[0], pos[1], pos[2], yaw,
                    (unsigned)linearSpaceFree());
    /* The world ring and the interior must not compete for linear memory. */
    world_release_cells();
    C3D_FrameSync();
    f3m_texture_cache_flush();
    if (!f3m_load_scene(scene_path, dir))
    {
        plat_log("world: interior scene missing: %s\n", scene_path);
        f3m_free_scene();
        return false;
    }
    memset(cell, 0, sizeof *cell);
    if (!f3m_load_cell_into(0, cell))
    {
        plat_log("world: interior geometry failed: %s\n", scene_path);
        f3m_free_scene();
        return false;
    }
    *scene = game_data_read_scene(game_path);
    if (!*scene || (*scene)->cell_count == 0)
    {
        plat_log("world: interior game data failed: %s\n", game_path);
        if (*scene) game_data_scene_free(*scene);
        *scene = NULL;
        f3m_unload_cell(cell);
        f3m_free_scene();
        return false;
    }
    s_interior_cell = &(*scene)->cells[0];
    collision_set_cell_source(interior_cell_source);
    plat_log("world: interior 0x%08X: %d meshes, %d doors, %d shapes, "
             "cell %d,%d, linear free %u\n", (unsigned)form_id,
             cell->mesh_count, (*scene)->cells[0].door_count,
             (*scene)->cells[0].shape_count, (*scene)->cells[0].gx,
             (*scene)->cells[0].gy, (unsigned)linearSpaceFree());
    return true;
}

static void leave_interior(F3mCell* cell, G5mScene** scene)
{
    event_log_write(EVT_STREAM, "event=interior_leave linear_free=%u",
                    (unsigned)linearSpaceFree());
    collision_set_cell_source(world_find_cell);
    s_interior_cell = NULL;
    if (*scene)
    {
        game_data_scene_free(*scene);
        *scene = NULL;
    }
    f3m_unload_cell(cell);
    f3m_free_scene();
}

/* Debug override: sdmc:/3ds/fnv/spawn.txt = "x y z yaw_deg [pitch_deg]". */
static bool read_spawn_override(float pos[3], float* yaw_rad, float* pitch_rad)
{
    FILE* f = fopen("sdmc:/3ds/fnv/spawn.txt", "rb");
    if (!f) return false;
    float x, y, z, yaw_deg, pitch_deg = 0.0f;
    int n = fscanf(f, "%f %f %f %f %f", &x, &y, &z, &yaw_deg, &pitch_deg);
    fclose(f);
    if (n < 4) return false;
    pos[0] = x; pos[1] = y; pos[2] = z;
    *yaw_rad = yaw_deg * (3.14159265f / 180.0f);
    *pitch_rad = pitch_deg * (3.14159265f / 180.0f);
    plat_log("world: spawn.txt override %.1f %.1f %.1f yaw %.1f pitch %.1f\n",
             x, y, z, yaw_deg, pitch_deg);
    return true;
}

static void setup_screens(void)
{
    unsigned old_top_format = (unsigned)gfxGetScreenFormat(GFX_TOP);
    gfxSetScreenFormat(GFX_TOP, GSP_BGR8_OES);
    gfxSetDoubleBuffering(GFX_TOP, true);
    gfxScreenSwapBuffers(GFX_TOP, false);
    gspWaitForVBlank();
    /* The console must leave GFX_TOP before the BGR8 world pass; clear the
     * old console frame so it cannot flash as colour noise while loading. */
    os_log_console(0);
    os_clear_top_lcd();
    plat_log("world: top framebuffer format %u -> %u (BGR8), transfer RGB8\n",
             old_top_format, (unsigned)gfxGetScreenFormat(GFX_TOP));
}

/* Keep the Pip-Boy location and map markers in sync with the world viewer. */
static void update_pipboy_world(const float pos[3], float yaw, bool interior,
                                u32 interior_id)
{
    char name[48];
    int gx = (int)floorf(pos[0] / 4096.0f);
    int gy = (int)floorf(pos[1] / 4096.0f);
    int dx, dy;
    if (interior)
        snprintf(name, sizeof name, "INTERIOR %08X", (unsigned)interior_id);
    else
        snprintf(name, sizeof name, "WASTELAND %d,%d", gx, gy);
    game_state_set_location(name, pos[0], pos[1], pos[2], yaw, gx, gy);
    game_state_clear_markers();
    if (!interior)
    {
        for (dy = -1; dy <= 1; ++dy)
        {
            for (dx = -1; dx <= 1; ++dx)
            {
                const WorldIndexCell* c = world_index_cell_at(gx + dx, gy + dy);
                if (!c)
                    continue;
                game_state_add_marker((u32)((c->gx + 4096) * 8192 + (c->gy + 4096)),
                                      (c->min[0] + c->max[0]) * 0.5f,
                                      (c->min[1] + c->max[1]) * 0.5f, 2, "CELL");
            }
        }
    }
}

static const char* world_dir(const char* fallback){
    static char dir[512];
    static int loaded;
    if (!loaded)
    {
        loaded = 1;
        snprintf(dir, sizeof dir, "%s", fallback);
        FILE* f = fopen("sdmc:/3ds/fnv/worldonly.txt", "rb");
        if (f)
        {
            char line[512] = {0};
            if (fgets(line, sizeof line, f))
            {
                size_t n = strlen(line);
                while (n && (line[n - 1] == '\n' || line[n - 1] == '\r' ||
                             line[n - 1] == ' ' || line[n - 1] == '\t'))
                    line[--n] = 0;
                if (n && (strchr(line, '/') || strchr(line, '\\')))
                    snprintf(dir, sizeof dir, "%s", line);
            }
            fclose(f);
        }
    }
    return dir;
}

int world_run(const char* dir, int max_frames)
{
    if (!dir) dir = world_dir("sdmc:/3ds/fnvviewer/world/");
    size_t linear_before = linearSpaceFree();
    plat_log("world: stage 5 M5 free-fly %s (linear free %u before GPU)\n",
             dir, (unsigned)linear_before);
    setup_screens();
    C3D_RenderTarget* target = NULL;
    if (!f3m_gpu_init(&target)) return -1;
    game_state_init();
    if (!pipboy_init(target))
        plat_log("world: pipboy init failed; continuing without lower screen\n");
    top_ui_init();
    top_ui_set_debug(pipboy_debug_hud());
    plat_log("world: linear free after GPU init %u\n",
             (unsigned)linearSpaceFree());
    if (!world_load(dir))
    {
        pipboy_shutdown();
        f3m_gpu_shutdown(target);
        return -1;
    }

    const float* spawn = world_spawn();
    float pos[3] = { spawn[0], spawn[1], spawn[2] + 108.0f };
    float yaw = world_spawn_yaw();
    float pitch = 0.0f;
    float custom[3];
    float custom_yaw = 0.0f;
    float custom_pitch = 0.0f;
    bool custom_spawn = read_spawn_override(custom, &custom_yaw,
                                            &custom_pitch);
    if (custom_spawn)
    {
        pos[0] = custom[0]; pos[1] = custom[1]; pos[2] = custom[2];
        yaw = custom_yaw;
        pitch = custom_pitch;
    }
    float eye[3] = { pos[0], pos[1], pos[2] };
    bool player_mode = world_game_enabled();
    /* The spawn warm-up needs the terrain height from .game.  In player mode
     * collision stays on; free-fly turns it off again after the snap.  This
     * must happen before the first world_update: otherwise cells load without
     * their .game sidecar and the spawn never finds the ground. */
    world_set_game_data(true);
    /* Warm the ring until the spawn cell is resident, then put the camera on
     * the terrain.  The index spawn is a hint; LAND is the authority.
     * Cells stream mesh-by-mesh now, so give the loader enough frames to
     * finish the spawn cell instead of assuming one call loads it. */
    for (int i = 0; i < 300 && world_resident_count() == 0; ++i)
        world_update(eye);
    {
        int gx = (int)floorf(eye[0] / 4096.0f);
        int gy = (int)floorf(eye[1] / 4096.0f);
        for (int i = 0; i < 300 && !world_find_cell(gx, gy); ++i)
            world_update(eye);
        float ground = 0.0f;
        if (collision_terrain_height(eye[0], eye[1], &ground) &&
            pos[2] < ground + 200.0f)
        {
            pos[2] = ground + 108.0f;
            eye[2] = pos[2];
            plat_log("world: spawn snapped to terrain %.1f\n", ground);
        }
    }
    if (!player_mode) world_set_game_data(false);
    world_update(eye);

    Player player;
    if (player_mode)
    {
        float feet[3] = { spawn[0], spawn[1], spawn[2] };
        if (custom_spawn)
        {
            feet[0] = custom[0];
            feet[1] = custom[1];
            feet[2] = custom[2] - 108.0f;
        }
        float ground = 0.0f;
        if (collision_terrain_height(feet[0], feet[1], &ground))
            feet[2] = ground;
        player_init(&player, feet, world_spawn_yaw());
        player_eye(&player, eye);
        plat_log("world: player mode at %.1f %.1f %.1f (ground %.1f)\n",
                 feet[0], feet[1], feet[2], ground);
    }
    event_log_write(EVT_STREAM,
                    "event=world_loaded cells=%d lod=%d textures=%d "
                    "resident=%d player=%d spawn=%.1f,%.1f,%.1f linear_free=%u",
                    world_cell_count(), world_lod_count(),
                    f3m_texture_cache_count(), world_resident_count(),
                    player_mode ? 1 : 0, spawn[0], spawn[1], spawn[2],
                    (unsigned)linearSpaceFree());
    event_log_memory("world_loaded");

    /* M5 world-game doors: the world catalog is exterior-only, so a door with
     * an interior destination swaps the ring for interiors/<formid>.f3m. */
    F3mCell interior_cell;
    memset(&interior_cell, 0, sizeof interior_cell);
    G5mScene* interior_scene = NULL;
    bool in_interior = false;
    bool waiting_world = false;
    u32 interior_id = 0;
    int door_cooldown = 0;
    float saved_pos[3] = { 0.0f, 0.0f, 0.0f };
    float saved_yaw = 0.0f;
    bool crosshair = crosshair_enabled();
    top_ui_set_crosshair_enabled(crosshair);
    top_ui_clear_markers();

    bool auto_play = autoplay();
    bool auto_turn = autoplay_turn();
    bool auto_look = autoplay_look();
    bool auto_pan = autoplay_pan();
    bool auto_doors = autoplay_doors();
    bool skip_topui = debug_switch("notopui.txt");
    bool skip_pipboy = debug_switch("nopipboy.txt");
    if (auto_play && max_frames <= 0) max_frames = 1800;
    if (max_frames <= 0) max_frames = read_max_frames();
    if (auto_play || max_frames > 0)
        plat_log("world: autoplay: %s (max %d frames)\n",
                 auto_play ? (auto_doors ? "door cycle"
                            : auto_pan ? "panning"
                            : auto_look ? "looking around"
                                        : "flying forward")
                           : "manual",
                 max_frames);
    unsigned long long freq = os_tick_freq();
    unsigned long long last = os_ticks();
    float accum = 0.0f;
    float fps = 0.0f;
    /* Worst frame in the current 300-frame window: a streaming hitch shows
     * up here even when the average FPS looks fine. */
    float worst_dt = 0.0f;
    int frames = 0;
    float update_ms_sum = 0.0f, draw_ms_sum = 0.0f;
    int timing_frames = 0;
    long long win_draws = 0, win_tris = 0, win_meshes = 0, win_culled = 0;
    long long win_tev = 0, win_texbind = 0, win_stat_frames = 0;
    long long all_draws = 0, all_tris = 0, all_meshes = 0, all_culled = 0;
    long long all_tev = 0, all_texbind = 0, all_stat_frames = 0;
    bool was_paused = false;
    update_pipboy_world(eye, yaw, false, 0);
    pipboy_notify("PIP-BOY ONLINE", pipboy_theme_current()->primary_bright, 150);

    while (aptMainLoop())
    {
        hidScanInput();
        u32 held = hidKeysHeld();
        u32 down = hidKeysDown();
        event_log_set_frame((uint32_t)frames);
        if (down & KEY_SELECT) break;
        bool modal_before = game_is_paused();
        {
            bool dialogue_was_active = top_ui_dialogue_active();
            top_ui_update_input(down, held);
            if (dialogue_was_active || top_ui_dialogue_active())
                pipboy_update_input(0, 0);
            else
                pipboy_update_input(down, held);
        }
        bool paused = game_is_paused();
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

        unsigned long long now = os_ticks();
        float dt = freq ? (float)((double)(now - last) / (double)freq) : 0.0f;
        last = now;
        if (dt > 0.25f) dt = 0.25f;
        if (dt > worst_dt) worst_dt = dt;

        if (auto_play)
        {
            if (auto_doors)
            {
                held |= KEY_CSTICK_RIGHT;
                if ((frames % 30) == 0)
                    down |= KEY_A;
            }
            else if (auto_pan)
            {
                /* stationary slow pan; movement handled below */
            }
            else if (auto_look)
                held |= KEY_CSTICK_RIGHT;
            else
            {
                held |= KEY_CPAD_UP;
                if (auto_turn && (frames % 240) < 120)
                    held |= KEY_CSTICK_RIGHT;
            }
            if (!auto_doors && player_mode && (frames % 120) == 0)
                down |= KEY_A;
        }

        unsigned long long update_start = os_ticks();
        unsigned long long update_end = update_start;
        char prompt[64] = {0};
        const G5mDoor* current_door = NULL;
        if (!paused)
        {
        circlePosition pad;
        hidCircleRead(&pad);
        float mx = (float)pad.dx / 156.0f;
        float my = (float)pad.dy / 156.0f;
        if (held & KEY_CPAD_UP) my = 1.0f;
        if (held & KEY_CPAD_DOWN) my = -1.0f;
        if (held & KEY_CPAD_LEFT) mx = -1.0f;
        if (held & KEY_CPAD_RIGHT) mx = 1.0f;
        float length = sqrtf(mx * mx + my * my);
        if (length > 1.0f) { mx /= length; my /= length; }
        if (length < 0.15f) mx = my = 0.0f;
        if (auto_play && auto_doors) mx = my = 0.0f;

        if (player_mode)
        {
            if (!waiting_world)
            {
                /* Fixed step: a streaming hitch or a scene load must not turn
                 * one gravity step into a 187-unit drop through the floor. */
                accum += dt;
                if (accum > 0.25f) accum = 0.25f;
                int steps = 0;
                player_set_look(pipboy_settings()->sensitivity,
                                pipboy_settings()->invert_y);
                while (accum >= WORLD_FIXED_DT && steps < 4)
                {
                    player_update(&player, WORLD_FIXED_DT, held,
                                  steps == 0 ? down : 0, mx, my);
                    accum -= WORLD_FIXED_DT;
                    ++steps;
                }
                if (steps == 4 && accum >= WORLD_FIXED_DT)
                    accum = 0.0f;
            }
            player_eye(&player, eye);
            yaw = player.yaw;
            pitch = player.pitch;
            pos[0] = eye[0]; pos[1] = eye[1]; pos[2] = eye[2];
        }
        else
        {
            if (auto_pan)
            {
                yaw += 0.20f * dt;      /* ~16 s per half turn */
                mx = my = 0.0f;
            }
            float look = WORLD_LOOK_SPEED * dt;
            if (held & KEY_DLEFT) yaw -= look;
            if (held & KEY_DRIGHT) yaw += look;
            if (held & KEY_DUP) pitch += look;
            if (held & KEY_DDOWN) pitch -= look;
            if (held & KEY_CSTICK_LEFT) yaw -= look * 1.5f;
            if (held & KEY_CSTICK_RIGHT) yaw += look * 1.5f;
            if (held & KEY_CSTICK_UP) pitch += look * 1.2f;
            if (held & KEY_CSTICK_DOWN) pitch -= look * 1.2f;
            if (pitch > 1.4835f) pitch = 1.4835f;
            if (pitch < -1.4835f) pitch = -1.4835f;

            float cy = cosf(yaw), sy = sinf(yaw);
            float cp = cosf(pitch), sp = sinf(pitch);
            float forward[3] = { cy * cp, sy * cp, sp };
            float right[3] = { -sy, cy, 0.0f };
            float speed = WORLD_MOVE_SPEED * dt;
            pos[0] += (forward[0] * my - right[0] * mx) * speed;
            pos[1] += (forward[1] * my - right[1] * mx) * speed;
            pos[2] += forward[2] * my * speed;
            eye[0] = pos[0]; eye[1] = pos[1]; eye[2] = pos[2];
        }

        if (door_cooldown > 0) --door_cooldown;
        const G5mDoor* door = NULL;
        float door_dist = 0.0f;
        if (player_mode && !waiting_world && door_cooldown == 0)
        {
            if (in_interior && interior_scene)
                door = interact_find_door_cell(&interior_scene->cells[0], eye,
                                               player.yaw, player.pitch,
                                               WORLD_DOOR_DIST, &door_dist);
            else if (!in_interior)
                door = world_find_door(eye, player.yaw, player.pitch,
                                       WORLD_DOOR_DIST, &door_dist, NULL);
        }
        current_door = door;
        if (door)
            snprintf(prompt, sizeof prompt, "%s",
                     door->locked ? "Locked" : "A: open");
        if (door && !door->locked && (down & KEY_A))
        {
            event_log_write(EVT_STREAM,
                            "event=door_use id=0x%08X scene=%d dest_cell=%d "
                            "interior=%d linear_free=%u",
                            (unsigned)door->form_id, (int)door->dest_scene,
                            (int)door->dest_cell, in_interior ? 1 : 0,
                            (unsigned)linearSpaceFree());
            float dest[3] = { door->dest_pos[0], door->dest_pos[1],
                              door->dest_pos[2] };
            float dest_yaw = door->dest_yaw + WORLD_PI;
            if (in_interior)
            {
                if (door->dest_scene == G5M_DOOR_INTERIOR &&
                    (u32)door->dest_cell != interior_id)
                {
                    u32 next_id = (u32)door->dest_cell;
                    leave_interior(&interior_cell, &interior_scene);
                    in_interior = false;
                    if (enter_interior(dir, next_id, dest, dest_yaw,
                                       &interior_cell, &interior_scene))
                    {
                        player_init(&player, dest, dest_yaw);
                        player_eye(&player, eye);
                        in_interior = true;
                        interior_id = next_id;
                    }
                    else
                    {
                        player_init(&player, saved_pos, saved_yaw);
                        player_eye(&player, eye);
                        waiting_world = true;
                    }
                }
                else
                {
                    plat_log("world: leave interior 0x%08X -> %.1f %.1f %.1f\n",
                             (unsigned)interior_id, dest[0], dest[1], dest[2]);
                    leave_interior(&interior_cell, &interior_scene);
                    in_interior = false;
                    player_init(&player, dest, dest_yaw);
                    player_eye(&player, eye);
                    waiting_world = true;
                }
                door_cooldown = WORLD_DOOR_COOLDOWN;
                last = os_ticks();
                accum = 0.0f;
                continue;
            }
            if (door->dest_scene == G5M_DOOR_INTERIOR)
            {
                /* enter_interior() unloads the world ring, so the door (owned
                 * by a resident .game scene) must be copied out first. */
                u32 dest_id = (u32)door->dest_cell;
                saved_pos[0] = player.pos[0];
                saved_pos[1] = player.pos[1];
                saved_pos[2] = player.pos[2];
                saved_yaw = player.yaw;
                if (enter_interior(dir, dest_id, dest, dest_yaw,
                                   &interior_cell, &interior_scene))
                {
                    player_init(&player, dest, dest_yaw);
                    player_eye(&player, eye);
                    in_interior = true;
                    interior_id = dest_id;
                    plat_log("world: entered interior 0x%08X\n",
                             (unsigned)interior_id);
                }
                else
                {
                    /* Keep the player where the door was; the ring reloads. */
                    player_init(&player, saved_pos, saved_yaw);
                    player_eye(&player, eye);
                    waiting_world = true;
                }
                door_cooldown = WORLD_DOOR_COOLDOWN;
                last = os_ticks();
                accum = 0.0f;
                continue;
            }
            if (door->dest_scene == G5M_DOOR_EXTERIOR ||
                door->dest_scene == G5M_DOOR_SAME_CELL)
            {
                plat_log("world: door 0x%08X -> %.1f %.1f %.1f\n",
                         (unsigned)door->form_id, dest[0], dest[1], dest[2]);
                player_init(&player, dest, dest_yaw);
                player_eye(&player, eye);
                waiting_world = true;
                door_cooldown = WORLD_DOOR_COOLDOWN;
                last = os_ticks();
                accum = 0.0f;
                continue;
            }
            plat_log("world: door 0x%08X has no destination (scene %d)\n",
                     (unsigned)door->form_id, door->dest_scene);
        }

        update_start = os_ticks();
        if (!in_interior)
            world_update(eye);
        update_end = os_ticks();

        if (waiting_world && !in_interior)
        {
            int gx = (int)floorf(player.pos[0] / 4096.0f);
            int gy = (int)floorf(player.pos[1] / 4096.0f);
            if (world_find_cell(gx, gy))
            {
                float ground = 0.0f;
                if (collision_terrain_height(player.pos[0], player.pos[1],
                                             &ground) &&
                    player.pos[2] < ground + 200.0f)
                    player.pos[2] = ground;
                player.vel[0] = player.vel[1] = player.vel[2] = 0.0f;
                player_eye(&player, eye);
                pos[0] = eye[0]; pos[1] = eye[1]; pos[2] = eye[2];
                waiting_world = false;
                plat_log("world: destination cell %d,%d resident, resume\n",
                         gx, gy);
            }
        }
        } /* !paused */

        {
            int gx = (int)floorf(pos[0] / 4096.0f);
            int gy = (int)floorf(pos[1] / 4096.0f);
            PipBoySnapshot snap;
            TopInteraction interaction;
            TopUiSnapshot top;
            game_state_tick(paused ? 0.0f : dt);
            game_state_set_position(pos[0], pos[1], pos[2], yaw, gx, gy);
            if ((frames % 60) == 0)
                update_pipboy_world(eye, yaw, in_interior, interior_id);
            game_state_build_snapshot(&snap);
            pipboy_set_snapshot(&snap);

            memset(&interaction, 0, sizeof interaction);
            if (current_door)
            {
                interaction.kind = TOP_INTERACT_DOOR;
                interaction.reference_id = current_door->form_id;
                interaction.available = true;
                interaction.locked = current_door->locked;
                snprintf(interaction.label, sizeof interaction.label, "DOOR");
                snprintf(interaction.action, sizeof interaction.action, "OPEN");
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
            top.crouched = player_mode ? player.crouched : false;
            top.running = player_mode ? player.running : false;
            top.has_effect = snap.effect_count > 0;
            top.effect_name = top.has_effect ? snap.effects[0].name : NULL;
            top.eye[0] = eye[0];
            top.eye[1] = eye[1];
            top.eye[2] = eye[2];
            top.camera_yaw = yaw;
            top.camera_pitch = pitch;
            top.interaction = &interaction;
            top_ui_set_snapshot(&top);
        }
        top_ui_update(paused ? 0.0f : dt, (u32)frames);
        top_ui_check_warnings(top_ui_snapshot(), (u32)frames);
        top_ui_set_debug(pipboy_debug_hud());

        bool trace = world_trace_enabled();
        if (trace) plat_log("world: frame %d begin\n", frames);
        C3D_FrameBegin(C3D_FRAME_SYNCDRAW);
        unsigned long long draw_start = os_ticks();
        C3D_RenderTargetClear(target, C3D_CLEAR_ALL, 0x1A1A24FF, 0);
        C3D_FrameDrawOn(target);
        f3m_gpu_begin_frame();
        if (in_interior)
            world_draw_interior(target, &interior_cell, eye,
                                yaw * (180.0f / 3.14159265f),
                                pitch * (180.0f / 3.14159265f));
        else
            world_draw(target, eye, yaw * (180.0f / 3.14159265f),
                       pitch * (180.0f / 3.14159265f));
        unsigned long long draw_end = os_ticks();
        {
            const F3mStats* fs = f3m_stats();
            win_draws += fs->draws; win_tris += fs->triangles;
            win_meshes += fs->meshes; win_culled += fs->culled;
            win_tev += fs->tev_updates; win_texbind += fs->tex_binds;
            all_draws += fs->draws; all_tris += fs->triangles;
            all_meshes += fs->meshes; all_culled += fs->culled;
            all_tev += fs->tev_updates; all_texbind += fs->tex_binds;
            ++win_stat_frames; ++all_stat_frames;
        }
        if (!skip_topui)
            top_ui_draw();
        if (crosshair && trace)
        {
            C3D_FrameSync();
            plat_log("world: trace top ui\n");
        }
        C3D_FrameEnd(0);
        if (!skip_pipboy)
            pipboy_draw();
        if ((frames % 60) == 0)
        {
            EventFrameStats st;
            const F3mStats* fs = f3m_stats();
            const TopUiMetrics* tm = top_ui_metrics();
            size_t tex_vram = 0, tex_linear = 0;
            memset(&st, 0, sizeof st);
            st.fps = fps;
            st.gpu_ms = -1.0f;
            if (freq)
            {
                st.update_ms = (float)((double)(update_end - update_start) *
                                       1000.0 / (double)freq);
                st.draw_ms = (float)((double)(draw_end - draw_start) *
                                     1000.0 / (double)freq);
            }
            st.draws = fs->draws;
            st.triangles = fs->triangles;
            st.meshes = fs->meshes;
            st.culled = fs->culled;
            st.resident_cells = world_resident_count();
            st.resident_lod = world_resident_lod_count();
            st.textures = f3m_texture_cache_count();
            st.ui_quads = (int)tm->quads;
            st.ui_glyphs = (int)tm->text_glyphs;
            st.physics_bodies = -1;
            st.physics_awake = -1;
            event_log_frame_stats(&st);
            f3m_texture_cache_bytes(&tex_vram, &tex_linear);
            event_log_write(EVT_MEM,
                            "event=texture_cache count=%d vram_bytes=%u "
                            "linear_bytes=%u deferred=%d",
                            f3m_texture_cache_count(),
                            (unsigned)tex_vram, (unsigned)tex_linear,
                            f3m_deferred_free_count());
        }
        if (trace)
        {
            plat_log("world: frame %d end\n", frames);
            C3D_FrameSync();
            plat_log("world: trace posted\n");
        }
        ++frames;

        if (dt > 0.0f)
            fps = fps * 0.9f + (1.0f / dt) * 0.1f;
        if (freq && timing_frames < 1000000)
        {
            update_ms_sum += (float)((double)(update_end - update_start) *
                                     1000.0 / (double)freq);
            draw_ms_sum += (float)((double)(draw_end - draw_start) *
                                   1000.0 / (double)freq);
            ++timing_frames;
        }
        if ((frames % 60) == 0)
            hud_update(pos, yaw * (180.0f / 3.14159265f),
                       player_mode ? player.grounded : true,
                       player_mode ? player.crouched : false,
                       player_mode ? player.running : false,
                       in_interior ? 1 : world_resident_count(), frames, fps,
                       (unsigned)linearSpaceFree(),
                       prompt[0] ? prompt : NULL);
        if ((frames % 300) == 0)
        {
            float avg_update = timing_frames ? update_ms_sum / timing_frames : 0.0f;
            float avg_draw = timing_frames ? draw_ms_sum / timing_frames : 0.0f;
            plat_log("world: frame %d pos %.1f %.1f %.1f, cell %d,%d, "
                     "resident %d, lod %d, interior %d, textures %d, "
                     "linear free %u, vram free %u, fps %.1f, worst %.1f ms\n",
                     frames, pos[0], pos[1], pos[2], world_center_gx(),
                     world_center_gy(), world_resident_count(),
                     world_resident_lod_count(), in_interior ? 1 : 0,
                     f3m_texture_cache_count(),
                     (unsigned)linearSpaceFree(),
                     (unsigned)vramSpaceFree(), fps, worst_dt * 1000.0f);
            plat_log("world: submit avg %.1f draws, %.0f tris, %.1f meshes, "
                     "%.1f culled, %.1f tev, %.1f texbind; cpu update %.2f "
                     "draw %.2f ms; gpu %.2f ms proc %.2f ms; cmd %.0f%%\n",
                     win_stat_frames ? (double)win_draws / win_stat_frames : 0.0,
                     win_stat_frames ? (double)win_tris / win_stat_frames : 0.0,
                     win_stat_frames ? (double)win_meshes / win_stat_frames : 0.0,
                     win_stat_frames ? (double)win_culled / win_stat_frames : 0.0,
                     win_stat_frames ? (double)win_tev / win_stat_frames : 0.0,
                     win_stat_frames ? (double)win_texbind / win_stat_frames : 0.0,
                     avg_update, avg_draw,
                     C3D_GetDrawingTime(),
                     C3D_GetProcessingTime(),
                     C3D_GetCmdBufUsage() * 100.0f);
            worst_dt = 0.0f;
            update_ms_sum = draw_ms_sum = 0.0f;
            timing_frames = 0;
            win_draws = win_tris = win_meshes = win_culled = 0;
            win_tev = win_texbind = win_stat_frames = 0;
            {
                const PipBoyMetrics* m = pipboy_metrics();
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
                             (unsigned long)tm->draw_us,
                             (unsigned long)tm->quads,
                             (unsigned long)tm->text_glyphs,
                             (unsigned long)tm->markers,
                             (unsigned long)tm->markers_skipped,
                             (unsigned long)tm->notifications,
                             (unsigned long)tm->allocations);
                    event_log_write(EVT_UI,
                                    "event=ui topui_overlay=%d "
                                    "topui_update_us=%lu topui_draw_us=%lu "
                                    "topui_quads=%lu topui_glyphs=%lu "
                                    "markers=%lu/%lu pipboy_tab=%d "
                                    "pipboy_mode=%d pipboy_update_us=%lu "
                                    "pipboy_draw_us=%lu pipboy_glyphs=%lu "
                                    "pipboy_rects=%lu pipboy_notify=%lu",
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
    }

    plat_log("world: %d frames, pos %.1f %.1f %.1f, resident %d, "
             "linear free %u -> %u, vram free %u, fps %.1f, "
             "worst %.1f ms\n", frames, pos[0], pos[1], pos[2],
             world_resident_count(), (unsigned)linear_before,
             (unsigned)linearSpaceFree(), (unsigned)vramSpaceFree(),
             fps, worst_dt * 1000.0f);
    if (all_stat_frames)
        plat_log("world: totals avg %.1f draws, %.0f tris, %.1f meshes, "
                 "%.1f culled (%.0f%%), %.1f tev, %.1f texbind\n",
                 (double)all_draws / all_stat_frames,
                 (double)all_tris / all_stat_frames,
                 (double)all_meshes / all_stat_frames,
                 (double)all_culled / all_stat_frames,
                 100.0 * (double)all_culled / (double)all_meshes,
                 (double)all_tev / all_stat_frames,
                 (double)all_texbind / all_stat_frames);
    if (in_interior)
        leave_interior(&interior_cell, &interior_scene);
    top_ui_shutdown();
    pipboy_shutdown();
    world_free();
    f3m_gpu_shutdown(target);
    return frames;
}
