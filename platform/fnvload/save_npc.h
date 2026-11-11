/* NPCS section: placed-actor state keyed by stable FormID.
 *
 * Only the values the runtime can change are stored: flags (including the
 * dead bit), health, position and yaw.  The base object, capsule and name come
 * from the G5M cell and are never duplicated in the save. */
#ifndef FNVLOAD_SAVE_NPC_H
#define FNVLOAD_SAVE_NPC_H

#include "save_format.h"

#ifdef __cplusplus
extern "C" {
#endif

#define SAVE_NPC_VERSION 1u
#define SAVE_NPC_RECORD_SIZE 32u

SaveResult save_npc_write(SaveWriter* w, const SaveNpcState* npcs, int count);
SaveResult save_npc_read(SaveReader* r, u32 section_version, u32 section_size,
                         SaveNpcState* out, int capacity, int* out_count);

#ifdef __cplusplus
}
#endif

#endif
