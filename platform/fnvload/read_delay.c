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

#define READ_DELAY_FILE "sdmc:/3ds/fnv/readdelay.txt"
#define READ_CHUNK_FILE "sdmc:/3ds/fnv/readchunk.txt"
#define READ_CHUNK_DEFAULT (32u * 1024u)

static unsigned s_delay_ms;
static size_t s_chunk = READ_CHUNK_DEFAULT;
static bool s_loaded;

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

    FILE* f = fopen(path, "rb");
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
    fclose(f);
    *data = buffer;
    *size = total;
    return true;
}
