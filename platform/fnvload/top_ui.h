/* Top-screen gameplay HUD orchestration.
 *
 * The world remains the main visual focus.  This module owns only UI state:
 * a copied snapshot, the interaction descriptor, crosshair debounce, bounded
 * notifications/damage events, dialogue and markers.  It never owns gameplay
 * pointers and never allocates per frame.
 *
 * Pause is shared with the Pip-Boy through game_pause.h; the renderer does not
 * keep a second pause boolean. */
#ifndef TOP_UI_H
#define TOP_UI_H

#include "top_ui_types.h"
#include "top_ui_theme.h"

#ifdef __cplusplus
extern "C" {
#endif

bool top_ui_init(void);
void top_ui_shutdown(void);

void top_ui_set_snapshot(const TopUiSnapshot* snap);
const TopUiSnapshot* top_ui_snapshot(void);
void top_ui_set_interaction(const TopInteraction* interaction);

/* Live mode: gameplay input stays with the player.  Dialogue mode consumes
 * D-pad/A/B.  Call once per frame with the already-scanned keys. */
void top_ui_update_input(u32 down, u32 held);
void top_ui_update(float dt, u32 frame);

/* Draw inside the active top-screen C3D frame, after the 3D pass. */
void top_ui_draw(void);
/* Fade/loading frame used while a world transition reloads. */
void top_ui_draw_transition(u32 frame);
/* Full loading screen: title, real progress bar, status line and a rotating
 * tip.  ``progress`` is 0..1; ``frame`` drives the sweep and the tip. */
void top_ui_draw_loading(const char* title, const char* status, float progress,
                         u32 frame);

void top_ui_notify(const char* text, u32 color, u32 frames);
void top_ui_damage(int amount, float world_angle, bool critical,
                   bool radiation);
/* Short hit-confirmation tick around the crosshair. */
void top_ui_hitmarker(bool critical);
void top_ui_check_warnings(const TopUiSnapshot* snap, u32 frame);

void top_ui_set_fade(float alpha);
float top_ui_fade(void);
void top_ui_set_debug(bool on);
bool top_ui_debug(void);
void top_ui_set_crosshair_enabled(bool on);

void top_ui_set_markers(const WorldMarker* markers, int count);
void top_ui_clear_markers(void);

void top_ui_open_demo_dialogue(void);
bool top_ui_dialogue_active(void);

const TopUiMetrics* top_ui_metrics(void);

#ifdef __cplusplus
}
#endif

#endif
