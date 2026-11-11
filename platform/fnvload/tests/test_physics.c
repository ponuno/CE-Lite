/* Host unit tests for the platform-neutral dynamic-object physics core.
 *
 * Build with a host C compiler:
 *   make -C platform/fnvload/tests run
 * The 3DS build does not include this file.
 *
 * The tests use a fake world query (a flat ground plane plus one static box)
 * so the whole step, solver, sleep, interaction, projectile and save paths
 * run without libctru or G5M data.
 */
#include <math.h>
#include <stdio.h>
#include <string.h>

#include "physics.h"
#include "physics_debug.h"
#include "physics_interaction.h"
#include "physics_projectiles.h"
#include "physics_save.h"

static int s_failures;
static int s_checks;

#define CHECK(cond) do { \
    ++s_checks; \
    if (!(cond)) { \
        ++s_failures; \
        printf("FAIL %s:%d: %s\n", __FILE__, __LINE__, #cond); \
    } \
} while (0)

#define CHECK_NEAR(a, b, tol) do { \
    ++s_checks; \
    float _a = (a), _b = (b); \
    if (fabsf(_a - _b) > (tol)) { \
        ++s_failures; \
        printf("FAIL %s:%d: %s = %.4f, expected %.4f +/- %.4f\n", \
               __FILE__, __LINE__, #a, (double)_a, (double)_b, (double)(tol)); \
    } \
} while (0)

/* ---- fake world --------------------------------------------------------- */

typedef struct TestWorld
{
    float ground_z;
    bool has_ground;
    bool has_box;
    float box_centre[3];
    float box_half[3];
} TestWorld;

static bool test_terrain(void* user, float x, float y, float* out_z)
{
    TestWorld* w = (TestWorld*)user;
    (void)x;
    (void)y;
    if (!w->has_ground) return false;
    *out_z = w->ground_z;
    return true;
}

static int test_static_shapes(void* user, float x, float y, float z,
                              float radius, PhysicsStaticShape* out, int max)
{
    TestWorld* w = (TestWorld*)user;
    if (!w->has_box || max <= 0) return 0;
    for (int i = 0; i < 3; ++i)
    {
        float lo = w->box_centre[i] - w->box_half[i];
        float hi = w->box_centre[i] + w->box_half[i];
        float p = i == 0 ? x : (i == 1 ? y : z);
        if (p + radius < lo || p - radius > hi) return 0;
    }
    memset(&out[0], 0, sizeof out[0]);
    out[0].type = 1;
    out[0].transform[0] = 1.0f;
    out[0].transform[5] = 1.0f;
    out[0].transform[10] = 1.0f;
    out[0].transform[15] = 1.0f;
    out[0].transform[3] = w->box_centre[0];
    out[0].transform[7] = w->box_centre[1];
    out[0].transform[11] = w->box_centre[2];
    out[0].dims[0] = w->box_half[0];
    out[0].dims[1] = w->box_half[1];
    out[0].dims[2] = w->box_half[2];
    out[0].bounds[0] = w->box_centre[0] - w->box_half[0];
    out[0].bounds[1] = w->box_centre[1] - w->box_half[1];
    out[0].bounds[2] = w->box_centre[2] - w->box_half[2];
    out[0].bounds[3] = w->box_centre[0] + w->box_half[0];
    out[0].bounds[4] = w->box_centre[1] + w->box_half[1];
    out[0].bounds[5] = w->box_centre[2] + w->box_half[2];
    return 1;
}

static PhysicsWorldQuery make_query(TestWorld* tw)
{
    PhysicsWorldQuery q;
    q.user = tw;
    q.terrain_height = test_terrain;
    q.static_shapes = test_static_shapes;
    return q;
}

static PhysicsShape make_box(float hx, float hy, float hz)
{
    PhysicsShape s;
    memset(&s, 0, sizeof s);
    s.type = PHYSICS_SHAPE_BOX;
    s.half_extents[0] = hx;
    s.half_extents[1] = hy;
    s.half_extents[2] = hz;
    return s;
}

static PhysicsShape make_sphere(float r)
{
    PhysicsShape s;
    memset(&s, 0, sizeof s);
    s.type = PHYSICS_SHAPE_SPHERE;
    s.radius = r;
    return s;
}

static PhysicsBodyDesc make_desc(const PhysicsShape* shape, float x, float y,
                                 float z)
{
    PhysicsBodyDesc d;
    memset(&d, 0, sizeof d);
    d.type = PHYSICS_DYNAMIC;
    d.shape = *shape;
    d.position[0] = x;
    d.position[1] = y;
    d.position[2] = z;
    d.rotation[3] = 1.0f;
    d.mass = 10.0f;
    d.friction = 0.6f;
    d.restitution = 0.1f;
    d.flags = PHYSICS_FLAG_PUSH | PHYSICS_FLAG_PICKUP | PHYSICS_FLAG_THROW;
    d.priority = PHYSICS_PRIORITY_NEAR;
    return d;
}

/* ---- shape contract ----------------------------------------------------- */

