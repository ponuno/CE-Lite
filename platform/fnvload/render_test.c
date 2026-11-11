/* Stage 4 debug viewer: load converted F3M1/F3M2 scenes and draw them with
 * citro3d inside the game process, after Stage 3 has left the runtime and the
 * loaded data in place.  Stage 5 moved the GPU/scene code to render_f3m.c and
 * the streaming ring to stream.c; this file keeps the old free-fly camera,
 * L/R cell switching and autocycle diagnostics.
 */

#include <3ds.h>
#include <citro3d.h>
#include <tex3ds.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <math.h>

#include "plat.h"
#include "render_test.h"
#include "render_f3m.h"
#include "stream.h"

static float s_cam_eye[3];
static float s_cam_yaw;
static float s_cam_pitch;

/* Opt-in diagnostic: sdmc:/3ds/fnv/autocycle.txt switches cells every 240
 * frames, so an unattended auto.txt run exercises all of them. */
static bool auto_cycle(void)
{
    static int v = -1;
    if (v < 0)
    {
        FILE* f = fopen("sdmc:/3ds/fnv/autocycle.txt", "rb");
        v = f != NULL;
        if (f) fclose(f);
    }
    return v != 0;
}

static void init_stream_camera(void)
{
    int count = f3m_cell_count();
    for (int i = 0; i < count; ++i)
    {
        F3mCell* c = f3m_cell(i);
        if (c->is_cell && c->has_camera)
        {
            memcpy(s_cam_eye, c->eye, sizeof s_cam_eye);
            s_cam_yaw = c->yaw;
            s_cam_pitch = c->pitch;
            return;
        }
    }
    for (int i = 0; i < count; ++i)
    {
        F3mCell* c = f3m_cell(i);
        if (c->has_camera)
        {
            memcpy(s_cam_eye, c->eye, sizeof s_cam_eye);
            s_cam_yaw = c->yaw;
            s_cam_pitch = c->pitch;
            return;
        }
    }
}

static void update_stream_camera(void)
{
    u32 held = hidKeysHeld();
    float yaw = C3D_AngleFromDegrees(s_cam_yaw);
    float pitch = C3D_AngleFromDegrees(s_cam_pitch);
    float cp = cosf(pitch);
    float fx = cp * cosf(yaw), fy = cp * sinf(yaw), fz = sinf(pitch);
    float rx = sinf(yaw), ry = -cosf(yaw);
    const float speed = 40.0f;

    if (held & KEY_CPAD_UP)    { s_cam_eye[0] += fx * speed; s_cam_eye[1] += fy * speed; s_cam_eye[2] += fz * speed; }
    if (held & KEY_CPAD_DOWN)  { s_cam_eye[0] -= fx * speed; s_cam_eye[1] -= fy * speed; s_cam_eye[2] -= fz * speed; }
    if (held & KEY_CPAD_LEFT)  { s_cam_eye[0] -= rx * speed; s_cam_eye[1] -= ry * speed; }
    if (held & KEY_CPAD_RIGHT) { s_cam_eye[0] += rx * speed; s_cam_eye[1] += ry * speed; }
    if (held & KEY_DLEFT)      s_cam_yaw -= 1.2f;
    if (held & KEY_DRIGHT)     s_cam_yaw += 1.2f;
    if (held & KEY_DUP)        s_cam_pitch += 1.0f;
    if (held & KEY_DDOWN)      s_cam_pitch -= 1.0f;
    if (held & KEY_CSTICK_LEFT)  s_cam_yaw -= 1.8f;
    if (held & KEY_CSTICK_RIGHT) s_cam_yaw += 1.8f;
    if (held & KEY_CSTICK_UP)    s_cam_pitch += 1.3f;
    if (held & KEY_CSTICK_DOWN)  s_cam_pitch -= 1.3f;
    if (s_cam_pitch > 85.0f) s_cam_pitch = 85.0f;
    if (s_cam_pitch < -85.0f) s_cam_pitch = -85.0f;

    /* Unattended streaming test: autocycle.txt walks horizontally forward. */
    if (auto_cycle())
    {
        s_cam_eye[0] += cosf(yaw) * 24.0f;
        s_cam_eye[1] += sinf(yaw) * 24.0f;
    }
}

static void count_meshes(F3mCell* c, int* textured, int* transparent,
                         int* normals, int* unlit, int* tested, int* water)
{
    for (int i = 0; i < c->mesh_count; ++i)
    {
        F3mMesh* m = &c->meshes[i];
        if (m->has_texture) ++*textured;
        if (m->transparent) ++*transparent;
        if (m->has_normal) ++*normals;
        if (m->unlit) ++*unlit;
        if (m->alpha_test) ++*tested;
        if (m->water) ++*water;
    }
}

static bool activate_cell(int index)
{
    return f3m_load_cell_into(index, f3m_active());
}

