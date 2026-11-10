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

#define WORLD_LOOK_SPEED 1.7f
#define WORLD_MOVE_SPEED 600.0f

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
{    hud_init();
    unsigned old_top_format = (unsigned)gfxGetScreenFormat(GFX_TOP);
    gfxSetScreenFormat(GFX_TOP, GSP_BGR8_OES);
    gfxSetDoubleBuffering(GFX_TOP, true);
    gfxSwapBuffersGpu();
    gspWaitForVBlank();
    plat_log("world: top framebuffer format %u -> %u (BGR8), transfer RGB8\n",
             old_top_format, (unsigned)gfxGetScreenFormat(GFX_TOP));
}

static const char* world_dir(const char* fallback)
{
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
    plat_log("world: linear free after GPU init %u\n",
             (unsigned)linearSpaceFree());
    if (!world_load(dir))
    {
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
    /* Warm the ring until the spawn cell is resident, then put the camera on
     * the terrain.  The index spawn is a hint; LAND is the authority. */
    for (int i = 0; i < 16 && world_resident_count() == 0; ++i)
        world_update(eye);
    {
        int gx = (int)floorf(eye[0] / 4096.0f);
        int gy = (int)floorf(eye[1] / 4096.0f);
        for (int i = 0; i < 16 && !world_find_cell(gx, gy); ++i)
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
    world_update(eye);

    bool player_mode = world_game_enabled();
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

    bool auto_play = autoplay();
    bool auto_turn = autoplay_turn();
    bool auto_look = autoplay_look();
    if (auto_play && max_frames <= 0) max_frames = 1800;
    if (auto_play)
        plat_log("world: autoplay: %s (max %d frames)\n",
                 auto_look ? "looking around" : "flying forward",
                 max_frames);
    unsigned long long freq = os_tick_freq();
    unsigned long long last = os_ticks();
    float fps = 0.0f;
    int frames = 0;

    while (aptMainLoop())
    {
        hidScanInput();
        u32 held = hidKeysHeld();
        u32 down = hidKeysDown();
        if (down & KEY_START) break;
        if (max_frames > 0 && frames >= max_frames) break;

        unsigned long long now = os_ticks();
        float dt = freq ? (float)((double)(now - last) / (double)freq) : 0.0f;
        last = now;
        if (dt > 0.25f) dt = 0.25f;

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
        }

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

        if (player_mode)
        {
            player_update(&player, dt, held, down, mx, my);
            player_eye(&player, eye);
            yaw = player.yaw;
            pitch = player.pitch;
            pos[0] = eye[0]; pos[1] = eye[1]; pos[2] = eye[2];
        }
        else
        {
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

        world_update(eye);

        C3D_FrameBegin(C3D_FRAME_SYNCDRAW);
        C3D_RenderTargetClear(target, C3D_CLEAR_ALL, 0x1A1A24FF, 0);
        C3D_FrameDrawOn(target);
        world_draw(target, eye, yaw * (180.0f / 3.14159265f),
                   pitch * (180.0f / 3.14159265f));
        f3m_draw_crosshair();
        C3D_FrameEnd(0);
        ++frames;

        if (dt > 0.0f)
            fps = fps * 0.9f + (1.0f / dt) * 0.1f;
        if ((frames % 15) == 0)
            hud_update(pos, yaw * (180.0f / 3.14159265f),
                       player_mode ? player.grounded : true,
                       player_mode ? player.crouched : false,
                       player_mode ? player.running : false,
                       world_resident_count(), frames, fps,
                       (unsigned)linearSpaceFree(), NULL);
        if ((frames % 300) == 0)
            plat_log("world: frame %d pos %.1f %.1f %.1f, cell %d,%d, "
                     "resident %d, lod %d, textures %d, linear free %u\n",
                     frames, pos[0], pos[1], pos[2], world_center_gx(),
                     world_center_gy(), world_resident_count(),
                     world_resident_lod_count(), f3m_texture_cache_count(),
                     (unsigned)linearSpaceFree());
    }

    plat_log("world: %d frames, pos %.1f %.1f %.1f, resident %d, "
             "linear free %u -> %u\n", frames, pos[0], pos[1], pos[2],
             world_resident_count(), (unsigned)linear_before,
             (unsigned)linearSpaceFree());
    world_free();
    f3m_gpu_shutdown(target);
    return frames;
}