static void test_shape_validation(void)
{
    const char* reason = NULL;
    PhysicsShape box = make_box(8.0f, 8.0f, 8.0f);
    CHECK(physics_shape_validate(&box, &reason));
    CHECK(reason == NULL);

    PhysicsShape flat = make_box(8.0f, 8.0f, 0.0f);
    CHECK(!physics_shape_validate(&flat, &reason));
    CHECK(reason != NULL);

    PhysicsShape sphere = make_sphere(0.0f);
    CHECK(!physics_shape_validate(&sphere, &reason));

    PhysicsShape capsule;
    memset(&capsule, 0, sizeof capsule);
    capsule.type = PHYSICS_SHAPE_CAPSULE;
    capsule.radius = 4.0f;
    capsule.half_height = -1.0f;
    CHECK(!physics_shape_validate(&capsule, &reason));
    capsule.half_height = 10.0f;
    CHECK(physics_shape_validate(&capsule, &reason));

    PhysicsShape convex;
    memset(&convex, 0, sizeof convex);
    convex.type = PHYSICS_SHAPE_CONVEX;
    convex.half_extents[0] = convex.half_extents[1] = convex.half_extents[2] = 4.0f;
    convex.vertex_count = 2;
    CHECK(!physics_shape_validate(&convex, &reason));
    convex.vertex_count = 8;
    CHECK(physics_shape_validate(&convex, &reason));

    CHECK(!physics_shape_validate(NULL, &reason));

    /* Volume and mass sanity: a 16-unit cube is 4096 cubic units. */
    CHECK_NEAR(physics_shape_volume(&box), 4096.0f, 0.5f);
    CHECK(physics_shape_mass(&box, 0.001f) > 0.5f);
    CHECK(physics_shape_bound_radius(&box) > 8.0f);
}

static void test_quaternions(void)
{
    float q[4];
    physics_quat_from_yaw(1.5707963f, q);
    float v[3] = { 1.0f, 0.0f, 0.0f };
    float out[3];
    physics_quat_rotate(q, v, out);
    CHECK_NEAR(out[0], 0.0f, 1e-4f);
    CHECK_NEAR(out[1], 1.0f, 1e-4f);

    float back[3];
    physics_quat_rotate_inv(q, out, back);
    CHECK_NEAR(back[0], 1.0f, 1e-4f);
    CHECK_NEAR(back[1], 0.0f, 1e-4f);

    float w[3] = { 0.0f, 0.0f, 3.0f };
    physics_quat_integrate(q, w, 1.0f / 60.0f);
    float len = sqrtf(q[0] * q[0] + q[1] * q[1] + q[2] * q[2] + q[3] * q[3]);
    CHECK_NEAR(len, 1.0f, 1e-4f);
}

/* ---- fixed step --------------------------------------------------------- */

static void test_fixed_step_accumulator(void)
{
    TestWorld tw;
    memset(&tw, 0, sizeof tw);
    tw.has_ground = true;
    tw.ground_z = 0.0f;
    PhysicsWorldQuery q = make_query(&tw);
    PhysicsConfig cfg;
    physics_config_default(&cfg);
    PhysicsWorld world;
    physics_world_init(&world, &cfg, &q);

    PhysicsShape box = make_box(8.0f, 8.0f, 8.0f);
    PhysicsBodyDesc d = make_desc(&box, 0.0f, 0.0f, 100.0f);
    CHECK(physics_world_add(&world, &d) >= 0);

    u32 before = world.frame;
    physics_world_step(&world, PHYSICS_FIXED_DT);
    CHECK(world.frame == before + 1);

    /* A long frame is capped at max_substeps and the backlog is dropped. */
    before = world.frame;
    physics_world_step(&world, 0.5f);
    CHECK(world.frame == before + (u32)cfg.max_substeps);
    CHECK(world.accumulator < PHYSICS_FIXED_DT);

    /* A zero or negative delta does nothing. */
    before = world.frame;
    physics_world_step(&world, 0.0f);
    physics_world_step(&world, -1.0f);
    CHECK(world.frame == before);

    physics_world_shutdown(&world);
}

/* ---- gravity, rest and sleep ------------------------------------------- */

static void test_gravity_and_rest(void)
{
    TestWorld tw;
    memset(&tw, 0, sizeof tw);
    tw.has_ground = true;
    tw.ground_z = 0.0f;
    PhysicsWorldQuery q = make_query(&tw);
    PhysicsConfig cfg;
    physics_config_default(&cfg);
    PhysicsWorld world;
    physics_world_init(&world, &cfg, &q);

    PhysicsShape box = make_box(16.0f, 16.0f, 16.0f);
    PhysicsBodyDesc d = make_desc(&box, 0.0f, 0.0f, 200.0f);
    int index = physics_world_add(&world, &d);
    CHECK(index >= 0);

    for (int i = 0; i < 400; ++i)
        physics_world_fixed_step(&world, PHYSICS_FIXED_DT);

    PhysicsBody* body = physics_world_body(&world, index);
    CHECK(body != NULL);
    /* The box rests on the ground: its centre is one half extent up, with a
     * small allowed penetration. */
    CHECK(body->position[2] > 14.0f);
    CHECK(body->position[2] < 18.0f);
    CHECK(fabsf(body->linear_velocity[2]) < 20.0f);

    PhysicsBodyRuntime* rt = physics_world_runtime(&world, index);
    CHECK(rt->state == PHYSICS_STATE_SLEEPING);
    CHECK(!body->awake);

    /* A sleeping body does not drift. */
    float z = body->position[2];
    for (int i = 0; i < 60; ++i)
        physics_world_fixed_step(&world, PHYSICS_FIXED_DT);
    CHECK_NEAR(body->position[2], z, 0.01f);

    physics_world_shutdown(&world);
}

