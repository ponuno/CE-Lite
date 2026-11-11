/* Pause reason stack (see game_pause.h).  Platform-neutral. */

#include "game_pause.h"

#define PAUSE_STACK_MAX 16

static PipBoyPauseReason s_stack[PAUSE_STACK_MAX];
static int s_depth;

bool game_is_paused(void)
{
    return s_depth > 0;
}

PipBoyPauseReason game_pause_reason(void)
{
    if (s_depth <= 0)
        return PIPBOY_PAUSE_NONE;
    return s_stack[s_depth - 1];
}

void game_push_pause(PipBoyPauseReason reason)
{
    if (reason <= PIPBOY_PAUSE_NONE || reason >= PIPBOY_PAUSE_REASON_COUNT)
        return;
    if (s_depth >= PAUSE_STACK_MAX)
        return;
    s_stack[s_depth++] = reason;
}

void game_pop_pause(PipBoyPauseReason reason)
{
    int i;
    if (reason <= PIPBOY_PAUSE_NONE || reason >= PIPBOY_PAUSE_REASON_COUNT)
        return;
    for (i = s_depth - 1; i >= 0; --i)
    {
        if (s_stack[i] != reason)
            continue;
        /* Shift the entries above the removed one down by one.  This keeps
         * the order of the remaining reasons. */
        for (; i + 1 < s_depth; ++i)
            s_stack[i] = s_stack[i + 1];
        --s_depth;
        return;
    }
}

int game_pause_depth(PipBoyPauseReason reason)
{
    int i, n = 0;
    for (i = 0; i < s_depth; ++i)
        if (s_stack[i] == reason)
            ++n;
    return n;
}

void game_pause_reset(void)
{
    s_depth = 0;
}
