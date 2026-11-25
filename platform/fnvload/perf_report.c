/* Unified performance report: window aggregation and stable formatting.
 *
 * See perf_report.h for the contract.  This file has no platform dependency
 * so the aggregation rules (worst frame, 1% low, memory trend) are covered by
 * the host test suite.
 */
#include "perf_report.h"

#include <stdarg.h>
#include <stdio.h>
#include <string.h>

static const char* const s_profile_names[PERF_PROFILE_COUNT] =
{
    "safe",
    "balanced",
    "performance",
};

const char* perf_profile_name(PerfProfile profile)
{
    if (profile < 0 || profile >= PERF_PROFILE_COUNT)
        return "unknown";
    return s_profile_names[profile];
}

static char lower_ascii(char c)
{
    if (c >= 'A' && c <= 'Z')
        return (char)(c - 'A' + 'a');
    return c;
}

static bool equals_ignore_case(const char* a, const char* b)
{
    if (!a || !b) return false;
    while (*a && *b)
    {
        if (lower_ascii(*a) != lower_ascii(*b))
            return false;
        ++a;
        ++b;
    }
    return *a == '\0' && *b == '\0';
}

PerfProfile perf_profile_parse(const char* name)
{
    for (int i = 0; i < PERF_PROFILE_COUNT; ++i)
        if (equals_ignore_case(name, s_profile_names[i]))
            return (PerfProfile)i;
    return PERF_PROFILE_COUNT;
}

static void copy_id(char* dst, size_t size, const char* src)
{
    if (!dst || size == 0 || !src) return;
    size_t n = strlen(src);
    if (n >= size) n = size - 1;
    memcpy(dst, src, n);
    dst[n] = '\0';
}

void perf_report_init(PerfReport* report, const char* build_id,
                      const char* baseline_id, const char* region,
                      const char* console, const char* cpu_mode,
                      PerfProfile profile)
{
    if (!report) return;
    memset(report, 0, sizeof *report);
    copy_id(report->build_id, sizeof report->build_id, build_id);
    copy_id(report->baseline_id, sizeof report->baseline_id, baseline_id);
    copy_id(report->region, sizeof report->region, region);
    copy_id(report->console, sizeof report->console, console);
    copy_id(report->cpu_mode, sizeof report->cpu_mode, cpu_mode);
    report->profile = (profile >= 0 && profile < PERF_PROFILE_COUNT)
                    ? profile : PERF_PROFILE_BALANCED;
    report->last_command_buffer_pct = -1;
}

/* A negative measurement means "not available on this platform".  It is
 * skipped rather than folded in as zero, which would understate the cost. */
static void add_measure(double* sum, float value)
{
    if (value >= 0.0f)
        *sum += (double)value;
}

void perf_report_frame(PerfReport* report, const PerfFrameSample* sample)
{
    if (!report || !sample) return;
    float frame_ms = sample->frame_ms;
    if (frame_ms < 0.0f) frame_ms = 0.0f;

    report->ring_frame_ms[report->ring_next] = frame_ms;
    report->ring_next = (report->ring_next + 1) % PERF_REPORT_RING;
    if (report->ring_count < PERF_REPORT_RING)
        ++report->ring_count;

    report->sum_frame_ms += (double)frame_ms;
    add_measure(&report->sum_update_ms, sample->update_ms);
    add_measure(&report->sum_draw_ms, sample->draw_ms);
    add_measure(&report->sum_submit_ms, sample->submit_ms);
    add_measure(&report->sum_world_ms, sample->world_ms);
    add_measure(&report->sum_actors_ms, sample->actors_ms);
    add_measure(&report->sum_prepare_ms, sample->prepare_ms);
    add_measure(&report->sum_hud_ms, sample->hud_ms);
    if (sample->characters >= 0) report->sum_characters += sample->characters;
    if (sample->char_verts >= 0) report->sum_char_verts += sample->char_verts;
    if (sample->char_skinned >= 0)
        report->sum_char_skinned += sample->char_skinned;
    add_measure(&report->sum_gpu_ms, sample->gpu_ms);
    add_measure(&report->sum_gpu_proc_ms, sample->gpu_proc_ms);
    add_measure(&report->sum_physics_ms, sample->physics_ms);
    add_measure(&report->sum_ui_update_ms, sample->ui_update_ms);
    add_measure(&report->sum_ui_draw_ms, sample->ui_draw_ms);
    if (sample->draws >= 0) report->sum_draws += sample->draws;
    if (sample->triangles >= 0) report->sum_triangles += sample->triangles;
    if (sample->world_triangles >= 0)
        report->sum_world_triangles += sample->world_triangles;
    if (sample->fallback >= 0) report->sum_fallback += sample->fallback;
    if (sample->meshes >= 0) report->sum_meshes += sample->meshes;
    if (sample->culled >= 0) report->sum_culled += sample->culled;
    if (sample->occl_culled >= 0)
        report->sum_occl_culled += sample->occl_culled;
    if (sample->occl_tris >= 0) report->sum_occl_tris += sample->occl_tris;
    if (sample->state_changes >= 0)
        report->sum_state_changes += sample->state_changes;
    if (sample->state_changes_unsorted >= 0)
        report->sum_state_changes_unsorted += sample->state_changes_unsorted;
    if (sample->tev_updates >= 0) report->sum_tev_updates += sample->tev_updates;
    if (sample->tex_binds >= 0) report->sum_tex_binds += sample->tex_binds;
    if (sample->lod_transitions > 0)
        report->sum_lod_transitions += sample->lod_transitions;
    if (sample->streaming_stalls > 0)
        report->sum_streaming_stalls += sample->streaming_stalls;
    if (sample->command_buffer_pct >= 0)
        report->last_command_buffer_pct = sample->command_buffer_pct;

    ++report->frames;
    ++report->total_frames;
    report->total_frame_ms += (double)frame_ms;
    if (frame_ms > report->total_worst_ms)
        report->total_worst_ms = frame_ms;
}