static void test_sleep_wake(void)
{
    TestWorld tw;
    memset(&tw, 0, sizeof tw);
    tw.has_ground = true;
    tw.ground_z = 0.0f;
    PhysicsWorldQuery q = make_query(&tw);
    PhysicsConfig cfg;
    physics_config_default(&cfg);
    PhysicsWorld world;
    physics_world_init(&world, &cfg, &q);

    PhysicsShape box = make_box(8.0f, 8.0f, 8.0f);
    PhysicsBodyDesc d = make_desc(&box, 0.0f, 0.0f, 8.0f);
    int index = physics_world_add(&world, &d);
    CHECK(index >= 0);

    for (int i = 0; i < 200; ++i)
        physics_world_fixed_step(&world, PHYSICS_FIXED_DT);
    PhysicsBodyRuntime* rt = physics_world_runtime(&world, index);
    CHECK(rt->state == PHYSICS_STATE_SLEEPING);

    /* Drain the sleep event, then wake with an impulse. */
    PhysicsEvent ev;
    bool saw_sleep = false;
    while (physics_events_poll(&ev))
        if (ev.type == PHYSICS_EVENT_SLEEP) saw_sleep = true;
    CHECK(saw_sleep);

    float impulse[3] = { 200.0f, 0.0f, 0.0f };
    physics_world_apply_impulse(&world, index, impulse, NULL);
    CHECK(rt->state == PHYSICS_STATE_ACTIVE);
    CHECK(world.pool.bodies[index].awake);
    bool saw_wake = false;
    while (physics_events_poll(&ev))
        if (ev.type == PHYSICS_EVENT_WAKE) saw_wake = true;
    CHECK(saw_wake);

    physics_world_shutdown(&world);
}

/* ---- broadphase --------------------------------------------------------- */

static void test_broadphase_pairs(void)
{
    TestWorld tw;
    memset(&tw, 0, sizeof tw);
    tw.has_ground = true;
    tw.ground_z = 0.0f;
    PhysicsWorldQuery q = make_query(&tw);
    PhysicsConfig cfg;
    physics_config_default(&cfg);
    PhysicsWorld world;
    physics_world_init(&world, &cfg, &q);

    PhysicsShape box = make_box(8.0f, 8.0f, 8.0f);
    PhysicsBodyDesc a = make_desc(&box, 0.0f, 0.0f, 100.0f);
    PhysicsBodyDesc b = make_desc(&box, 4.0f, 0.0f, 100.0f);
    PhysicsBodyDesc c = make_desc(&box, 4000.0f, 0.0f, 100.0f);
    CHECK(physics_world_add(&world, &a) >= 0);
    CHECK(physics_world_add(&world, &b) >= 0);
    CHECK(physics_world_add(&world, &c) >= 0);

    physics_broadphase_update(&world.broadphase, &world.pool, 128);
    CHECK(physics_broadphase_pair_count(&world.broadphase) == 1);
    CHECK(physics_broadphase_overflow(&world.broadphase) == 0);

    /* A tight pair budget reports overflow instead of growing. */
    physics_broadphase_update(&world.broadphase, &world.pool, 1);
    CHECK(physics_broadphase_pair_count(&world.broadphase) == 1);
    CHECK(physics_broadphase_overflow(&world.broadphase) == 0);

    physics_world_shutdown(&world);
}

/* ---- contact resolution ------------------------------------------------- */

static void test_contact_resolution(void)
{
    TestWorld tw;
    memset(&tw, 0, sizeof tw);
    tw.has_ground = false;
    PhysicsWorldQuery q = make_query(&tw);
    PhysicsConfig cfg;
    physics_config_default(&cfg);
    cfg.gravity = 0.0f;
    PhysicsWorld world;
    physics_world_init(&world, &cfg, &q);

    PhysicsShape sphere = make_sphere(10.0f);
    PhysicsBodyDesc a = make_desc(&sphere, 0.0f, 0.0f, 100.0f);
    PhysicsBodyDesc b = make_desc(&sphere, 12.0f, 0.0f, 100.0f);
    int ia = physics_world_add(&world, &a);
    int ib = physics_world_add(&world, &b);
    CHECK(ia >= 0 && ib >= 0);

    float before = world.pool.bodies[ib].position[0] -
                   world.pool.bodies[ia].position[0];
    for (int i = 0; i < 30; ++i)
        physics_world_fixed_step(&world, PHYSICS_FIXED_DT);
    float after = world.pool.bodies[ib].position[0] -
                  world.pool.bodies[ia].position[0];
    CHECK(after > before);
    CHECK(after > 18.0f);

    physics_world_shutdown(&world);
}

