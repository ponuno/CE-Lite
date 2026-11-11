#ifndef FNVLOAD_INTERACT_H
#define FNVLOAD_INTERACT_H

#include <3ds.h>
#include <stdbool.h>

#include "game_data.h"

#ifdef __cplusplus
extern "C" {
#endif

/* Cast the view ray against every door AABB in the scene.  Returns the
 * nearest door within max_dist, or NULL.  Angles are radians, Z up. */
const G5mDoor* interact_find_door(const G5mScene* scene, const float eye[3],
                                  float yaw, float pitch, float max_dist,
                                  float* out_distance);
/* Same ray test for one cell (world streaming keeps one G5M scene per cell). */
const G5mDoor* interact_find_door_cell(const G5mCell* cell, const float eye[3],
                                       float yaw, float pitch, float max_dist,
                                       float* out_distance);

#ifdef __cplusplus
}
#endif

#endif
