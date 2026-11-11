/* Stage 5 fixed-step game loop.
 *
 * M4 adds door interaction and a two-world slice: exterior area.f3m and
 * interior.f3m.  The player activates a door with A; a short black fade hides
 * the streaming/scene reload, then the player is placed at the XTEL dest.
 */

#include <3ds.h>
#include <citro3d.h>
#include <stdio.h>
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

#define FIXED_DT (1.0f / 60.0f)
#define FADE_FRAMES 12
#define DOOR_COOLDOWN 30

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

/* Returns true to resume, false to quit. */
static bool pause_loop(void)
{
    hud_pause(true);
    while (aptMainLoop())
    {
        hidScanInput();
        u32 down = hidKeysDown();
        if (down & KEY_START)
        {
            hud_pause(false);
            return true;
        }
        if (down & KEY_SELECT)
            return false;
        gspWaitForVBlank();
    }
    return false;
}

static void snap_to_ground(float pos[3])
{
    float ground;
    if (collision_terrain_height(pos[0], pos[1], &ground))
        pos[2] = ground + 32.0f;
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
    hud_init();
    /* consoleInit(GFX_TOP) selected RGB565 during start-up.  The render target
     * transfers RGB8, so restore the matching LCD format too. */
    unsigned old_top_format = (unsigned)gfxGetScreenFormat(GFX_TOP);
    gfxSetScreenFormat(GFX_TOP, GSP_BGR8_OES);
    gfxSetDoubleBuffering(GFX_TOP, true);
    gfxSwapBuffersGpu();
    gspWaitForVBlank();
    plat_log("game: top framebuffer format %u -> %u (BGR8), transfer RGB8\n",
             old_top_format, (unsigned)gfxGetScreenFormat(GFX_TOP));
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
    *out_scene = scene;
    return true;
}

static void draw_black(C3D_RenderTarget* target)
{
    C3D_FrameBegin(C3D_FRAME_SYNCDRAW);
    C3D_RenderTargetClear(target, C3D_CLEAR_ALL, 0x000000FF, 0);
    C3D_FrameDrawOn(target);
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

    Player player;
    const G5mScene* scene = NULL;
    bool interior = false;
    if (!load_world(scene_path, game_path, asset_root, false, true, NULL, 0.0f,
                    &player, &scene))
    {
        f3m_gpu_shutdown(target);
        return -1;
    }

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

    while (aptMainLoop())
    {
        hidScanInput();
        u32 held = hidKeysHeld();
        u32 down = hidKeysDown();
        if (down & KEY_START)
        {
            if (!pause_loop()) break;
            last = os_ticks();
            continue;
        }
        if (down & KEY_L) hud_set_debug(!hud_debug());
        if (max_frames > 0 && frames >= max_frames) break;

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

        if (transition == 1)
        {
            draw_black(target);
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
                char prev_scene[512], prev_game[512];
                snprintf(prev_scene, sizeof prev_scene, "%s", interior
                         ? INTERIOR_SCENE : EXTERIOR_SCENE);
                snprintf(prev_game, sizeof prev_game, "%s", interior
                         ? INTERIOR_GAME : EXTERIOR_GAME);
                float prev_pos[3] = { player.pos[0], player.pos[1],
                                      player.pos[2] };
                float prev_yaw = player.yaw;
                const G5mScene* next_scene_data = NULL;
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
        while (accum >= FIXED_DT && steps < 4)
        {
            player_update(&player, FIXED_DT, held, down, pad_x, pad_y);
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

        float eye[3];
        player_eye(&player, eye);
        float door_dist = 0.0f;
        const G5mDoor* door = NULL;
        if (door_cooldown == 0)
            door = interact_find_door(scene, eye, player.yaw, player.pitch,
                                      128.0f, &door_dist);
        char prompt[64] = {0};
        if (door)
            snprintf(prompt, sizeof prompt, "%s",
                     door->locked ? "Locked" : "A: open");
        if (door && !door->locked && (down & KEY_A))
        {
            pending_pos[0] = door->dest_pos[0];
            pending_pos[1] = door->dest_pos[1];
            pending_pos[2] = door->dest_pos[2];
            pending_yaw = door->dest_yaw + 3.14159265f;
            transition = 1;
            transition_frames = 0;
            plat_log("game: activate door 0x%08X -> %.1f %.1f %.1f yaw %.3f\n",
                     (unsigned)door->form_id, pending_pos[0], pending_pos[1],
                     pending_pos[2], pending_yaw);
            continue;
        }

        stream_update(eye);

        float yaw_deg = player.yaw * (180.0f / 3.14159265f);
        float pitch_deg = player.pitch * (180.0f / 3.14159265f);
        C3D_FrameBegin(C3D_FRAME_SYNCDRAW);
        C3D_RenderTargetClear(target, C3D_CLEAR_ALL, 0x1A1A24FF, 0);
        C3D_FrameDrawOn(target);
        if (!interior)
        {
            f3m_draw_sky(eye, yaw_deg, pitch_deg, 60000.0f);
            f3m_fog_begin(1.0f, 60000.0f, 0.00006f, 1.4f, 0xB9B4A6FF);
        }
        else
            f3m_fog_end();
        stream_draw(target, eye, yaw_deg, pitch_deg);
        if (!interior) f3m_fog_end();
        f3m_draw_crosshair();
        C3D_FrameEnd(0);
        ++frames;

        if (dt > 0.0f)
            fps = fps * 0.9f + (1.0f / dt) * 0.1f;
        if ((frames % 60) == 0)
            hud_update(player.pos, player.yaw * (180.0f / 3.14159265f),
                       player.grounded, player.crouched, player.running,
                       stream_resident_count(), frames, fps,
                       (unsigned)linearSpaceFree(),
                       prompt[0] ? prompt : NULL);
        if ((frames % 300) == 0)
            plat_log("game: frame %d pos %.1f %.1f %.1f, grounded %d, "
                     "resident %d, interior %d, linear free %u\n",
                     frames, player.pos[0], player.pos[1], player.pos[2],
                     player.grounded ? 1 : 0, stream_resident_count(),
                     interior ? 1 : 0, (unsigned)linearSpaceFree());
    }

    plat_log("game: %d frames, pos %.1f %.1f %.1f, linear free %u -> %u\n",
             frames, player.pos[0], player.pos[1], player.pos[2],
             (unsigned)linear_before, (unsigned)linearSpaceFree());
    stream_free();
    f3m_free_scene();
    f3m_gpu_shutdown(target);
    game_data_free();
    return frames;
}