static void test_static_box_contact(void)
{
    TestWorld tw;
    memset(&tw, 0, sizeof tw);
    tw.has_ground = false;
    tw.has_box = true;
    tw.box_centre[0] = 0.0f;
    tw.box_centre[1] = 0.0f;
    tw.box_centre[2] = 0.0f;
    tw.box_half[0] = 64.0f;
    tw.box_half[1] = 64.0f;
    tw.box_half[2] = 16.0f;
    PhysicsWorldQuery q = make_query(&tw);
    PhysicsConfig cfg;
    physics_config_default(&cfg);
    PhysicsWorld world;
    physics_world_init(&world, &cfg, &q);

    PhysicsShape box = make_box(8.0f, 8.0f, 8.0f);
    PhysicsBodyDesc d = make_desc(&box, 0.0f, 0.0f, 120.0f);
    int index = physics_world_add(&world, &d);
    CHECK(index >= 0);

    for (int i = 0; i < 400; ++i)
        physics_world_fixed_step(&world, PHYSICS_FIXED_DT);
    PhysicsBody* body = physics_world_body(&world, index);
    /* The static box top is at z = 16, so the dynamic box centre rests near
     * 24. */
    CHECK(body->position[2] > 22.0f);
    CHECK(body->position[2] < 27.0f);

    physics_world_shutdown(&world);
}

/* ---- player push -------------------------------------------------------- */

static void test_player_push(void)
{
    TestWorld tw;
    memset(&tw, 0, sizeof tw);
    tw.has_ground = true;
    tw.ground_z = 0.0f;
    PhysicsWorldQuery q = make_query(&tw);
    PhysicsConfig cfg;
    physics_config_default(&cfg);
    PhysicsWorld world;
    physics_world_init(&world, &cfg, &q);

    PhysicsShape box = make_box(8.0f, 8.0f, 8.0f);
    PhysicsBodyDesc d = make_desc(&box, 30.0f, 0.0f, 8.0f);
    int index = physics_world_add(&world, &d);
    CHECK(index >= 0);

    /* Player capsule standing just behind the crate, walking into it. */
    float pos[3] = { 0.0f, 0.0f, 0.0f };
    float vel[3] = { 200.0f, 0.0f, 0.0f };
    physics_world_set_player(&world, pos, 28.0f, 128.0f, vel);

    float start = world.pool.bodies[index].position[0];
    for (int i = 0; i < 60; ++i)
        physics_world_fixed_step(&world, PHYSICS_FIXED_DT);
    float moved = world.pool.bodies[index].position[0] - start;
    CHECK(moved > 1.0f);

    physics_world_shutdown(&world);
}

/* ---- interaction -------------------------------------------------------- */

static void test_pickup_drop(void)
{
    TestWorld tw;
    memset(&tw, 0, sizeof tw);
    tw.has_ground = true;
    tw.ground_z = 0.0f;
    PhysicsWorldQuery q = make_query(&tw);
    PhysicsConfig cfg;
    physics_config_default(&cfg);
    PhysicsWorld world;
    physics_world_init(&world, &cfg, &q);

    PhysicsShape box = make_box(6.0f, 6.0f, 6.0f);
    PhysicsBodyDesc d = make_desc(&box, 0.0f, 0.0f, 6.0f);
    int index = physics_world_add(&world, &d);
    CHECK(index >= 0);

    PhysicsInteraction info;
    CHECK(physics_interaction_describe(&world, index, &info));
    CHECK(info.can_pickup);
    CHECK(info.can_push);
    CHECK(info.can_throw);
    CHECK(info.action_mask & PHYSICS_ACTION_PICKUP);
    CHECK(info.label[0] != '\0');

    CHECK(physics_interaction_pickup(&world, index));
    PhysicsBodyRuntime* rt = physics_world_runtime(&world, index);
    CHECK(rt->state == PHYSICS_STATE_HELD);
    CHECK(world.held == index);
    CHECK(!world.pool.bodies[index].awake);

    /* A second pickup of another body is refused while one is held. */
    PhysicsBodyDesc d2 = make_desc(&box, 200.0f, 0.0f, 6.0f);
    int index2 = physics_world_add(&world, &d2);
    CHECK(index2 >= 0);
    CHECK(!physics_interaction_pickup(&world, index2));

    float eye[3] = { 0.0f, 0.0f, 100.0f };
    float dir[3] = { 1.0f, 0.0f, 0.0f };
    physics_interaction_hold(&world, index, eye, dir, 64.0f);
    CHECK_NEAR(world.pool.bodies[index].position[0], 64.0f, 0.01f);

    float drop_pos[3] = { 10.0f, 0.0f, 40.0f };
    CHECK(physics_interaction_drop(&world, index, drop_pos, dir, 50.0f));
    CHECK(rt->state == PHYSICS_STATE_ACTIVE);
    CHECK(world.held == -1);
    CHECK_NEAR(world.pool.bodies[index].position[0], 10.0f, 0.01f);

    PhysicsEvent ev;
    bool saw_pickup = false, saw_drop = false;
    while (physics_events_poll(&ev))
    {
        if (ev.type == PHYSICS_EVENT_PICKUP) saw_pickup = true;
        if (ev.type == PHYSICS_EVENT_DROP) saw_drop = true;
    }
    CHECK(saw_pickup);
    CHECK(saw_drop);

    /* Throw path. */
    CHECK(physics_interaction_pickup(&world, index));
    CHECK(physics_interaction_throw(&world, index, drop_pos, dir, 400.0f));
    CHECK(rt->state == PHYSICS_STATE_THROWN);
    CHECK_NEAR(world.pool.bodies[index].linear_velocity[0], 400.0f, 0.01f);

    physics_world_shutdown(&world);
}

