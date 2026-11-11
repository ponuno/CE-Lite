/* Pip-Boy mode / tab / modal stack.  Platform-neutral so it can be unit
 * tested on a host.  The renderer and input router live in pipboy.c. */
#ifndef PIPBOY_STATE_H
#define PIPBOY_STATE_H

#include "pipboy_types.h"
#include "game_pause.h"

#ifdef __cplusplus
extern "C" {
#endif

typedef enum PipBoyMode
{
    PIPBOY_MODE_LIVE = 0,
    PIPBOY_MODE_INVENTORY,
    PIPBOY_MODE_SETTINGS
} PipBoyMode;

typedef enum PipBoyTab
{
    PIPBOY_TAB_STAT = 0,
    PIPBOY_TAB_ITEMS,
    PIPBOY_TAB_DATA,
    PIPBOY_TAB_MAP,
    PIPBOY_TAB_COUNT
} PipBoyTab;

#define PIPBOY_MODAL_MAX 4

void pipboy_state_reset(void);
PipBoyMode pipboy_state_mode(void);
PipBoyTab pipboy_state_tab(void);
/* The tab that was selected before the first modal opened. */
PipBoyTab pipboy_state_live_tab(void);
void pipboy_state_set_tab(PipBoyTab tab);
/* dir = +1 next, -1 previous; wraps. */
void pipboy_state_next_tab(int dir);

/* Push a modal and its pause reason.  Returns false when the same modal is
 * already on top (opening it twice must not corrupt the pause stack). */
bool pipboy_state_open(PipBoyMode mode);
/* Pop the top modal and its pause reason.  Returns false when no modal is
 * open.  Closing the last modal restores the live tab. */
bool pipboy_state_close(void);
int pipboy_state_depth(void);
/* index 0 is the bottom-most modal. */
PipBoyMode pipboy_state_modal(int index);

#ifdef __cplusplus
}
#endif

#endif
