/* WORLD section: persistent reference state keyed by stable FormID and cell.
 *
 * Only references that are persistent or differ from their baseline are
 * written.  The compact record is 16 bytes; movable objects add a 28-byte
 * transform when SAVE_REF_FLAG_HAS_TRANSFORM is set. */
#ifndef FNVLOAD_SAVE_WORLD_H
#define FNVLOAD_SAVE_WORLD_H

#include "save_format.h"

#ifdef __cplusplus
extern "C" {
#endif

#define SAVE_WORLD_VERSION 1u
#define SAVE_WORLD_RECORD_SIZE 16u
#define SAVE_WORLD_TRANSFORM_SIZE 28u

SaveResult save_world_write(SaveWriter* w, const SaveWorldReference* refs,
                            int count);
SaveResult save_world_read(SaveReader* r, u32 section_version,
                           u32 section_size, SaveWorldReference* out,
                           int capacity, int* out_count);

#ifdef __cplusplus
}
#endif

#endif
