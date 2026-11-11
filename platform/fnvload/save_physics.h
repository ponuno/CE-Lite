/* DYNAMIC_OBJECTS section: the persistence side of the physics bridge.
 *
 * Only logical state is written.  Contact manifolds, broadphase buckets,
 * sleeping timers and solver caches are runtime data and never reach the
 * file.  The physics implementation owns the bodies; this module only knows
 * PersistentObjectState. */
#ifndef FNVLOAD_SAVE_PHYSICS_H
#define FNVLOAD_SAVE_PHYSICS_H

#include "save_format.h"

#ifdef __cplusplus
extern "C" {
#endif

#define SAVE_PHYSICS_VERSION 1u
#define SAVE_PHYSICS_RECORD_SIZE 60u

SaveResult save_physics_write(SaveWriter* w,
                              const PersistentObjectState* objects,
                              int count);
SaveResult save_physics_read(SaveReader* r, u32 section_version,
                             u32 section_size, PersistentObjectState* out,
                             int capacity, int* out_count);

#ifdef __cplusplus
}
#endif

#endif