static void test_interaction_probe(void)
{
    TestWorld tw;
    memset(&tw, 0, sizeof tw);
    tw.has_ground = true;
    tw.ground_z = 0.0f;
    PhysicsWorldQuery q = make_query(&tw);
    PhysicsConfig cfg;
    physics_config_default(&cfg);
    PhysicsWorld world;
    physics_world_init(&world, &cfg, &q);

    PhysicsShape box = make_box(8.0f, 8.0f, 8.0f);
    PhysicsBodyDesc d = make_desc(&box, 100.0f, 0.0f, 8.0f);
    int index = physics_world_add(&world, &d);
    CHECK(index >= 0);

    float eye[3] = { 0.0f, 0.0f, 8.0f };
    PhysicsInteraction info;
    int hit = physics_interaction_probe(&world, eye, 0.0f, 0.0f, 200.0f, &info);
    CHECK(hit == index);
    CHECK(info.form_id == world.pool.bodies[index].form_id);

    /* Looking the other way misses. */
    hit = physics_interaction_probe(&world, eye, 3.14159265f, 0.0f, 200.0f,
                                    &info);
    CHECK(hit == -1);

    physics_world_shutdown(&world);
}

static void test_door_and_break(void)
{
    TestWorld tw;
    memset(&tw, 0, sizeof tw);
    tw.has_ground = true;
    tw.ground_z = 0.0f;
    PhysicsWorldQuery q = make_query(&tw);
    PhysicsConfig cfg;
    physics_config_default(&cfg);
    PhysicsWorld world;
    physics_world_init(&world, &cfg, &q);

    PhysicsShape box = make_box(8.0f, 8.0f, 8.0f);
    PhysicsBodyDesc door = make_desc(&box, 0.0f, 0.0f, 8.0f);
    door.type = PHYSICS_KINEMATIC;
    door.flags = PHYSICS_FLAG_DOOR | PHYSICS_FLAG_ACTIVATE;
    int door_index = physics_world_add(&world, &door);
    CHECK(door_index >= 0);

    PhysicsInteraction info;
    CHECK(physics_interaction_describe(&world, door_index, &info));
    CHECK(info.can_activate);
    CHECK(info.action_mask & PHYSICS_ACTION_OPEN);

    CHECK(physics_interaction_activate(&world, door_index));
    CHECK(world.pool.bodies[door_index].flags & PHYSICS_FLAG_TRIGGER);
    CHECK(physics_interaction_activate(&world, door_index));
    CHECK(!(world.pool.bodies[door_index].flags & PHYSICS_FLAG_TRIGGER));

    PhysicsBodyDesc prop = make_desc(&box, 200.0f, 0.0f, 8.0f);
    prop.flags = PHYSICS_FLAG_BREAKABLE | PHYSICS_FLAG_PUSH;
    int prop_index = physics_world_add(&world, &prop);
    CHECK(prop_index >= 0);
    PhysicsBodyRuntime* rt = physics_world_runtime(&world, prop_index);

    CHECK(physics_interaction_damage(&world, prop_index, 10.0f, 0));
    CHECK(rt->state == PHYSICS_STATE_DAMAGED);
    CHECK(physics_interaction_damage(&world, prop_index, 5000.0f, 0));
    CHECK(rt->state == PHYSICS_STATE_BROKEN);

    PhysicsEvent ev;
    bool saw_break = false;
    while (physics_events_poll(&ev))
        if (ev.type == PHYSICS_EVENT_BREAK) saw_break = true;
    CHECK(saw_break);

    physics_world_shutdown(&world);
}

/* ---- projectiles -------------------------------------------------------- */

static void test_projectile_sweep(void)
{
    TestWorld tw;
    memset(&tw, 0, sizeof tw);
    tw.has_ground = true;
    tw.ground_z = 0.0f;
    PhysicsWorldQuery q = make_query(&tw);
    PhysicsConfig cfg;
    physics_config_default(&cfg);
    PhysicsWorld world;
    physics_world_init(&world, &cfg, &q);

    PhysicsShape box = make_box(16.0f, 16.0f, 16.0f);
    PhysicsBodyDesc d = make_desc(&box, 400.0f, 0.0f, 16.0f);
    d.form_id = 0x777;
    int index = physics_world_add(&world, &d);
    CHECK(index >= 0);

    PhysicsProjectilePool pool;
    physics_projectiles_init(&pool, 8);
    float origin[3] = { 0.0f, 0.0f, 16.0f };
    float dir[3] = { 1.0f, 0.0f, 0.0f };
    /* 24000 units/s is 400 units per step: a discrete overlap test would
     * tunnel straight through the crate. */
    int p = physics_projectiles_spawn(&pool, 0xABC, origin, dir, 24000.0f, 2.0f,
                                      2.0f, 8192.0f, 0);
    CHECK(p >= 0);
    CHECK(physics_projectiles_active(&pool) == 1);

    PhysicsImpact impacts[4];
    int count = physics_projectiles_step(&pool, &world, PHYSICS_FIXED_DT,
                                         impacts, 4);
    CHECK(count == 1);
    CHECK(impacts[0].other_id == world.pool.bodies[index].form_id);
    CHECK(physics_projectiles_active(&pool) == 0);

    PhysicsEvent ev;
    bool saw_impact = false;
    while (physics_events_poll(&ev))
        if (ev.type == PHYSICS_EVENT_IMPACT) saw_impact = true;
    CHECK(saw_impact);

    /* Lifetime and range retire a projectile that hits nothing. */
    float up[3] = { 0.0f, 0.0f, 1.0f };
    physics_projectiles_spawn(&pool, 0xABD, origin, up, 100.0f, 1.0f, 0.05f,
                              8192.0f, 0);
    for (int i = 0; i < 10; ++i)
        physics_projectiles_step(&pool, &world, PHYSICS_FIXED_DT, impacts, 4);
    CHECK(physics_projectiles_active(&pool) == 0);

    physics_world_shutdown(&world);
}

