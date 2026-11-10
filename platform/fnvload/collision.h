#ifndef FNVLOAD_COLLISION_H
#define FNVLOAD_COLLISION_H

#include <3ds.h>
#include <stdbool.h>

#include "game_data.h"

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

#ifdef __cplusplus
}
#endif

#endif
