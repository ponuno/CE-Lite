#ifndef FNVLOAD_GAME_H
#define FNVLOAD_GAME_H

#ifdef __cplusplus
extern "C" {
#endif

/* Stage 5 playable slice: stream area.f3m around the player, collide with the
 * G5M terrain, draw the first-person view and update the bottom-screen HUD.
 * max_frames <= 0 means "until START"; auto.txt runs pass 600. */
int game_run(const char* scene_path, const char* game_path,
             const char* asset_root, int max_frames);

#ifdef __cplusplus
}
#endif

#endif
