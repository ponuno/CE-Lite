/* Dynamic-object physics world: fixed 60 Hz step, contact generation, sleep
 * and metrics.
 *
 * The world never draws and never owns gameplay rules.  It publishes body
 * transforms and a bounded event queue; the renderer, the interaction system
 * and the save layer read those.
 *
 * Static world collision is reached through PhysicsWorldQuery, so this module
 * has no dependency on G5M or libctru and can be unit tested on a host.
 */
#ifndef FNVLOAD_PHYSICS_H
#define FNVLOAD_PHYSICS_H

#include "pipboy_types.h"
#include "physics_broadphase.h"
#include "physics_events.h"
#include "physics_objects.h"
#include "physics_shapes.h"
#include "physics_solver.h"

#ifdef __cplusplus
extern "C" {
#endif

#define PHYSICS_FIXED_DT (1.0f / 60.0f)
#define PHYSICS_MAX_STATIC_SHAPES 16

/* One static collision shape handed to the physics layer by collision.c.
 * ``type`` uses the G5M shape values (1 box, 2 sphere, 3 capsule, 4 convex,
 * 5 triangle mesh). */
typedef struct PhysicsStaticShape
{
    u32 type;
    float transform[16];      /* row-major 4x4, world space */
    float dims[3];
    float bounds[6];
    const float* vertices;
    u32 vertex_count;
    const u16* indices;
    u32 index_count;
} PhysicsStaticShape;

typedef struct PhysicsWorldQuery
{
    void* user;
    bool (*terrain_height)(void* user, float x, float y, float* out_z);
    /* Fills up to ``max`` shapes whose world AABB overlaps the sphere. */
    int (*static_shapes)(void* user, float x, float y, float z, float radius,
                         PhysicsStaticShape* out, int max);
} PhysicsWorldQuery;

typedef struct PhysicsConfig
{
    int max_dynamic_bodies;
    int max_awake_bodies;
    int max_contact_pairs;
    int max_solver_iterations;
    int max_projectiles;
    int max_substeps;
    float gravity;
    float sleep_linear;
    float sleep_angular;
    int sleep_frames;
    float density;
    float kill_z;             /* below this a body is disabled */
} PhysicsConfig;

/* Target-specific simulation budgets.  The names match the runtime
 * optimization profiles, so one build report can name a single profile for
 * the renderer, the texture cache and the simulation.  ``SAFE`` keeps the
 * most bodies awake, ``PERFORMANCE`` the fewest. */
typedef enum PhysicsBudget
{
    PHYSICS_BUDGET_SAFE = 0,
    PHYSICS_BUDGET_BALANCED,
    PHYSICS_BUDGET_PERFORMANCE,
    PHYSICS_BUDGET_COUNT
} PhysicsBudget;

typedef struct PhysicsMetrics
{
    u32 step_us;
    u32 broadphase_us;
    int bodies;
    int awake;
    int sleeping;
    int pairs;
    int contacts;
    int solver_iterations;
    int projectiles;
    int peak_awake;
    int peak_pairs;
    int overflow_frames;
    int degraded_frames;
    int allocations;
    int created;
    int destroyed;
    u32 events;
    u32 dropped_events;
} PhysicsMetrics;

typedef struct PhysicsBodyDesc
{
    u32 form_id;
    u32 base_form_id;
    PhysicsBodyType type;
    PhysicsShape shape;
    float position[3];
    float rotation[4];
    float mass;
    float friction;
    float restitution;
    u32 flags;
    u32 material;
    u32 interaction_flags;
    u32 breakable_id;
    u32 linked_reference;
    u32 cell_id;
    u8 priority;
} PhysicsBodyDesc;

typedef struct PhysicsWorld
{
    PhysicsBodyPool pool;
    PhysicsBroadphase broadphase;
    PhysicsSolver solver;
    PhysicsConfig config;
    PhysicsWorldQuery query;
    float accumulator;
    u32 frame;
    PhysicsMetrics metrics;
    /* Player capsule proxy: kinematic, never moved by the solver. */
    float player_pos[3];
    float player_vel[3];
    float player_radius;
    float player_height;
    bool player_valid;
    int held;                 /* body index held by the player, -1 = none */
    u32 cell_id;
    /* Optional microsecond clock supplied by the platform.  When present the
     * world times its own broadphase; when absent the field stays 0 and the
     * caller reports the whole step instead. */
    u32 (*clock_us)(void* user);
    void* clock_user;
} PhysicsWorld;

void physics_config_default(PhysicsConfig* config);
/* Apply one of the target budgets.  Unknown values fall back to BALANCED. */
void physics_config_for_budget(PhysicsConfig* config, PhysicsBudget budget);
const char* physics_budget_name(PhysicsBudget budget);
void physics_world_init(PhysicsWorld* world, const PhysicsConfig* config,
                        const PhysicsWorldQuery* query);
void physics_world_shutdown(PhysicsWorld* world);
/* Install the optional microsecond clock used for broadphase timing. */
void physics_world_set_clock(PhysicsWorld* world, u32 (*clock_us)(void* user),
                             void* user);
/* Record the wall time of the last step and the number of live projectiles.
 * The runtime owns both measurements; the world only stores them so one
 * metrics read returns a complete picture. */
void physics_world_record_timing(PhysicsWorld* world, u32 step_us);
void physics_world_record_projectiles(PhysicsWorld* world, int count);
/* Removes every body (cell unload).  Keeps the configuration. */
void physics_world_clear(PhysicsWorld* world);

/* Creates a body from a descriptor.  Returns the pool index or -1. */
int physics_world_add(PhysicsWorld* world, const PhysicsBodyDesc* desc);
void physics_world_remove(PhysicsWorld* world, int index);
PhysicsBody* physics_world_body(PhysicsWorld* world, int index);
PhysicsBodyRuntime* physics_world_runtime(PhysicsWorld* world, int index);
int physics_world_body_count(const PhysicsWorld* world);
int physics_world_find(const PhysicsWorld* world, u32 form_id);

/* Player capsule used for push contacts. */
void physics_world_set_player(PhysicsWorld* world, const float pos[3],
                              float radius, float height,
                              const float vel[3]);
void physics_world_clear_player(PhysicsWorld* world);

/* Accumulator loop.  ``real_dt`` is clamped and the substep count is capped
 * so a long frame cannot start a simulation spiral. */
void physics_world_step(PhysicsWorld* world, float real_dt);
/* One deterministic fixed step; exposed for tests and for the game loop when
 * it already owns the accumulator. */
void physics_world_fixed_step(PhysicsWorld* world, float dt);

void physics_world_wake(PhysicsWorld* world, int index);
void physics_world_apply_impulse(PhysicsWorld* world, int index,
                                 const float impulse[3],
                                 const float point[3]);
/* Ray against body AABBs.  Returns the nearest body index or -1. */
int physics_world_raycast(const PhysicsWorld* world, const float origin[3],
                          const float dir[3], float max_dist,
                          float* out_distance);
/* Nearest body whose centre is within ``radius`` of the point, or -1. */
int physics_world_nearest(const PhysicsWorld* world, const float point[3],
                          float radius, float* out_distance);

const PhysicsMetrics* physics_world_metrics(const PhysicsWorld* world);
void physics_world_refresh_metrics(PhysicsWorld* world);

#ifdef __cplusplus
}
#endif

#endif
