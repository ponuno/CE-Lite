/* Pip-Boy mode / tab / modal stack. */

#include "pipboy_state.h"

static PipBoyTab s_tab = PIPBOY_TAB_STAT;
static PipBoyTab s_live_tab = PIPBOY_TAB_STAT;
static PipBoyMode s_stack[PIPBOY_MODAL_MAX];
static int s_depth;

static PipBoyPauseReason mode_reason(PipBoyMode mode)
{
    switch (mode)
    {
    case PIPBOY_MODE_INVENTORY: return PIPBOY_PAUSE_INVENTORY;
    case PIPBOY_MODE_SETTINGS:  return PIPBOY_PAUSE_SETTINGS;
    default:                    return PIPBOY_PAUSE_NONE;
    }
}

void pipboy_state_reset(void)
{
    s_tab = PIPBOY_TAB_STAT;
    s_live_tab = PIPBOY_TAB_STAT;
    s_depth = 0;
    game_pause_reset();
}

PipBoyMode pipboy_state_mode(void)
{
    if (s_depth <= 0)
        return PIPBOY_MODE_LIVE;
    return s_stack[s_depth - 1];
}

PipBoyTab pipboy_state_tab(void)
{
    return s_tab;
}

PipBoyTab pipboy_state_live_tab(void)
{
    return s_live_tab;
}

void pipboy_state_set_tab(PipBoyTab tab)
{
    if (tab >= PIPBOY_TAB_COUNT)
        return;
    s_tab = tab;
    if (s_depth <= 0)
        s_live_tab = tab;
}

void pipboy_state_next_tab(int dir)
{
    int tab;
    if (dir == 0)
        return;
    tab = (int)s_tab + (dir > 0 ? 1 : -1);
    if (tab < 0)
        tab = PIPBOY_TAB_COUNT - 1;
    if (tab >= PIPBOY_TAB_COUNT)
        tab = 0;
    pipboy_state_set_tab((PipBoyTab)tab);
}

bool pipboy_state_open(PipBoyMode mode)
{
    PipBoyPauseReason reason = mode_reason(mode);
    if (reason == PIPBOY_PAUSE_NONE)
        return false;
    if (s_depth >= PIPBOY_MODAL_MAX)
        return false;
    if (s_depth > 0 && s_stack[s_depth - 1] == mode)
        return false;
    if (s_depth == 0)
        s_live_tab = s_tab;
    s_stack[s_depth++] = mode;
    game_push_pause(reason);
    return true;
}

bool pipboy_state_close(void)
{
    PipBoyMode mode;
    if (s_depth <= 0)
        return false;
    mode = s_stack[--s_depth];
    game_pop_pause(mode_reason(mode));
    if (s_depth == 0)
        s_tab = s_live_tab;
    return true;
}

int pipboy_state_depth(void)
{
    return s_depth;
}

PipBoyMode pipboy_state_modal(int index)
{
    if (index < 0 || index >= s_depth)
        return PIPBOY_MODE_LIVE;
    return s_stack[index];
}
