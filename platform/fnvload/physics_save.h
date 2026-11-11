/* Versioned persistent state for dynamic objects.
 *
 * Only logical state is stored: form ID, cell, flags, transform and the
 * object state.  Contact manifolds, broadphase buckets and solver caches are
 * transient and never saved.
 *
 * The module works on a caller-provided buffer so it can be unit tested on a
 * host and so the runtime can decide where the bytes live.
 */
#ifndef FNVLOAD_PHYSICS_SAVE_H
#define FNVLOAD_PHYSICS_SAVE_H

#include "pipboy_types.h"
#include "physics.h"

#ifdef __cplusplus
extern "C" {
#endif

#define PHYSICS_SAVE_MAGIC "PHS1"
#define PHYSICS_SAVE_VERSION 1u
#define PHYSICS_SAVE_HEADER 12
#define PHYSICS_SAVE_RECORD 44

/* Bytes needed for the current world, or -1. */
int physics_save_size(const PhysicsWorld* world);
/* Serializes the world.  Returns the byte count or -1 when the buffer is too
 * small. */
int physics_save_write(const PhysicsWorld* world, u8* buffer, int capacity);
/* Applies a saved section.  Returns the number of records applied, or -1 when
 * the data is malformed; a malformed section leaves the world untouched. */
int physics_save_read(PhysicsWorld* world, const u8* buffer, int size);

#ifdef __cplusplus
}
#endif

#endif
