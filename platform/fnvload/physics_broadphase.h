/* Hashed uniform-grid broadphase with a hard pair budget.
 *
 * Bodies are inserted by their world AABB into hashed buckets.  A body whose
 * AABB spans more than two buckets per axis goes into a small "large" list
 * that is tested against every other body, so a big prop cannot silently
 * lose contacts.  Pair generation is bounded: when the budget is reached the
 * overflow counter increments and the remaining pairs are skipped, which lets
 * the world module degrade low-priority bodies instead of stalling.
 */
#ifndef FNVLOAD_PHYSICS_BROADPHASE_H
#define FNVLOAD_PHYSICS_BROADPHASE_H

#include "pipboy_types.h"
#include "physics_objects.h"

#ifdef __cplusplus
extern "C" {
#endif

#define PHYSICS_BUCKET_SIZE 512.0f
#define PHYSICS_BUCKET_COUNT 256
#define PHYSICS_MAX_PAIRS 128
#define PHYSICS_MAX_LARGE 8

typedef struct PhysicsPair
{
    int a;
    int b;
} PhysicsPair;

typedef struct PhysicsBroadphase
{
    int bucket_head[PHYSICS_BUCKET_COUNT];   /* body index + 1, 0 = empty */
    int next[PHYSICS_MAX_BODIES];
    int large[PHYSICS_MAX_LARGE];
    int large_count;
    PhysicsPair pairs[PHYSICS_MAX_PAIRS];
    int pair_count;
    int overflow;
    int inserted;
} PhysicsBroadphase;

void physics_broadphase_reset(PhysicsBroadphase* bp);
/* Rebuilds the buckets and the pair list from the pool's current AABBs.
 * ``max_pairs`` may lower the budget below PHYSICS_MAX_PAIRS. */
void physics_broadphase_update(PhysicsBroadphase* bp, PhysicsBodyPool* pool,
                               int max_pairs);
int physics_broadphase_pair_count(const PhysicsBroadphase* bp);
int physics_broadphase_overflow(const PhysicsBroadphase* bp);

#ifdef __cplusplus
}
#endif

#endif
