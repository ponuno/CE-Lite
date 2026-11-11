/* PLAYER section: transform, vitals and active status effects. */
#ifndef FNVLOAD_SAVE_PLAYER_H
#define FNVLOAD_SAVE_PLAYER_H

#include "save_format.h"

#ifdef __cplusplus
extern "C" {
#endif

#define SAVE_PLAYER_VERSION 1u
#define SAVE_PLAYER_BASE_SIZE 64u /* fields before the effect list */
#define SAVE_EFFECT_SIZE 12u

SaveResult save_player_write(SaveWriter* w, const SavePlayerState* state);
SaveResult save_player_read(SaveReader* r, u32 section_version,
                            u32 section_size, SavePlayerState* out);

/* Yaw/pitch are the runtime camera convention (radians, Z up).  The saved
 * rotation is a unit quaternion x,y,z,w so a future source-game transform can
 * be applied without inventing a second convention. */
void save_player_rotation_from_yaw_pitch(float yaw, float pitch,
                                         float rotation[4]);
void save_player_yaw_pitch_from_rotation(const float rotation[4], float* yaw,
                                         float* pitch);

#ifdef __cplusplus
}
#endif

#endif
