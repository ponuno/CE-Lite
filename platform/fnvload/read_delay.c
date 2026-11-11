/* Deterministic SD-latency simulation (see read_delay.h).
 *
 * The 3DS SD driver is the source of the streaming stalls, and its speed is
 * not reproducible in an emulator.  Sleeping in the read path gives a fixed,
 * hardware-like cost: for example 20 ms per 32 KiB chunk is roughly 1.6 MB/s,
 * while 100 ms per 4 KiB chunk models a very slow card.
 */

#include <3ds.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "read_delay.h"
#include "plat.h"

#define READ_DELAY_FILE "sdmc:/3ds/fnv/readdelay.txt"
#define READ_CHUNK_FILE "sdmc:/3ds/fnv/readchunk.txt"
#define READ_CHUNK_DEFAULT (32u * 1024u)
/* readtime.txt: log the open/size/read/close split for slow reads.  The
 * streaming stalls are per-file, not per-byte, so this separates the fixed
 * cost (fopen/fseek/ftell/fclose round trips) from the transfer. */
#define READ_TIME_FILE "sdmc:/3ds/fnv/readtime.txt"

static unsigned s_delay_ms;
static size_t s_chunk = READ_CHUNK_DEFAULT;
static bool s_loaded;
static bool s_time_on;
static bool s_time_loaded;

static bool time_enabled(void)
{
    if (!s_time_loaded)
    {
        s_time_loaded = true;
        FILE* f = fopen(READ_TIME_FILE, "rb");
        if (f)
        {
            s_time_on = true;
            fclose(f);
        }
    }
    return s_time_on;
}

static unsigned long long now_ticks(void)
{
    return (unsigned long long)svcGetSystemTick();
}

static double ticks_to_ms(unsigned long long ticks)
{
    return (double)ticks * 1000.0 / (double)SYSCLOCK_ARM11;
}

static void load_config(void)
{
    if (s_loaded) return;
    s_loaded = true;
    s_delay_ms = 0;
    s_chunk = READ_CHUNK_DEFAULT;

    FILE* f = fopen(READ_DELAY_FILE, "rb");
    if (f)
    {
        unsigned ms = 0, kib = 0;
        int n = fscanf(f, "%u %u", &ms, &kib);
        fclose(f);
        if (n >= 1) s_delay_ms = ms;
        if (n >= 2 && kib > 0) s_chunk = (size_t)kib * 1024u;
    }
    FILE* c = fopen(READ_CHUNK_FILE, "rb");
    if (c)
    {
        unsigned kib = 0;
        int n = fscanf(c, "%u", &kib);
        fclose(c);
        if (n == 1 && kib > 0) s_chunk = (size_t)kib * 1024u;
    }
    if (s_chunk == 0) s_chunk = READ_CHUNK_DEFAULT;
}

unsigned read_delay_ms(void)
{
    load_config();
    return s_delay_ms;
}

size_t read_delay_chunk(void)
{
    load_config();
    return s_chunk;
}

void read_delay_pause(void)
{
    load_config();
    if (s_delay_ms)
        svcSleepThread((s64)s_delay_ms * 1000000LL);
}

bool read_file_delayed(const char* path, void** data, size_t* size)
{
    *data = NULL;
    *size = 0;
    load_config();
    bool timing = time_enabled();
    unsigned long long t_open = 0, t_size = 0, t_read = 0, t_close = 0;

    if (timing) t_open = now_ticks();
    FILE* f = fopen(path, "rb");
    if (timing) t_size = now_ticks();
    if (!f) return false;
    if (fseek(f, 0, SEEK_END) != 0)
    {
        fclose(f);
        return false;
    }
    long end = ftell(f);
    rewind(f);
    if (end <= 0)
    {
        fclose(f);
        return false;
    }
    size_t total = (size_t)end;
    void* buffer = malloc(total);
    if (!buffer)
    {
        fclose(f);
        return false;
    }
    if (timing) t_read = now_ticks();
    if (s_delay_ms == 0)
    {
        /* No simulation: one large read is the fast path on real hardware
         * (the whole point of buffering the file).  Chunking is only used
         * when a test delay is configured. */
        if (fread(buffer, 1, total, f) != total)
        {
            fclose(f);
            free(buffer);
            return false;
        }
    }
    else
    {
        size_t offset = 0;
        while (offset < total)
        {
            size_t want = s_chunk;
            if (want > total - offset) want = total - offset;
            read_delay_pause();
            if (fread((u8*)buffer + offset, 1, want, f) != want)
            {
                fclose(f);
                free(buffer);
                return false;
            }
            offset += want;
        }
    }
    if (timing) t_close = now_ticks();
    fclose(f);
    if (timing)
    {
        unsigned long long t_end = now_ticks();
        double open_ms = ticks_to_ms(t_size - t_open);
        double size_ms = ticks_to_ms(t_read - t_size);
        double read_ms = ticks_to_ms(t_close - t_read);
        double close_ms = ticks_to_ms(t_end - t_close);
        double total_ms = open_ms + size_ms + read_ms + close_ms;
        if (total_ms >= 20.0)
            plat_log("read: %s: %.0f ms (open %.0f, size %.0f, read %.0f, "
                     "close %.0f, %u bytes)\n",
                     path, total_ms, open_ms, size_ms, read_ms, close_ms,
                     (unsigned)total);
    }
    *data = buffer;
    *size = total;
    return true;
}

bool read_file_range_delayed(const char* path, long offset, size_t size,
                             void** data, size_t* out_size)
{
    *data = NULL;
    *out_size = 0;
    if (!path || size == 0 || offset < 0) return false;
    load_config();
    bool timing = time_enabled();
    unsigned long long t_open = 0, t_read = 0, t_close = 0;

    if (timing) t_open = now_ticks();
    FILE* f = fopen(path, "rb");
    if (!f) return false;
    if (fseek(f, offset, SEEK_SET) != 0)
    {
        fclose(f);
        return false;
    }
    void* buffer = malloc(size);
    if (!buffer)
    {
        fclose(f);
        return false;
    }
    if (timing) t_read = now_ticks();
    if (s_delay_ms == 0)
    {
        if (fread(buffer, 1, size, f) != size)
        {
            fclose(f);
            free(buffer);
            return false;
        }
    }
    else
    {
        size_t done = 0;
        while (done < size)
        {
            size_t want = s_chunk;
            if (want > size - done) want = size - done;
            read_delay_pause();
            if (fread((u8*)buffer + done, 1, want, f) != want)
            {
                fclose(f);
                free(buffer);
                return false;
            }
            done += want;
        }
    }
    if (timing) t_close = now_ticks();
    fclose(f);
    if (timing)
    {
        unsigned long long t_end = now_ticks();
        double total_ms = ticks_to_ms(t_end - t_open);
        if (total_ms >= 20.0)
            plat_log("read: %s [%ld+%u]: %.0f ms (open %.0f, read %.0f, "
                     "close %.0f)\n", path, offset, (unsigned)size, total_ms,
                     ticks_to_ms(t_read - t_open),
                     ticks_to_ms(t_close - t_read),
                     ticks_to_ms(t_end - t_close));
    }
    *data = buffer;
    *out_size = size;
    return true;
}
