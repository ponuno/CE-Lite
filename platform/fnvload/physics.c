/* Dynamic-object physics world.
 *
 * Step order (fixed 60 Hz):
 *   1. gravity and queued forces
 *   2. integrate velocities and transforms
 *   3. update broadphase proxies
 *   4. detect contacts and triggers
 *   5. solve contacts (impulses, friction, restitution, position correction)
 *   6. clamp unsafe velocities (inside the solver)
 *   7. sleep inactive bodies
 *   8. publish events
 *
 * The module is platform-neutral: static world collision arrives through
 * PhysicsWorldQuery, so the same code runs on the 3DS and in host tests.
 */

#include <math.h>
#include <string.h>

#include "physics.h"

#define PHYSICS_SKIN 0.5f
#define PHYSICS_WAKE_SPEED 12.0f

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

static float length3(const float v[3])
{
    return sqrtf(dot3(v, v));
}

static void sub3(const float a[3], const float b[3], float out[3])
{
    out[0] = a[0] - b[0];
    out[1] = a[1] - b[1];
    out[2] = a[2] - b[2];
}

static void negate3(float v[3])
{
    v[0] = -v[0];
    v[1] = -v[1];
    v[2] = -v[2];
}

void physics_config_default(PhysicsConfig* config)
{
    if (!config) return;
    config->max_dynamic_bodies = 64;
    config->max_awake_bodies = 32;
    config->max_contact_pairs = 128;
    config->max_solver_iterations = 4;
    config->max_projectiles = 32;
    config->max_substeps = 4;
    config->gravity = 3000.0f;
    config->sleep_linear = 6.0f;
    config->sleep_angular = 0.35f;
    config->sleep_frames = 45;
    config->density = 0.0006f;
    config->kill_z = -100000.0f;
}

const char* physics_budget_name(PhysicsBudget budget)
{
    switch (budget)
    {
        case PHYSICS_BUDGET_SAFE: return "safe";
        case PHYSICS_BUDGET_BALANCED: return "balanced";
        case PHYSICS_BUDGET_PERFORMANCE: return "performance";
        default: return "unknown";
    }
}

void physics_config_for_budget(PhysicsConfig* config, PhysicsBudget budget)
{
    if (!config) return;
    physics_config_default(config);
    switch (budget)
    {
        case PHYSICS_BUDGET_SAFE:
            /* Keep the most simulation alive: this is the reference build. */
            config->max_dynamic_bodies = 64;
            config->max_awake_bodies = 40;
            config->max_contact_pairs = 192;
            config->max_solver_iterations = 5;
            config->max_projectiles = 32;
            config->max_substeps = 4;
            config->sleep_frames = 30;
            break;
        case PHYSICS_BUDGET_PERFORMANCE:
            /* Fewer awake bodies, fewer pairs, two solver iterations and a
             * shorter projectile budget.  Sleeping is faster so a settled
             * pile stops costing time sooner. */
            config->max_dynamic_bodies = 64;
            config->max_awake_bodies = 20;
            config->max_contact_pairs = 80;
            config->max_solver_iterations = 2;
            config->max_projectiles = 12;
            config->max_substeps = 2;
            config->sleep_frames = 60;
            break;
        case PHYSICS_BUDGET_BALANCED:
        default:
            /* physics_config_default() already holds the balanced values. */
            break;
    }
}

void physics_world_init(PhysicsWorld* world, const PhysicsConfig* config,
                        const PhysicsWorldQuery* query)
{
    if (!world) return;
    memset(world, 0, sizeof *world);
    if (config)
        world->config = *config;
    else
        physics_config_default(&world->config);
    if (world->config.max_dynamic_bodies < 1)
        world->config.max_dynamic_bodies = 1;
    if (world->config.max_dynamic_bodies > PHYSICS_MAX_BODIES)
        world->config.max_dynamic_bodies = PHYSICS_MAX_BODIES;
    if (world->config.max_substeps < 1) world->config.max_substeps = 1;
    if (world->config.max_substeps > 8) world->config.max_substeps = 8;
    if (world->config.sleep_frames < 1) world->config.sleep_frames = 1;
    if (query)
        world->query = *query;
    physics_pool_init(&world->pool, world->config.max_dynamic_bodies);
    physics_broadphase_reset(&world->broadphase);
    PhysicsSolverConfig sc;
    physics_solver_config_default(&sc);
    sc.iterations = world->config.max_solver_iterations;
    physics_solver_begin(&world->solver, &world->pool, &sc);
    physics_events_reset();
    world->held = -1;
    world->player_valid = false;
}

void physics_world_shutdown(PhysicsWorld* world)
{
    if (!world) return;
    physics_world_clear(world);
    world->query.user = NULL;
    world->query.terrain_height = NULL;
    world->query.static_shapes = NULL;
}

void physics_world_clear(PhysicsWorld* world)
{
    if (!world) return;
    for (int i = 0; i < world->pool.capacity; ++i)
        if (world->pool.runtime[i].used)
            physics_pool_release(&world->pool, i);
    physics_broadphase_reset(&world->broadphase);
    world->held = -1;
    world->cell_id = 0;
    world->accumulator = 0.0f;
    physics_events_reset();
}

static void update_aabb(PhysicsWorld* world, int index)
{
    PhysicsBody* body = &world->pool.bodies[index];
    PhysicsBodyRuntime* rt = &world->pool.runtime[index];
    physics_shape_aabb(&rt->shape, body->position, body->rotation,
                       rt->aabb_min, rt->aabb_max);
    rt->bound_radius = physics_shape_bound_radius(&rt->shape);
}

