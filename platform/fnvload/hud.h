#ifndef FNVLOAD_HUD_H
#define FNVLOAD_HUD_H

#include <3ds.h>
#include <stdbool.h>

#ifdef __cplusplus
extern "C" {
#endif

/* Compatibility wrapper for the old stage-5 HUD.  The lower screen is now the
 * Pip-Boy (see pipboy.h); these functions feed the optional debug overlay and
 * keep existing call sites working. */
void hud_init(void);
void hud_update(const float pos[3], float yaw_deg, bool grounded,
                bool crouched, bool running, int resident, int frames,
                float fps, unsigned linear_free, const char* prompt);
/* Toggles the Pip-Boy debug overlay (also available in settings). */
void hud_set_debug(bool enabled);
bool hud_debug(void);
/* Deprecated: pause is now an explicit reason stack in game_pause.h. */
void hud_pause(bool paused);

#ifdef __cplusplus
}
#endif

#endif