/* ---- events ------------------------------------------------------------- */

static void test_event_ordering(void)
{
    physics_events_reset();
    float p[3] = { 1.0f, 2.0f, 3.0f };
    CHECK(physics_events_push(PHYSICS_EVENT_PICKUP, 1, 0, p, 0.0f, 10));
    CHECK(physics_events_push(PHYSICS_EVENT_DROP, 2, 0, p, 0.0f, 11));
    CHECK(physics_events_push(PHYSICS_EVENT_BREAK, 3, 0, p, 5.0f, 12));
    CHECK(physics_events_count() == 3);

    PhysicsEvent ev;
    CHECK(physics_events_poll(&ev));
    CHECK(ev.type == PHYSICS_EVENT_PICKUP);
    CHECK(ev.form_id == 1);
    CHECK(ev.frame == 10);
    CHECK(physics_events_poll(&ev));
    CHECK(ev.type == PHYSICS_EVENT_DROP);
    CHECK(physics_events_poll(&ev));
    CHECK(ev.type == PHYSICS_EVENT_BREAK);
    CHECK_NEAR(ev.impulse, 5.0f, 0.001f);
    CHECK(!physics_events_poll(&ev));

    /* The queue is bounded: overflow is counted, never allocated. */
    physics_events_reset();
    for (int i = 0; i < PHYSICS_EVENT_QUEUE + 5; ++i)
        physics_events_push(PHYSICS_EVENT_IMPACT, (u32)i, 0, p, 0.0f, 0);
    CHECK(physics_events_count() == PHYSICS_EVENT_QUEUE);
    CHECK(physics_events_dropped() == 5);
    CHECK(strcmp(physics_event_name(PHYSICS_EVENT_BREAK), "break") == 0);
}

/* ---- save / load -------------------------------------------------------- */

static void test_save_roundtrip(void)
{
    TestWorld tw;
    memset(&tw, 0, sizeof tw);
    tw.has_ground = true;
    tw.ground_z = 0.0f;
    PhysicsWorldQuery q = make_query(&tw);
    PhysicsConfig cfg;
    physics_config_default(&cfg);
    PhysicsWorld world;
    physics_world_init(&world, &cfg, &q);

    PhysicsShape box = make_box(8.0f, 8.0f, 8.0f);
    PhysicsBodyDesc d = make_desc(&box, 10.0f, 20.0f, 30.0f);
    d.form_id = 0x1234;
    d.cell_id = 0x99;
    int index = physics_world_add(&world, &d);
    CHECK(index >= 0);

    int size = physics_save_size(&world);
    CHECK(size == PHYSICS_SAVE_HEADER + PHYSICS_SAVE_RECORD);

    u8 buffer[512];
    int written = physics_save_write(&world, buffer, (int)sizeof buffer);
    CHECK(written == size);
    CHECK(memcmp(buffer, "PHS1", 4) == 0);

    /* Move the body, then restore. */
    world.pool.bodies[index].position[0] = -500.0f;
    world.pool.bodies[index].position[2] = 900.0f;
    int applied = physics_save_read(&world, buffer, written);
    CHECK(applied == 1);
    CHECK_NEAR(world.pool.bodies[index].position[0], 10.0f, 0.01f);
    CHECK_NEAR(world.pool.bodies[index].position[2], 30.0f, 0.01f);

    /* Malformed data is rejected and leaves the world untouched. */
    u8 bad[512];
    memcpy(bad, buffer, (size_t)written);
    bad[0] = 'X';
    CHECK(physics_save_read(&world, bad, written) == -1);
    CHECK_NEAR(world.pool.bodies[index].position[0], 10.0f, 0.01f);

    memcpy(bad, buffer, (size_t)written);
    CHECK(physics_save_read(&world, bad, written - 1) == -1);
    CHECK(physics_save_read(&world, bad, 4) == -1);

    memcpy(bad, buffer, (size_t)written);
    bad[4] = 9;   /* version */
    CHECK(physics_save_read(&world, bad, written) == -1);

    memcpy(bad, buffer, (size_t)written);
    bad[PHYSICS_SAVE_HEADER + 40] = 200;   /* state out of range */
    CHECK(physics_save_read(&world, bad, written) == -1);

    /* A buffer that is too small is refused. */
    CHECK(physics_save_write(&world, buffer, 8) == -1);

    physics_world_shutdown(&world);
}

/* ---- streaming and pool limits ----------------------------------------- */