int physics_world_add(PhysicsWorld* world, const PhysicsBodyDesc* desc)
{
    if (!world || !desc) return -1;
    const char* reason = NULL;
    if (!physics_shape_validate(&desc->shape, &reason))
        return -1;
    int index = physics_pool_alloc(&world->pool);
    if (index < 0) return -1;

    PhysicsBody* body = &world->pool.bodies[index];
    PhysicsBodyRuntime* rt = &world->pool.runtime[index];

    body->form_id = desc->form_id;
    body->base_form_id = desc->base_form_id;
    body->type = desc->type;
    body->position[0] = desc->position[0];
    body->position[1] = desc->position[1];
    body->position[2] = desc->position[2];
    body->rotation[0] = desc->rotation[0];
    body->rotation[1] = desc->rotation[1];
    body->rotation[2] = desc->rotation[2];
    body->rotation[3] = desc->rotation[3];
    if (body->rotation[0] == 0.0f && body->rotation[1] == 0.0f &&
        body->rotation[2] == 0.0f && body->rotation[3] == 0.0f)
        physics_quat_identity(body->rotation);
    else
        physics_quat_normalize(body->rotation);
    body->mass = desc->mass > 0.0f ? desc->mass : 1.0f;
    body->friction = desc->friction;
    body->restitution = desc->restitution;
    body->flags = desc->flags;
    body->enabled = true;
    body->awake = desc->type == PHYSICS_DYNAMIC;

    rt->shape = desc->shape;
    rt->cell_id = desc->cell_id;
    rt->material = desc->material;
    rt->interaction_flags = desc->interaction_flags;
    rt->breakable_id = desc->breakable_id;
    rt->linked_reference = desc->linked_reference;
    rt->priority = desc->priority;
    rt->sleep_frames = 0;
    rt->contact_frames = 0;
    rt->bucket = -1;

    if (desc->type == PHYSICS_DYNAMIC)
    {
        rt->inv_mass = 1.0f / body->mass;
        float radius = physics_shape_bound_radius(&rt->shape);
        float inertia = body->mass * radius * radius * 0.4f;
        rt->inv_inertia = inertia > 1e-4f ? 1.0f / inertia : 0.0f;
        if (rt->shape.type == PHYSICS_SHAPE_BOX ||
            rt->shape.type == PHYSICS_SHAPE_CONVEX)
        {
            /* Solid box principal inertia: I = m/3 * (a^2 + b^2) for the
             * other two half extents.  The long axis of a bottle therefore
             * has a much smaller inertia than its transverse axes. */
            float hx = rt->shape.half_extents[0];
            float hy = rt->shape.half_extents[1];
            float hz = rt->shape.half_extents[2];
            float ix = body->mass / 3.0f * (hy * hy + hz * hz);
            float iy = body->mass / 3.0f * (hx * hx + hz * hz);
            float iz = body->mass / 3.0f * (hx * hx + hy * hy);
            rt->inv_inertia_local[0] = ix > 1e-4f ? 1.0f / ix : 0.0f;
            rt->inv_inertia_local[1] = iy > 1e-4f ? 1.0f / iy : 0.0f;
            rt->inv_inertia_local[2] = iz > 1e-4f ? 1.0f / iz : 0.0f;
        }
        else
        {
            rt->inv_inertia_local[0] = rt->inv_inertia;
            rt->inv_inertia_local[1] = rt->inv_inertia;
            rt->inv_inertia_local[2] = rt->inv_inertia;
        }
    }
    else
    {
        rt->inv_mass = 0.0f;
        rt->inv_inertia = 0.0f;
    }

    physics_body_sync_shape(body, &rt->shape);
    update_aabb(world, index);
    physics_body_set_state(&world->pool, index, PHYSICS_STATE_ACTIVE);
    ++world->metrics.created;
    physics_pool_refresh_counts(&world->pool);
    return index;
}

void physics_world_remove(PhysicsWorld* world, int index)
{
    if (!world || index < 0 || index >= world->pool.capacity) return;
    if (!world->pool.runtime[index].used) return;
    if (world->held == index) world->held = -1;
    physics_events_push(PHYSICS_EVENT_REMOVED,
                        world->pool.bodies[index].form_id, 0,
                        world->pool.bodies[index].position, 0.0f,
                        world->frame);
    physics_pool_release(&world->pool, index);
    ++world->metrics.destroyed;
}

PhysicsBody* physics_world_body(PhysicsWorld* world, int index)
{
    if (!world || index < 0 || index >= world->pool.capacity) return NULL;
    if (!world->pool.runtime[index].used) return NULL;
    return &world->pool.bodies[index];
}

PhysicsBodyRuntime* physics_world_runtime(PhysicsWorld* world, int index)
{
    if (!world || index < 0 || index >= world->pool.capacity) return NULL;
    if (!world->pool.runtime[index].used) return NULL;
    return &world->pool.runtime[index];
}

int physics_world_body_count(const PhysicsWorld* world)
{
    return world ? world->pool.count : 0;
}

int physics_world_find(const PhysicsWorld* world, u32 form_id)
{
    if (!world) return -1;
    for (int i = 0; i < world->pool.capacity; ++i)
    {
        if (!world->pool.runtime[i].used) continue;
        if (world->pool.bodies[i].form_id == form_id) return i;
    }
    return -1;
}

void physics_world_set_player(PhysicsWorld* world, const float pos[3],
                              float radius, float height,
                              const float vel[3])
{
    if (!world) return;
    world->player_pos[0] = pos[0];
    world->player_pos[1] = pos[1];
    world->player_pos[2] = pos[2];
    world->player_radius = radius;
    world->player_height = height;
    if (vel)
    {
        world->player_vel[0] = vel[0];
        world->player_vel[1] = vel[1];
        world->player_vel[2] = vel[2];
    }
    else
        world->player_vel[0] = world->player_vel[1] = world->player_vel[2] = 0.0f;
    world->player_valid = true;
}

