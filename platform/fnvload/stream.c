/* Camera-based streaming ring for exterior F3M2 areas.
 *
 * The F3M2 header lists one entry per exterior cell (cell_<gx>_<gy>) plus a
 * 'lod' entry.  Only the 3x3 ring around the camera and the LOD stay in
 * linear memory; cells are unloaded before new ones are loaded so a ring swap
 * does not peak above the heap.
 */

#include <3ds.h>
#include <citro3d.h>
#include <math.h>
#include <stdio.h>
#include <string.h>

#include "plat.h"
#include "render_f3m.h"
#include "stream.h"
#include "event_log.h"

static F3mCell s_resident[F3M_MAX_CELLS];
static bool s_defer_logged[F3M_MAX_CELLS];
static int s_count;
static int s_radius = 1;
static bool s_single;

void stream_init(void)
{
    memset(s_resident, 0, sizeof s_resident);
    memset(s_defer_logged, 0, sizeof s_defer_logged);
    s_count = f3m_cell_count();
    s_single = !f3m_streaming();
}

int stream_resident_count(void)
{
    int n = 0;
    for (int i = 0; i < s_count; ++i)
        if (s_resident[i].loaded) ++n;
    return n;
}

F3mCell* stream_resident(int index)
{
    if (index < 0 || index >= s_count) return NULL;
    return &s_resident[index];
}

bool stream_cell_resident(int gx, int gy)
{
    for (int i = 0; i < s_count; ++i)
        if (s_resident[i].loaded && s_resident[i].is_cell &&
            s_resident[i].grid_x == gx && s_resident[i].grid_y == gy)
            return true;
    return false;
}

void stream_update(const float eye[3])
{
    if (s_single)
    {
        if (s_count <= 0 || s_resident[0].loaded || s_resident[0].failed)
            return;
        F3mCell* meta = f3m_cell(0);
        if (!meta) return;
        if (linearSpaceFree() < (size_t)meta->size + 256 * 1024)
        {
            if (!s_defer_logged[0])
            {
                plat_log("stream: defer single cell (%ld bytes, linear free %u)\n",
                         meta->size, (unsigned)linearSpaceFree());
                s_defer_logged[0] = true;
            }
            return;
        }
        s_defer_logged[0] = false;
        if (f3m_load_cell_into(0, &s_resident[0]))
            plat_log("stream: load single cell '%s' (linear free %u)\n",
                     s_resident[0].name, (unsigned)linearSpaceFree());
        else
        {
            plat_log("stream: failed to load single cell\n");
            s_resident[0].failed = true;
        }
        return;
    }

    int cgx = (int)floorf(eye[0] / 4096.0f);
    int cgy = (int)floorf(eye[1] / 4096.0f);

    /* Unload first so a ring swap does not peak above the linear heap. */
    for (int i = 0; i < s_count; ++i)
    {
        F3mCell* meta = f3m_cell(i);
        if (!meta || !meta->is_cell) continue;
        int dx = meta->grid_x - cgx;
        int dy = meta->grid_y - cgy;
        if (dx < 0) dx = -dx;
        if (dy < 0) dy = -dy;
        bool want = dx + dy <= s_radius;
        if (!want && s_resident[i].loaded)
        {
            plat_log("stream: unload '%s' (camera cell %d,%d)\n",
                     meta->name, cgx, cgy);
            event_log_write(EVT_STREAM,
                            "event=stream_unload name=%s gx=%d gy=%d "
                            "linear_free=%u",
                            meta->name, meta->grid_x, meta->grid_y,
                            (unsigned)linearSpaceFree());
            f3m_unload_cell(&s_resident[i]);
        }
    }

    for (int i = 0; i < s_count; ++i)
    {
        F3mCell* meta = f3m_cell(i);
        if (!meta) continue;
        bool want;
        if (meta->is_lod)
            want = true;
        else if (meta->is_cell)
        {
            int dx = meta->grid_x - cgx;
            int dy = meta->grid_y - cgy;
            if (dx < 0) dx = -dx;
            if (dy < 0) dy = -dy;
            want = dx + dy <= s_radius;
        }
        else
            continue;
        if (!want || s_resident[i].loaded || s_resident[i].failed)
            continue;
        /* Keep headroom for textures/command buffers; skip this frame if the
         * cell's geometry does not fit, and retry after another unload. */
        if (linearSpaceFree() < (size_t)meta->size + 256 * 1024)
        {
            if (!s_defer_logged[i])
            {
                plat_log("stream: defer '%s' (%ld bytes, linear free %u)\n",
                         meta->name, meta->size,
                         (unsigned)linearSpaceFree());
                s_defer_logged[i] = true;
            }
            continue;
        }
        s_defer_logged[i] = false;
        if (f3m_load_cell_into(i, &s_resident[i]))
        {
            plat_log("stream: load '%s' (camera cell %d,%d, resident %d)\n",
                     meta->name, cgx, cgy, stream_resident_count());
            event_log_write(EVT_STREAM,
                            "event=stream_load name=%s gx=%d gy=%d "
                            "meshes=%d file_bytes=%ld resident=%d "
                            "linear_free=%u",
                            meta->name, meta->grid_x, meta->grid_y,
                            s_resident[i].mesh_count, meta->size,
                            stream_resident_count(),
                            (unsigned)linearSpaceFree());
        }
        else
        {
            plat_log("stream: failed to load '%s'\n", meta->name);
            event_log_write(EVT_ERROR,
                            "event=stream_load_failed name=%s linear_free=%u",
                            meta->name, (unsigned)linearSpaceFree());
            s_resident[i].failed = true;
        }
    }
}

