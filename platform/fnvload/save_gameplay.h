/* GAMEPLAY save section framing.
 *
 * The payload belongs to `gameplay.c` (quests, objective masks, variables,
 * said-once reply FormIDs, reputation, XP and the dialogue clock).  This pair
 * only frames those bytes as a CES1 section and enforces the size ceiling; the
 * save layer never interprets the contents and gameplay never knows where the
 * file lives. */
#ifndef FNVLOAD_SAVE_GAMEPLAY_H
#define FNVLOAD_SAVE_GAMEPLAY_H

#include "save_format.h"

#ifdef __cplusplus
extern "C" {
#endif

#define SAVE_GAMEPLAY_VERSION 1u

SaveResult save_gameplay_write(SaveWriter* w, const u8* payload, u32 size);
/* Reads the payload into a caller buffer.  A payload larger than `capacity`
 * (or than SAVE_MAX_GAMEPLAY) is rejected instead of truncated. */
SaveResult save_gameplay_read(SaveReader* r, u32 section_version, u32 size,
                              u8* out, u32 capacity, u32* out_size);

#ifdef __cplusplus
}
#endif

#endif