void physics_world_clear_player(PhysicsWorld* world)
{
    if (!world) return;
    world->player_valid = false;
}

void physics_world_wake(PhysicsWorld* world, int index)
{
    if (!world || index < 0 || index >= world->pool.capacity) return;
    PhysicsBodyRuntime* rt = &world->pool.runtime[index];
    if (!rt->used) return;
    if (world->pool.bodies[index].awake) return;
    if (rt->state == PHYSICS_STATE_SLEEPING)
    {
        physics_body_set_state(&world->pool, index, PHYSICS_STATE_ACTIVE);
        physics_events_push(PHYSICS_EVENT_WAKE,
                            world->pool.bodies[index].form_id, 0,
                            world->pool.bodies[index].position, 0.0f,
                            world->frame);
    }
    else if (rt->state == PHYSICS_STATE_ACTIVE ||
             rt->state == PHYSICS_STATE_THROWN)
    {
        /* Defensive: an ACTIVE body whose awake flag was cleared would
         * otherwise accept an impulse and never integrate it. */
        world->pool.bodies[index].awake = true;
        rt->sleep_frames = 0;
    }
}

void physics_world_apply_impulse(PhysicsWorld* world, int index,
                                 const float impulse[3],
                                 const float point[3])
{
    if (!world || index < 0 || index >= world->pool.capacity) return;
    PhysicsBody* body = &world->pool.bodies[index];
    PhysicsBodyRuntime* rt = &world->pool.runtime[index];
    if (!rt->used || body->type != PHYSICS_DYNAMIC) return;
    physics_world_wake(world, index);
    body->linear_velocity[0] += impulse[0] * rt->inv_mass;
    body->linear_velocity[1] += impulse[1] * rt->inv_mass;
    body->linear_velocity[2] += impulse[2] * rt->inv_mass;
    if (point)
    {
        float r[3];
        float torque[3];
        float local[3];
        float world[3];
        sub3(point, body->position, r);
        cross3(r, impulse, torque);
        /* Torque is world-space; the principal inertia is body-local. */
        physics_quat_rotate_inv(body->rotation, torque, local);
        local[0] *= rt->inv_inertia_local[0];
        local[1] *= rt->inv_inertia_local[1];
        local[2] *= rt->inv_inertia_local[2];
        physics_quat_rotate(body->rotation, local, world);
        body->angular_velocity[0] += world[0];
        body->angular_velocity[1] += world[1];
        body->angular_velocity[2] += world[2];
    }
}

/* ---- contact generation ------------------------------------------------- */

/* Lowest sample points of a body, used for terrain and floor contacts. */
static int lowest_points(const PhysicsBody* body, const PhysicsShape* shape,
                         float out[4][3])
{
    switch (shape->type)
    {
        case PHYSICS_SHAPE_BOX:
        case PHYSICS_SHAPE_CONVEX:
        {
            /* All eight corners, then keep the four with the lowest world Z.
             * Sampling only the local -Z face is wrong for an upside-down or
             * tumbling box: its lowest corners are then on the local +Z face,
             * the terrain contact misses them, and the body sinks. */
            float corners[8][3];
            int n = 0;
            for (int sx = -1; sx <= 1; sx += 2)
                for (int sy = -1; sy <= 1; sy += 2)
                    for (int sz = -1; sz <= 1; sz += 2)
                    {
                        float local[3] = { shape->half_extents[0] * sx,
                                           shape->half_extents[1] * sy,
                                           shape->half_extents[2] * sz };
                        float world[3];
                        physics_quat_rotate(body->rotation, local, world);
                        corners[n][0] = body->position[0] + world[0];
                        corners[n][1] = body->position[1] + world[1];
                        corners[n][2] = body->position[2] + world[2];
                        ++n;
                    }
            for (int k = 0; k < 4; ++k)
            {
                int best = k;
                for (int j = k + 1; j < 8; ++j)
                    if (corners[j][2] < corners[best][2]) best = j;
                if (best != k)
                {
                    float tmp[3];
                    memcpy(tmp, corners[k], sizeof tmp);
                    memcpy(corners[k], corners[best], sizeof tmp);
                    memcpy(corners[best], tmp, sizeof tmp);
                }
                out[k][0] = corners[k][0];
                out[k][1] = corners[k][1];
                out[k][2] = corners[k][2];
            }
            return 4;
        }
        case PHYSICS_SHAPE_SPHERE:
            out[0][0] = body->position[0];
            out[0][1] = body->position[1];
            out[0][2] = body->position[2] - shape->radius;
            return 1;
        case PHYSICS_SHAPE_CAPSULE:
        {
            float local[3] = { 0.0f, 0.0f, -shape->half_height };
            float world[3];
            physics_quat_rotate(body->rotation, local, world);
            out[0][0] = body->position[0] + world[0];
            out[0][1] = body->position[1] + world[1];
            out[0][2] = body->position[2] + world[2] - shape->radius;
            return 1;
        }
        default:
            out[0][0] = body->position[0];
            out[0][1] = body->position[1];
            out[0][2] = body->position[2];
            return 1;
    }
}

static void terrain_contacts(PhysicsWorld* world, int index)
{
    if (!world->query.terrain_height) return;
    PhysicsBody* body = &world->pool.bodies[index];
    PhysicsBodyRuntime* rt = &world->pool.runtime[index];
    float samples[4][3];
    int count = lowest_points(body, &rt->shape, samples);
    float best_depth = 0.0f;
    float max_ground = -1e30f;
    for (int i = 0; i < count; ++i)
    {
        float ground;
        if (!world->query.terrain_height(world->query.user, samples[i][0],
                                         samples[i][1], &ground))
            continue;
        float depth = ground - samples[i][2];
        if (depth > best_depth) best_depth = depth;
        if (ground > max_ground) max_ground = ground;
    }
    if (best_depth <= 0.0f) return;
    /* Contact under the body's centre, not under the deepest corner.  A box
     * that is tilted by a few degrees otherwise gets a single corner contact,
     * which applies torque, rocks, and never sleeps; the centre contact is
     * the stable approximation this one-contact solver can afford. */
    float point[3] = { body->position[0], body->position[1], max_ground };
    float normal[3] = { 0.0f, 0.0f, 1.0f };
    physics_solver_add(&world->solver, -1, index, point, normal, best_depth,
                       body->friction, body->restitution);
}

