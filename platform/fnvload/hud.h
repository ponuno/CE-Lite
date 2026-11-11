#ifndef FNVLOAD_HUD_H
#define FNVLOAD_HUD_H

#include <3ds.h>
#include <stdbool.h>

#ifdef __cplusplus
extern "C" {
#endif

/* Stage 5 HUD: the bottom screen is a console with player/streaming/debug
 * values.  The top-screen crosshair is drawn by render_f3m. */
void hud_init(void);
void hud_update(const float pos[3], float yaw_deg, bool grounded,
                bool crouched, bool running, int resident, int frames,
                float fps, unsigned linear_free, const char* prompt);
/* L toggles the streaming/collision counters; the playable HUD stays. */
void hud_set_debug(bool enabled);
bool hud_debug(void);
/* START pause menu: START resumes, SELECT quits. */
void hud_pause(bool paused);

#ifdef __cplusplus
}
#endif

#endif