void stream_draw(C3D_RenderTarget* target, const float eye[3],
                 float yaw_deg, float pitch_deg)
{
    (void)target;
    f3m_stats_reset();
    static int trans_depth = -1;
    if (trans_depth < 0)
    {
        FILE* f = fopen("sdmc:/3ds/fnv/transdepth.txt", "rb");
        trans_depth = f != NULL;
        if (f) fclose(f);
    }
    f3m_camera_begin(eye, yaw_deg, pitch_deg, 60000.0f);

    C3D_AlphaBlend(GPU_BLEND_ADD, GPU_BLEND_ADD,
                   GPU_ONE, GPU_ZERO, GPU_ONE, GPU_ZERO);
    C3D_DepthTest(true, GPU_GEQUAL, GPU_WRITE_ALL);
    for (int i = 0; i < s_count; ++i)
        if (s_resident[i].loaded &&
            f3m_cell_visible(&s_resident[i], eye, yaw_deg, pitch_deg))
            f3m_draw_cell_pass(&s_resident[i], false, -1);

    C3D_AlphaBlend(GPU_BLEND_ADD, GPU_BLEND_ADD,
                   GPU_SRC_ALPHA, GPU_ONE_MINUS_SRC_ALPHA,
                   GPU_SRC_ALPHA, GPU_ONE_MINUS_SRC_ALPHA);
    C3D_DepthTest(true, GPU_GEQUAL,
                  trans_depth ? GPU_WRITE_ALL : GPU_WRITE_COLOR);
    for (int i = 0; i < s_count; ++i)
        if (s_resident[i].loaded &&
            f3m_cell_visible(&s_resident[i], eye, yaw_deg, pitch_deg))
            f3m_draw_cell_pass(&s_resident[i], true, 1);
    for (int i = 0; i < s_count; ++i)
        if (s_resident[i].loaded &&
            f3m_cell_visible(&s_resident[i], eye, yaw_deg, pitch_deg))
            f3m_draw_cell_pass(&s_resident[i], true, 0);
}

void stream_free(void)
{
    for (int i = 0; i < F3M_MAX_CELLS; ++i)
        f3m_unload_cell(&s_resident[i]);
    memset(s_resident, 0, sizeof s_resident);
    memset(s_defer_logged, 0, sizeof s_defer_logged);
    s_count = 0;
    s_single = false;
}
