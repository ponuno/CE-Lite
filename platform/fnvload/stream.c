/* Camera-based streaming ring for exterior F3M2 areas.
 *
 * The F3M2 header lists one entry per exterior cell (cell_<gx>_<gy>), an
 * optional simplified copy of each cell (cell_<gx>_<gy>.mid) and a 'lod'
 * entry.  Three tiers stay in linear memory:
 *
 *   full  Manhattan radius 1 around the camera: complete geometry.
 *   mid   Chebyshev radius 2 outside the full bubble: authored _lod.nif
 *         geometry, no collision, no gameplay.  This is what fills the four
 *         diagonal holes a Manhattan ring leaves.
 *   lod   the baked terrain carpet, always resident.
 *
 * Cells are unloaded before new ones are loaded so a ring swap does not peak
 * above the heap.  The tier arithmetic lives in cell_tier.c so it is unit
 * tested on the host.
 */

#include <3ds.h>
#include <citro3d.h>
#include <math.h>
#include <stdio.h>
#include <string.h>

#include "plat.h"
#include "render_f3m.h"
#include "stream.h"
#include "cell_tier.h"
#include "event_log.h"

/* A cell that leaves the ring is kept until it is this many cells further out.
 * Without the slack a diagonal step unloads three cells and loads three
 * others, and every swap is a visible pop: the console log showed cell_-17_0,
 * cell_-18_1 and cell_-18_0 each loaded three times in one run. */
#define STREAM_UNLOAD_SLACK 1

static F3mCell s_resident[F3M_MAX_CELLS];
static bool s_defer_logged[F3M_MAX_CELLS];
static int s_count;
static CellTierPolicy s_tier;
static bool s_single;

void stream_init(void)
{
    memset(s_resident, 0, sizeof s_resident);
    memset(s_defer_logged, 0, sizeof s_defer_logged);
    s_count = f3m_cell_count();
    s_single = !f3m_streaming();
    cell_tier_policy_default(&s_tier);
    /* midradius.txt: shrink or grow the simplified ring for an A/B run. */
    FILE* f = fopen("sdmc:/3ds/fnv/midradius.txt", "rb");
    if (f)
    {
        int value = 0;
        if (fscanf(f, "%d", &value) == 1 && value >= 0 && value <= 8)
            s_tier.mid_radius = value;
        fclose(f);
    }
}

/* Tier an entry belongs to, from its name. */
static CellTier entry_tier(const F3mCell* meta)
{
    if (meta->is_lod) return CELL_TIER_LOD;
    if (meta->is_mid) return CELL_TIER_MID;
    if (meta->is_cell) return CELL_TIER_FULL;
    return CELL_TIER_NONE;
}

/* True when the full entry of this cell is resident. */
static bool full_resident(int gx, int gy)
{
    for (int i = 0; i < s_count; ++i)
        if (s_resident[i].loaded && s_resident[i].is_cell &&
            !s_resident[i].is_mid &&
            s_resident[i].grid_x == gx && s_resident[i].grid_y == gy)
            return true;
    return false;
}

/* True when entry ``i`` should be resident for a camera in (cgx, cgy).
 *
 * The full tier is decided with no slack, so the bubble is exactly the plus
 * shape.  A full entry that is already loaded is kept one ring further out
 * (STREAM_UNLOAD_SLACK) so a boundary step does not reload it.  The mid entry
 * of a cell is wanted whenever the cell is in the mid ring and the full entry
 * is not resident: that is what fills the diagonal holes without ever drawing
 * the same building twice.  A cell that has just become full keeps its mid
 * entry until the full one finishes streaming, so walking into a mid cell does
 * not open a hole for the frames the full cell takes to arrive. */
static bool cell_wanted(int i, int cgx, int cgy)
{
    const F3mCell* meta = f3m_cell(i);
    if (!meta) return false;
    CellTier entry = entry_tier(meta);
    if (entry == CELL_TIER_LOD) return true;
    CellTier want = cell_tier_for(&s_tier, meta->grid_x, meta->grid_y,
                                  cgx, cgy, 0);
    if (entry == CELL_TIER_MID)
        return (want == CELL_TIER_MID || want == CELL_TIER_FULL) &&
               !full_resident(meta->grid_x, meta->grid_y);
    if (entry != CELL_TIER_FULL) return false;
    if (want == CELL_TIER_FULL) return true;
    if (!s_resident[i].loaded) return false;
    return cell_tier_for(&s_tier, meta->grid_x, meta->grid_y, cgx, cgy,
                         STREAM_UNLOAD_SLACK) == CELL_TIER_FULL;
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
    return full_resident(gx, gy);
}