/* Rotation quaternion from three orthonormal axes. */
static void quat_from_axes(const float ax[3], const float ay[3],
                           const float az[3], float q[4])
{
    float m00 = ax[0], m01 = ay[0], m02 = az[0];
    float m10 = ax[1], m11 = ay[1], m12 = az[1];
    float m20 = ax[2], m21 = ay[2], m22 = az[2];
    float trace = m00 + m11 + m22;
    if (trace > 0.0f)
    {
        float s = sqrtf(trace + 1.0f) * 2.0f;
        q[3] = 0.25f * s;
        q[0] = (m21 - m12) / s;
        q[1] = (m02 - m20) / s;
        q[2] = (m10 - m01) / s;
    }
    else if (m00 > m11 && m00 > m22)
    {
        float s = sqrtf(1.0f + m00 - m11 - m22) * 2.0f;
        q[3] = (m21 - m12) / s;
        q[0] = 0.25f * s;
        q[1] = (m01 + m10) / s;
        q[2] = (m02 + m20) / s;
    }
    else if (m11 > m22)
    {
        float s = sqrtf(1.0f + m11 - m00 - m22) * 2.0f;
        q[3] = (m02 - m20) / s;
        q[0] = (m01 + m10) / s;
        q[1] = 0.25f * s;
        q[2] = (m12 + m21) / s;
    }
    else
    {
        float s = sqrtf(1.0f + m22 - m00 - m11) * 2.0f;
        q[3] = (m10 - m01) / s;
        q[0] = (m02 + m20) / s;
        q[1] = (m12 + m21) / s;
        q[2] = 0.25f * s;
    }
    physics_quat_normalize(q);
}

static void static_shape_frame(const PhysicsStaticShape* st, float centre[3],
                               float ax[3], float ay[3], float az[3],
                               float q[4])
{
    const float* m = st->transform;
    centre[0] = m[3];
    centre[1] = m[7];
    centre[2] = m[11];
    ax[0] = m[0]; ax[1] = m[1]; ax[2] = m[2];
    ay[0] = m[4]; ay[1] = m[5]; ay[2] = m[6];
    az[0] = m[8]; az[1] = m[9]; az[2] = m[10];
    float len = length3(ax);
    if (len > 1e-6f) { ax[0] /= len; ax[1] /= len; ax[2] /= len; }
    len = length3(ay);
    if (len > 1e-6f) { ay[0] /= len; ay[1] /= len; ay[2] /= len; }
    len = length3(az);
    if (len > 1e-6f) { az[0] /= len; az[1] /= len; az[2] /= len; }
    quat_from_axes(ax, ay, az, q);
}

/* Collapses several corner contacts into one averaged contact so a box
 * resting on a floor mesh does not receive four separate position
 * corrections. */
static int merge_contacts(const PhysicsContact* in, int count,
                          PhysicsContact* out)
{
    if (count <= 0) return 0;
    if (count == 1)
    {
        out[0] = in[0];
        return 1;
    }
    float px = 0.0f, py = 0.0f, pz = 0.0f;
    float nx = 0.0f, ny = 0.0f, nz = 0.0f;
    float depth = 0.0f;
    for (int i = 0; i < count; ++i)
    {
        px += in[i].point[0];
        py += in[i].point[1];
        pz += in[i].point[2];
        nx += in[i].normal[0];
        ny += in[i].normal[1];
        nz += in[i].normal[2];
        if (in[i].depth > depth) depth = in[i].depth;
    }
    float inv = 1.0f / (float)count;
    out[0].point[0] = px * inv;
    out[0].point[1] = py * inv;
    out[0].point[2] = pz * inv;
    float len = sqrtf(nx * nx + ny * ny + nz * nz);
    if (len > 1e-5f)
    {
        out[0].normal[0] = nx / len;
        out[0].normal[1] = ny / len;
        out[0].normal[2] = nz / len;
    }
    else
    {
        out[0].normal[0] = 0.0f;
        out[0].normal[1] = 0.0f;
        out[0].normal[2] = 1.0f;
    }
    out[0].depth = depth;
    return 1;
}

/* Contacts between one dynamic body and one static shape.  The returned
 * normals point from the static shape towards the body. */
