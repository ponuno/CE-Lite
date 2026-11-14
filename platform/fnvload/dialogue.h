/* NPC conversations on the lower screen.
 *
 * The original game puts the whole conversation on the Pip-Boy screen: the
 * speaker's line at the top, the numbered replies under it, and the world
 * keeps running behind the top screen.  This module owns that conversation
 * state and its renderer; it is platform-neutral so the host tests can drive
 * it without libctru.
 *
 * The tree is built from the NPC's flags rather than from the game's DIAL
 * records: the converter does not carry dialogue topics yet, so the replies
 * are a small hand-written set that matches the tone of each archetype
 * (settler, trader, guard, hostile). */
#ifndef FNVLOAD_DIALOGUE_H
#define FNVLOAD_DIALOGUE_H

#include "pipboy_types.h"

#ifdef __cplusplus
extern "C" {
#endif

#define DIALOGUE_MAX_NODES 16
#define DIALOGUE_MAX_CHOICES 4
#define DIALOGUE_TEXT_MAX 224
#define DIALOGUE_CHOICE_MAX 96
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

typedef struct DialogueNode
{
    char text[DIALOGUE_TEXT_MAX];
    int choice_count;
    char choices[DIALOGUE_MAX_CHOICES][DIALOGUE_CHOICE_MAX];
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
/* Build the conversation for this actor and make it active.  Returns false
 * when the actor cannot talk (dead, or no name). */
bool dialogue_open(const DialogueActor* actor);
void dialogue_close(void);
bool dialogue_active(void);
const Dialogue* dialogue_current(void);
/* D-pad up/down moves the selection, A confirms, B ends the conversation.
 * Returns the action of the confirmed reply, or NONE. */
DialogueAction dialogue_input(u32 down);
/* Jump to a node (used by the caller after an action, e.g. a trade screen). */
void dialogue_goto(int node);
/* Append a line to the current node's text, for results the caller produces
 * (a trade summary, a heal confirmation). */
void dialogue_append(const char* text);

/* Render the conversation into the lower-screen framebuffer.  Uses the
 * Pip-Boy palette so it matches the rest of the bottom screen. */
void dialogue_draw(u8* framebuffer);

#ifdef __cplusplus
}
#endif

#endif