void perf_report_memory(PerfReport* report, const PerfMemory* memory)
{
    if (!report || !memory) return;
    report->memory = *memory;
    if (!report->memory_valid)
    {
        report->memory_first = *memory;
        report->memory_valid = true;
    }
    report->memory_last = *memory;
}

/* Worst ``count/100`` frames, at least one.  Insertion sort is fine for a
 * 256-entry ring and keeps the module free of qsort callbacks. */
static float worst_percent_ms(const float* values, int count, int percent)
{
    if (count <= 0) return 0.0f;
    float sorted[PERF_REPORT_RING];
    int n = count < PERF_REPORT_RING ? count : PERF_REPORT_RING;
    for (int i = 0; i < n; ++i)
    {
        float v = values[i];
        int j = i - 1;
        while (j >= 0 && sorted[j] < v)
        {
            sorted[j + 1] = sorted[j];
            --j;
        }
        sorted[j + 1] = v;
    }
    int take = n * percent / 100;
    if (take < 1) take = 1;
    if (take > n) take = n;
    double sum = 0.0;
    for (int i = 0; i < take; ++i)
        sum += (double)sorted[i];
    return (float)(sum / (double)take);
}

/* Single worst frame in the ring. */
static float worst_frame_ms(const float* values, int count)
{
    float worst = 0.0f;
    int n = count < PERF_REPORT_RING ? count : PERF_REPORT_RING;
    for (int i = 0; i < n; ++i)
        if (values[i] > worst)
            worst = values[i];
    return worst;
}

static float average(double sum, int frames)
{
    if (frames <= 0) return 0.0f;
    return (float)(sum / (double)frames);
}

