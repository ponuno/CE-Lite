#ifndef FNVLOAD_RENDER_TEST_H
#define FNVLOAD_RENDER_TEST_H

#ifdef __cplusplus
extern "C" {
#endif

/* Load an F3M1 scene or an F3M2 multi-cell container + .t3x textures, draw
 * with citro3d, then release everything.  For F3M1, <asset_root>/camera.txt is
 * used when present ("x y z yaw_deg pitch_deg"); otherwise the scene auto-fits
 * and rotates.  F3M2 cells carry their own camera and are switched with L/R.
 * max_frames <= 0 means "until START is pressed"; otherwise stop after that many
 * frames (used by auto.txt runs).
 * Returns the number of rendered frames, or -1 if the assets could not be loaded. */
int render_test_run(const char* scene_path, const char* asset_root, int max_frames);

#ifdef __cplusplus
}
#endif

#endif
