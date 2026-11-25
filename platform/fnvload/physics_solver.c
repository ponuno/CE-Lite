/* Sequential-impulse contact solver. */

#include <math.h>
#include <string.h>

#include "physics_solver.h"
#include "physics_shapes.h"

static float dot3(const float a[3], const float b[3])
{
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
}

static void cross3(const float a[3], const float b[3], float out[3])
{
    out[0] = a[1] * b[2] - a[2] * b[1];
    out[1] = a[2] * b[0] - a[0] * b[2];
    out[2] = a[0] * b[1] - a[1] * b[0];
}

static void sub3(const float a[3], const float b[3], float out[3])
{
    out[0] = a[0] - b[0];
    out[1] = a[1] - b[1];
    out[2] = a[2] - b[2];
}

void physics_solver_config_default(PhysicsSolverConfig* config)
{
    if (!config) return;
    config->iterations = 4;
    config->position_correction = 1.0f;
    config->position_bias = 0.0f;
    /* Small slop: 0.5 left a visible half-unit gap/penetration cycle on a
     * resting bottle (it read as a float).  The centre terrain contact is
     * stable enough for 0.05. */
    config->penetration_slop = 0.05f;
    config->max_linear_velocity = 2500.0f;
    config->max_angular_velocity = 12.0f;
    config->restitution_threshold = 60.0f;
}

void physics_solver_begin(PhysicsSolver* solver, PhysicsBodyPool* pool,
                          const PhysicsSolverConfig* config)
{
    if (!solver) return;
    memset(solver, 0, sizeof *solver);
    solver->pool = pool;
    if (config)
        solver->config = *config;
    else
        physics_solver_config_default(&solver->config);
}

bool physics_solver_add(PhysicsSolver* solver, int a, int b,
                        const float point[3], const float normal[3],
                        float depth, float friction, float restitution)
{
    if (!solver) return false;
    if (solver->count >= PHYSICS_MAX_CONTACTS)
    {
        ++solver->overflow;
        return false;
    }
    PhysicsContactPoint* c = &solver->contacts[solver->count++];
    c->a = a;
    c->b = b;
    c->point[0] = point[0];
    c->point[1] = point[1];
    c->point[2] = point[2];
    c->normal[0] = normal[0];
    c->normal[1] = normal[1];
    c->normal[2] = normal[2];
    c->depth = depth;
    c->friction = friction;
    c->restitution = restitution;
    c->normal_impulse = 0.0f;
    c->tangent_impulse = 0.0f;
    c->effective_mass = 0.0f;
    return true;
}

/* Inverse mass of one side.  A static side (index < 0) has zero inverse
 * mass, which makes the impulse math fall out naturally.  The angular part is
 * handled by angular_term() with the body-local inertia tensor. */
static float side_inv_mass(const PhysicsBodyPool* pool, int index)
{
    if (index < 0) return 0.0f;
    const PhysicsBody* body = &pool->bodies[index];
    const PhysicsBodyRuntime* rt = &pool->runtime[index];
    if (body->type != PHYSICS_DYNAMIC || !body->enabled) return 0.0f;
    return rt->inv_mass;
}

/* r x n, transformed through the body-local principal inverse inertia and
 * back to world space.  This is the angular part of the effective mass. */
static float angular_term(const PhysicsBodyPool* pool, int index,
                          const float r[3], const float n[3])
{
    if (index < 0) return 0.0f;
    const PhysicsBody* body = &pool->bodies[index];
    const PhysicsBodyRuntime* rt = &pool->runtime[index];
    float rn[3], local[3], world[3];
    if (body->type != PHYSICS_DYNAMIC || !body->enabled) return 0.0f;
    cross3(r, n, rn);
    physics_quat_rotate_inv(body->rotation, rn, local);
    local[0] *= rt->inv_inertia_local[0];
    local[1] *= rt->inv_inertia_local[1];
    local[2] *= rt->inv_inertia_local[2];
    physics_quat_rotate(body->rotation, local, world);
    return dot3(rn, world);
}

