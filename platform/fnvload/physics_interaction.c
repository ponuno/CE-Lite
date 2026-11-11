/* Player interaction with dynamic bodies. */

#include <math.h>
#include <stdio.h>
#include <string.h>

#include "physics_interaction.h"

#define PHYSICS_BREAK_IMPULSE 900.0f

static void label_for(const PhysicsBody* body, const PhysicsBodyRuntime* rt,
                      char* out, int cap)
{
    const char* name = "PROP";
    if (body->flags & PHYSICS_FLAG_DOOR)
        name = "DOOR";
    else if (body->flags & PHYSICS_FLAG_BREAKABLE)
        name = "BREAKABLE";
    else if (body->flags & PHYSICS_FLAG_PICKUP)
        name = "ITEM";
    else if (body->type == PHYSICS_KINEMATIC)
        name = "FIXTURE";
    snprintf(out, (size_t)cap, "%s", name);
    (void)rt;
}

bool physics_interaction_describe(PhysicsWorld* world, int index,
                                  PhysicsInteraction* out)
{
    if (!world || !out) return false;
    PhysicsBody* body = physics_world_body(world, index);
    PhysicsBodyRuntime* rt = physics_world_runtime(world, index);
    if (!body || !rt) return false;

    memset(out, 0, sizeof *out);
    out->form_id = body->form_id;
    out->locked = (body->flags & PHYSICS_FLAG_LOCKED) != 0;
    out->can_push = (body->flags & PHYSICS_FLAG_PUSH) != 0 &&
                    body->type == PHYSICS_DYNAMIC;
    out->can_pickup = (body->flags & PHYSICS_FLAG_PICKUP) != 0 &&
                      body->type == PHYSICS_DYNAMIC;
    out->can_throw = (body->flags & PHYSICS_FLAG_THROW) != 0 &&
                     body->type == PHYSICS_DYNAMIC;
    out->can_activate = (body->flags & PHYSICS_FLAG_ACTIVATE) != 0 ||
                        (body->flags & PHYSICS_FLAG_DOOR) != 0;
    if (out->can_push) out->action_mask |= PHYSICS_ACTION_PUSH;
    if (out->can_pickup) out->action_mask |= PHYSICS_ACTION_PICKUP;
    if (out->can_throw) out->action_mask |= PHYSICS_ACTION_THROW;
    if (out->can_activate) out->action_mask |= PHYSICS_ACTION_ACTIVATE;
    if (body->flags & PHYSICS_FLAG_DOOR) out->action_mask |= PHYSICS_ACTION_OPEN;
    if (body->flags & PHYSICS_FLAG_TRIGGER) out->action_mask |= PHYSICS_ACTION_TRIGGER;
    if (body->flags & PHYSICS_FLAG_BREAKABLE) out->action_mask |= PHYSICS_ACTION_DAMAGE;
    label_for(body, rt, out->label, PHYSICS_LABEL_MAX);
    return true;
}

int physics_interaction_probe(PhysicsWorld* world, const float eye[3],
                              float yaw, float pitch, float max_dist,
                              PhysicsInteraction* out)
{
    if (!world) return -1;
    float cp = cosf(pitch);
    float dir[3] = { cp * cosf(yaw), cp * sinf(yaw), sinf(pitch) };
    float distance = 0.0f;
    int index = physics_world_raycast(world, eye, dir, max_dist, &distance);
    if (index < 0)
    {
        if (out) memset(out, 0, sizeof *out);
        return -1;
    }
    if (out && !physics_interaction_describe(world, index, out))
        return -1;
    return index;
}

bool physics_interaction_pickup(PhysicsWorld* world, int index)
{
    if (!world) return false;
    PhysicsBody* body = physics_world_body(world, index);
    PhysicsBodyRuntime* rt = physics_world_runtime(world, index);
    if (!body || !rt) return false;
    if (!(body->flags & PHYSICS_FLAG_PICKUP)) return false;
    if (body->type != PHYSICS_DYNAMIC) return false;
    if (world->held >= 0 && world->held != index) return false;
    if (!physics_body_set_state(&world->pool, index, PHYSICS_STATE_GRABBED))
        return false;
    if (!physics_body_set_state(&world->pool, index, PHYSICS_STATE_HELD))
        return false;
    body->flags |= PHYSICS_FLAG_HELD;
    world->held = index;
    physics_events_push(PHYSICS_EVENT_PICKUP, body->form_id, 0, body->position,
                        0.0f, world->frame);
    return true;
}

bool physics_interaction_drop(PhysicsWorld* world, int index,
                              const float pos[3], const float dir[3],
                              float impulse)
{
    if (!world) return false;
    PhysicsBody* body = physics_world_body(world, index);
    PhysicsBodyRuntime* rt = physics_world_runtime(world, index);
    if (!body || !rt) return false;
    if (rt->state != PHYSICS_STATE_HELD) return false;
    if (pos)
    {
        body->position[0] = pos[0];
        body->position[1] = pos[1];
        body->position[2] = pos[2];
    }
    body->flags &= ~PHYSICS_FLAG_HELD;
    if (!physics_body_set_state(&world->pool, index, PHYSICS_STATE_ACTIVE))
        return false;
    if (dir && impulse > 0.0f)
    {
        float push[3] = { dir[0] * impulse, dir[1] * impulse,
                          dir[2] * impulse };
        physics_world_apply_impulse(world, index, push, NULL);
    }
    if (world->held == index) world->held = -1;
    physics_events_push(PHYSICS_EVENT_DROP, body->form_id, 0, body->position,
                        0.0f, world->frame);
    return true;
}

