/* Stage 5 fixed-step game loop.
 *
 * This is deliberately a vertical slice: stream the converted exterior area,
 * keep the player on the G5M terrain, draw first person and print the debug
 * HUD.  Doors, static collision and prompts arrive in M3/M4.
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

#define FIXED_DT (1.0f / 60.0f)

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

int game_run(const char* scene_path, const char* game_path,
             const char* asset_root, int max_frames)
{
    size_t linear_before = linearSpaceFree();
    plat_log("game: stage 5 scene %s, data %s\n", scene_path, game_path);
    setup_screens();

    if (!game_data_load(game_path))
        return -1;
    if (game_data_scene_count() == 0)
    {
        plat_log("game: no scenes in %s\n", game_path);
        game_data_free();
        return -1;
    }
    const G5mScene* scene = game_data_scene(0);

    C3D_RenderTarget* target = NULL;
    if (!f3m_gpu_init(&target))
    {
        game_data_free();
        return -1;
    }
    if (!f3m_load_scene(scene_path, asset_root))
    {
        f3m_free_scene();
        f3m_gpu_shutdown(target);
        game_data_free();
        return -1;
    }
    if (!f3m_streaming())
    {
        plat_log("game: %s is not an F3M2 streaming scene\n", scene_path);
        f3m_free_scene();
        f3m_gpu_shutdown(target);
        game_data_free();
        return -1;
    }

    float spawn[3] = { scene->spawn[0], scene->spawn[1], scene->spawn[2] };
    float spawn_yaw = scene->spawn_yaw;
    read_spawn_override(spawn, &spawn_yaw);
    if (spawn[2] <= 0.0f)
        snap_to_ground(spawn);
    Player player;
    player_init(&player, spawn, spawn_yaw);
    stream_init();
    float eye[3];
    player_eye(&player, eye);
    stream_update(eye);
    if (stream_resident_count() == 0)
    {
        plat_log("game: no resident cells around spawn\n");
        stream_free();
        f3m_free_scene();
        f3m_gpu_shutdown(target);
        game_data_free();
        return -1;
    }

    plat_log("game: spawn %.1f %.1f %.1f yaw %.3f, resident %d, "
             "linear free %u\n", spawn[0], spawn[1], spawn[2],
             spawn_yaw, stream_resident_count(),
             (unsigned)linearSpaceFree());

    int frames = 0;
    int hud_frames = 0;
    bool auto_play = autoplay();
    bool auto_turn = autoplay_turn();
    if (auto_play && max_frames <= 0) max_frames = 1800;
    if (auto_play) plat_log("game: autoplay.txt found: walking forward (max %d frames)\n", max_frames);
    unsigned long long freq = os_tick_freq();
    unsigned long long last = os_ticks();
    float accum = 0.0f;
    float fps = 0.0f;

    while (aptMainLoop())
    {
        hidScanInput();
        u32 held = hidKeysHeld();
        u32 down = hidKeysDown();
        if (down & KEY_START) break;
        if (max_frames > 0 && frames >= max_frames) break;

        if (auto_play)
        {
            held |= KEY_CPAD_UP;
            if (auto_turn && (frames % 240) < 120)
                held |= KEY_CSTICK_RIGHT;
        }

        circlePosition pad;
        hidCircleRead(&pad);
        float pad_x = (float)pad.dx / 156.0f;
        float pad_y = (float)pad.dy / 156.0f;

        unsigned long long now = os_ticks();
        float dt = freq ? (float)((double)(now - last) / (double)freq) : 0.0f;
        last = now;
        if (dt > 0.25f) dt = 0.25f;
        accum += dt;
        int steps = 0;
        while (accum >= FIXED_DT && steps < 4)
        {
            player_update(&player, FIXED_DT, held, down, pad_x, pad_y);
            accum -= FIXED_DT;
            ++steps;
        }
        if (steps == 4 && accum >= FIXED_DT)
            accum = 0.0f;   /* do not accumulate a slow-motion backlog */
        if (player.pos[2] < -100000.0f)
        {
            plat_log("game: fell out of the world, respawning\n");
            player_init(&player, spawn, spawn_yaw);
        }

        player_eye(&player, eye);
        stream_update(eye);

        C3D_FrameBegin(C3D_FRAME_SYNCDRAW);
        C3D_RenderTargetClear(target, C3D_CLEAR_ALL, 0x1A1A24FF, 0);
        C3D_FrameDrawOn(target);
        stream_draw(target, eye, player.yaw * (180.0f / 3.14159265f),
                    player.pitch * (180.0f / 3.14159265f));
        C3D_FrameEnd(0);
        ++frames;

        if (dt > 0.0f)
            fps = fps * 0.9f + (1.0f / dt) * 0.1f;
        if ((frames % 15) == 0)
        {
            hud_update(player.pos, player.yaw * (180.0f / 3.14159265f),
                       player.grounded, player.crouched, player.running,
                       stream_resident_count(), frames, fps,
                       (unsigned)linearSpaceFree());
            ++hud_frames;
        }
        if ((frames % 300) == 0)
            plat_log("game: frame %d pos %.1f %.1f %.1f, grounded %d, "
                     "resident %d, linear free %u\n",
                     frames, player.pos[0], player.pos[1], player.pos[2],
                     player.grounded ? 1 : 0, stream_resident_count(),
                     (unsigned)linearSpaceFree());
    }

    plat_log("game: %d frames, pos %.1f %.1f %.1f, linear free %u -> %u\n",
             frames, player.pos[0], player.pos[1], player.pos[2],
             (unsigned)linear_before, (unsigned)linearSpaceFree());
    (void)hud_frames;
    stream_free();
    f3m_free_scene();
    f3m_gpu_shutdown(target);
    game_data_free();
    return frames;
}