static void apply_impulse(PhysicsBodyPool* pool, int index,
                          const float impulse[3], const float r[3],
                          float sign)
{
    if (index < 0) return;
    PhysicsBody* body = &pool->bodies[index];
    const PhysicsBodyRuntime* rt = &pool->runtime[index];
    if (body->type != PHYSICS_DYNAMIC || !body->enabled) return;
    body->linear_velocity[0] += sign * impulse[0] * rt->inv_mass;
    body->linear_velocity[1] += sign * impulse[1] * rt->inv_mass;
    body->linear_velocity[2] += sign * impulse[2] * rt->inv_mass;
    float torque[3], local[3], world[3];
    cross3(r, impulse, torque);
    physics_quat_rotate_inv(body->rotation, torque, local);
    local[0] *= rt->inv_inertia_local[0];
    local[1] *= rt->inv_inertia_local[1];
    local[2] *= rt->inv_inertia_local[2];
    physics_quat_rotate(body->rotation, local, world);
    body->angular_velocity[0] += sign * world[0];
    body->angular_velocity[1] += sign * world[1];
    body->angular_velocity[2] += sign * world[2];
}

static void clamp_velocity(PhysicsBody* body, const PhysicsSolverConfig* cfg)
{
    float lin = sqrtf(dot3(body->linear_velocity, body->linear_velocity));
    if (lin > cfg->max_linear_velocity)
    {
        float s = cfg->max_linear_velocity / lin;
        body->linear_velocity[0] *= s;
        body->linear_velocity[1] *= s;
        body->linear_velocity[2] *= s;
    }
    float ang = sqrtf(dot3(body->angular_velocity, body->angular_velocity));
    if (ang > cfg->max_angular_velocity)
    {
        float s = cfg->max_angular_velocity / ang;
        body->angular_velocity[0] *= s;
        body->angular_velocity[1] *= s;
        body->angular_velocity[2] *= s;
    }
}

