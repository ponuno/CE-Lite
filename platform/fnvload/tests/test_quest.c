/* Host unit tests for the quest engine.
 *
 *   make -C platform/fnvload/tests run
 */
#include <stdio.h>
#include <string.h>

#include "quest.h"
#include "game_state.h"
#include "save_format.h"
#include "pipboy_theme.h"

static int s_failures;
static int s_checks;

#define CHECK(cond) do { \
    ++s_checks; \
    if (!(cond)) { \
        ++s_failures; \
        printf("FAIL %s:%d: %s\n", __FILE__, __LINE__, #cond); \
    } \
} while (0)

#define QUEST_FIRST_STEPS 0x0010C001u
#define QUEST_PEST_CONTROL 0x0010C002u
#define QUEST_SUPPLY_RUN 0x0010C003u

/* game_state.c is linked so quest_sync() writes into the real GameState.  Its
 * UI side effects are stubbed here. */
void pipboy_notify(const char* text, u32 color, u32 frames)
{
    (void)text;
    (void)color;
    (void)frames;
}

void pipboy_data_visit(const char* name, int gx, int gy)
{
    (void)name;
    (void)gx;
    (void)gy;
}

void pipboy_data_log(const char* text, u32 frame)
{
    (void)text;
    (void)frame;
}

void pipboy_data_note_door(void)
{
}

const PipBoyTheme* pipboy_theme_current(void)
{
    static PipBoyTheme theme;
    return &theme;
}

static void test_init(void)
{
    quest_init();
    CHECK(quest_count() == 3);
    CHECK(quest_find(QUEST_FIRST_STEPS) != NULL);
    CHECK(quest_find(QUEST_PEST_CONTROL) != NULL);
    CHECK(quest_find(QUEST_SUPPLY_RUN) != NULL);
    CHECK(quest_find(0xDEADBEEFu) == NULL);
    CHECK(quest_find(0) == NULL);
    CHECK(quest_at(-1) == NULL);
    CHECK(quest_at(quest_count()) == NULL);

    CHECK(strcmp(quest_at(0)->title, "FIRST STEPS") == 0);
    CHECK(quest_at(0)->objective_count == 2);
    CHECK(quest_at(0)->stage == 0);
    CHECK(!quest_at(0)->complete);
    CHECK(quest_at(1)->objective_count == 1);
    CHECK(quest_at(1)->objectives[0].needed == 3);
    CHECK(quest_at(2)->objective_count == 2);
    CHECK(quest_at(2)->objectives[0].needed == 5);
}

static void test_visit_and_talk(void)
{
    Quest* q;
    quest_init();
    q = quest_find(QUEST_FIRST_STEPS);
    CHECK(q != NULL);

    CHECK(quest_note_visit() == 1);
    CHECK(q->objectives[0].done);
    CHECK(q->stage == 1);
    CHECK(!q->complete);

    /* A second visit must not double-count a finished objective. */
    CHECK(quest_note_visit() == 0);
    CHECK(q->stage == 1);

    CHECK(quest_note_talk(0x00012345u) == 1);
    CHECK(q->objectives[1].done);
    CHECK(q->stage == 2);
    CHECK(q->complete);
}

static void test_kill_counting(void)
{
    Quest* q;
    quest_init();
    q = quest_find(QUEST_PEST_CONTROL);
    CHECK(q != NULL);

    /* Killing people is not killing creatures: the generic hook must not
     * advance the creature objective. */
    CHECK(quest_note_kill(0x00011111u) == 0);
    CHECK(q->objectives[0].progress == 0);

    CHECK(quest_note_kill_creature(0x00011111u) == 0);
    CHECK(q->objectives[0].progress == 1);
    CHECK(!q->objectives[0].done);
    CHECK(quest_note_kill_creature(0x00011112u) == 0);
    CHECK(q->objectives[0].progress == 2);
    CHECK(quest_note_kill_creature(0x00011113u) == 1);
    CHECK(q->objectives[0].done);
    CHECK(q->complete);
    CHECK(q->stage == 1);

    /* A completed quest ignores further kills. */
    CHECK(quest_note_kill_creature(0x00011114u) == 0);
    CHECK(q->objectives[0].progress == 3);
}

