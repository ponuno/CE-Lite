/* Physics counters and debug visualization. */

#include <stdio.h>

#include "physics_debug.h"

u32 physics_debug_color(const PhysicsBody* body, const PhysicsBodyRuntime* rt)
{
    if (!body || !rt) return 0xFFFFFFFFu;
    if (rt->state == PHYSICS_STATE_BROKEN) return 0xFF4040FFu;
    if (rt->state == PHYSICS_STATE_HELD) return 0x40FF40FFu;
    if (body->type == PHYSICS_KINEMATIC) return 0x4080FFFFu;
    if (body->type == PHYSICS_TRIGGER) return 0xFFFF40FFu;
    if (!body->awake) return 0x808080FFu;
    return 0xE0E0E0FFu;
}

void physics_debug_draw(const PhysicsWorld* world, PhysicsDebugDrawFn fn,
                        void* user, bool only_awake)
{
    if (!world || !fn) return;
    for (int i = 0; i < world->pool.capacity; ++i)
    {
        const PhysicsBodyRuntime* rt = &world->pool.runtime[i];
        if (!rt->used) continue;
        const PhysicsBody* body = &world->pool.bodies[i];
        if (!body->enabled) continue;
        if (only_awake && !body->awake) continue;
        float half[3];
        switch (rt->shape.type)
        {
            case PHYSICS_SHAPE_BOX:
            case PHYSICS_SHAPE_CONVEX:
                half[0] = rt->shape.half_extents[0];
                half[1] = rt->shape.half_extents[1];
                half[2] = rt->shape.half_extents[2];
                break;
            case PHYSICS_SHAPE_SPHERE:
                half[0] = half[1] = half[2] = rt->shape.radius;
                break;
            case PHYSICS_SHAPE_CAPSULE:
                half[0] = half[1] = rt->shape.radius;
                half[2] = rt->shape.half_height + rt->shape.radius;
                break;
            default:
                half[0] = half[1] = half[2] = 1.0f;
                break;
        }
        fn(user, body->position, half, body->rotation,
           physics_debug_color(body, rt));
    }
}

void physics_debug_format(const PhysicsMetrics* metrics, char* out, int cap)
{
    if (!out || cap <= 0) return;
    if (!metrics)
    {
        snprintf(out, (size_t)cap, "physics: no metrics");
        return;
    }
    snprintf(out, (size_t)cap,
             "physics: bodies %d awake %d sleep %d pairs %d contacts %d "
             "iter %d overflow %d degraded %d created %d destroyed %d "
             "events %lu dropped %lu",
             metrics->bodies, metrics->awake, metrics->sleeping,
             metrics->pairs, metrics->contacts, metrics->solver_iterations,
             metrics->overflow_frames, metrics->degraded_frames,
             metrics->created, metrics->destroyed,
             (unsigned long)metrics->events,
             (unsigned long)metrics->dropped_events);
}