bool perf_report_window(PerfReport* report, PerfWindow* out)
{
    if (!report || !out) return false;
    memset(out, 0, sizeof *out);
    int frames = report->frames;
    if (frames <= 0)
        return false;

    out->frames = frames;
    out->avg_frame_ms = average(report->sum_frame_ms, frames);
    out->avg_fps = out->avg_frame_ms > 0.0f ? 1000.0f / out->avg_frame_ms : 0.0f;
    out->worst_frame_ms = worst_frame_ms(report->ring_frame_ms,
                                         report->ring_count);
    float worst1 = worst_percent_ms(report->ring_frame_ms,
                                    report->ring_count, 1);
    out->fps_1pct_low = worst1 > 0.0f ? 1000.0f / worst1 : 0.0f;
    out->avg_update_ms = average(report->sum_update_ms, frames);
    out->avg_draw_ms = average(report->sum_draw_ms, frames);
    out->avg_submit_ms = average(report->sum_submit_ms, frames);
    out->avg_world_ms = average(report->sum_world_ms, frames);
    out->avg_actors_ms = average(report->sum_actors_ms, frames);
    out->avg_prepare_ms = average(report->sum_prepare_ms, frames);
    out->avg_hud_ms = average(report->sum_hud_ms, frames);
    out->avg_characters = average(report->sum_characters, frames);
    out->avg_char_verts = average(report->sum_char_verts, frames);
    out->avg_char_skinned = average(report->sum_char_skinned, frames);
    out->avg_gpu_ms = average(report->sum_gpu_ms, frames);
    out->avg_gpu_proc_ms = average(report->sum_gpu_proc_ms, frames);
    out->avg_physics_ms = average(report->sum_physics_ms, frames);
    out->avg_ui_update_ms = average(report->sum_ui_update_ms, frames);
    out->avg_ui_draw_ms = average(report->sum_ui_draw_ms, frames);
    out->avg_draws = average(report->sum_draws, frames);
    out->avg_triangles = average(report->sum_triangles, frames);
    out->avg_world_triangles = average(report->sum_world_triangles, frames);
    out->avg_fallback = average(report->sum_fallback, frames);
    out->avg_meshes = average(report->sum_meshes, frames);
    out->avg_culled = average(report->sum_culled, frames);
    out->avg_occl_culled = average(report->sum_occl_culled, frames);
    out->avg_occl_tris = average(report->sum_occl_tris, frames);
    out->avg_state_changes = average(report->sum_state_changes, frames);
    out->avg_state_changes_unsorted =
        average(report->sum_state_changes_unsorted, frames);
    out->avg_tev_updates = average(report->sum_tev_updates, frames);
    out->avg_tex_binds = average(report->sum_tex_binds, frames);
    out->lod_transitions = report->sum_lod_transitions;
    out->streaming_stalls = report->sum_streaming_stalls;
    out->command_buffer_pct = report->last_command_buffer_pct;

    report->frames = 0;
    report->ring_count = 0;
    report->ring_next = 0;
    report->sum_frame_ms = 0.0;
    report->sum_update_ms = 0.0;
    report->sum_draw_ms = 0.0;
    report->sum_submit_ms = 0.0;
    report->sum_world_ms = 0.0;
    report->sum_actors_ms = 0.0;
    report->sum_prepare_ms = 0.0;
    report->sum_hud_ms = 0.0;
    report->sum_characters = 0.0;
    report->sum_char_verts = 0.0;
    report->sum_char_skinned = 0.0;
    report->sum_gpu_ms = 0.0;
    report->sum_gpu_proc_ms = 0.0;
    report->sum_physics_ms = 0.0;
    report->sum_ui_update_ms = 0.0;
    report->sum_ui_draw_ms = 0.0;
    report->sum_draws = 0.0;
    report->sum_triangles = 0.0;
    report->sum_world_triangles = 0.0;
    report->sum_fallback = 0.0;
    report->sum_meshes = 0.0;
    report->sum_culled = 0.0;
    report->sum_occl_culled = 0.0;
    report->sum_occl_tris = 0.0;
    report->sum_state_changes = 0.0;
    report->sum_state_changes_unsorted = 0.0;
    report->sum_tev_updates = 0.0;
    report->sum_tex_binds = 0.0;
    report->sum_lod_transitions = 0;
    report->sum_streaming_stalls = 0;
    return true;
}

/* Append helper: returns the new length, or -1 when the buffer is too small.
 * Truncation is reported as failure so a caller never logs a half line. */
static int append(char* buffer, size_t size, int used, const char* fmt, ...)
{
    if (used < 0 || (size_t)used >= size)
        return -1;
    va_list args;
    va_start(args, fmt);
    int written = vsnprintf(buffer + used, size - (size_t)used, fmt, args);
    va_end(args);
    if (written < 0)
        return -1;
    if ((size_t)written >= size - (size_t)used)
        return -1;
    return used + written;
}