static int body_vs_static(const PhysicsBody* body, const PhysicsShape* shape,
                          const PhysicsStaticShape* st, PhysicsContact* out,
                          int max)
{
    float centre[3], ax[3], ay[3], az[3], q[4];
    static_shape_frame(st, centre, ax, ay, az, q);
    int count = 0;

    if (st->type == 1)   /* box */
    {
        float half[3] = { st->dims[0], st->dims[1], st->dims[2] };
        switch (shape->type)
        {
            case PHYSICS_SHAPE_BOX:
            case PHYSICS_SHAPE_CONVEX:
                count = physics_contact_box_box(
                    body->position, shape->half_extents, body->rotation,
                    centre, half, q, out, max);
                break;
            case PHYSICS_SHAPE_SPHERE:
                count = physics_contact_sphere_box(
                    body->position, shape->radius, centre, half, q, out, max);
                break;
            case PHYSICS_SHAPE_CAPSULE:
            {
                float local[3] = { 0.0f, 0.0f, shape->half_height };
                float world[3];
                physics_quat_rotate(body->rotation, local, world);
                float a[3] = { body->position[0] - world[0],
                               body->position[1] - world[1],
                               body->position[2] - world[2] };
                float b[3] = { body->position[0] + world[0],
                               body->position[1] + world[1],
                               body->position[2] + world[2] };
                count = physics_contact_capsule_box(a, b, shape->radius,
                                                    centre, half, q, out, max);
                break;
            }
            default:
                break;
        }
        for (int i = 0; i < count; ++i)
            negate3(out[i].normal);
        return count;
    }

    if (st->type == 2)   /* sphere */
    {
        float radius = st->dims[0];
        switch (shape->type)
        {
            case PHYSICS_SHAPE_BOX:
            case PHYSICS_SHAPE_CONVEX:
                count = physics_contact_sphere_box(
                    centre, radius, body->position, shape->half_extents,
                    body->rotation, out, max);
                break;
            case PHYSICS_SHAPE_SPHERE:
                count = physics_contact_sphere_sphere(
                    centre, radius, body->position, shape->radius, out, max);
                break;
            case PHYSICS_SHAPE_CAPSULE:
            {
                float local[3] = { 0.0f, 0.0f, shape->half_height };
                float world[3];
                physics_quat_rotate(body->rotation, local, world);
                float a[3] = { body->position[0] - world[0],
                               body->position[1] - world[1],
                               body->position[2] - world[2] };
                float b[3] = { body->position[0] + world[0],
                               body->position[1] + world[1],
                               body->position[2] + world[2] };
                count = physics_contact_capsule_sphere(
                    a, b, shape->radius, centre, radius, out, max);
                for (int i = 0; i < count; ++i)
                    negate3(out[i].normal);
                break;
            }
            default:
                break;
        }
        return count;
    }

    if (st->type == 3 || st->type == 4)   /* capsule / convex: box fallback */
    {
        float half[3];
        if (st->type == 3)
        {
            half[0] = st->dims[0];
            half[1] = st->dims[0];
            half[2] = st->dims[1] * 0.5f + st->dims[0];
        }
        else
        {
            half[0] = (st->bounds[3] - st->bounds[0]) * 0.5f;
            half[1] = (st->bounds[4] - st->bounds[1]) * 0.5f;
            half[2] = (st->bounds[5] - st->bounds[2]) * 0.5f;
            centre[0] = (st->bounds[0] + st->bounds[3]) * 0.5f;
            centre[1] = (st->bounds[1] + st->bounds[4]) * 0.5f;
            centre[2] = (st->bounds[2] + st->bounds[5]) * 0.5f;
            physics_quat_identity(q);
        }
        if (half[0] < 1e-3f || half[1] < 1e-3f || half[2] < 1e-3f)
            return 0;
        switch (shape->type)
        {
            case PHYSICS_SHAPE_BOX:
            case PHYSICS_SHAPE_CONVEX:
                count = physics_contact_box_box(
                    body->position, shape->half_extents, body->rotation,
                    centre, half, q, out, max);
                break;
            case PHYSICS_SHAPE_SPHERE:
                count = physics_contact_sphere_box(
                    body->position, shape->radius, centre, half, q, out, max);
                break;
            case PHYSICS_SHAPE_CAPSULE:
            {
                float local[3] = { 0.0f, 0.0f, shape->half_height };
                float world[3];
                physics_quat_rotate(body->rotation, local, world);
                float a[3] = { body->position[0] - world[0],
                               body->position[1] - world[1],
                               body->position[2] - world[2] };
                float b[3] = { body->position[0] + world[0],
                               body->position[1] + world[1],
                               body->position[2] + world[2] };
                count = physics_contact_capsule_box(a, b, shape->radius,
                                                    centre, half, q, out, max);
                break;
            }
            default:
                break;
        }
        for (int i = 0; i < count; ++i)
            negate3(out[i].normal);
        return count;
    }

    if (st->type == 5 && st->vertices && st->indices)   /* triangle mesh */
    {
        switch (shape->type)
        {
            case PHYSICS_SHAPE_SPHERE:
                count = physics_contact_sphere_mesh(
                    body->position, shape->radius, st->vertices,
                    st->vertex_count, st->indices, st->index_count, out, max);
                break;
            case PHYSICS_SHAPE_BOX:
            case PHYSICS_SHAPE_CONVEX:
            {
                float samples[4][3];
                PhysicsContact raw[16];
                int n = lowest_points(body, shape, samples);
                int raw_count = 0;
                for (int i = 0; i < n; ++i)
                    raw_count += physics_contact_point_mesh(
                        samples[i], PHYSICS_SKIN, st->vertices,
                        st->vertex_count, st->indices, st->index_count,
                        raw + raw_count, 16 - raw_count);
                count = merge_contacts(raw, raw_count, out);
                break;
            }
            case PHYSICS_SHAPE_CAPSULE:
            {
                float local[3] = { 0.0f, 0.0f, shape->half_height };
                float world[3];
                physics_quat_rotate(body->rotation, local, world);
                float a[3] = { body->position[0] - world[0],
                               body->position[1] - world[1],
                               body->position[2] - world[2] };
                float b[3] = { body->position[0] + world[0],
                               body->position[1] + world[1],
                               body->position[2] + world[2] };
                count = physics_contact_sphere_mesh(
                    a, shape->radius, st->vertices, st->vertex_count,
                    st->indices, st->index_count, out, max);
                if (count < max)
                    count += physics_contact_sphere_mesh(
                        b, shape->radius, st->vertices, st->vertex_count,
                        st->indices, st->index_count, out + count,
                        max - count);
                break;
            }
            default:
                break;
        }
        return count;
    }
    return 0;
}