void stream_progress(const float eye[3], int* wanted, int* ready)
{
    int cgx = (int)floorf(eye[0] / 4096.0f);
    int cgy = (int)floorf(eye[1] / 4096.0f);
    int want = 0, have = 0;
    for (int i = 0; i < s_count; ++i)
    {
        F3mCell* meta = f3m_cell(i);
        if (!meta) continue;
        if (!cell_wanted(i, cgx, cgy)) continue;
        ++want;
        if (s_resident[i].loaded) ++have;
    }
    if (wanted) *wanted = want;
    if (ready) *ready = have;
}

/* Report a finished or failed cell load.  Shared by the single-cell and the
 * ring paths so both log the same event names. */
static void stream_report(int i, int result, int cgx, int cgy)
{
    if (result < 0)
    {
        plat_log("stream: failed to load '%s'\n", s_resident[i].name);
        event_log_write(EVT_ERROR,
                        "event=stream_load_failed name=%s linear_free=%u",
                        s_resident[i].name, (unsigned)linearSpaceFree());
        s_resident[i].failed = true;
        return;
    }
    if (result == 0) return;
    plat_log("stream: load '%s' (camera cell %d,%d, resident %d)\n",
             s_resident[i].name, cgx, cgy, stream_resident_count());
    event_log_write(EVT_STREAM,
                    "event=stream_load name=%s gx=%d gy=%d meshes=%d "
                    "resident=%d linear_free=%u",
                    s_resident[i].name, s_resident[i].grid_x,
                    s_resident[i].grid_y, s_resident[i].mesh_count,
                    stream_resident_count(), (unsigned)linearSpaceFree());
}

void stream_update(const float eye[3])
{
    if (s_single)
    {
        if (s_count <= 0) return;
        /* The meshes arrive one chunk per frame, so entering an interior no
         * longer blocks a single frame for the whole cell. */
        if (f3m_cell_load_active(&s_resident[0]))
        {
            stream_report(0, f3m_cell_load_step(&s_resident[0]), 0, 0);
            return;
        }
        if (s_resident[0].loaded || s_resident[0].failed) return;
        F3mCell* meta = f3m_cell(0);
        if (!meta) return;
        if (linearSpaceFree() < (size_t)meta->size + 256 * 1024)
        {
            if (!s_defer_logged[0])
            {
                plat_log("stream: defer single cell (%ld bytes, linear free "
                         "%u)\n", meta->size, (unsigned)linearSpaceFree());
                s_defer_logged[0] = true;
            }
            return;
        }
        s_defer_logged[0] = false;
        if (!f3m_cell_load_begin(meta, &s_resident[0]))
        {
            plat_log("stream: failed to load single cell\n");
            s_resident[0].failed = true;
        }
        return;
    }

    int cgx = (int)floorf(eye[0] / 4096.0f);
    int cgy = (int)floorf(eye[1] / 4096.0f);

    /* Finish the cell already streaming before starting another one.  Each
     * step loads one mesh chunk, so a frame costs the largest chunk instead of
     * the whole cell. */
    for (int i = 0; i < s_count; ++i)
    {
        if (!f3m_cell_load_active(&s_resident[i])) continue;
        stream_report(i, f3m_cell_load_step(&s_resident[i]), cgx, cgy);
        return;
    }

    /* Unload first so a ring swap does not peak above the linear heap.  A mid
     * entry is dropped the moment its cell becomes full: keeping both would
     * draw the same building twice and z-fight. */
    for (int i = 0; i < s_count; ++i)
    {
        F3mCell* meta = f3m_cell(i);
        if (!meta || !meta->is_cell) continue;
        if (!s_resident[i].loaded) continue;
        if (cell_wanted(i, cgx, cgy)) continue;
        plat_log("stream: unload '%s' (camera cell %d,%d)\n",
                 meta->name, cgx, cgy);
        event_log_write(EVT_STREAM,
                        "event=stream_unload name=%s gx=%d gy=%d "
                        "linear_free=%u",
                        meta->name, meta->grid_x, meta->grid_y,
                        (unsigned)linearSpaceFree());
        f3m_unload_cell(&s_resident[i]);
    }

    /* Start at most one new cell per frame; its meshes then arrive over the
     * following frames.  The terrain carpet goes first so the ground exists
     * before anything stands on it, then the full bubble, then the mid ring. */
    for (int pass = 0; pass < 3; ++pass)
    {
        CellTier tier = pass == 0 ? CELL_TIER_LOD
                       : pass == 1 ? CELL_TIER_FULL : CELL_TIER_MID;
        for (int i = 0; i < s_count; ++i)
        {
            F3mCell* meta = f3m_cell(i);
            if (!meta) continue;
            if (entry_tier(meta) != tier) continue;
            if (!cell_wanted(i, cgx, cgy)) continue;
            if (s_resident[i].loaded || s_resident[i].failed)
                continue;
            /* Keep headroom for textures/command buffers; skip this frame if
             * the cell's geometry does not fit, and retry after another
             * unload. */
            if (linearSpaceFree() < (size_t)meta->size + 256 * 1024)
            {
                if (!s_defer_logged[i])
                {
                    plat_log("stream: defer '%s' (%ld bytes, linear free "
                             "%u)\n", meta->name, meta->size,
                             (unsigned)linearSpaceFree());
                    s_defer_logged[i] = true;
                }
                continue;
            }
            s_defer_logged[i] = false;
            /* The worker is already filling this cell's buffer; load it next
             * frame instead of blocking this one on the SD card. */
            if (f3m_cell_prefetch_pending(meta->path, (long)meta->offset,
                                          (size_t)meta->size)) return;
            if (!f3m_cell_load_begin(meta, &s_resident[i]))
            {
                plat_log("stream: failed to load '%s'\n", meta->name);
                event_log_write(EVT_ERROR,
                                "event=stream_load_failed name=%s "
                                "linear_free=%u",
                                meta->name, (unsigned)linearSpaceFree());
                s_resident[i].failed = true;
                continue;
            }
            return;
        }
    }

    /* Nothing to load this frame: ask the worker for the next cell the ring
     * will need, so its read overlaps the frames that follow. */
    for (int pass = 0; pass < 3; ++pass)
    {
        CellTier tier = pass == 0 ? CELL_TIER_LOD
                       : pass == 1 ? CELL_TIER_FULL : CELL_TIER_MID;
        for (int i = 0; i < s_count; ++i)
        {
            F3mCell* meta = f3m_cell(i);
            if (!meta) continue;
            if (entry_tier(meta) != tier) continue;
            if (!cell_wanted(i, cgx, cgy)) continue;
            if (s_resident[i].loaded || s_resident[i].failed)
                continue;
            f3m_cell_prefetch(meta->path, (long)meta->offset,
                              (size_t)meta->size);
            return;
        }
    }
}