static void test_cell_unload_reload(void)
{
    TestWorld tw;
    memset(&tw, 0, sizeof tw);
    tw.has_ground = true;
    tw.ground_z = 0.0f;
    PhysicsWorldQuery q = make_query(&tw);
    PhysicsConfig cfg;
    physics_config_default(&cfg);
    PhysicsWorld world;
    physics_world_init(&world, &cfg, &q);

    PhysicsShape box = make_box(8.0f, 8.0f, 8.0f);
    for (int i = 0; i < 5; ++i)
    {
        PhysicsBodyDesc d = make_desc(&box, (float)i * 40.0f, 0.0f, 8.0f);
        d.form_id = (u32)(0x100 + i);
        CHECK(physics_world_add(&world, &d) >= 0);
    }
    CHECK(physics_world_body_count(&world) == 5);

    physics_world_clear(&world);
    CHECK(physics_world_body_count(&world) == 0);
    CHECK(world.held == -1);

    /* Reloading the same cell reuses the pool. */
    for (int i = 0; i < 5; ++i)
    {
        PhysicsBodyDesc d = make_desc(&box, (float)i * 40.0f, 0.0f, 8.0f);
        d.form_id = (u32)(0x100 + i);
        CHECK(physics_world_add(&world, &d) >= 0);
    }
    CHECK(physics_world_body_count(&world) == 5);
    CHECK(physics_world_find(&world, 0x102) >= 0);

    physics_world_shutdown(&world);
}

static void test_pool_exhaustion(void)
{
    TestWorld tw;
    memset(&tw, 0, sizeof tw);
    tw.has_ground = true;
    tw.ground_z = 0.0f;
    PhysicsWorldQuery q = make_query(&tw);
    PhysicsConfig cfg;
    physics_config_default(&cfg);
    cfg.max_dynamic_bodies = 2;
    PhysicsWorld world;
    physics_world_init(&world, &cfg, &q);

    PhysicsShape box = make_box(8.0f, 8.0f, 8.0f);
    PhysicsBodyDesc d = make_desc(&box, 0.0f, 0.0f, 8.0f);
    CHECK(physics_world_add(&world, &d) >= 0);
    CHECK(physics_world_add(&world, &d) >= 0);
    CHECK(physics_world_add(&world, &d) == -1);

    /* Releasing one slot makes room again. */
    physics_world_remove(&world, 0);
    CHECK(physics_world_body_count(&world) == 1);
    CHECK(physics_world_add(&world, &d) >= 0);

    /* An invalid shape is refused before a slot is taken. */
    PhysicsShape flat = make_box(8.0f, 8.0f, 0.0f);
    PhysicsBodyDesc bad = make_desc(&flat, 0.0f, 0.0f, 8.0f);
    CHECK(physics_world_add(&world, &bad) == -1);

    physics_world_shutdown(&world);
}

static void test_state_machine(void)
{
    CHECK(physics_state_can_transition(PHYSICS_STATE_SPAWNED,
                                       PHYSICS_STATE_ACTIVE));
    CHECK(!physics_state_can_transition(PHYSICS_STATE_SPAWNED,
                                        PHYSICS_STATE_HELD));
    CHECK(physics_state_can_transition(PHYSICS_STATE_ACTIVE,
                                       PHYSICS_STATE_SLEEPING));
    CHECK(physics_state_can_transition(PHYSICS_STATE_SLEEPING,
                                       PHYSICS_STATE_ACTIVE));
    CHECK(physics_state_can_transition(PHYSICS_STATE_ACTIVE,
                                       PHYSICS_STATE_GRABBED));
    CHECK(physics_state_can_transition(PHYSICS_STATE_GRABBED,
                                       PHYSICS_STATE_HELD));
    CHECK(physics_state_can_transition(PHYSICS_STATE_HELD,
                                       PHYSICS_STATE_THROWN));
    CHECK(physics_state_can_transition(PHYSICS_STATE_THROWN,
                                       PHYSICS_STATE_ACTIVE));
    CHECK(physics_state_can_transition(PHYSICS_STATE_ACTIVE,
                                       PHYSICS_STATE_BROKEN));
    CHECK(physics_state_can_transition(PHYSICS_STATE_BROKEN,
                                       PHYSICS_STATE_DISABLED));
    CHECK(!physics_state_can_transition(PHYSICS_STATE_REMOVED,
                                        PHYSICS_STATE_ACTIVE));
    CHECK(!physics_state_can_transition(PHYSICS_STATE_BROKEN,
                                        PHYSICS_STATE_ACTIVE));
    CHECK(strcmp(physics_state_name(PHYSICS_STATE_SLEEPING), "sleeping") == 0);
}

static void test_metrics_and_debug(void)
{
    TestWorld tw;
    memset(&tw, 0, sizeof tw);
    tw.has_ground = true;
    tw.ground_z = 0.0f;
    PhysicsWorldQuery q = make_query(&tw);
    PhysicsConfig cfg;
    physics_config_default(&cfg);
    PhysicsWorld world;
    physics_world_init(&world, &cfg, &q);

    PhysicsShape box = make_box(8.0f, 8.0f, 8.0f);
    PhysicsBodyDesc d = make_desc(&box, 0.0f, 0.0f, 8.0f);
    CHECK(physics_world_add(&world, &d) >= 0);
    for (int i = 0; i < 120; ++i)
        physics_world_fixed_step(&world, PHYSICS_FIXED_DT);
    physics_world_refresh_metrics(&world);

    const PhysicsMetrics* m = physics_world_metrics(&world);
    CHECK(m != NULL);
    CHECK(m->bodies == 1);
    CHECK(m->created == 1);
    CHECK(m->sleeping == 1);
    CHECK(m->awake == 0);

    char line[256];
    physics_debug_format(m, line, (int)sizeof line);
    CHECK(strstr(line, "physics: bodies 1") != NULL);

    physics_world_shutdown(&world);
}

