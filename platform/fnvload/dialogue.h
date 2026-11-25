/* NPC conversations on the lower screen.
 *
 * The original game puts the whole conversation on the Pip-Boy screen: the
 * speaker's line at the top, the numbered replies under it, and the world
 * keeps running behind the top screen.  This module owns that conversation
 * state and its renderer; it is platform-neutral so the host tests can drive
 * it without libctru.
 *
 * An imported conversation (G6M dialogue) is the normal mode: the line and
 * replies point into the loaded pack, so no text is copied or truncated.
 * A live node keeps the full reply list (up to DIALOGUE_MAX_CHOICES) while the
 * renderer shows a scrollable window.  The hand-written tree is a diagnostic
 * fallback for builds without a pack.
 *
 * Reading and confirming are separate inputs: L/R page the speaker's line,
 * D-pad moves the reply selection, A confirms, B leaves. */
#ifndef FNVLOAD_DIALOGUE_H
#define FNVLOAD_DIALOGUE_H

#include "pipboy_types.h"

#ifdef __cplusplus
extern "C" {
#endif

#define DIALOGUE_MAX_NODES 16
/* Must cover the longest TCLT list the pack carries.  The Goodsprings closure
 * has replies with 17 player links; the runtime keeps a hard ceiling and
 * reports when the pack exceeds it instead of silently dropping choices. */
#define DIALOGUE_MAX_CHOICES 32
#define DIALOGUE_TEXT_MAX 512
#define DIALOGUE_STATUS_MAX 96
#define DIALOGUE_SPEAKER_MAX 32

/* What confirming a reply does.  NONE means "go to the next node". */
typedef enum DialogueAction
{
    DIALOGUE_ACTION_NONE = 0,
    DIALOGUE_ACTION_END,
    DIALOGUE_ACTION_TRADE,
    DIALOGUE_ACTION_HEAL,
    DIALOGUE_ACTION_ATTACK,
    DIALOGUE_ACTION_INFO
} DialogueAction;

/* Optional platform voice.  dialogue.c calls play() when a new imported line
 * is shown and stop() when the line is dismissed or the conversation ends.
 * The callback owns the decoder and must never block the UI. */
typedef struct DialogueVoiceHooks
{
    void* user;
    void (*play)(void* user, u32 info_form, int response);
    void (*stop)(void* user);
} DialogueVoiceHooks;

typedef struct DialogueNode
{
    /* Fallback text and caller-appended results.  An imported line is not
     * copied here; ``external_text`` points into the gameplay pack. */
    char text[DIALOGUE_TEXT_MAX];
    const char* external_text;
    int choice_count;
    /* Points at static literals (fallback tree) or pack strings (live). */
    const char* choices[DIALOGUE_MAX_CHOICES];
    int next[DIALOGUE_MAX_CHOICES];         /* node index, -1 = stay */
    DialogueAction action[DIALOGUE_MAX_CHOICES];
} DialogueNode;

typedef struct Dialogue
{
    bool active;
    /* A live conversation is driven by the imported G6M dialogue; nodes[0]
     * is rebuilt from the current line and choices every step.  Without a
     * pack the hand-written tree is the fallback (diagnostic only). */
    bool live;
    char speaker[DIALOGUE_SPEAKER_MAX];
    int node_count;
    DialogueNode nodes[DIALOGUE_MAX_NODES];
    int current;
    int selected;
    /* First visible reply in the full list; kept so selection can move past
     * the first screenful without hiding the selected row. */
    int choice_scroll;
    /* First wrapped line of the speaker's line shown on screen. */
    int text_page;
    /* Last layout values, published for input and the host tests. */
    int text_page_count;
    int visible_first;
    int visible_count;
    int visible_last;
    /* Honest degraded state: an imported script command was unsupported or
     * failed, or the pack exceeded a runtime ceiling.  The conversation still
     * shows the original line, but the UI says the effect did not run. */
    bool degraded;
    char status[DIALOGUE_STATUS_MAX];
    /* Set by dialogue_input() when the player confirms a reply that has an
     * action; the caller performs it and clears it. */
    DialogueAction pending;
} Dialogue;

/* What the caller knows about the NPC.  Kept as plain values so this header
 * does not depend on npc.h. */
typedef struct DialogueActor
{
    const char* name;
    /* Placed reference and base form.  Required for an imported conversation:
     * conditions run on the reference, the base form selects the replies. */
    u32 form_id;
    u32 base_form_id;
    bool hostile;
    bool dead;
    bool trader;
    bool guard;
    bool friendly;
    int health;
    int max_health;
    int caps;
} DialogueActor;

void dialogue_reset(void);
/* Install (or clear, with NULL) the voice hooks.  The hooks are not reset by
 * dialogue_reset(); they belong to the platform, not to one conversation. */
void dialogue_set_voice_hooks(const DialogueVoiceHooks* hooks);
/* Build the conversation for this actor and make it active.  Returns false
 * when the actor cannot talk (dead, or no name). */
bool dialogue_open(const DialogueActor* actor);
void dialogue_close(void);
bool dialogue_active(void);
const Dialogue* dialogue_current(void);
/* D-pad up/down moves the selection, L/R page the speaker's line, A
 * confirms, B ends the conversation.  Returns the action of the confirmed
 * reply, or NONE. */
DialogueAction dialogue_input(u32 down);
/* Jump to a node (used by the caller after an action, e.g. a trade screen). */
void dialogue_goto(int node);
/* Append a line to the current node's text, for results the caller produces
 * (a trade summary, a heal confirmation).  In live mode this copies the
 * imported line into the bounded buffer first; a truncation is reported
 * instead of being silent. */
void dialogue_append(const char* text);

/* Public view used by the renderer and the tests. */
const char* dialogue_text(const DialogueNode* node);
const char* dialogue_choice_text(const DialogueNode* node, int index);
/* Recompute the visible window after the caller changed the selection or the
 * terminal was resized (the size is fixed today, kept explicit for tests). */
void dialogue_layout_update(void);
int dialogue_text_page_count(void);
int dialogue_text_page(void);
int dialogue_visible_first(void);
int dialogue_visible_count(void);
/* Mark the conversation degraded with a human-readable reason. */
void dialogue_note_error(const char* message);

/* Render the conversation into the lower-screen framebuffer.  Uses the
 * Pip-Boy palette so it matches the rest of the bottom screen. */
void dialogue_draw(u8* framebuffer);

#ifdef __cplusplus
}
#endif

#endif
