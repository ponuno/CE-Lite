/* Bridge between the physics world and the persistence registry.
 *
 * The physics implementation owns bodies and simulation.  This adapter only
 * copies logical state into GameState before a save and applies restored
 * records after a load.  Solver caches, contact manifolds and broadphase
 * buckets are never touched. */
#ifndef FNVLOAD_SAVE_PHYSICS_BRIDGE_H
#define FNVLOAD_SAVE_PHYSICS_BRIDGE_H

#include "physics.h"
#include "save_format.h"

#ifdef __cplusplus
extern "C" {
#endif

/* Copies every live body into the GameState dynamic-object registry.  Returns
 * the number exported, or -1 when the world is not initialized. */
int save_physics_export_world(const PhysicsWorld* world);
/* Applies one restored record to a matching live body.  Returns true when a
 * body with the same FormID exists. */
bool save_physics_restore_object(PhysicsWorld* world,
                                 const PersistentObjectState* object);
/* Convenience loop over a record array; returns the number applied. */
int save_physics_restore_world(PhysicsWorld* world,
                               const PersistentObjectState* objects,
                               int count);

#ifdef __cplusplus
}
#endif

#endif
