#include <stdarg.h>
#include <stdio.h>
#include <string.h>

#include "event_log.h"
#include "os.h"

#ifdef __3DS__
#include <3ds.h>
#endif

#define EVENT_BUFFER_SIZE 16384

static FILE* s_file;
static char s_buffer[EVENT_BUFFER_SIZE];
static size_t s_length;
static uint64_t s_start_ticks;
static uint64_t s_ticks_per_second;
static uint64_t s_last_flush_ms;
static uint32_t s_frame;
static int s_ready;

static const char* category_name(EventCategory cat)
{
    switch (cat)
    {
    case EVT_BOOT:    return "BOOT";
    case EVT_FRAME:   return "FRAME";
    case EVT_STREAM:  return "STREAM";
    case EVT_GPU:     return "GPU";
    case EVT_MEM:     return "MEM";
    case EVT_UI:      return "UI";
    case EVT_PHYSICS: return "PHYSICS";
    case EVT_NPC:     return "NPC";
    case EVT_SAVE:    return "SAVE";
    case EVT_INPUT:   return "INPUT";
    case EVT_ERROR:   return "ERROR";
    case EVT_PERF:    return "PERF";
    default:          return "OTHER";
    }
}

void event_log_flush(void)
{
    if (!s_file || s_length == 0)
        return;
    fwrite(s_buffer, 1, s_length, s_file);
    fflush(s_file);
    s_length = 0;
    if (s_ticks_per_second)
        s_last_flush_ms = (os_ticks() - s_start_ticks) * 1000ULL /
                          s_ticks_per_second;
}

/* Streaming and texture events are numerous (one per mesh/texture) and used
 * to force an SD write each.  Keep them in RAM and flush on a short interval
 * or when the buffer is nearly full; errors and saves still flush at once.
 * A hard CPU abort can lose at most the last 200 ms of non-error events. */
static int flush_due(EventCategory cat)
{
    if (cat == EVT_ERROR || cat == EVT_SAVE) return 1;
    if (s_length >= sizeof s_buffer * 3 / 4) return 1;
    if (!s_ticks_per_second) return 1;
    uint64_t now = (os_ticks() - s_start_ticks) * 1000ULL /
                   s_ticks_per_second;
    return now - s_last_flush_ms >= 200ULL;
}

static void flush_if_needed(size_t added)
{
    if (s_length + added >= sizeof s_buffer)
        event_log_flush();
}

void event_log_init(const char* path)
{
    char default_path[640];
    if (s_ready)
        return;
    if (!path)
    {
        snprintf(default_path, sizeof default_path, "%sevents.log",
                 os_game_root());
        path = default_path;
    }
    s_start_ticks = os_ticks();
    s_ticks_per_second = os_tick_freq();
    s_frame = 0;
    s_length = 0;
    s_file = fopen(path, "w");
    s_ready = 1;
    if (!s_file)
    {
        s_ready = 0;
        return;
    }
    event_log_write(EVT_BOOT, "event=log_open path=%s", path);
    event_log_flush();
}

void event_log_shutdown(void)
{
    if (!s_ready)
        return;
    event_log_write(EVT_BOOT, "event=log_close");
    event_log_flush();
    if (s_file)
        fclose(s_file);
    s_file = NULL;
    s_ready = 0;
}

void event_log_set_frame(uint32_t frame)
{
    s_frame = frame;
}

void event_log_write(EventCategory cat, const char* fmt, ...)
{
    char line[512];
    char message[384];
    va_list ap;
    uint64_t ms = 0;
    int n;
    if (!s_file)
        return;
    if (!fmt)
        fmt = "";
    va_start(ap, fmt);
    vsnprintf(message, sizeof message, fmt, ap);
    va_end(ap);
    if (s_ticks_per_second)
        ms = (os_ticks() - s_start_ticks) * 1000ULL / s_ticks_per_second;
    n = snprintf(line, sizeof line, "t=%llu f=%u cat=%s %s\n",
                 (unsigned long long)ms, (unsigned)s_frame,
                 category_name(cat), message);
    if (n < 0)
        return;
    if ((size_t)n >= sizeof line)
        n = (int)sizeof line - 1;
    flush_if_needed((size_t)n);
    if (s_length + (size_t)n > sizeof s_buffer)
        event_log_flush();
    memcpy(s_buffer + s_length, line, (size_t)n);
    s_length += (size_t)n;
    /* Errors, saves and streaming/GPU events are the ones most useful after a
     * crash; frame/memory chatter stays buffered until the next heartbeat. */
    if (flush_due(cat))
        event_log_flush();
}

void event_log_memory(const char* tag)
{
    unsigned linear_free = 0;
    unsigned vram_free = 0;
    unsigned long long heap_used = os_mem_used();
    unsigned long long heap_free = os_mem_heap_left();
    unsigned long long app_free = os_mem_free();
#ifdef __3DS__
    linear_free = (unsigned)linearSpaceFree();
    vram_free = (unsigned)vramSpaceFree();
#endif
    event_log_write(EVT_MEM,
                    "event=sample tag=%s linear_free=%u vram_free=%u "
                    "heap_used=%llu heap_free=%llu app_free=%llu",
                    tag ? tag : "-", linear_free, vram_free,
                    (unsigned long long)heap_used,
                    (unsigned long long)heap_free,
                    (unsigned long long)app_free);
}

void event_log_frame_stats(const EventFrameStats* st)
{
    unsigned linear_free = 0;
    unsigned vram_free = 0;
    unsigned long long heap_used = os_mem_used();
    unsigned long long heap_free = os_mem_heap_left();
    unsigned long long app_free = os_mem_free();
    if (!st)
        return;
#ifdef __3DS__
    linear_free = (unsigned)linearSpaceFree();
    vram_free = (unsigned)vramSpaceFree();
#endif
    event_log_write(EVT_PERF,
                    "event=frame fps=%.1f update_ms=%.2f draw_ms=%.2f "
                    "gpu_ms=%.2f draws=%d tris=%d meshes=%d culled=%d "
                    "occl_culled=%d occl_tris=%d "
                    "cells=%d lod=%d textures=%d ui_quads=%d ui_glyphs=%d "
                    "bodies=%d awake=%d linear_free=%u vram_free=%u "
                    "heap_used=%llu heap_free=%llu app_free=%llu",
                    st->fps, st->update_ms, st->draw_ms, st->gpu_ms,
                    st->draws, st->triangles, st->meshes, st->culled,
                    st->occl_culled, st->occl_tris,
                    st->resident_cells, st->resident_lod, st->textures,
                    st->ui_quads, st->ui_glyphs,
                    st->physics_bodies, st->physics_awake,
                    linear_free, vram_free,
                    (unsigned long long)heap_used,
                    (unsigned long long)heap_free,
                    (unsigned long long)app_free);
    event_log_flush();
}

void event_log_resource(EventCategory cat, const char* tag, long long bytes,
                        const char* detail)
{
    event_log_write(cat, "event=resource tag=%s bytes=%lld detail=%s",
                    tag ? tag : "-", bytes, detail ? detail : "-");
}
