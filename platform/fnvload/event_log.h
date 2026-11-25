/* Structured event log for debugging runs.
 *
 * The human-readable fnvplat.log already traces the boot and the streaming
 * decisions.  This module adds a second, machine-friendly stream with a
 * timestamp, the frame number, a category and key=value fields.  It is meant
 * to answer "what happened, in which order, and how much memory did each step
 * consume" without having to parse free-form prose.
 *
 * The log is buffered (a few KiB) and flushed periodically and after every
 * error, so a crash still leaves the last seconds of events on the SD card.
 * All calls are no-ops until event_log_init() succeeds.
 */
#ifndef FNVLOAD_EVENT_LOG_H
#define FNVLOAD_EVENT_LOG_H

#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

typedef enum EventCategory
{
    EVT_BOOT = 0,
    EVT_FRAME,
    EVT_STREAM,
    EVT_GPU,
    EVT_MEM,
    EVT_UI,
    EVT_PHYSICS,
    EVT_NPC,
    EVT_SAVE,
    EVT_INPUT,
    EVT_ERROR,
    EVT_PERF,
    EVT_COUNT
} EventCategory;

/* path == NULL uses sdmc:/3ds/fnv/events.log.  The file is truncated at start. */
void event_log_init(const char* path);
void event_log_shutdown(void);
void event_log_flush(void);

/* Set by the frame loop; included in every following line. */
void event_log_set_frame(uint32_t frame);

/* Append one line: "t=<ms> f=<frame> cat=<CAT> <fmt...>".
 * The fmt should start with an event=<name> field. */
void event_log_write(EventCategory cat, const char* fmt, ...);

/* Platform memory snapshot: linear GPU heap, VRAM, newlib heap and the
 * application region.  Values are in bytes. */
void event_log_memory(const char* tag);

/* Compact per-frame/periodic performance line.  Pass -1 for unknown values. */
typedef struct EventFrameStats
{
    float fps;
    float update_ms;
    float draw_ms;
    float gpu_ms;
    int draws;
    int triangles;
    int meshes;
    int culled;
    int occl_culled;
    int occl_tris;
    int resident_cells;
    int resident_lod;
    int textures;
    int ui_quads;
    int ui_glyphs;
    int physics_bodies;
    int physics_awake;
} EventFrameStats;

void event_log_frame_stats(const EventFrameStats* stats);

/* Attribute a named resource allocation/free.  bytes may be negative for a
 * release.  This only formats a line; callers own the accounting. */
void event_log_resource(EventCategory cat, const char* tag, long long bytes,
                        const char* detail);

#ifdef __cplusplus
}
#endif

#endif
