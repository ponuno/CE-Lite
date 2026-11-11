/* Compact runtime collision shapes for dynamic objects.
 *
 * The converter never exports a triangle mesh as a dynamic body: a movable
 * object gets a box, sphere, capsule or a bounded convex hull.  Static world
 * collision keeps using the G5M triangle meshes through collision.c.
 *
 * This module is platform-neutral (it only needs the shared integer types) so
 * the whole physics core can be built and unit tested on a host.
 */
#ifndef FNVLOAD_PHYSICS_SHAPES_H
#define FNVLOAD_PHYSICS_SHAPES_H

#include "pipboy_types.h"

#ifdef __cplusplus
extern "C" {
#endif

/* A convex hull is accepted by the format but the v1 runtime approximates it
 * with its bounding box; the vertex budget keeps the record small. */
#define PHYSICS_MAX_CONVEX_VERTICES 16

typedef enum PhysicsShapeType
{
    PHYSICS_SHAPE_BOX = 0,
    PHYSICS_SHAPE_SPHERE,
    PHYSICS_SHAPE_CAPSULE,
    PHYSICS_SHAPE_CONVEX,
    PHYSICS_SHAPE_COUNT
} PhysicsShapeType;

typedef struct PhysicsShape
{
    PhysicsShapeType type;
    float half_extents[3];   /* box: half extents, convex: hull bounds */
    float radius;            /* sphere, capsule */
    float half_height;       /* capsule: half the cylindrical section */
    u32 vertex_count;        /* convex only */
    float vertices[PHYSICS_MAX_CONVEX_VERTICES * 3];
} PhysicsShape;

/* One contact point.  ``normal`` points from body A towards body B, so moving
 * A by -normal * depth and B by +normal * depth separates them. */
typedef struct PhysicsContact
{
    float point[3];
    float normal[3];
    float depth;
} PhysicsContact;

/* ---- quaternions (xyzw, unit length) ------------------------------------ */

void physics_quat_identity(float q[4]);
void physics_quat_from_yaw(float yaw, float q[4]);
void physics_quat_normalize(float q[4]);
void physics_quat_rotate(const float q[4], const float v[3], float out[3]);
void physics_quat_rotate_inv(const float q[4], const float v[3], float out[3]);
/* Integrates an angular velocity for one step and renormalizes. */
void physics_quat_integrate(float q[4], const float angular_velocity[3],
                            float dt);
void physics_quat_to_matrix(const float q[4], float out[9]);

/* ---- shape contract ----------------------------------------------------- */

/* Rejects degenerate or zero-volume shapes.  ``reason`` may be NULL; it is
 * filled with a short static string when the shape is invalid. */
bool physics_shape_validate(const PhysicsShape* shape, const char** reason);
/* World-space AABB of a placed shape. */
void physics_shape_aabb(const PhysicsShape* shape, const float position[3],
                        const float rotation[4], float out_min[3],
                        float out_max[3]);
float physics_shape_volume(const PhysicsShape* shape);
/* Bounding radius around the shape centre, used for broadphase and sleep. */
float physics_shape_bound_radius(const PhysicsShape* shape);
/* Conservative mass from volume and a density class (kg per cubic unit). */
float physics_shape_mass(const PhysicsShape* shape, float density);

/* ---- narrowphase -------------------------------------------------------- */

/* Each function writes at most ``max`` contacts and returns the count.  All
 * of them are pure: no allocation, no global state. */

int physics_contact_sphere_sphere(const float ca[3], float ra,
                                  const float cb[3], float rb,
                                  PhysicsContact* out, int max);

/* Sphere vs oriented box.  ``box_rotation`` may be NULL for an axis-aligned
 * box. */
int physics_contact_sphere_box(const float centre[3], float radius,
                               const float box_centre[3],
                               const float box_half[3],
                               const float box_rotation[4],
                               PhysicsContact* out, int max);

/* Oriented box vs oriented box (15-axis SAT, deepest axis). */
int physics_contact_box_box(const float ca[3], const float ha[3],
                            const float ra[4],
                            const float cb[3], const float hb[3],
                            const float rb[4],
                            PhysicsContact* out, int max);

/* Capsule (segment + radius) vs sphere. */
int physics_contact_capsule_sphere(const float a[3], const float b[3],
                                   float radius, const float centre[3],
                                   float sphere_radius,
                                   PhysicsContact* out, int max);

/* Capsule vs oriented box: both capsule endpoints against the box. */
int physics_contact_capsule_box(const float a[3], const float b[3],
                                float radius, const float box_centre[3],
                                const float box_half[3],
                                const float box_rotation[4],
                                PhysicsContact* out, int max);

/* Sphere vs a triangle soup.  ``vertices`` is xyz-packed, ``indices`` is a
 * triangle list.  Used for dynamic bodies against static world meshes. */
int physics_contact_sphere_mesh(const float centre[3], float radius,
                                const float* vertices, u32 vertex_count,
                                const u16* indices, u32 index_count,
                                PhysicsContact* out, int max);

/* Point vs triangle soup with a skin radius: the cheap path for box corners
 * resting on a static floor mesh. */
int physics_contact_point_mesh(const float point[3], float skin,
                               const float* vertices, u32 vertex_count,
                               const u16* indices, u32 index_count,
                               PhysicsContact* out, int max);

/* Closest point on a triangle, exposed for the collision adapter and tests. */
void physics_closest_point_triangle(const float p[3], const float a[3],
                                    const float b[3], const float c[3],
                                    float out[3]);

#ifdef __cplusplus
}
#endif

#endif
