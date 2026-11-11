/* Unified performance report for the runtime.
 *
 * One record aggregates the counters that used to be scattered across
 * world_run.c, game.c, physics.c, pipboy.c and top_ui.c: frame time, CPU
 * update/draw preparation, GPU drawing/processing, draw calls, triangles,
 * visible and culled meshes, material-state changes, TEV updates, texture
 * binds, texture cache bytes, vertex/index bytes, linear heap, largest free
 * block, VRAM, streaming stalls, physics step time, UI update/draw time,
 * command-buffer usage, LOD transitions and the memory trend.
 *
 * The module is platform-neutral: it includes pipboy_types.h, not libctru, so
 * the aggregation and formatting rules are unit tested on the host.  Callers
 * own the measurement; this module owns the window, the 1% low, the trend and
 * the stable key=value line that goes into the log and the build report.
 *
 * Every profile line carries the identity fields the optimization contract
 * requires: build ID, source baseline ID, optimization profile, region/camera
 * route, console model, CPU/GPU mode and frame count.
 */
#ifndef FNVLOAD_PERF_REPORT_H
#define FNVLOAD_PERF_REPORT_H

#include "pipboy_types.h"

#ifdef __cplusplus
extern "C" {
#endif

#define PERF_REPORT_ID_MAX 64
/* Frame ring used for the worst frame and the 1% low.  256 frames is ~8.5 s
 * at 30 FPS, which is long enough to catch a streaming hitch without hiding
 * it behind a long average. */
#define PERF_REPORT_RING 256

/* Optimization profiles are the same names the asset recipes use, so a
 * runtime log and a recipe pack can be compared without a translation table. */
typedef enum PerfProfile
{
    PERF_PROFILE_SAFE = 0,
    PERF_PROFILE_BALANCED,
    PERF_PROFILE_PERFORMANCE,
    PERF_PROFILE_COUNT
} PerfProfile;

/* One frame of measurements.  Pass -1 for a value the platform cannot
 * measure; the aggregator skips it instead of averaging a fake zero. */
typedef struct PerfFrameSample
{
    float frame_ms;
    float update_ms;        /* CPU: world/streaming/physics/UI update */
    float draw_ms;          /* CPU: draw preparation and submission */
    float gpu_ms;           /* C3D_GetDrawingTime() */
    float gpu_proc_ms;      /* C3D_GetProcessingTime() */
    float physics_ms;       /* physics_world_step() */
    float ui_update_ms;     /* Pip-Boy + top-screen update */
    float ui_draw_ms;       /* Pip-Boy + top-screen draw */
    int draws;
    int triangles;
    int meshes;
    int culled;
    int state_changes;      /* material-key transitions actually emitted */
    /* What the same frame would have cost in submission order.  The pair is
     * the sorting measurement: the win is the difference, not a prediction. */
    int state_changes_unsorted;
    int tev_updates;
    int tex_binds;
    int lod_transitions;
    int streaming_stalls;
    int command_buffer_pct;
} PerfFrameSample;

/* Memory snapshot.  ``largest_free`` is reported separately from
 * ``linear_free`` because a fragmented heap fails an allocation long before
 * the total runs out.  A platform that cannot query the largest contiguous
 * block reports 0, which the formatter prints as-is; it is never guessed. */
typedef struct PerfMemory
{
    size_t linear_free;
    size_t linear_largest;
    size_t vram_free;
    size_t texture_vram;
    size_t texture_linear;
    size_t vertex_bytes;
    size_t index_bytes;
    size_t heap_free;
} PerfMemory;

/* Aggregated window.  ``frames`` is the number of samples folded in. */
typedef struct PerfWindow
{
    int frames;
    float avg_frame_ms;
    float avg_fps;
    float worst_frame_ms;
    float fps_1pct_low;
    float avg_update_ms;
    float avg_draw_ms;
    float avg_gpu_ms;
    float avg_gpu_proc_ms;
    float avg_physics_ms;
    float avg_ui_update_ms;
    float avg_ui_draw_ms;
    float avg_draws;
    float avg_triangles;
    float avg_meshes;
    float avg_culled;
    float avg_state_changes;
    float avg_state_changes_unsorted;
    float avg_tev_updates;
    float avg_tex_binds;
    int lod_transitions;
    int streaming_stalls;
    int command_buffer_pct;
} PerfWindow;

typedef struct PerfReport
{
    char build_id[PERF_REPORT_ID_MAX];
    char baseline_id[PERF_REPORT_ID_MAX];
    char region[PERF_REPORT_ID_MAX];
    char console[PERF_REPORT_ID_MAX];
    char cpu_mode[PERF_REPORT_ID_MAX];
    PerfProfile profile;
    u32 frames;
    /* Window accumulation. */
    int ring_count;
    int ring_next;
    float ring_frame_ms[PERF_REPORT_RING];
    double sum_frame_ms;
    double sum_update_ms;
    double sum_draw_ms;
    double sum_gpu_ms;
    double sum_gpu_proc_ms;
    double sum_physics_ms;
    double sum_ui_update_ms;
    double sum_ui_draw_ms;
    double sum_draws;
    double sum_triangles;
    double sum_meshes;
    double sum_culled;
    double sum_state_changes;
    double sum_state_changes_unsorted;
    double sum_tev_updates;
    double sum_tex_binds;
    int sum_lod_transitions;
    int sum_streaming_stalls;
    int last_command_buffer_pct;
    /* Totals over the whole run, for the final report line. */
    u32 total_frames;
    double total_frame_ms;
    float total_worst_ms;
    /* Memory trend. */
    PerfMemory memory;
    bool memory_valid;
    PerfMemory memory_first;
    PerfMemory memory_last;
} PerfReport;

const char* perf_profile_name(PerfProfile profile);
/* Accepts "safe", "balanced", "performance" (case-insensitive).  Returns
 * PERF_PROFILE_COUNT when the name is unknown. */
PerfProfile perf_profile_parse(const char* name);

/* Identity fields are copied and truncated.  NULL keeps the current value. */
void perf_report_init(PerfReport* report, const char* build_id,
                      const char* baseline_id, const char* region,
                      const char* console, const char* cpu_mode,
                      PerfProfile profile);

/* Fold one frame into the window and the run totals. */
void perf_report_frame(PerfReport* report, const PerfFrameSample* sample);

/* Record a memory snapshot.  The first snapshot is kept as the trend origin. */
void perf_report_memory(PerfReport* report, const PerfMemory* memory);

/* Compute the window aggregate and reset the window accumulators.  Returns
 * false when no frame was recorded since the previous call. */
bool perf_report_window(PerfReport* report, PerfWindow* out);

/* Format one stable key=value line.  Returns the number of bytes written
 * (excluding the terminator), or 0 when the buffer is too small. */
int perf_report_format(const PerfReport* report, const PerfWindow* window,
                       char* buffer, size_t size);

/* Format the end-of-run summary: totals, worst frame and the memory trend. */
int perf_report_format_summary(const PerfReport* report, char* buffer,
                               size_t size);

#ifdef __cplusplus
}
#endif

#endif
