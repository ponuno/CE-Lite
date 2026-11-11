/* Versioned persistent state for dynamic objects. */

#include <string.h>

#include "physics_save.h"

static void put_u32(u8* p, u32 v)
{
    p[0] = (u8)(v & 0xFF);
    p[1] = (u8)((v >> 8) & 0xFF);
    p[2] = (u8)((v >> 16) & 0xFF);
    p[3] = (u8)((v >> 24) & 0xFF);
}

static u32 get_u32(const u8* p)
{
    return (u32)p[0] | ((u32)p[1] << 8) | ((u32)p[2] << 16) |
           ((u32)p[3] << 24);
}

static void put_f32(u8* p, float v)
{
    u32 bits;
    memcpy(&bits, &v, 4);
    put_u32(p, bits);
}

static float get_f32(const u8* p)
{
    u32 bits = get_u32(p);
    float v;
    memcpy(&v, &bits, 4);
    return v;
}

int physics_save_size(const PhysicsWorld* world)
{
    if (!world) return -1;
    int count = 0;
    for (int i = 0; i < world->pool.capacity; ++i)
    {
        const PhysicsBodyRuntime* rt = &world->pool.runtime[i];
        if (!rt->used) continue;
        if (rt->state == PHYSICS_STATE_REMOVED) continue;
        ++count;
    }
    return PHYSICS_SAVE_HEADER + count * PHYSICS_SAVE_RECORD;
}

int physics_save_write(const PhysicsWorld* world, u8* buffer, int capacity)
{
    if (!world || !buffer) return -1;
    int needed = physics_save_size(world);
    if (needed < 0 || capacity < needed) return -1;

    int count = (needed - PHYSICS_SAVE_HEADER) / PHYSICS_SAVE_RECORD;
    memcpy(buffer, PHYSICS_SAVE_MAGIC, 4);
    put_u32(buffer + 4, PHYSICS_SAVE_VERSION);
    put_u32(buffer + 8, (u32)count);

    u8* p = buffer + PHYSICS_SAVE_HEADER;
    for (int i = 0; i < world->pool.capacity; ++i)
    {
        const PhysicsBodyRuntime* rt = &world->pool.runtime[i];
        if (!rt->used) continue;
        if (rt->state == PHYSICS_STATE_REMOVED) continue;
        const PhysicsBody* body = &world->pool.bodies[i];
        put_u32(p + 0, body->form_id);
        put_u32(p + 4, rt->cell_id);
        put_u32(p + 8, body->flags);
        put_f32(p + 12, body->position[0]);
        put_f32(p + 16, body->position[1]);
        put_f32(p + 20, body->position[2]);
        put_f32(p + 24, body->rotation[0]);
        put_f32(p + 28, body->rotation[1]);
        put_f32(p + 32, body->rotation[2]);
        put_f32(p + 36, body->rotation[3]);
        put_u32(p + 40, (u32)rt->state);
        p += PHYSICS_SAVE_RECORD;
    }
    return needed;
}

int physics_save_read(PhysicsWorld* world, const u8* buffer, int size)
{
    if (!world || !buffer) return -1;
    if (size < PHYSICS_SAVE_HEADER) return -1;
    if (memcmp(buffer, PHYSICS_SAVE_MAGIC, 4) != 0) return -1;
    u32 version = get_u32(buffer + 4);
    if (version != PHYSICS_SAVE_VERSION) return -1;
    u32 count = get_u32(buffer + 8);
    if (count > (u32)PHYSICS_MAX_BODIES) return -1;
    if (size != PHYSICS_SAVE_HEADER + (int)count * PHYSICS_SAVE_RECORD)
        return -1;

    /* Validate every record before touching the world so a truncated or
     * corrupt section cannot leave it half applied. */
    const u8* p = buffer + PHYSICS_SAVE_HEADER;
    for (u32 i = 0; i < count; ++i, p += PHYSICS_SAVE_RECORD)
    {
        u32 state = get_u32(p + 40);
        if (state >= (u32)PHYSICS_STATE_COUNT) return -1;
        for (int k = 0; k < 3; ++k)
        {
            float v = get_f32(p + 12 + k * 4);
            if (!(v == v)) return -1;          /* NaN */
        }
        for (int k = 0; k < 4; ++k)
        {
            float v = get_f32(p + 24 + k * 4);
            if (!(v == v)) return -1;
        }
    }

    int applied = 0;
    p = buffer + PHYSICS_SAVE_HEADER;
    for (u32 i = 0; i < count; ++i, p += PHYSICS_SAVE_RECORD)
    {
        u32 form_id = get_u32(p + 0);
        int index = physics_world_find(world, form_id);
        if (index < 0) continue;
        PhysicsBody* body = &world->pool.bodies[index];
        PhysicsBodyRuntime* rt = &world->pool.runtime[index];
        body->position[0] = get_f32(p + 12);
        body->position[1] = get_f32(p + 16);
        body->position[2] = get_f32(p + 20);
        body->rotation[0] = get_f32(p + 24);
        body->rotation[1] = get_f32(p + 28);
        body->rotation[2] = get_f32(p + 32);
        body->rotation[3] = get_f32(p + 36);
        physics_quat_normalize(body->rotation);
        body->flags = get_u32(p + 8);
        rt->cell_id = get_u32(p + 4);

        PhysicsObjectState state = (PhysicsObjectState)get_u32(p + 40);
        /* A held or grabbed object is restored as a free body: the player is
         * not holding anything after a load. */
        if (state == PHYSICS_STATE_HELD || state == PHYSICS_STATE_GRABBED)
            state = PHYSICS_STATE_ACTIVE;
        if (state == PHYSICS_STATE_SLEEPING)
        {
            physics_body_set_state(&world->pool, index, PHYSICS_STATE_ACTIVE);
            physics_body_set_state(&world->pool, index,
                                   PHYSICS_STATE_SLEEPING);
        }
        else if (state == PHYSICS_STATE_BROKEN ||
                 state == PHYSICS_STATE_DISABLED)
        {
            physics_body_set_state(&world->pool, index, PHYSICS_STATE_ACTIVE);
            physics_body_set_state(&world->pool, index, state);
        }
        else
        {
            physics_body_set_state(&world->pool, index, PHYSICS_STATE_ACTIVE);
        }
        body->linear_velocity[0] = 0.0f;
        body->linear_velocity[1] = 0.0f;
        body->linear_velocity[2] = 0.0f;
        body->angular_velocity[0] = 0.0f;
        body->angular_velocity[1] = 0.0f;
        body->angular_velocity[2] = 0.0f;
        physics_shape_aabb(&rt->shape, body->position, body->rotation,
                           rt->aabb_min, rt->aabb_max);
        ++applied;
    }
    physics_pool_refresh_counts(&world->pool);
    return applied;
}
