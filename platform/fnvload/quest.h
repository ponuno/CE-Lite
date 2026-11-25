/* Minimal quest engine.
 *
 * The converter does not carry QUST records, so the slice ships a small
 * hand-authored quest set tied to the Goodsprings area.  Each quest is a list
 * of objectives with a trigger and a count; gameplay calls the note_* hooks
 * and the engine advances the stage and completes the quest.
 *
 * The module is platform-neutral and owns no UI: quest_sync() pushes the
 * state into GameState (which the save and the Pip-Boy read) and the Pip-Boy
 * DATA tab renders it.
 */
#ifndef FNVLOAD_QUEST_H
#define FNVLOAD_QUEST_H

#include "pipboy_types.h"

#ifdef __cplusplus
extern "C" {
#endif

#define QUEST_MAX 8
#define QUEST_MAX_OBJECTIVES 4
#define QUEST_TITLE_MAX 32
#define QUEST_TEXT_MAX 48
#define QUEST_LOCATION_MAX 24

typedef enum QuestTrigger
{
    QUEST_TRIGGER_KILL = 0,   /* target = actor base FormID, 0 = any */
    QUEST_TRIGGER_KILL_CREATURE, /* like KILL, but only non-humanoid actors */
    QUEST_TRIGGER_TALK,       /* target = actor base FormID, 0 = any */
    QUEST_TRIGGER_ITEM,       /* target = item base FormID, 0 = any */
    QUEST_TRIGGER_DOOR,       /* target unused */
    QUEST_TRIGGER_VISIT,      /* target unused */
    QUEST_TRIGGER_COUNT
} QuestTrigger;

typedef struct QuestObjective
{
    char text[QUEST_TEXT_MAX];
    u8 trigger;
    u32 target;
    int needed;
    int progress;
    bool done;
} QuestObjective;

typedef struct Quest
{
    u32 form_id;
    char title[QUEST_TITLE_MAX];
    char location[QUEST_LOCATION_MAX];
    QuestObjective objectives[QUEST_MAX_OBJECTIVES];
    int objective_count;
    int stage;
    bool complete;
} Quest;

void quest_init(void);
void quest_clear(void);
int quest_count(void);
const Quest* quest_at(int index);
Quest* quest_find(u32 form_id);

/* Progress hooks.  Each returns the number of objectives that completed on
 * this call, so the caller can raise a notification. */
int quest_note_kill(u32 base_form_id);
/* Advances only the creature objectives.  game.c calls this for a non-humanoid
 * actor so "kill 3 creatures" does not complete on three settlers. */
int quest_note_kill_creature(u32 base_form_id);
int quest_note_talk(u32 base_form_id);
int quest_note_item(u32 base_form_id);
/* Advances the item objectives by ``count`` pickups (one per stack taken). */
int quest_note_items(int count);
int quest_note_door(void);
int quest_note_visit(void);

/* Pushes every quest into GameState so the save and the Pip-Boy see it. */
void quest_sync(void);

/* Restores the engine from the quest states the save loader put in GameState.
 * The save stores the number of completed objectives (stage), not partial
 * progress, so the objective in progress restarts at zero. */
void quest_apply_save(void);

#ifdef __cplusplus
}
#endif

#endif