/* CPU half of the world pass: camera matrices, the occlusion pre-pass and the
 * per-mesh cull/sort for every visible cell.  None of it issues GPU commands,
 * so it runs before C3D_FrameBegin and overlaps the previous frame's GPU work.
 * stream_submit() then only walks the prepared draw lists. */
void stream_prepare(const float eye[3], float yaw_deg, float pitch_deg)
{
    f3m_stats_reset();
    f3m_camera_setup(eye, yaw_deg, pitch_deg, 60000.0f);

    /* Occlusion pre-pass: rasterise the occluders of every visible cell into
     * the coarse depth buffer before the first draw, so mesh_visible() can
     * reject geometry that is on screen but hidden. */
    f3m_occlusion_begin();
    for (int i = 0; i < s_count; ++i)
        if (s_resident[i].loaded &&
            f3m_cell_visible(&s_resident[i], eye, yaw_deg, pitch_deg))
            f3m_occlusion_add_cell(&s_resident[i]);
    f3m_occlusion_build();

    f3m_draw_list_reset();
    for (int i = 0; i < s_count; ++i)
        if (s_resident[i].loaded &&
            f3m_cell_visible(&s_resident[i], eye, yaw_deg, pitch_deg))
            f3m_cell_pass_prepare(&s_resident[i], false, -1);
    for (int i = 0; i < s_count; ++i)
        if (s_resident[i].loaded &&
            f3m_cell_visible(&s_resident[i], eye, yaw_deg, pitch_deg))
            f3m_cell_pass_prepare(&s_resident[i], true, 1);
    for (int i = 0; i < s_count; ++i)
        if (s_resident[i].loaded &&
            f3m_cell_visible(&s_resident[i], eye, yaw_deg, pitch_deg))
            f3m_cell_pass_prepare(&s_resident[i], true, 0);
}

void stream_submit(const float eye[3], float yaw_deg, float pitch_deg)
{
    static int trans_depth = -1;
    if (trans_depth < 0)
    {
        FILE* f = fopen("sdmc:/3ds/fnv/transdepth.txt", "rb");
        trans_depth = f != NULL;
        if (f) fclose(f);
    }
    f3m_camera_upload();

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

void stream_draw(C3D_RenderTarget* target, const float eye[3],
                 float yaw_deg, float pitch_deg)
{
    (void)target;
    stream_prepare(eye, yaw_deg, pitch_deg);
    stream_submit(eye, yaw_deg, pitch_deg);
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
