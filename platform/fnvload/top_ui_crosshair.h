/* Crosshair state and debounce.
 *
 * The state comes from the existing interaction ray result.  A short debounce
 * keeps the icon from flickering when the ray crosses between two nearby
 * objects. */
#ifndef TOP_UI_CROSSHAIR_H
#define TOP_UI_CROSSHAIR_H

#include "top_ui_types.h"

#ifdef __cplusplus
extern "C" {
#endif

#define TOP_UI_CROSSHAIR_DEBOUNCE 6

typedef enum TopCrosshairState
{
    TOP_CROSS_NEUTRAL = 0,
    TOP_CROSS_INTERACTABLE,
    TOP_CROSS_DOOR,
    TOP_CROSS_ACTOR,
    TOP_CROSS_HOSTILE,
    TOP_CROSS_ITEM,
    TOP_CROSS_TERMINAL,
    TOP_CROSS_LOCKED,
    TOP_CROSS_STATE_COUNT
} TopCrosshairState;

typedef struct TopCrosshair
{
    TopCrosshairState state;
    TopCrosshairState candidate;
    int candidate_frames;
} TopCrosshair;

void top_crosshair_reset(TopCrosshair* cross);
TopCrosshairState top_crosshair_desired(const TopInteraction* interaction);
void top_crosshair_update(TopCrosshair* cross, const TopInteraction* interaction);
TopCrosshairState top_crosshair_state(const TopCrosshair* cross);

#ifdef __cplusplus
}
#endif

#endif
