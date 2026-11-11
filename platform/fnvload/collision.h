#ifndef FNVLOAD_COLLISION_H
#define FNVLOAD_COLLISION_H

#include <3ds.h>
#include <stdbool.h>

#include "game_data.h"
#include "physics.h"

#ifdef __cplusplus
extern "C" {
#endif

/* Terrain heightfield collision for the player capsule.  Static bhk shapes
 * are added in the next milestone; this module already owns the capsule move
 * so that change stays local. */
void collision_reset(void);
void collision_set_cell_source(const G5mCell* (*source)(int gx, int gy));
bool collision_terrain_height(float x, float y, float* out_height);
/* Integrates ``pos``/``vel`` for one fixed step and resolves the feet against
 * the terrain.  ``pos`` is the feet position (Z up). */
void collision_move_capsule(float pos[3], float vel[3], float radius,
                            float height, float dt, bool* grounded);
/* Static-world view for the physics layer: terrain height plus the nearby
 * G5M boxes and a bounded triangle window from the nearest mesh shape.
 *
 * The returned query borrows a module-static triangle scratch buffer, so the
 * shapes it hands out stay valid only until the next ``static_shapes`` call.
 * The solver consumes them immediately, which is the only supported use. */
PhysicsWorldQuery collision_physics_query(void);

#ifdef __cplusplus
}
#endif

#endif
