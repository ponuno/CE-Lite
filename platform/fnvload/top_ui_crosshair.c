/* Crosshair state and debounce. */

#include "top_ui_crosshair.h"

void top_crosshair_reset(TopCrosshair* cross)
{
    if (!cross)
        return;
    cross->state = TOP_CROSS_NEUTRAL;
    cross->candidate = TOP_CROSS_NEUTRAL;
    cross->candidate_frames = 0;
}

TopCrosshairState top_crosshair_desired(const TopInteraction* interaction)
{
    if (!interaction || interaction->kind == TOP_INTERACT_NONE)
        return TOP_CROSS_NEUTRAL;
    if (interaction->locked)
        return TOP_CROSS_LOCKED;
    if (!interaction->available)
        return TOP_CROSS_NEUTRAL;
    if (interaction->hostile)
        return TOP_CROSS_HOSTILE;
    switch (interaction->kind)
    {
    case TOP_INTERACT_DOOR:      return TOP_CROSS_DOOR;
    case TOP_INTERACT_ACTOR:     return TOP_CROSS_ACTOR;
    case TOP_INTERACT_CONTAINER: return TOP_CROSS_ITEM;
    case TOP_INTERACT_ITEM:      return TOP_CROSS_ITEM;
    case TOP_INTERACT_TERMINAL:  return TOP_CROSS_TERMINAL;
    case TOP_INTERACT_UNKNOWN:   return TOP_CROSS_INTERACTABLE;
    default:                     return TOP_CROSS_NEUTRAL;
    }
}

void top_crosshair_update(TopCrosshair* cross, const TopInteraction* interaction)
{
    TopCrosshairState desired;
    if (!cross)
        return;
    desired = top_crosshair_desired(interaction);
    if (desired == cross->state)
    {
        cross->candidate = desired;
        cross->candidate_frames = 0;
        return;
    }
    if (desired != cross->candidate)
    {
        cross->candidate = desired;
        cross->candidate_frames = 1;
        return;
    }
    ++cross->candidate_frames;
    if (cross->candidate_frames >= TOP_UI_CROSSHAIR_DEBOUNCE)
    {
        cross->state = desired;
        cross->candidate_frames = 0;
    }
}

TopCrosshairState top_crosshair_state(const TopCrosshair* cross)
{
    return cross ? cross->state : TOP_CROSS_NEUTRAL;
}
