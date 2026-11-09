#ifndef FNVLOAD_HUD_H
#define FNVLOAD_HUD_H

#include <3ds.h>
#include <stdbool.h>

#ifdef __cplusplus
extern "C" {
#endif

/* Stage 5 HUD: the bottom screen is a console with player/streaming/debug
 * values.  The top-screen crosshair arrives with M5. */
void hud_init(void);
void hud_update(const float pos[3], float yaw_deg, bool grounded,
                bool crouched, bool running, int resident, int frames,
                float fps, unsigned linear_free, const char* prompt);

#ifdef __cplusplus
}
#endif

#endif
