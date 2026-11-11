/* Swept-sphere projectiles. */

#include <math.h>
#include <string.h>

#include "physics_projectiles.h"

void physics_projectiles_init(PhysicsProjectilePool* pool, int capacity)
{
    if (!pool) return;
    memset(pool, 0, sizeof *pool);
    if (capacity < 0) capacity = 0;
    if (capacity > PHYSICS_MAX_PROJECTILES)
        capacity = PHYSICS_MAX_PROJECTILES;
    pool->capacity = capacity;
}

void physics_projectiles_clear(PhysicsProjectilePool* pool)
{
    if (!pool) return;
    memset(pool->items, 0, sizeof pool->items);
    pool->active = 0;
}

int physics_projectiles_active(const PhysicsProjectilePool* pool)
{
    return pool ? pool->active : 0;
}

int physics_projectiles_spawn(PhysicsProjectilePool* pool, u32 form_id,
                              const float origin[3], const float dir[3],
                              float speed, float radius, float lifetime,
                              float max_range, u32 instigator)
{
    if (!pool || !origin || !dir) return -1;
    for (int i = 0; i < pool->capacity; ++i)
    {
        PhysicsProjectile* p = &pool->items[i];
        if (p->active) continue;
        memset(p, 0, sizeof *p);
        p->active = true;
        p->form_id = form_id;
        p->instigator = instigator;
        p->position[0] = origin[0];
        p->position[1] = origin[1];
        p->position[2] = origin[2];
        p->velocity[0] = dir[0] * speed;
        p->velocity[1] = dir[1] * speed;
        p->velocity[2] = dir[2] * speed;
        p->radius = radius > 0.0f ? radius : 1.0f;
        p->lifetime = lifetime > 0.0f ? lifetime : 2.0f;
        p->max_range = max_range > 0.0f ? max_range : 8192.0f;
        p->travelled = 0.0f;
        ++pool->active;
        return i;
    }
    return -1;
}

/* Ray vs AABB expanded by ``radius`` (Minkowski sum). */
static bool sweep_aabb(const float origin[3], const float delta[3],
                       const float bmin[3], const float bmax[3], float radius,
                       float* out_t)
{
    float tmin = 0.0f;
    float tmax = 1.0f;
    for (int i = 0; i < 3; ++i)
    {
        float lo = bmin[i] - radius;
        float hi = bmax[i] + radius;
        if (fabsf(delta[i]) < 1e-6f)
        {
            if (origin[i] < lo || origin[i] > hi) return false;
        }
        else
        {
            float t1 = (lo - origin[i]) / delta[i];
            float t2 = (hi - origin[i]) / delta[i];
            if (t1 > t2)
            {
                float tmp = t1;
                t1 = t2;
                t2 = tmp;
            }
            if (t1 > tmin) tmin = t1;
            if (t2 < tmax) tmax = t2;
            if (tmin > tmax) return false;
        }
    }
    *out_t = tmin;
    return true;
}

int physics_projectiles_step(PhysicsProjectilePool* pool, PhysicsWorld* world,
                             float dt, PhysicsImpact* out, int max)
{
    if (!pool || !world || dt <= 0.0f) return 0;
    int impacts = 0;
    for (int i = 0; i < pool->capacity; ++i)
    {
        PhysicsProjectile* p = &pool->items[i];
        if (!p->active) continue;

        float delta[3] = { p->velocity[0] * dt, p->velocity[1] * dt,
                           p->velocity[2] * dt };
        float step_len = sqrtf(delta[0] * delta[0] + delta[1] * delta[1] +
                               delta[2] * delta[2]);

        int hit_body = -1;
        float hit_t = 1.0f;
        for (int b = 0; b < world->pool.capacity; ++b)
        {
            const PhysicsBodyRuntime* rt = &world->pool.runtime[b];
            if (!rt->used) continue;
            const PhysicsBody* body = &world->pool.bodies[b];
            if (!body->enabled) continue;
            if (body->type == PHYSICS_TRIGGER) continue;
            if (rt->state == PHYSICS_STATE_HELD) continue;
            if (body->form_id == p->instigator) continue;
            float t;
            if (sweep_aabb(p->position, delta, rt->aabb_min, rt->aabb_max,
                           p->radius, &t) && t < hit_t)
            {
                hit_t = t;
                hit_body = b;
            }
        }

        /* Terrain: sample the swept segment. */
        float terrain_t = 2.0f;
        if (world->query.terrain_height)
        {
            const int samples = 4;
            for (int s = 1; s <= samples; ++s)
            {
                float t = (float)s / (float)samples;
                float x = p->position[0] + delta[0] * t;
                float y = p->position[1] + delta[1] * t;
                float z = p->position[2] + delta[2] * t;
                float ground;
                if (!world->query.terrain_height(world->query.user, x, y,
                                                 &ground))
                    continue;
                if (z - p->radius <= ground)
                {
                    terrain_t = t;
                    break;
                }
            }
        }

        if (hit_body >= 0 && hit_t <= terrain_t)
        {
            PhysicsBody* body = &world->pool.bodies[hit_body];
            if (out && impacts < max)
            {
                PhysicsImpact* im = &out[impacts++];
                im->form_id = p->form_id;
                im->other_id = body->form_id;
                im->position[0] = p->position[0] + delta[0] * hit_t;
                im->position[1] = p->position[1] + delta[1] * hit_t;
                im->position[2] = p->position[2] + delta[2] * hit_t;
                float speed = sqrtf(p->velocity[0] * p->velocity[0] +
                                    p->velocity[1] * p->velocity[1] +
                                    p->velocity[2] * p->velocity[2]);
                im->speed = speed;
                im->normal[0] = -p->velocity[0] / (speed > 1e-4f ? speed : 1.0f);
                im->normal[1] = -p->velocity[1] / (speed > 1e-4f ? speed : 1.0f);
                im->normal[2] = -p->velocity[2] / (speed > 1e-4f ? speed : 1.0f);
                im->instigator = p->instigator;
            }
            physics_events_push(PHYSICS_EVENT_IMPACT, p->form_id,
                                body->form_id, p->position, hit_t,
                                world->frame);
            p->active = false;
            --pool->active;
            continue;
        }
        if (terrain_t <= 1.0f)
        {
            if (out && impacts < max)
            {
                PhysicsImpact* im = &out[impacts++];
                im->form_id = p->form_id;
                im->other_id = 0;
                im->position[0] = p->position[0] + delta[0] * terrain_t;
                im->position[1] = p->position[1] + delta[1] * terrain_t;
                im->position[2] = p->position[2] + delta[2] * terrain_t;
                float speed = sqrtf(p->velocity[0] * p->velocity[0] +
                                    p->velocity[1] * p->velocity[1] +
                                    p->velocity[2] * p->velocity[2]);
                im->speed = speed;
                im->normal[0] = 0.0f;
                im->normal[1] = 0.0f;
                im->normal[2] = 1.0f;
                im->instigator = p->instigator;
            }
            physics_events_push(PHYSICS_EVENT_IMPACT, p->form_id, 0,
                                p->position, terrain_t, world->frame);
            p->active = false;
            --pool->active;
            continue;
        }

        p->position[0] += delta[0];
        p->position[1] += delta[1];
        p->position[2] += delta[2];
        p->travelled += step_len;
        p->lifetime -= dt;
        if (p->lifetime <= 0.0f || p->travelled >= p->max_range)
        {
            p->active = false;
            --pool->active;
        }
    }
    return impacts;
}