int render_test_run(const char* scene_path, const char* asset_root, int max_frames)
{
    size_t linear_before = linearSpaceFree();
    C3D_RenderTarget* target = NULL;
    if (!f3m_gpu_init(&target))
        return -1;

    plat_log("render: GPU initialized before scene import; console on bottom\n");
    if (!f3m_load_scene(scene_path, asset_root))
    {
        f3m_free_scene();
        f3m_gpu_shutdown(target);
        return -1;
    }

    int total_meshes = 0;
    for (int ci = 0; ci < f3m_cell_count(); ++ci)
    {
        F3mCell* c = f3m_cell(ci);
        total_meshes += c->mesh_count;
        plat_log("render: cell %d/%d '%s': %d meshes\n", ci + 1,
                 f3m_cell_count(), c->name, c->mesh_count);
    }

    if (f3m_streaming())
    {
        stream_init();
        init_stream_camera();
        /* The ring loads incrementally now; drive it until the camera cell is
         * resident before the first frame is drawn. */
        for (int i = 0; i < 600 && stream_resident_count() == 0; ++i)
            stream_update(s_cam_eye);
        if (stream_resident_count() == 0)
        {
            plat_log("render: stream scene has no resident cells\n");
            stream_free();
            f3m_free_scene();
            f3m_gpu_shutdown(target);
            return -1;
        }
        int textured = 0, transparent = 0, normals = 0, unlit = 0, tested = 0, water = 0;
        for (int ci = 0; ci < f3m_cell_count(); ++ci)
        {
            F3mCell* c = stream_resident(ci);
            if (c && c->loaded)
                count_meshes(c, &textured, &transparent, &normals, &unlit,
                             &tested, &water);
        }
        plat_log("render: stream scene %s: %d entries, %d resident, "
                 "%d meshes (%d textured, %d normal-mapped, %d unlit, "
                 "%d alpha-test, %d transparent, %d water), camera %.1f %.1f %.1f "
                 "yaw %.1f pitch %.1f, linear free %u -> %u bytes\n",
                 scene_path, f3m_cell_count(), stream_resident_count(),
                 total_meshes, textured, normals, unlit, tested, transparent,
                 water, s_cam_eye[0], s_cam_eye[1], s_cam_eye[2],
                 s_cam_yaw, s_cam_pitch, (unsigned)linear_before,
                 (unsigned)linearSpaceFree());
    }
    else
    {
        if (f3m_cell_count() > 1)
            plat_log("render: press L/R to switch cells (only one cell is resident)\n");
        if (!activate_cell(0))
        {
            plat_log("render: cannot load the first cell\n");
            f3m_free_scene();
            f3m_gpu_shutdown(target);
            return -1;
        }
        F3mCell* c = f3m_active();
        int textured = 0, transparent = 0, normals = 0, unlit = 0, tested = 0, water = 0;
        count_meshes(c, &textured, &transparent, &normals, &unlit, &tested,
                     &water);
        plat_log("render: scene %s: %d cells, %d meshes total; active '%s' has "
                 "%d meshes (%d textured, %d normal-mapped, %d unlit, %d alpha-test, "
                 "%d transparent, %d water), linear free %u -> %u bytes\n",
                 scene_path, f3m_cell_count(), total_meshes, c->name,
                 c->mesh_count, textured, normals, unlit, tested,
                 transparent, water, (unsigned)linear_before,
                 (unsigned)linearSpaceFree());
    }

    int frames = 0;
    int active = 0;
    bool cycle = auto_cycle();
    while (aptMainLoop())
    {
        hidScanInput();
        u32 down = hidKeysDown();
        if (down & KEY_START) break;
        if (max_frames > 0 && frames >= max_frames) break;
        if (f3m_streaming())
        {
            update_stream_camera();
            stream_update(s_cam_eye);
        }
        else
        {
            if (cycle && f3m_cell_count() > 1 && frames > 0 && (frames % 240) == 0)
            {
                int next = (active + 1) % f3m_cell_count();
                if (activate_cell(next))
                {
                    active = next;
                    plat_log("render: autocycle -> %d/%d '%s'\n", active + 1,
                             f3m_cell_count(), f3m_active()->name);
                }
                else
                    plat_log("render: autocycle failed for cell %d/%d\n",
                             next + 1, f3m_cell_count());
            }
            if (f3m_cell_count() > 1 && (down & (KEY_L | KEY_R)))
            {
                int next = active;
                if (down & KEY_R) next = (active + 1) % f3m_cell_count();
                if (down & KEY_L) next = (active + f3m_cell_count() - 1) % f3m_cell_count();
                if (next != active)
                {
                    if (activate_cell(next))
                    {
                        active = next;
                        plat_log("render: cell %d/%d '%s'\n", active + 1,
                                 f3m_cell_count(), f3m_active()->name);
                    }
                    else
                        plat_log("render: cell %d/%d failed to load, keeping '%s'\n",
                                 next + 1, f3m_cell_count(), f3m_active()->name);
                }
            }
        }

        C3D_FrameBegin(C3D_FRAME_SYNCDRAW);
        C3D_RenderTargetClear(target, C3D_CLEAR_ALL, 0x1A1A24FF, 0);
        C3D_FrameDrawOn(target);
        if (f3m_streaming())
            stream_draw(target, s_cam_eye, s_cam_yaw, s_cam_pitch);
        else
        {
            F3mCell* c = f3m_active();
            if (!c->has_camera)
                c->angle += C3D_AngleFromDegrees(0.35f);
            f3m_draw_cell_auto(target, c);
        }
        C3D_FrameEnd(0);
        ++frames;
        if (f3m_streaming() && (frames % 120) == 0)
            plat_log("stream: frame %d eye %.0f %.0f %.0f, camera cell %d,%d, "
                     "resident %d, linear free %u\n",
                     frames, s_cam_eye[0], s_cam_eye[1], s_cam_eye[2],
                     (int)floorf(s_cam_eye[0] / 4096.0f),
                     (int)floorf(s_cam_eye[1] / 4096.0f),
                     stream_resident_count(),
                     (unsigned)linearSpaceFree());
    }

    plat_log("render: %d frames\n", frames);
    if (f3m_streaming())
        stream_free();
    f3m_free_scene();
    f3m_gpu_shutdown(target);
    return frames;
}
