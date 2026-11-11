/* Player interaction with dynamic bodies: probe, push, pick up, drop, throw,
 * activate and damage.
 *
 * The interaction layer owns no gameplay rules.  It changes object state,
 * applies impulses and publishes events; the caller decides what a pickup
 * means for the inventory or what a break means for a quest.
 */
#ifndef FNVLOAD_PHYSICS_INTERACTION_H
#define FNVLOAD_PHYSICS_INTERACTION_H

#include "pipboy_types.h"
#include "physics.h"

#ifdef __cplusplus
extern "C" {
#endif

#define PHYSICS_ACTION_PUSH     0x01u
#define PHYSICS_ACTION_PICKUP   0x02u
#define PHYSICS_ACTION_DROP     0x04u
#define PHYSICS_ACTION_THROW    0x08u
#define PHYSICS_ACTION_ACTIVATE 0x10u
#define PHYSICS_ACTION_OPEN     0x20u
#define PHYSICS_ACTION_TRIGGER  0x40u
#define PHYSICS_ACTION_DAMAGE   0x80u

#define PHYSICS_LABEL_MAX 48

typedef struct PhysicsInteraction
{
    u32 form_id;
    u32 action_mask;
    bool can_pickup;
    bool can_push;
    bool can_throw;
    bool can_activate;
    bool locked;
    char label[PHYSICS_LABEL_MAX];
} PhysicsInteraction;

/* Casts the view ray against dynamic bodies and fills the descriptor.
 * Returns the body index or -1. */
int physics_interaction_probe(PhysicsWorld* world, const float eye[3],
                              float yaw, float pitch, float max_dist,
                              PhysicsInteraction* out);
/* Fills the descriptor for one body without a ray test. */
bool physics_interaction_describe(PhysicsWorld* world, int index,
                                  PhysicsInteraction* out);

/* GRABBED -> HELD.  The body leaves the active simulation. */
bool physics_interaction_pickup(PhysicsWorld* world, int index);
/* HELD -> ACTIVE at ``pos`` with a small impulse. */
bool physics_interaction_drop(PhysicsWorld* world, int index,
                              const float pos[3], const float dir[3],
                              float impulse);
/* HELD -> THROWN along ``dir``. */
bool physics_interaction_throw(PhysicsWorld* world, int index,
                               const float pos[3], const float dir[3],
                               float speed);
/* Applies a push impulse; wakes the body. */
bool physics_interaction_push(PhysicsWorld* world, int index,
                              const float dir[3], float impulse);
/* Doors toggle open/closed; breakables take damage. */
bool physics_interaction_activate(PhysicsWorld* world, int index);
/* DAMAGED, or BROKEN when the impulse exceeds the break threshold. */
bool physics_interaction_damage(PhysicsWorld* world, int index, float impulse,
                                u32 instigator_id);
/* Keeps a held body in front of the player. */
void physics_interaction_hold(PhysicsWorld* world, int index,
                              const float eye[3], const float dir[3],
                              float distance);

#ifdef __cplusplus
}
#endif

#endif