static void test_item_counting(void)
{
    Quest* q;
    int i;
    quest_init();
    q = quest_find(QUEST_SUPPLY_RUN);
    CHECK(q != NULL);

    for (i = 0; i < 4; ++i)
        CHECK(quest_note_item(0x00004241u) == 0);
    CHECK(q->objectives[0].progress == 4);
    CHECK(!q->objectives[0].done);
    CHECK(quest_note_item(0x00004241u) == 1);
    CHECK(q->objectives[0].done);
    CHECK(!q->complete);
    CHECK(quest_note_door() == 1);
    CHECK(q->complete);

    /* The batch form advances once per stack, so a container with three
     * stacks counts as three items. */
    quest_init();
    q = quest_find(QUEST_SUPPLY_RUN);
    CHECK(q != NULL);
    CHECK(quest_note_items(3) == 0);
    CHECK(q->objectives[0].progress == 3);
    CHECK(quest_note_items(2) == 1);
    CHECK(q->objectives[0].done);
}

static void test_sync(void)
{
    const SaveQuestState* s;
    quest_init();
    game_state_init();
    game_state_quests_clear();

    quest_note_visit();
    quest_note_kill_creature(1);
    quest_sync();

    s = game_state_quest_find(QUEST_FIRST_STEPS);
    CHECK(s != NULL);
    CHECK(s->stage == 1);
    CHECK((s->flags & SAVE_QUEST_ACTIVE) != 0);
    CHECK((s->flags & SAVE_QUEST_COMPLETED) == 0);

    s = game_state_quest_find(QUEST_PEST_CONTROL);
    CHECK(s != NULL);
    CHECK(s->stage == 0);

    /* Finish PEST CONTROL and re-sync: the completed flag must appear. */
    quest_note_kill_creature(2);
    quest_note_kill_creature(3);
    quest_sync();
    s = game_state_quest_find(QUEST_PEST_CONTROL);
    CHECK(s != NULL);
    CHECK(s->stage == 1);
    CHECK((s->flags & SAVE_QUEST_COMPLETED) != 0);
}

static void test_apply_save(void)
{
    Quest* q;
    quest_init();
    game_state_init();
    game_state_quests_clear();

    /* The save says FIRST STEPS is done and PEST CONTROL has no completed
     * objective yet. */
    game_state_quest_set(QUEST_FIRST_STEPS, 2,
                         SAVE_QUEST_ACTIVE | SAVE_QUEST_COMPLETED);
    game_state_quest_set(QUEST_PEST_CONTROL, 0, SAVE_QUEST_ACTIVE);
    quest_apply_save();

    q = quest_find(QUEST_FIRST_STEPS);
    CHECK(q != NULL);
    CHECK(q->stage == 2);
    CHECK(q->complete);
    CHECK(q->objectives[0].done);
    CHECK(q->objectives[1].done);

    q = quest_find(QUEST_PEST_CONTROL);
    CHECK(q != NULL);
    CHECK(q->stage == 0);
    CHECK(!q->complete);
    CHECK(!q->objectives[0].done);
    CHECK(q->objectives[0].progress == 0);

    /* A corrupt or newer stage must not index past the authored objectives. */
    game_state_quest_set(QUEST_PEST_CONTROL, 99, SAVE_QUEST_ACTIVE);
    quest_apply_save();
    q = quest_find(QUEST_PEST_CONTROL);
    CHECK(q->stage == 1);
    CHECK(q->complete);
    CHECK(q->objectives[0].done);
}

static void test_clear(void)
{
    quest_init();
    CHECK(quest_count() == 3);
    quest_clear();
    CHECK(quest_count() == 0);
    CHECK(quest_at(0) == NULL);
    /* Hooks on an empty set are no-ops, not crashes. */
    CHECK(quest_note_kill(1) == 0);
    CHECK(quest_note_visit() == 0);
    quest_sync();
}

int main(void)
{
    test_init();
    test_visit_and_talk();
    test_kill_counting();
    test_item_counting();
    test_sync();
    test_apply_save();
    test_clear();
    printf("%d checks, %d failed\n", s_checks, s_failures);
    return s_failures == 0 ? 0 : 1;
}