static void static_contacts(PhysicsWorld* world, int index)
{
    if (!world->query.static_shapes) return;
    PhysicsBody* body = &world->pool.bodies[index];
    PhysicsBodyRuntime* rt = &world->pool.runtime[index];
    PhysicsStaticShape shapes[PHYSICS_MAX_STATIC_SHAPES];
    float radius = rt->bound_radius + 4.0f;
    int n = world->query.static_shapes(world->query.user, body->position[0],
                                       body->position[1], body->position[2],
                                       radius, shapes, PHYSICS_MAX_STATIC_SHAPES);
    if (n <= 0) return;
    if (n > PHYSICS_MAX_STATIC_SHAPES) n = PHYSICS_MAX_STATIC_SHAPES;
    for (int i = 0; i < n; ++i)
    {
        PhysicsContact contacts[4];
        int count = body_vs_static(body, &rt->shape, &shapes[i], contacts, 4);
        for (int c = 0; c < count; ++c)
        {
            physics_solver_add(&world->solver, -1, index, contacts[c].point,
                               contacts[c].normal, contacts[c].depth,
                               body->friction, body->restitution);
        }
    }
}

static void player_contacts(PhysicsWorld* world, int index)
{
    if (!world->player_valid) return;
    PhysicsBody* body = &world->pool.bodies[index];
    PhysicsBodyRuntime* rt = &world->pool.runtime[index];
    if (body->flags & PHYSICS_FLAG_NO_PLAYER_COLLIDE) return;
    if (body->type != PHYSICS_DYNAMIC) return;

    float radius = world->player_radius;
    float height = world->player_height;
    float a[3] = { world->player_pos[0], world->player_pos[1],
                   world->player_pos[2] + radius };
    float b[3] = { world->player_pos[0], world->player_pos[1],
                   world->player_pos[2] + height - radius };
    if (b[2] < a[2]) b[2] = a[2];

    PhysicsContact contacts[2];
    int count = 0;
    switch (rt->shape.type)
    {
        case PHYSICS_SHAPE_SPHERE:
            count = physics_contact_capsule_sphere(a, b, radius,
                                                   body->position,
                                                   rt->shape.radius,
                                                   contacts, 2);
            break;
        case PHYSICS_SHAPE_BOX:
        case PHYSICS_SHAPE_CONVEX:
            count = physics_contact_capsule_box(a, b, radius, body->position,
                                                rt->shape.half_extents,
                                                body->rotation, contacts, 2);
            break;
        case PHYSICS_SHAPE_CAPSULE:
        {
            float local[3] = { 0.0f, 0.0f, rt->shape.half_height };
            float world_axis[3];
            physics_quat_rotate(body->rotation, local, world_axis);
            float ba[3] = { body->position[0] - world_axis[0],
                            body->position[1] - world_axis[1],
                            body->position[2] - world_axis[2] };
            float bb[3] = { body->position[0] + world_axis[0],
                            body->position[1] + world_axis[1],
                            body->position[2] + world_axis[2] };
            count = physics_contact_capsule_sphere(a, b, radius, ba,
                                                   rt->shape.radius,
                                                   contacts, 1);
            if (count < 2)
                count += physics_contact_capsule_sphere(a, b, radius, bb,
                                                        rt->shape.radius,
                                                        contacts + count,
                                                        2 - count);
            break;
        }
        default:
            break;
    }
    if (count <= 0) return;

    /* The player is kinematic: give the contact the player's velocity so a
     * walking player pushes the body instead of only separating it. */
    physics_world_wake(world, index);
    for (int i = 0; i < count; ++i)
    {
        physics_solver_add(&world->solver, -1, index, contacts[i].point,
                           contacts[i].normal, contacts[i].depth,
                           body->friction, 0.0f);
    }
    /* Direct push: the solver treats the player as static, so add the
     * relative velocity as an impulse along the contact normal. */
    float speed = length3(world->player_vel);
    if (speed > 1.0f)
    {
        float push[3] = { world->player_vel[0] * body->mass * 0.35f,
                          world->player_vel[1] * body->mass * 0.35f,
                          0.0f };
        physics_world_apply_impulse(world, index, push, NULL);
    }
}

static void pair_contacts(PhysicsWorld* world, int a, int b)
{
    PhysicsBody* ba = &world->pool.bodies[a];
    PhysicsBodyRuntime* ra = &world->pool.runtime[a];
    PhysicsBody* bb = &world->pool.bodies[b];
    PhysicsBodyRuntime* rb = &world->pool.runtime[b];

    bool a_dynamic = ba->type == PHYSICS_DYNAMIC;
    bool b_dynamic = bb->type == PHYSICS_DYNAMIC;
    if (!a_dynamic && !b_dynamic) return;

    /* Wake a sleeping body when a moving one reaches it. */
    float speed_a = length3(ba->linear_velocity);
    float speed_b = length3(bb->linear_velocity);
    if (!ba->awake && b_dynamic && speed_b > PHYSICS_WAKE_SPEED)
        physics_world_wake(world, a);
    if (!bb->awake && a_dynamic && speed_a > PHYSICS_WAKE_SPEED)
        physics_world_wake(world, b);
    if (!ba->awake && !bb->awake) return;

    PhysicsContact contacts[2];
    int count = 0;
    PhysicsShapeType ta = ra->shape.type;
    PhysicsShapeType tb = rb->shape.type;

    if (ta == PHYSICS_SHAPE_SPHERE && tb == PHYSICS_SHAPE_SPHERE)
        count = physics_contact_sphere_sphere(ba->position, ra->shape.radius,
                                              bb->position, rb->shape.radius,
                                              contacts, 2);
    else if (ta == PHYSICS_SHAPE_SPHERE)
        count = physics_contact_sphere_box(ba->position, ra->shape.radius,
                                           bb->position, rb->shape.half_extents,
                                           bb->rotation, contacts, 2);
    else if (tb == PHYSICS_SHAPE_SPHERE)
    {
        count = physics_contact_sphere_box(bb->position, rb->shape.radius,
                                           ba->position, ra->shape.half_extents,
                                           ba->rotation, contacts, 2);
        for (int i = 0; i < count; ++i)
            negate3(contacts[i].normal);
    }
    else
        count = physics_contact_box_box(ba->position, ra->shape.half_extents,
                                        ba->rotation, bb->position,
                                        rb->shape.half_extents, bb->rotation,
                                        contacts, 2);

    float friction = sqrtf(ba->friction * bb->friction);
    float restitution = ba->restitution > bb->restitution
                            ? ba->restitution : bb->restitution;
    for (int i = 0; i < count; ++i)
    {
        physics_solver_add(&world->solver, a, b, contacts[i].point,
                           contacts[i].normal, contacts[i].depth, friction,
                           restitution);
        if (contacts[i].depth > 1.0f)
            physics_events_push(PHYSICS_EVENT_IMPACT, ba->form_id, bb->form_id,
                                contacts[i].point, contacts[i].depth,
                                world->frame);
    }
}

