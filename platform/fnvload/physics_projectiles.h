/* Lightweight projectile path: swept sphere, bounded lifetime and range.
 *
 * Projectiles never enter the rigid-body solver.  Each step sweeps the
 * segment travelled during the step against body AABBs and the terrain
 * heightfield, so a fast projectile cannot tunnel through a crate.
 */
#ifndef FNVLOAD_PHYSICS_PROJECTILES_H
#define FNVLOAD_PHYSICS_PROJECTILES_H

#include "pipboy_types.h"
#include "physics.h"

#ifdef __cplusplus
extern "C" {
#endif

#define PHYSICS_MAX_PROJECTILES 32

typedef struct PhysicsProjectile
{
    bool active;
    u32 form_id;
    u32 instigator;
    float position[3];
    float velocity[3];
    float radius;
    float lifetime;
    float max_range;
    float travelled;
    u32 collision_mask;
} PhysicsProjectile;

typedef struct PhysicsProjectilePool
{
    PhysicsProjectile items[PHYSICS_MAX_PROJECTILES];
    int capacity;
    int active;
} PhysicsProjectilePool;

typedef struct PhysicsImpact
{
    u32 form_id;
    u32 other_id;
    float position[3];
    float normal[3];
    float speed;
    u32 instigator;
} PhysicsImpact;

void physics_projectiles_init(PhysicsProjectilePool* pool, int capacity);
void physics_projectiles_clear(PhysicsProjectilePool* pool);
int physics_projectiles_active(const PhysicsProjectilePool* pool);
/* Returns the projectile index or -1 when the pool is full. */
int physics_projectiles_spawn(PhysicsProjectilePool* pool, u32 form_id,
                              const float origin[3], const float dir[3],
                              float speed, float radius, float lifetime,
                              float max_range, u32 instigator);
/* Advances every projectile and writes the impacts of this step.  Returns the
 * impact count. */
int physics_projectiles_step(PhysicsProjectilePool* pool, PhysicsWorld* world,
                             float dt, PhysicsImpact* out, int max);

#ifdef __cplusplus
}
#endif

#endif