int perf_report_format(const PerfReport* report, const PerfWindow* window,
                       char* buffer, size_t size)
{
    if (!report || !window || !buffer || size == 0)
        return 0;
    buffer[0] = '\0';
    int n = 0;
    n = append(buffer, size, n,
               "perf: build=%s baseline=%s profile=%s region=%s console=%s "
               "cpu=%s frames=%d",
               report->build_id[0] ? report->build_id : "-",
               report->baseline_id[0] ? report->baseline_id : "-",
               perf_profile_name(report->profile),
               report->region[0] ? report->region : "-",
               report->console[0] ? report->console : "-",
               report->cpu_mode[0] ? report->cpu_mode : "-",
               window->frames);
    if (n < 0) { buffer[0] = 0; return 0; }
    n = append(buffer, size, n,
               " fps=%.1f frame_ms=%.2f worst_ms=%.2f low1_fps=%.1f",
               window->avg_fps, window->avg_frame_ms, window->worst_frame_ms,
               window->fps_1pct_low);
    if (n < 0) { buffer[0] = 0; return 0; }
    n = append(buffer, size, n,
               " cpu_update_ms=%.2f cpu_draw_ms=%.2f cpu_submit_ms=%.2f "
               "cpu_world_ms=%.2f cpu_actors_ms=%.2f cpu_prepare_ms=%.2f "
               "cpu_hud_ms=%.2f "
               "gpu_ms=%.2f gpu_proc_ms=%.2f physics_ms=%.2f "
               "ui_update_ms=%.2f ui_draw_ms=%.2f",
               window->avg_update_ms, window->avg_draw_ms,
               window->avg_submit_ms, window->avg_world_ms,
               window->avg_actors_ms, window->avg_prepare_ms,
               window->avg_hud_ms,
               window->avg_gpu_ms,
               window->avg_gpu_proc_ms, window->avg_physics_ms,
               window->avg_ui_update_ms, window->avg_ui_draw_ms);
    if (n < 0) { buffer[0] = 0; return 0; }
    n = append(buffer, size, n,
               " draws=%.1f tris=%.0f world_tris=%.0f fallback=%.1f "
               "meshes=%.1f culled=%.1f "
               "occl_culled=%.1f occl_tris=%.0f "
               "state_changes=%.1f state_changes_unsorted=%.1f "
               "tev=%.1f texbind=%.1f chars=%.1f char_verts=%.0f "
               "char_skinned=%.0f",
               window->avg_draws, window->avg_triangles,
               window->avg_world_triangles, window->avg_fallback,
               window->avg_meshes,
               window->avg_culled, window->avg_occl_culled,
               window->avg_occl_tris, window->avg_state_changes,
               window->avg_state_changes_unsorted,
               window->avg_tev_updates, window->avg_tex_binds,
               window->avg_characters, window->avg_char_verts,
               window->avg_char_skinned);
    if (n < 0) { buffer[0] = 0; return 0; }
    n = append(buffer, size, n,
               " lod_transitions=%d stalls=%d cmd_pct=%d",
               window->lod_transitions, window->streaming_stalls,
               window->command_buffer_pct);
    if (n < 0) { buffer[0] = 0; return 0; }
    if (report->memory_valid)
    {
        n = append(buffer, size, n,
                   " linear_free=%u linear_largest=%u vram_free=%u "
                   "tex_vram=%u tex_linear=%u vbuf=%u ibuf=%u heap_free=%u",
                   (unsigned)report->memory.linear_free,
                   (unsigned)report->memory.linear_largest,
                   (unsigned)report->memory.vram_free,
                   (unsigned)report->memory.texture_vram,
                   (unsigned)report->memory.texture_linear,
                   (unsigned)report->memory.vertex_bytes,
                   (unsigned)report->memory.index_bytes,
                   (unsigned)report->memory.heap_free);
        if (n < 0) { buffer[0] = 0; return 0; }
    }
    return n;
}

int perf_report_format_summary(const PerfReport* report, char* buffer,
                               size_t size)
{
    if (!report || !buffer || size == 0)
        return 0;
    buffer[0] = '\0';
    float avg_ms = report->total_frames
                 ? (float)(report->total_frame_ms / (double)report->total_frames)
                 : 0.0f;
    float avg_fps = avg_ms > 0.0f ? 1000.0f / avg_ms : 0.0f;
    int n = append(buffer, size, 0,
                   "perf_summary: build=%s profile=%s region=%s console=%s "
                   "frames=%u avg_fps=%.1f avg_ms=%.2f worst_ms=%.2f",
                   report->build_id[0] ? report->build_id : "-",
                   perf_profile_name(report->profile),
                   report->region[0] ? report->region : "-",
                   report->console[0] ? report->console : "-",
                   (unsigned)report->total_frames, avg_fps, avg_ms,
                   report->total_worst_ms);
    if (n < 0) { buffer[0] = 0; return 0; }
    if (report->memory_valid)
    {
        long long linear_delta = (long long)report->memory_last.linear_free -
                                 (long long)report->memory_first.linear_free;
        long long vram_delta = (long long)report->memory_last.vram_free -
                               (long long)report->memory_first.vram_free;
        n = append(buffer, size, n,
                   " linear_free=%u->%u delta=%lld vram_free=%u->%u "
                   "delta=%lld linear_largest=%u",
                   (unsigned)report->memory_first.linear_free,
                   (unsigned)report->memory_last.linear_free, linear_delta,
                   (unsigned)report->memory_first.vram_free,
                   (unsigned)report->memory_last.vram_free, vram_delta,
                   (unsigned)report->memory_last.linear_largest);
        if (n < 0) { buffer[0] = 0; return 0; }
    }
    return n;
}
