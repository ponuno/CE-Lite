/* Compatibility wrapper for the old stage-5 HUD.
 *
 * The lower screen is now rendered by the Pip-Boy.  hud_update() only fills
 * the optional debug overlay; the playable values come from the game state
 * snapshot (game_state.h) and are set by the game loop. */

#include <stdio.h>

#include "hud.h"
#include "pipboy.h"

void hud_init(void)
{
    /* pipboy_init() must run after f3m_gpu_init(); the game/world loops call
     * it directly.  Kept as a no-op for old call sites. */
}

void hud_set_debug(bool enabled)
{
    pipboy_set_debug_hud(enabled);
}

bool hud_debug(void)
{
    return pipboy_debug_hud();
}

void hud_update(const float pos[3], float yaw_deg, bool grounded,
                bool crouched, bool running, int resident, int frames,
                float fps, unsigned linear_free, const char* prompt)
{
    char line1[64];
    char line2[64];
    snprintf(line1, sizeof line1, "POS %.0f %.0f %.0f YAW %.0f %s %s",
             (double)pos[0], (double)pos[1], (double)pos[2],
             (double)yaw_deg, grounded ? "GROUND" : "AIR",
             crouched ? "CROUCH" : (running ? "RUN" : "WALK"));
    snprintf(line2, sizeof line2, "CELL %d,%d RES %d FPS %.1f FREE %uK",
             (int)(pos[0] / 4096.0f), (int)(pos[1] / 4096.0f), resident,
             (double)fps, linear_free >> 10);
    pipboy_set_debug_info(line1, line2, prompt ? prompt : "");
    (void)frames;
}

void hud_pause(bool paused)
{
    (void)paused;
}
