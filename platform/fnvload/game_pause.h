/* Explicit pause reasons for the Pip-Boy / simulation contract.
 *
 * A single boolean is not enough: the inventory can be open while the settings
 * screen is pushed on top of it, and a future dialogue/death reason must be
 * able to nest without corrupting the state.  The implementation keeps a small
 * stack; game_is_paused() is true while the stack is non-empty.
 */
#ifndef FNVLOAD_GAME_PAUSE_H
#define FNVLOAD_GAME_PAUSE_H

#include <stdbool.h>

#ifdef __cplusplus
extern "C" {
#endif

typedef enum PipBoyPauseReason
{
    PIPBOY_PAUSE_NONE = 0,
    PIPBOY_PAUSE_INVENTORY,
    PIPBOY_PAUSE_SETTINGS,
    PIPBOY_PAUSE_DIALOGUE,
    PIPBOY_PAUSE_DEAD,
    PIPBOY_PAUSE_REASON_COUNT
} PipBoyPauseReason;

/* The top-screen UI and the gameplay loop share the same pause stack.  These
 * aliases keep the implementation prompt's names available without creating a
 * second pause state. */
typedef PipBoyPauseReason GamePauseReason;
#define GAME_PAUSE_NONE      PIPBOY_PAUSE_NONE
#define GAME_PAUSE_INVENTORY PIPBOY_PAUSE_INVENTORY
#define GAME_PAUSE_SETTINGS  PIPBOY_PAUSE_SETTINGS
#define GAME_PAUSE_DIALOGUE  PIPBOY_PAUSE_DIALOGUE
#define GAME_PAUSE_DEAD      PIPBOY_PAUSE_DEAD

/* True while at least one reason is active. */
bool game_is_paused(void);
/* The most recently pushed reason, or PIPBOY_PAUSE_NONE. */
PipBoyPauseReason game_pause_reason(void);
/* Push a reason.  Pushing the same reason twice is allowed and needs two
 * pops; the stack depth is bounded and extra pushes are ignored. */
void game_push_pause(PipBoyPauseReason reason);
/* Remove the top-most occurrence of this reason, leaving other reasons
 * untouched.  Popping a reason that is not active is a no-op. */
void game_pop_pause(PipBoyPauseReason reason);
/* Number of active entries for one reason (for tests and diagnostics). */
int game_pause_depth(PipBoyPauseReason reason);
/* Clear the whole stack (load/new-game/tests). */
void game_pause_reset(void);

#ifdef __cplusplus
}
#endif

#endif