/* ---- step --------------------------------------------------------------- */

static void integrate(PhysicsWorld* world, float dt)
{
    float gravity = world->config.gravity;
    for (int i = 0; i < world->pool.capacity; ++i)
    {
        PhysicsBodyRuntime* rt = &world->pool.runtime[i];
        if (!rt->used) continue;
        PhysicsBody* body = &world->pool.bodies[i];
        if (body->type != PHYSICS_DYNAMIC) continue;
        if (!body->enabled || !body->awake) continue;
        if (rt->state == PHYSICS_STATE_HELD ||
            rt->state == PHYSICS_STATE_GRABBED)
            continue;

        body->linear_velocity[2] -= gravity * dt;
        /* The centre terrain contact has no lever arm, so friction cannot
         * damp a spin.  A small angular damping stops the "slowly rotating
         * bottle" and lets the sleep pass retire it. */
        for (int k = 0; k < 3; ++k)
        {
            body->linear_velocity[k] *= 0.999f;
            body->angular_velocity[k] *= 0.97f;
        }
        body->position[0] += body->linear_velocity[0] * dt;
        body->position[1] += body->linear_velocity[1] * dt;
        body->position[2] += body->linear_velocity[2] * dt;
        physics_quat_integrate(body->rotation, body->angular_velocity, dt);
        update_aabb(world, i);
    }
}

static void sleep_pass(PhysicsWorld* world)
{
    const PhysicsConfig* cfg = &world->config;
    for (int i = 0; i < world->pool.capacity; ++i)
    {
        PhysicsBodyRuntime* rt = &world->pool.runtime[i];
        if (!rt->used) continue;
        PhysicsBody* body = &world->pool.bodies[i];
        if (body->type != PHYSICS_DYNAMIC) continue;
        if (!body->enabled || !body->awake) continue;
        if (rt->state == PHYSICS_STATE_HELD ||
            rt->state == PHYSICS_STATE_GRABBED)
            continue;
        /* Never sleep while the body is still below the heightfield.  The
         * contact solver corrects the position, but a body that reached the
         * low-velocity threshold in the same step could otherwise retire
         * half-buried and never generate another terrain contact. */
        if (world->query.terrain_height)
        {
            float ground;
            if (world->query.terrain_height(world->query.user,
                                            body->position[0],
                                            body->position[1], &ground) &&
                rt->aabb_min[2] < ground - 1.0f)
            {
                rt->sleep_frames = 0;
                continue;
            }
        }
        float lin = length3(body->linear_velocity);
        float ang = length3(body->angular_velocity);
        if (lin < cfg->sleep_linear && ang < cfg->sleep_angular)
        {
            ++rt->sleep_frames;
            if (rt->sleep_frames >= cfg->sleep_frames)
            {
                physics_body_set_state(&world->pool, i,
                                       PHYSICS_STATE_SLEEPING);
                physics_events_push(PHYSICS_EVENT_SLEEP, body->form_id, 0,
                                    body->position, 0.0f, world->frame);
            }
        }
        else
            rt->sleep_frames = 0;
    }
}

static void kill_pass(PhysicsWorld* world)
{
    for (int i = 0; i < world->pool.capacity; ++i)
    {
        PhysicsBodyRuntime* rt = &world->pool.runtime[i];
        if (!rt->used) continue;
        PhysicsBody* body = &world->pool.bodies[i];
        if (body->type != PHYSICS_DYNAMIC) continue;
        if (body->position[2] > world->config.kill_z) continue;
        physics_body_set_state(&world->pool, i, PHYSICS_STATE_DISABLED);
        physics_events_push(PHYSICS_EVENT_REMOVED, body->form_id, 0,
                            body->position, 0.0f, world->frame);
    }
}

void physics_world_fixed_step(PhysicsWorld* world, float dt)
{
    if (!world || dt <= 0.0f) return;
    ++world->frame;

    integrate(world, dt);

    u32 broadphase_start = world->clock_us ? world->clock_us(world->clock_user)
                                           : 0u;
    physics_broadphase_update(&world->broadphase, &world->pool,
                              world->config.max_contact_pairs);
    if (world->clock_us)
        world->metrics.broadphase_us =
            world->clock_us(world->clock_user) - broadphase_start;
    physics_solver_begin(&world->solver, &world->pool, NULL);
    world->solver.config.iterations = world->config.max_solver_iterations;

    int awake = 0;
    for (int i = 0; i < world->pool.capacity; ++i)
    {
        PhysicsBodyRuntime* rt = &world->pool.runtime[i];
        if (!rt->used) continue;
        PhysicsBody* body = &world->pool.bodies[i];
        if (body->type != PHYSICS_DYNAMIC) continue;
        if (!body->enabled) continue;
        if (body->awake)
        {
            if (awake >= world->config.max_awake_bodies)
            {
                /* Budget exceeded: keep the body asleep this step. */
                ++world->metrics.degraded_frames;
                continue;
            }
            ++awake;
            terrain_contacts(world, i);
            static_contacts(world, i);
        }
        player_contacts(world, i);
    }

    for (int p = 0; p < world->broadphase.pair_count; ++p)
        pair_contacts(world, world->broadphase.pairs[p].a,
                      world->broadphase.pairs[p].b);

    physics_solver_solve(&world->solver, dt);
    sleep_pass(world);
    kill_pass(world);

    /* Positions changed during the solve; refresh the published AABBs. */
    for (int i = 0; i < world->pool.capacity; ++i)
        if (world->pool.runtime[i].used)
            update_aabb(world, i);

    if (world->broadphase.overflow > 0)
        ++world->metrics.overflow_frames;
    physics_pool_refresh_counts(&world->pool);
}

