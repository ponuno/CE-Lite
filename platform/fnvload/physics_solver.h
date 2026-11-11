/* Sequential-impulse contact solver with positional correction.
 *
 * The solver is deliberately small: one contact point per pair, a scalar
 * inertia approximation and a fixed iteration count.  That is enough for
 * stable resting contacts and predictable behaviour at 60 Hz; accurate
 * stacking is explicitly out of scope for v1.
 */
#ifndef FNVLOAD_PHYSICS_SOLVER_H
#define FNVLOAD_PHYSICS_SOLVER_H

#include "pipboy_types.h"
#include "physics_objects.h"

#ifdef __cplusplus
extern "C" {
#endif

#define PHYSICS_MAX_CONTACTS 128

typedef struct PhysicsSolverConfig
{
    int iterations;              /* sequential impulse passes */
    float position_correction;   /* 0..1 of the penetration removed per step */
    float position_bias;         /* Baumgarte factor for the normal impulse */
    float penetration_slop;      /* allowed overlap, world units */
    float max_linear_velocity;
    float max_angular_velocity;
    float restitution_threshold; /* below this approach speed, no bounce */
} PhysicsSolverConfig;

typedef struct PhysicsContactPoint
{
    int a;                       /* body index, -1 = static world */
    int b;                       /* body index, -1 = static world */
    float point[3];
    float normal[3];             /* from a towards b */
    float depth;
    float friction;
    float restitution;
    float normal_impulse;
    float tangent_impulse;
    float effective_mass;
} PhysicsContactPoint;

typedef struct PhysicsSolver
{
    PhysicsContactPoint contacts[PHYSICS_MAX_CONTACTS];
    int count;
    int overflow;
    PhysicsSolverConfig config;
    PhysicsBodyPool* pool;
} PhysicsSolver;

void physics_solver_config_default(PhysicsSolverConfig* config);
void physics_solver_begin(PhysicsSolver* solver, PhysicsBodyPool* pool,
                          const PhysicsSolverConfig* config);
/* Adds a contact.  Returns false when the contact budget is exhausted. */
bool physics_solver_add(PhysicsSolver* solver, int a, int b,
                        const float point[3], const float normal[3],
                        float depth, float friction, float restitution);
/* Velocity pass, then positional correction.  ``dt`` is the fixed step. */
void physics_solver_solve(PhysicsSolver* solver, float dt);
int physics_solver_contact_count(const PhysicsSolver* solver);
int physics_solver_overflow(const PhysicsSolver* solver);

#ifdef __cplusplus
}
#endif

#endif
