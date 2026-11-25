/* Dynamic body registry: a fixed pool plus the explicit object state machine.
 *
 * There is no allocation during gameplay.  A body slot is reused only after
 * its object reached PHYSICS_STATE_REMOVED, so indices handed to the
 * broadphase, the solver and the renderer stay valid for a whole step.
 */
#ifndef FNVLOAD_PHYSICS_OBJECTS_H
#define FNVLOAD_PHYSICS_OBJECTS_H

#include "pipboy_types.h"
#include "physics_shapes.h"

#ifdef __cplusplus
extern "C" {
#endif

/* Configurable ceiling; the pool is sized for the largest supported value. */
#define PHYSICS_MAX_BODIES 64

typedef enum PhysicsBodyType
{
    PHYSICS_STATIC = 0,
    PHYSICS_DYNAMIC,
    PHYSICS_KINEMATIC,
    PHYSICS_TRIGGER,
    PHYSICS_PROJECTILE,
    PHYSICS_BODY_TYPE_COUNT
} PhysicsBodyType;

/* Body flags.  The low bits mirror the G5M interaction mask so the converter
 * and the runtime agree on the meaning. */
#define PHYSICS_FLAG_PICKUP            0x0001u
#define PHYSICS_FLAG_PUSH              0x0002u
#define PHYSICS_FLAG_THROW             0x0004u
#define PHYSICS_FLAG_ACTIVATE          0x0008u
#define PHYSICS_FLAG_BREAKABLE         0x0010u
#define PHYSICS_FLAG_PERSISTENT        0x0020u
#define PHYSICS_FLAG_NO_PLAYER_COLLIDE 0x0040u
#define PHYSICS_FLAG_APPROXIMATED      0x0080u
#define PHYSICS_FLAG_LOCKED            0x0100u
#define PHYSICS_FLAG_DOOR              0x0200u
#define PHYSICS_FLAG_TRIGGER           0x0400u
#define PHYSICS_FLAG_HELD              0x0800u

/* Object state machine (section 11 of the design). */
typedef enum PhysicsObjectState
{
    PHYSICS_STATE_SPAWNED = 0,
    PHYSICS_STATE_ACTIVE,
    PHYSICS_STATE_SLEEPING,
    PHYSICS_STATE_GRABBED,
    PHYSICS_STATE_HELD,
    PHYSICS_STATE_THROWN,
    PHYSICS_STATE_DAMAGED,
    PHYSICS_STATE_BROKEN,
    PHYSICS_STATE_DISABLED,
    PHYSICS_STATE_REMOVED,
    PHYSICS_STATE_COUNT
} PhysicsObjectState;

/* Streaming priority classes; lower value wins when the contact budget is
 * exceeded. */
typedef enum PhysicsPriority
{
    PHYSICS_PRIORITY_NEAR = 0,
    PHYSICS_PRIORITY_INTERACTIVE,
    PHYSICS_PRIORITY_QUEST,
    PHYSICS_PRIORITY_DISTANT,
    PHYSICS_PRIORITY_STATE_ONLY,
    PHYSICS_PRIORITY_COUNT
} PhysicsPriority;

/* Stable runtime descriptor.  The shape fields are filled once at creation
 * and never mutated by the solver. */
typedef struct PhysicsBody
{
    u32 form_id;
    u32 base_form_id;
    PhysicsBodyType type;
    PhysicsShapeType shape_type;
    float position[3];
    float rotation[4];
    float linear_velocity[3];
    float angular_velocity[3];
    float half_extents[3];
    float radius;
    float half_height;
    float mass;
    float restitution;
    float friction;
    u32 flags;
    bool awake;
    bool enabled;
} PhysicsBody;

/* Runtime-only data the save file never stores. */
typedef struct PhysicsBodyRuntime
{
    PhysicsObjectState state;
    PhysicsShape shape;
    u32 cell_id;
    u32 material;
    u32 interaction_flags;
    u32 breakable_id;
    u32 linked_reference;
    u8 priority;
    u8 sleep_frames;
    u8 contact_frames;
    float inv_mass;
    float inv_inertia;              /* scalar fallback (sphere/capsule) */
    /* Principal inverse inertia in body-local axes.  A bottle must spin much
     * faster around its long axis than end-over-end; a scalar inertia made
     * every prop rotate like a ball. */
    float inv_inertia_local[3];
    float bound_radius;
    float aabb_min[3];
    float aabb_max[3];
    int bucket;              /* broadphase bucket, -1 = unregistered */
    bool used;
} PhysicsBodyRuntime;

typedef struct PhysicsBodyPool
{
    PhysicsBody bodies[PHYSICS_MAX_BODIES];
    PhysicsBodyRuntime runtime[PHYSICS_MAX_BODIES];
    int capacity;
    int count;               /* live (non-removed) bodies */
    int awake_count;
} PhysicsBodyPool;

void physics_pool_init(PhysicsBodyPool* pool, int capacity);
/* Returns a free slot index or -1 when the pool is exhausted. */
int physics_pool_alloc(PhysicsBodyPool* pool);
/* Marks a body removed and releases its slot for reuse. */
void physics_pool_release(PhysicsBodyPool* pool, int index);
/* Recomputes the live/awake counters after a batch of changes. */
void physics_pool_refresh_counts(PhysicsBodyPool* pool);

bool physics_state_can_transition(PhysicsObjectState from,
                                  PhysicsObjectState to);
/* Applies a transition and returns false (leaving the state untouched) when
 * the transition is not allowed. */
bool physics_body_set_state(PhysicsBodyPool* pool, int index,
                            PhysicsObjectState to);
const char* physics_state_name(PhysicsObjectState state);
const char* physics_body_type_name(PhysicsBodyType type);

/* Fills the published descriptor fields from the runtime shape. */
void physics_body_sync_shape(PhysicsBody* body, const PhysicsShape* shape);

#ifdef __cplusplus
}
#endif

#endif
