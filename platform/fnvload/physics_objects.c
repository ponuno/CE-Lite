/* Fixed body pool and the explicit object state machine. */

#include <string.h>

#include "physics_objects.h"

/* Allowed transitions.  Indexed [from][to].  The table is deliberately
 * explicit: an illegal transition is a programming error, not a silent
 * state change. */
static const u8 s_transitions[PHYSICS_STATE_COUNT][PHYSICS_STATE_COUNT] = {
    /* from SPAWNED */
    { 0, 1, 0, 0, 0, 0, 0, 0, 1, 1 },
    /* from ACTIVE */
    { 0, 1, 1, 1, 0, 1, 1, 1, 1, 1 },
    /* from SLEEPING */
    { 0, 1, 0, 1, 0, 0, 1, 1, 1, 1 },
    /* from GRABBED */
    { 0, 1, 0, 0, 1, 0, 0, 0, 0, 1 },
    /* from HELD */
    { 0, 1, 0, 0, 0, 1, 0, 0, 0, 1 },
    /* from THROWN */
    { 0, 1, 1, 0, 0, 0, 1, 1, 0, 1 },
    /* from DAMAGED */
    { 0, 1, 0, 0, 0, 0, 0, 1, 1, 1 },
    /* from BROKEN */
    { 0, 0, 0, 0, 0, 0, 0, 0, 1, 1 },
    /* from DISABLED */
    { 0, 1, 0, 0, 0, 0, 0, 0, 0, 1 },
    /* from REMOVED: terminal */
    { 0, 0, 0, 0, 0, 0, 0, 0, 0, 0 },
};

void physics_pool_init(PhysicsBodyPool* pool, int capacity)
{
    if (!pool) return;
    if (capacity < 0) capacity = 0;
    if (capacity > PHYSICS_MAX_BODIES) capacity = PHYSICS_MAX_BODIES;
    memset(pool, 0, sizeof *pool);
    pool->capacity = capacity;
    for (int i = 0; i < PHYSICS_MAX_BODIES; ++i)
    {
        pool->runtime[i].bucket = -1;
        pool->runtime[i].state = PHYSICS_STATE_REMOVED;
    }
}

int physics_pool_alloc(PhysicsBodyPool* pool)
{
    if (!pool) return -1;
    for (int i = 0; i < pool->capacity; ++i)
    {
        if (pool->runtime[i].used) continue;
        PhysicsBody* body = &pool->bodies[i];
        PhysicsBodyRuntime* rt = &pool->runtime[i];
        memset(body, 0, sizeof *body);
        memset(rt, 0, sizeof *rt);
        rt->used = true;
        rt->state = PHYSICS_STATE_SPAWNED;
        rt->bucket = -1;
        rt->priority = PHYSICS_PRIORITY_NEAR;
        body->enabled = true;
        body->awake = false;
        body->mass = 1.0f;
        body->friction = 0.6f;
        body->restitution = 0.1f;
        physics_quat_identity(body->rotation);
        ++pool->count;
        return i;
    }
    return -1;
}

void physics_pool_release(PhysicsBodyPool* pool, int index)
{
    if (!pool || index < 0 || index >= pool->capacity) return;
    PhysicsBodyRuntime* rt = &pool->runtime[index];
    if (!rt->used) return;
    rt->state = PHYSICS_STATE_REMOVED;
    rt->used = false;
    rt->bucket = -1;
    pool->bodies[index].enabled = false;
    pool->bodies[index].awake = false;
    physics_pool_refresh_counts(pool);
}

void physics_pool_refresh_counts(PhysicsBodyPool* pool)
{
    if (!pool) return;
    int live = 0;
    int awake = 0;
    for (int i = 0; i < pool->capacity; ++i)
    {
        if (!pool->runtime[i].used) continue;
        ++live;
        if (pool->bodies[i].awake) ++awake;
    }
    pool->count = live;
    pool->awake_count = awake;
}

bool physics_state_can_transition(PhysicsObjectState from,
                                  PhysicsObjectState to)
{
    if (from < 0 || from >= PHYSICS_STATE_COUNT) return false;
    if (to < 0 || to >= PHYSICS_STATE_COUNT) return false;
    return s_transitions[from][to] != 0;
}

bool physics_body_set_state(PhysicsBodyPool* pool, int index,
                            PhysicsObjectState to)
{
    if (!pool || index < 0 || index >= pool->capacity) return false;
    PhysicsBodyRuntime* rt = &pool->runtime[index];
    if (!rt->used) return false;
    if (rt->state == to) return true;
    if (!physics_state_can_transition(rt->state, to)) return false;
    rt->state = to;
    PhysicsBody* body = &pool->bodies[index];
    switch (to)
    {
        case PHYSICS_STATE_SLEEPING:
            body->awake = false;
            body->linear_velocity[0] = 0.0f;
            body->linear_velocity[1] = 0.0f;
            body->linear_velocity[2] = 0.0f;
            body->angular_velocity[0] = 0.0f;
            body->angular_velocity[1] = 0.0f;
            body->angular_velocity[2] = 0.0f;
            rt->sleep_frames = 0;
            break;
        case PHYSICS_STATE_ACTIVE:
        case PHYSICS_STATE_THROWN:
            body->awake = true;
            rt->sleep_frames = 0;
            break;
        case PHYSICS_STATE_HELD:
        case PHYSICS_STATE_GRABBED:
            body->awake = false;
            body->linear_velocity[0] = 0.0f;
            body->linear_velocity[1] = 0.0f;
            body->linear_velocity[2] = 0.0f;
            body->angular_velocity[0] = 0.0f;
            body->angular_velocity[1] = 0.0f;
            body->angular_velocity[2] = 0.0f;
            break;
        case PHYSICS_STATE_BROKEN:
        case PHYSICS_STATE_DISABLED:
            body->awake = false;
            body->enabled = false;
            break;
        case PHYSICS_STATE_REMOVED:
            body->awake = false;
            body->enabled = false;
            break;
        default:
            break;
    }
    physics_pool_refresh_counts(pool);
    return true;
}

const char* physics_state_name(PhysicsObjectState state)
{
    switch (state)
    {
        case PHYSICS_STATE_SPAWNED: return "spawned";
        case PHYSICS_STATE_ACTIVE: return "active";
        case PHYSICS_STATE_SLEEPING: return "sleeping";
        case PHYSICS_STATE_GRABBED: return "grabbed";
        case PHYSICS_STATE_HELD: return "held";
        case PHYSICS_STATE_THROWN: return "thrown";
        case PHYSICS_STATE_DAMAGED: return "damaged";
        case PHYSICS_STATE_BROKEN: return "broken";
        case PHYSICS_STATE_DISABLED: return "disabled";
        case PHYSICS_STATE_REMOVED: return "removed";
        default: return "unknown";
    }
}

const char* physics_body_type_name(PhysicsBodyType type)
{
    switch (type)
    {
        case PHYSICS_STATIC: return "static";
        case PHYSICS_DYNAMIC: return "dynamic";
        case PHYSICS_KINEMATIC: return "kinematic";
        case PHYSICS_TRIGGER: return "trigger";
        case PHYSICS_PROJECTILE: return "projectile";
        default: return "unknown";
    }
}

void physics_body_sync_shape(PhysicsBody* body, const PhysicsShape* shape)
{
    if (!body || !shape) return;
    body->shape_type = shape->type;
    body->half_extents[0] = shape->half_extents[0];
    body->half_extents[1] = shape->half_extents[1];
    body->half_extents[2] = shape->half_extents[2];
    body->radius = shape->radius;
    body->half_height = shape->half_height;
}
