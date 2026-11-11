/* INVENTORY section: stable base FormID, instance ID, count, condition and
 * equipped/favourite/ownership flags. */
#ifndef FNVLOAD_SAVE_INVENTORY_H
#define FNVLOAD_SAVE_INVENTORY_H

#include "save_format.h"

#ifdef __cplusplus
extern "C" {
#endif

#define SAVE_INVENTORY_VERSION 1u
#define SAVE_INVENTORY_ENTRY_SIZE 20u
#define SAVE_INVENTORY_MAX_COUNT 1000000

SaveResult save_inventory_write(SaveWriter* w,
                                const SaveInventoryEntry* entries, int count);
SaveResult save_inventory_read(SaveReader* r, u32 section_version,
                               u32 section_size, SaveInventoryEntry* out,
                               int capacity, int* out_count);

#ifdef __cplusplus
}
#endif

#endif
