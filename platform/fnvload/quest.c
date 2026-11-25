/* Minimal quest engine.  See quest.h for the contract. */

#include <stdio.h>
#include <string.h>

#include "quest.h"
#include "game_state.h"
#include "save_format.h"

static Quest s_quests[QUEST_MAX];
static int s_count;

static void copy_text(char* dst, size_t size, const char* src)
{
    size_t i = 0;
    if (!src)
    {
        dst[0] = '\0';
        return;
    }
    for (; i + 1 < size && src[i]; ++i)
        dst[i] = src[i];
    dst[i] = '\0';
}

static QuestObjective* add_objective(Quest* q, const char* text, u8 trigger,
                                     u32 target, int needed)
{
    QuestObjective* o;
    if (q->objective_count >= QUEST_MAX_OBJECTIVES)
        return NULL;
    o = &q->objectives[q->objective_count++];
    memset(o, 0, sizeof *o);
    copy_text(o->text, sizeof o->text, text);
    o->trigger = trigger;
    o->target = target;
    o->needed = needed > 0 ? needed : 1;
    return o;
}

static Quest* add_quest(u32 form_id, const char* title, const char* location)
{
    Quest* q;
    if (s_count >= QUEST_MAX)
        return NULL;
    q = &s_quests[s_count++];
    memset(q, 0, sizeof *q);
    q->form_id = form_id;
    copy_text(q->title, sizeof q->title, title);
    copy_text(q->location, sizeof q->location, location);
    return q;
}

void quest_init(void)
{
    Quest* q;

    memset(s_quests, 0, sizeof s_quests);
    s_count = 0;

    /* 1. The opening errand: look around and talk to somebody. */
    q = add_quest(0x0010C001u, "FIRST STEPS", "GOODSPRINGS");
    if (q)
    {
        add_objective(q, "VISIT A CELL", QUEST_TRIGGER_VISIT, 0, 1);
        add_objective(q, "TALK TO A LOCAL", QUEST_TRIGGER_TALK, 0, 1);
    }

    /* 2. Clear the creatures out of the ruins.  The trigger is creature-only:
     * killing townsfolk must not complete it. */
    q = add_quest(0x0010C002u, "PEST CONTROL", "GOODSPRINGS");
    if (q)
        add_objective(q, "KILL 3 CREATURES", QUEST_TRIGGER_KILL_CREATURE, 0, 3);

    /* 3. Scavenge and move on. */
    q = add_quest(0x0010C003u, "SUPPLY RUN", "HIGHWAY 95");
    if (q)
    {
        add_objective(q, "PICK UP 5 ITEMS", QUEST_TRIGGER_ITEM, 0, 5);
        add_objective(q, "USE A DOOR", QUEST_TRIGGER_DOOR, 0, 1);
    }
}

void quest_clear(void)
{
    s_count = 0;
}

int quest_count(void)
{
    return s_count;
}

const Quest* quest_at(int index)
{
    if (index < 0 || index >= s_count)
        return NULL;
    return &s_quests[index];
}

Quest* quest_find(u32 form_id)
{
    int i;
    if (form_id == 0)
        return NULL;
    for (i = 0; i < s_count; ++i)
        if (s_quests[i].form_id == form_id)
            return &s_quests[i];
    return NULL;
}

/* Advances every matching objective.  Returns how many completed. */
static int note(u8 trigger, u32 target)
{
    int i, j, completed = 0;
    for (i = 0; i < s_count; ++i)
    {
        Quest* q = &s_quests[i];
        if (q->complete)
            continue;
        for (j = 0; j < q->objective_count; ++j)
        {
            QuestObjective* o = &q->objectives[j];
            if (o->done || o->trigger != trigger)
                continue;
            /* A zero target matches anything; otherwise the base FormID has
             * to be the one the objective names. */
            if (o->target != 0 && target != 0 && o->target != target)
                continue;
            if (o->progress < o->needed)
                ++o->progress;
            if (o->progress >= o->needed)
            {
                o->done = true;
                ++completed;
            }
        }
        /* The stage is the number of finished objectives, so the Pip-Boy can
         * show progress without a second counter. */
        q->stage = 0;
        for (j = 0; j < q->objective_count; ++j)
            if (q->objectives[j].done)
                ++q->stage;
        if (q->stage >= q->objective_count && q->objective_count > 0)
            q->complete = true;
    }
    return completed;
}

int quest_note_kill(u32 base_form_id)
{
    return note(QUEST_TRIGGER_KILL, base_form_id);
}

int quest_note_kill_creature(u32 base_form_id)
{
    return note(QUEST_TRIGGER_KILL_CREATURE, base_form_id);
}

int quest_note_talk(u32 base_form_id)
{
    return note(QUEST_TRIGGER_TALK, base_form_id);
}

int quest_note_item(u32 base_form_id)
{
    return note(QUEST_TRIGGER_ITEM, base_form_id);
}

int quest_note_items(int count)
{
    int i, completed = 0;
    for (i = 0; i < count; ++i)
        completed += note(QUEST_TRIGGER_ITEM, 0);
    return completed;
}

int quest_note_door(void)
{
    return note(QUEST_TRIGGER_DOOR, 0);
}

int quest_note_visit(void)
{
    return note(QUEST_TRIGGER_VISIT, 0);
}

void quest_sync(void)
{
    int i;
    for (i = 0; i < s_count; ++i)
    {
        const Quest* q = &s_quests[i];
        u32 flags = SAVE_QUEST_ACTIVE;
        if (q->complete)
            flags |= SAVE_QUEST_COMPLETED;
        game_state_quest_set(q->form_id, q->stage, flags);
    }
}

void quest_apply_save(void)
{
    int i, j;
    for (i = 0; i < s_count; ++i)
    {
        Quest* q = &s_quests[i];
        const SaveQuestState* saved = game_state_quest_find(q->form_id);
        int done;
        if (!saved)
            continue;
        /* stage is the number of finished objectives.  Clamp it so a corrupt
         * or future save cannot index past the authored list. */
        done = saved->stage;
        if (done < 0)
            done = 0;
        if (done > q->objective_count)
            done = q->objective_count;
        q->stage = done;
        q->complete = (saved->flags & SAVE_QUEST_COMPLETED) != 0 ||
                      (q->objective_count > 0 && done >= q->objective_count);
        for (j = 0; j < q->objective_count; ++j)
        {
            q->objectives[j].done = j < done;
            q->objectives[j].progress = j < done ? q->objectives[j].needed : 0;
        }
    }
}