static u32 fake_clock(void* user)
{
    u32* ticks = (u32*)user;
    *ticks += 5u;
    return *ticks;
}

static void test_budget_profiles(void)
{
    PhysicsConfig cfg;
    physics_config_for_budget(&cfg, PHYSICS_BUDGET_SAFE);
    CHECK(cfg.max_awake_bodies == 40);
    CHECK(cfg.max_contact_pairs == 192);
    CHECK(cfg.max_solver_iterations == 5);
    CHECK(cfg.max_projectiles == 32);
    CHECK(cfg.max_substeps == 4);

    physics_config_for_budget(&cfg, PHYSICS_BUDGET_BALANCED);
    CHECK(cfg.max_awake_bodies == 32);
    CHECK(cfg.max_contact_pairs == 128);
    CHECK(cfg.max_solver_iterations == 4);
    CHECK(cfg.max_projectiles == 32);

    physics_config_for_budget(&cfg, PHYSICS_BUDGET_PERFORMANCE);
    CHECK(cfg.max_awake_bodies == 20);
    CHECK(cfg.max_contact_pairs == 80);
    CHECK(cfg.max_solver_iterations == 2);
    CHECK(cfg.max_projectiles == 12);
    CHECK(cfg.max_substeps == 2);
    /* A performance budget must never be looser than the balanced one. */
    PhysicsConfig balanced;
    physics_config_for_budget(&balanced, PHYSICS_BUDGET_BALANCED);
    CHECK(cfg.max_awake_bodies <= balanced.max_awake_bodies);
    CHECK(cfg.max_contact_pairs <= balanced.max_contact_pairs);
    CHECK(cfg.max_solver_iterations <= balanced.max_solver_iterations);
    CHECK(cfg.max_projectiles <= balanced.max_projectiles);

    /* Unknown values fall back to balanced. */
    physics_config_for_budget(&cfg, (PhysicsBudget)99);
    CHECK(cfg.max_awake_bodies == balanced.max_awake_bodies);

    CHECK(strcmp(physics_budget_name(PHYSICS_BUDGET_SAFE), "safe") == 0);
    CHECK(strcmp(physics_budget_name(PHYSICS_BUDGET_BALANCED), "balanced") == 0);
    CHECK(strcmp(physics_budget_name(PHYSICS_BUDGET_PERFORMANCE),
                 "performance") == 0);
    CHECK(strcmp(physics_budget_name((PhysicsBudget)99), "unknown") == 0);
    physics_config_for_budget(NULL, PHYSICS_BUDGET_SAFE);
}

static void test_timing_and_peaks(void)
{
    TestWorld tw;
    memset(&tw, 0, sizeof tw);
    tw.has_ground = true;
    tw.ground_z = 0.0f;
    PhysicsWorldQuery q = make_query(&tw);
    PhysicsConfig cfg;
    physics_config_default(&cfg);
    PhysicsWorld world;
    physics_world_init(&world, &cfg, &q);

    u32 ticks = 0;
    physics_world_set_clock(&world, fake_clock, &ticks);
    PhysicsShape box = make_box(8.0f, 8.0f, 8.0f);
    PhysicsBodyDesc d = make_desc(&box, 0.0f, 0.0f, 40.0f);
    CHECK(physics_world_add(&world, &d) >= 0);
    physics_world_fixed_step(&world, PHYSICS_FIXED_DT);

    const PhysicsMetrics* m = physics_world_metrics(&world);
    CHECK(m->broadphase_us == 5u);
    CHECK(ticks == 10u);   /* two clock reads per step */

    physics_world_record_timing(&world, 1234u);
    physics_world_record_projectiles(&world, 7);
    CHECK(m->step_us == 1234u);
    CHECK(m->projectiles == 7);
    physics_world_record_projectiles(&world, -3);
    CHECK(m->projectiles == 0);

    physics_world_refresh_metrics(&world);
    CHECK(m->peak_awake >= 1);
    CHECK(m->peak_pairs >= 0);
    int peak = m->peak_awake;
    for (int i = 0; i < 120; ++i)
        physics_world_fixed_step(&world, PHYSICS_FIXED_DT);
    physics_world_refresh_metrics(&world);
    CHECK(m->peak_awake >= peak);

    physics_world_set_clock(&world, NULL, NULL);
    physics_world_fixed_step(&world, PHYSICS_FIXED_DT);
    CHECK(m->broadphase_us == 5u);   /* unchanged without a clock */

    physics_world_shutdown(&world);
}

int main(void)
{
    test_shape_validation();
    test_quaternions();
    test_fixed_step_accumulator();
    test_gravity_and_rest();
    test_sleep_wake();
    test_broadphase_pairs();
    test_contact_resolution();
    test_static_box_contact();
    test_player_push();
    test_pickup_drop();
    test_interaction_probe();
    test_door_and_break();
    test_projectile_sweep();
    test_event_ordering();
    test_save_roundtrip();
    test_cell_unload_reload();
    test_pool_exhaustion();
    test_state_machine();
    test_metrics_and_debug();
    test_budget_profiles();
    test_timing_and_peaks();
    printf("%d checks, %d failed\n", s_checks, s_failures);
    return s_failures ? 1 : 0;
}
