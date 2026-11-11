#ifndef FNVLOAD_READ_DELAY_H
#define FNVLOAD_READ_DELAY_H

#include <stdbool.h>
#include <stddef.h>

#ifdef __cplusplus
extern "C" {
#endif

/* Deterministic SD-latency simulation for streaming tests.
 *
 * sdmc:/3ds/fnv/readdelay.txt: "<milliseconds> [<chunk KiB>]" (default 0/32).
 * Every read is split into chunks, and the main thread sleeps for the given
 * number of milliseconds before each chunk.  This makes hitches reproducible
 * on an SSD/emulator, independent of the host disk.  Removing the file turns
 * the simulation off. */

unsigned read_delay_ms(void);
size_t read_delay_chunk(void);

/* Read the whole file into a malloc buffer with the configured delay.
 * The caller owns *data and frees it. */
bool read_file_delayed(const char* path, void** data, size_t* size);

/* Read one range of a file.  A cell lives at an offset inside a shared F3M
 * container, so reading the whole file to reach it pulled 12 MiB off the card
 * for a 3 MiB cell.  The caller owns *data and frees it. */
bool read_file_range_delayed(const char* path, long offset, size_t size,
                             void** data, size_t* out_size);

/* One delay, for small header/metadata reads that bypass the chunk loop. */
void read_delay_pause(void);

#ifdef __cplusplus
}
#endif

#endif
