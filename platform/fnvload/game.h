#ifndef FNVLOAD_GAME_H
#define FNVLOAD_GAME_H

#include "game_pause.h"

#ifdef __cplusplus
extern "C" {
#endif

/* Stage 5 playable slice: stream area.f3m around the player, collide with the
 * G5M terrain, draw the first-person view and update the Pip-Boy.
 * max_frames <= 0 means "until SELECT"; auto.txt runs pass 600. */
int game_run(const char* scene_path, const char* game_path,
             const char* asset_root, int max_frames);

#ifdef __cplusplus
}
#endif

#endif