bool physics_interaction_throw(PhysicsWorld* world, int index,
                               const float pos[3], const float dir[3],
                               float speed)
{
    if (!world) return false;
    PhysicsBody* body = physics_world_body(world, index);
    PhysicsBodyRuntime* rt = physics_world_runtime(world, index);
    if (!body || !rt) return false;
    if (rt->state != PHYSICS_STATE_HELD) return false;
    if (pos)
    {
        body->position[0] = pos[0];
        body->position[1] = pos[1];
        body->position[2] = pos[2];
    }
    body->flags &= ~PHYSICS_FLAG_HELD;
    if (!physics_body_set_state(&world->pool, index, PHYSICS_STATE_THROWN))
        return false;
    if (dir)
    {
        body->linear_velocity[0] = dir[0] * speed;
        body->linear_velocity[1] = dir[1] * speed;
        body->linear_velocity[2] = dir[2] * speed;
    }
    if (world->held == index) world->held = -1;
    physics_events_push(PHYSICS_EVENT_THROW, body->form_id, 0, body->position,
                        speed, world->frame);
    return true;
}

bool physics_interaction_push(PhysicsWorld* world, int index,
                              const float dir[3], float impulse)
{
    if (!world || !dir) return false;
    PhysicsBody* body = physics_world_body(world, index);
    if (!body) return false;
    if (!(body->flags & PHYSICS_FLAG_PUSH)) return false;
    if (body->type != PHYSICS_DYNAMIC) return false;
    float push[3] = { dir[0] * impulse, dir[1] * impulse, dir[2] * impulse };
    physics_world_apply_impulse(world, index, push, NULL);
    return true;
}

bool physics_interaction_activate(PhysicsWorld* world, int index)
{
    if (!world) return false;
    PhysicsBody* body = physics_world_body(world, index);
    PhysicsBodyRuntime* rt = physics_world_runtime(world, index);
    if (!body || !rt) return false;
    if (body->flags & PHYSICS_FLAG_LOCKED) return false;
    if (body->flags & PHYSICS_FLAG_DOOR)
    {
        bool open = (body->flags & PHYSICS_FLAG_TRIGGER) != 0;
        if (open)
        {
            body->flags &= ~PHYSICS_FLAG_TRIGGER;
            physics_events_push(PHYSICS_EVENT_DOOR_CLOSE, body->form_id, 0,
                                body->position, 0.0f, world->frame);
        }
        else
        {
            body->flags |= PHYSICS_FLAG_TRIGGER;
            physics_events_push(PHYSICS_EVENT_DOOR_OPEN, body->form_id, 0,
                                body->position, 0.0f, world->frame);
        }
        return true;
    }
    if (body->flags & PHYSICS_FLAG_ACTIVATE)
    {
        physics_events_push(PHYSICS_EVENT_TRIGGER, body->form_id,
                            rt->linked_reference, body->position, 0.0f,
                            world->frame);
        return true;
    }
    return false;
}

bool physics_interaction_damage(PhysicsWorld* world, int index, float impulse,
                                u32 instigator_id)
{
    if (!world) return false;
    PhysicsBody* body = physics_world_body(world, index);
    PhysicsBodyRuntime* rt = physics_world_runtime(world, index);
    if (!body || !rt) return false;
    if (!(body->flags & PHYSICS_FLAG_BREAKABLE)) return false;

    if (impulse >= PHYSICS_BREAK_IMPULSE)
    {
        if (!physics_body_set_state(&world->pool, index, PHYSICS_STATE_BROKEN))
            return false;
        PhysicsBreakEvent br;
        br.form_id = body->form_id;
        br.breakable_id = rt->breakable_id;
        br.position[0] = body->position[0];
        br.position[1] = body->position[1];
        br.position[2] = body->position[2];
        br.impulse = impulse;
        br.instigator_id = instigator_id;
        physics_events_push(PHYSICS_EVENT_BREAK, br.form_id, br.breakable_id,
                            br.position, br.impulse, world->frame);
        return true;
    }
    if (!physics_body_set_state(&world->pool, index, PHYSICS_STATE_DAMAGED))
        return false;
    physics_events_push(PHYSICS_EVENT_IMPACT, body->form_id, instigator_id,
                        body->position, impulse, world->frame);
    return true;
}

void physics_interaction_hold(PhysicsWorld* world, int index,
                              const float eye[3], const float dir[3],
                              float distance)
{
    if (!world || !eye || !dir) return;
    PhysicsBody* body = physics_world_body(world, index);
    PhysicsBodyRuntime* rt = physics_world_runtime(world, index);
    if (!body || !rt) return;
    if (rt->state != PHYSICS_STATE_HELD) return;
    body->position[0] = eye[0] + dir[0] * distance;
    body->position[1] = eye[1] + dir[1] * distance;
    body->position[2] = eye[2] + dir[2] * distance;
    body->linear_velocity[0] = 0.0f;
    body->linear_velocity[1] = 0.0f;
    body->linear_velocity[2] = 0.0f;
    body->angular_velocity[0] = 0.0f;
    body->angular_velocity[1] = 0.0f;
    body->angular_velocity[2] = 0.0f;
    physics_shape_aabb(&rt->shape, body->position, body->rotation,
                       rt->aabb_min, rt->aabb_max);
}