void physics_world_step(PhysicsWorld* world, float real_dt)
{
    if (!world) return;
    if (real_dt < 0.0f) real_dt = 0.0f;
    if (real_dt > 0.25f) real_dt = 0.25f;
    world->accumulator += real_dt;
    int steps = 0;
    while (world->accumulator >= PHYSICS_FIXED_DT &&
           steps < world->config.max_substeps)
    {
        physics_world_fixed_step(world, PHYSICS_FIXED_DT);
        world->accumulator -= PHYSICS_FIXED_DT;
        ++steps;
    }
    if (steps >= world->config.max_substeps &&
        world->accumulator >= PHYSICS_FIXED_DT)
        world->accumulator = 0.0f;   /* drop the backlog, no spiral */
}

/* ---- queries ------------------------------------------------------------ */

static bool ray_aabb(const float origin[3], const float dir[3],
                     const float bounds_min[3], const float bounds_max[3],
                     float max_dist, float* out_t)
{
    float tmin = 0.0f;
    float tmax = max_dist;
    for (int i = 0; i < 3; ++i)
    {
        if (fabsf(dir[i]) < 1e-6f)
        {
            if (origin[i] < bounds_min[i] || origin[i] > bounds_max[i])
                return false;
        }
        else
        {
            float t1 = (bounds_min[i] - origin[i]) / dir[i];
            float t2 = (bounds_max[i] - origin[i]) / dir[i];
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

int physics_world_raycast(const PhysicsWorld* world, const float origin[3],
                          const float dir[3], float max_dist,
                          float* out_distance)
{
    if (!world) return -1;
    int best = -1;
    float best_t = max_dist;
    for (int i = 0; i < world->pool.capacity; ++i)
    {
        const PhysicsBodyRuntime* rt = &world->pool.runtime[i];
        if (!rt->used) continue;
        const PhysicsBody* body = &world->pool.bodies[i];
        if (!body->enabled) continue;
        if (rt->state == PHYSICS_STATE_HELD ||
            rt->state == PHYSICS_STATE_REMOVED)
            continue;
        float t;
        if (ray_aabb(origin, dir, rt->aabb_min, rt->aabb_max, best_t, &t) &&
            t < best_t)
        {
            best_t = t;
            best = i;
        }
    }
    if (out_distance) *out_distance = best_t;
    return best;
}

int physics_world_nearest(const PhysicsWorld* world, const float point[3],
                          float radius, float* out_distance)
{
    if (!world) return -1;
    int best = -1;
    float best_d2 = radius * radius;
    for (int i = 0; i < world->pool.capacity; ++i)
    {
        const PhysicsBodyRuntime* rt = &world->pool.runtime[i];
        if (!rt->used) continue;
        const PhysicsBody* body = &world->pool.bodies[i];
        if (!body->enabled) continue;
        float d[3];
        sub3(body->position, point, d);
        float d2 = dot3(d, d);
        if (d2 < best_d2)
        {
            best_d2 = d2;
            best = i;
        }
    }
    if (out_distance) *out_distance = sqrtf(best_d2);
    return best;
}

const PhysicsMetrics* physics_world_metrics(const PhysicsWorld* world)
{
    return world ? &world->metrics : NULL;
}

void physics_world_set_clock(PhysicsWorld* world, u32 (*clock_us)(void* user),
                             void* user)
{
    if (!world) return;
    world->clock_us = clock_us;
    world->clock_user = user;
}

void physics_world_record_timing(PhysicsWorld* world, u32 step_us)
{
    if (!world) return;
    world->metrics.step_us = step_us;
}

void physics_world_record_projectiles(PhysicsWorld* world, int count)
{
    if (!world) return;
    world->metrics.projectiles = count < 0 ? 0 : count;
}

void physics_world_refresh_metrics(PhysicsWorld* world)
{
    if (!world) return;
    PhysicsMetrics* m = &world->metrics;
    m->bodies = world->pool.count;
    m->awake = 0;
    m->sleeping = 0;
    for (int i = 0; i < world->pool.capacity; ++i)
    {
        const PhysicsBodyRuntime* rt = &world->pool.runtime[i];
        if (!rt->used) continue;
        if (rt->state == PHYSICS_STATE_SLEEPING) ++m->sleeping;
        else if (world->pool.bodies[i].awake) ++m->awake;
    }
    m->pairs = world->broadphase.pair_count;
    m->contacts = world->solver.count;
    m->solver_iterations = world->solver.config.iterations;
    m->events = (u32)physics_events_count();
    m->dropped_events = physics_events_dropped();
    /* Peaks show how close a scene runs to its budget; the instantaneous
     * values above are what the current frame actually used. */
    if (m->awake > m->peak_awake) m->peak_awake = m->awake;
    if (m->pairs > m->peak_pairs) m->peak_pairs = m->pairs;
}