void physics_solver_solve(PhysicsSolver* solver, float dt)
{
    if (!solver || !solver->pool || solver->count == 0) return;
    PhysicsBodyPool* pool = solver->pool;
    const PhysicsSolverConfig* cfg = &solver->config;

    /* Precompute the effective mass of every contact. */
    for (int i = 0; i < solver->count; ++i)
    {
        PhysicsContactPoint* c = &solver->contacts[i];
        float inv_ma = side_inv_mass(pool, c->a);
        float inv_mb = side_inv_mass(pool, c->b);
        float ra[3] = { 0.0f, 0.0f, 0.0f };
        float rb[3] = { 0.0f, 0.0f, 0.0f };
        if (c->a >= 0)
            sub3(c->point, pool->bodies[c->a].position, ra);
        if (c->b >= 0)
            sub3(c->point, pool->bodies[c->b].position, rb);
        float k = inv_ma + inv_mb +
                  angular_term(pool, c->a, ra, c->normal) +
                  angular_term(pool, c->b, rb, c->normal);
        c->effective_mass = k > 1e-6f ? 1.0f / k : 0.0f;
    }

    for (int iter = 0; iter < cfg->iterations; ++iter)
    {
        for (int i = 0; i < solver->count; ++i)
        {
            PhysicsContactPoint* c = &solver->contacts[i];
            if (c->effective_mass <= 0.0f) continue;
            float inv_ma = side_inv_mass(pool, c->a);
            float inv_mb = side_inv_mass(pool, c->b);
            float ra[3] = { 0.0f, 0.0f, 0.0f };
            float rb[3] = { 0.0f, 0.0f, 0.0f };
            if (c->a >= 0)
                sub3(c->point, pool->bodies[c->a].position, ra);
            if (c->b >= 0)
                sub3(c->point, pool->bodies[c->b].position, rb);

            /* Relative velocity at the contact point. */
            float va[3] = { 0.0f, 0.0f, 0.0f };
            float vb[3] = { 0.0f, 0.0f, 0.0f };
            if (c->a >= 0)
            {
                const PhysicsBody* ba = &pool->bodies[c->a];
                float wxa[3];
                cross3(ba->angular_velocity, ra, wxa);
                va[0] = ba->linear_velocity[0] + wxa[0];
                va[1] = ba->linear_velocity[1] + wxa[1];
                va[2] = ba->linear_velocity[2] + wxa[2];
            }
            if (c->b >= 0)
            {
                const PhysicsBody* bb = &pool->bodies[c->b];
                float wxb[3];
                cross3(bb->angular_velocity, rb, wxb);
                vb[0] = bb->linear_velocity[0] + wxb[0];
                vb[1] = bb->linear_velocity[1] + wxb[1];
                vb[2] = bb->linear_velocity[2] + wxb[2];
            }
            float rel[3];
            sub3(vb, va, rel);
            float vn = dot3(rel, c->normal);

            /* Normal impulse with restitution only above the threshold.  The
             * Baumgarte bias pushes a penetrating body out with velocity so
             * gravity cannot accumulate a permanent sink. */
            float restitution = c->restitution;
            if (vn > -cfg->restitution_threshold) restitution = 0.0f;
            float bias = 0.0f;
            if (c->depth > cfg->penetration_slop && dt > 1e-6f)
                bias = (c->depth - cfg->penetration_slop) *
                       cfg->position_bias / dt;
            float target = -(1.0f + restitution) * vn + bias;
            float jn = target * c->effective_mass;
            float old = c->normal_impulse;
            float accumulated = old + jn;
            if (accumulated < 0.0f) accumulated = 0.0f;
            jn = accumulated - old;
            c->normal_impulse = accumulated;
            if (jn != 0.0f)
            {
                float impulse[3] = { c->normal[0] * jn, c->normal[1] * jn,
                                     c->normal[2] * jn };
                apply_impulse(pool, c->a, impulse, ra, -1.0f);
                apply_impulse(pool, c->b, impulse, rb, 1.0f);
            }

            /* Friction along the tangential relative velocity. */
            if (c->friction > 0.0f && c->normal_impulse > 0.0f)
            {
                float tangent[3];
                float vn_vec[3] = { c->normal[0] * vn, c->normal[1] * vn,
                                    c->normal[2] * vn };
                sub3(rel, vn_vec, tangent);
                float tlen = sqrtf(dot3(tangent, tangent));
                if (tlen > 1e-4f)
                {
                    tangent[0] /= tlen;
                    tangent[1] /= tlen;
                    tangent[2] /= tlen;
                    float kt = inv_ma + inv_mb +
                               angular_term(pool, c->a, ra, tangent) +
                               angular_term(pool, c->b, rb, tangent);
                    if (kt > 1e-6f)
                    {
                        float jt = -tlen / kt;
                        float limit = c->friction * c->normal_impulse;
                        float old_t = c->tangent_impulse;
                        float acc = old_t + jt;
                        if (acc > limit) acc = limit;
                        if (acc < -limit) acc = -limit;
                        jt = acc - old_t;
                        c->tangent_impulse = acc;
                        float impulse[3] = { tangent[0] * jt,
                                             tangent[1] * jt,
                                             tangent[2] * jt };
                        apply_impulse(pool, c->a, impulse, ra, -1.0f);
                        apply_impulse(pool, c->b, impulse, rb, 1.0f);
                    }
                }
            }
        }
    }

    /* Positional correction: remove a fraction of the remaining overlap. */
    for (int i = 0; i < solver->count; ++i)
    {
        PhysicsContactPoint* c = &solver->contacts[i];
        float depth = c->depth - cfg->penetration_slop;
        if (depth <= 0.0f) continue;
        float inv_ma = side_inv_mass(pool, c->a);
        float inv_mb = side_inv_mass(pool, c->b);
        float sum = inv_ma + inv_mb;
        if (sum <= 0.0f) continue;
        float correction = depth * cfg->position_correction / sum;
        if (c->a >= 0)
        {
            PhysicsBody* ba = &pool->bodies[c->a];
            ba->position[0] -= c->normal[0] * correction * inv_ma;
            ba->position[1] -= c->normal[1] * correction * inv_ma;
            ba->position[2] -= c->normal[2] * correction * inv_ma;
        }
        if (c->b >= 0)
        {
            PhysicsBody* bb = &pool->bodies[c->b];
            bb->position[0] += c->normal[0] * correction * inv_mb;
            bb->position[1] += c->normal[1] * correction * inv_mb;
            bb->position[2] += c->normal[2] * correction * inv_mb;
        }
    }

    /* Velocity clamps keep a bad contact from launching a body. */
    for (int i = 0; i < solver->count; ++i)
    {
        if (solver->contacts[i].a >= 0)
            clamp_velocity(&pool->bodies[solver->contacts[i].a], cfg);
        if (solver->contacts[i].b >= 0)
            clamp_velocity(&pool->bodies[solver->contacts[i].b], cfg);
    }
    (void)dt;
}

int physics_solver_contact_count(const PhysicsSolver* solver)
{
    return solver ? solver->count : 0;
}

int physics_solver_overflow(const PhysicsSolver* solver)
{
    return solver ? solver->overflow : 0;
}
