/* Host unit tests for the NPC conversation tree and its renderer.
 *
 *   make -C platform/fnvload/tests run
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "dialogue.h"
#include "gameplay.h"
#include "pipboy_types.h"

static int s_failures;
static int s_checks;

#define CHECK(cond) do { \
    ++s_checks; \
    if (!(cond)) { \
        ++s_failures; \
        printf("FAIL %s:%d: %s\n", __FILE__, __LINE__, #cond); \
    } \
} while (0)

static DialogueActor settler(void)
{
    DialogueActor a;
    memset(&a, 0, sizeof a);
    a.name = "GSEasyPete";
    a.friendly = true;
    a.health = 100;
    a.max_health = 100;
    a.caps = 250;
    return a;
}

static void test_open(void)
{
    DialogueActor a = settler();
    dialogue_reset();
    CHECK(!dialogue_active());
    CHECK(dialogue_open(&a));
    CHECK(dialogue_active());
    CHECK(strcmp(dialogue_current()->speaker, "GSEasyPete") == 0);
    CHECK(dialogue_current()->current == 0);
    CHECK(dialogue_current()->selected == 0);
    CHECK(dialogue_current()->nodes[0].choice_count >= 2);
    dialogue_close();
    CHECK(!dialogue_active());
}

static void test_dead_and_nameless(void)
{
    DialogueActor a = settler();
    a.dead = true;
    CHECK(!dialogue_open(&a));
    CHECK(!dialogue_active());

    a = settler();
    a.name = "";
    CHECK(!dialogue_open(&a));

    CHECK(!dialogue_open(NULL));
}

static void test_navigation(void)
{
    DialogueActor a = settler();
    int first;
    CHECK(dialogue_open(&a));
    first = dialogue_current()->selected;
    CHECK(dialogue_input(KEY_DDOWN) == DIALOGUE_ACTION_NONE);
    CHECK(dialogue_current()->selected != first);
    CHECK(dialogue_input(KEY_DUP) == DIALOGUE_ACTION_NONE);
    CHECK(dialogue_current()->selected == first);
    /* Wrapping backwards from the first reply lands on the last one. */
    CHECK(dialogue_input(KEY_DUP) == DIALOGUE_ACTION_NONE);
    CHECK(dialogue_current()->selected ==
          dialogue_current()->nodes[0].choice_count - 1);
    dialogue_close();
}

static void test_lore_branch(void)
{
    DialogueActor a = settler();
    int start;
    CHECK(dialogue_open(&a));
    start = dialogue_current()->current;
    /* The first reply is the lore branch. */
    CHECK(dialogue_input(KEY_A) == DIALOGUE_ACTION_NONE);
    CHECK(dialogue_active());
    CHECK(dialogue_current()->current != start);
    CHECK(dialogue_current()->nodes[dialogue_current()->current].text[0] != 0);
    dialogue_close();
}

static void test_end_reply(void)
{
    DialogueActor a = settler();
    int i, last;
    CHECK(dialogue_open(&a));
    last = dialogue_current()->nodes[0].choice_count - 1;
    for (i = 0; i < last; ++i)
        dialogue_input(KEY_DDOWN);
    CHECK(dialogue_current()->selected == last);
    CHECK(dialogue_input(KEY_A) == DIALOGUE_ACTION_END);
    CHECK(!dialogue_active());
}

static void test_b_closes(void)
{
    DialogueActor a = settler();
    CHECK(dialogue_open(&a));
    CHECK(dialogue_input(KEY_B) == DIALOGUE_ACTION_END);
    CHECK(!dialogue_active());
}

static void test_trader_has_trade(void)
{
    DialogueActor a = settler();
    int i, found = 0;
    a.trader = true;
    CHECK(dialogue_open(&a));
    for (i = 0; i < dialogue_current()->nodes[0].choice_count; ++i)
        if (dialogue_current()->nodes[0].action[i] == DIALOGUE_ACTION_TRADE)
            found = 1;
    CHECK(found);
    dialogue_close();
}

static void test_hurt_offers_heal(void)
{
    DialogueActor a = settler();
    int i, found = 0;
    a.health = 40;
    CHECK(dialogue_open(&a));
    for (i = 0; i < dialogue_current()->nodes[0].choice_count; ++i)
        if (dialogue_current()->nodes[0].action[i] == DIALOGUE_ACTION_HEAL)
            found = 1;
    CHECK(found);
    dialogue_close();

    /* A healthy NPC is not offered a heal. */
    a = settler();
    found = 0;
    CHECK(dialogue_open(&a));
    for (i = 0; i < dialogue_current()->nodes[0].choice_count; ++i)
        if (dialogue_current()->nodes[0].action[i] == DIALOGUE_ACTION_HEAL)
            found = 1;
    CHECK(!found);
    dialogue_close();
}

static void test_hostile_offers_attack(void)
{
    DialogueActor a = settler();
    int i, found = 0;
    a.hostile = true;
    CHECK(dialogue_open(&a));
    for (i = 0; i < dialogue_current()->nodes[0].choice_count; ++i)
        if (dialogue_current()->nodes[0].action[i] == DIALOGUE_ACTION_ATTACK)
            found = 1;
    CHECK(found);
    dialogue_close();
}

static void test_guard_greeting(void)
{
    DialogueActor a = settler();
    a.guard = true;
    CHECK(dialogue_open(&a));
    CHECK(strstr(dialogue_current()->nodes[0].text, "Move along") != NULL);
    dialogue_close();
}

static void test_append(void)
{
    DialogueActor a = settler();
    size_t before;
    CHECK(dialogue_open(&a));
    before = strlen(dialogue_current()->nodes[0].text);
    dialogue_append("You are carrying 250 caps.");
    CHECK(strlen(dialogue_current()->nodes[0].text) > before);
    CHECK(strstr(dialogue_current()->nodes[0].text, "250 caps") != NULL);
    /* Appending to a closed conversation is a no-op. */
    dialogue_close();
    dialogue_append("ignored");
    CHECK(!dialogue_active());
}

static void test_goto(void)
{
    DialogueActor a = settler();
    CHECK(dialogue_open(&a));
    dialogue_goto(1);
    CHECK(dialogue_current()->current == 1);
    CHECK(dialogue_current()->selected == 0);
    /* Out-of-range nodes are ignored. */
    dialogue_goto(99);
    CHECK(dialogue_current()->current == 1);
    dialogue_goto(-1);
    CHECK(dialogue_current()->current == 1);
    dialogue_close();
}

static void test_draw(void)
{
    static u8 framebuffer[320 * 240 * 3];
    DialogueActor a = settler();
    /* Drawing with no conversation must not touch the buffer. */
    memset(framebuffer, 0x5A, sizeof framebuffer);
    dialogue_reset();
    dialogue_draw(framebuffer);
    CHECK(framebuffer[0] == 0x5A);

    CHECK(dialogue_open(&a));
    memset(framebuffer, 0, sizeof framebuffer);
    dialogue_draw(framebuffer);
    /* The renderer clears to the theme background and draws text, so the
     * buffer must not stay uniformly zero. */
    {
        size_t i;
        int nonzero = 0;
        for (i = 0; i < sizeof framebuffer; ++i)
            if (framebuffer[i] != 0)
            {
                nonzero = 1;
                break;
            }
        CHECK(nonzero);
    }
    dialogue_close();
}

static bool real_base_form(void* user, uint32_t form, uint32_t* out)
{
    (void)user;
    if (form == 0x00104E85u || form == 0x00104E84u)
    {
        *out = 0x00104E84u;   /* GSSunnySmiles */
        return true;
    }
    return false;
}

/* Optional end-to-end conversation against the real pack.  This is the only
 * test that exercises the live dialogue path in dialogue.c: open -> advance ->
 * choose -> quest script.  CI skips it; the release check sets the env var. */
static void test_real_pack(void)
{
    const char* path = getenv("G6M_REAL_PACK");
    if (!path || !path[0]) return;
    CHECK(gameplay_load(path));
    if (!gameplay_loaded())
    {
        printf("real dialogue: load failed: %s\n", gameplay_error());
        return;
    }
    GmpWorld world;
    memset(&world, 0, sizeof world);
    world.ref_base_form = real_base_form;
    gameplay_set_world(&world);

    DialogueActor actor;
    memset(&actor, 0, sizeof actor);
    actor.name = "Sunny Smiles";
    actor.form_id = 0x00104E85u;
    actor.base_form_id = 0x00104E84u;
    actor.friendly = true;
    actor.health = 100;
    actor.max_health = 100;

    CHECK(dialogue_open(&actor));
    printf("real dialogue: %s\n", dialogue_current()->nodes[0].text);
    CHECK(strlen(dialogue_current()->nodes[0].text) > 0);
    for (int i = 0; i < 20 && gameplay_dialogue_active() &&
                    gameplay_dialogue_choice_count() == 0; ++i)
        dialogue_input(KEY_A);
    int choices = dialogue_current()->nodes[0].choice_count;
    printf("real dialogue choices: %d\n", choices);
    for (int i = 0; i < choices; ++i)
        printf("  [%d] %s\n", i, dialogue_current()->nodes[0].choices[i]);
    CHECK(choices > 0);

    int select = -1;
    for (int i = 0; i < choices; ++i)
        if (strstr(dialogue_current()->nodes[0].choices[i], "Doc Mitchell"))
            select = i;
    if (select >= 0)
    {
        for (int i = 0; i < select; ++i) dialogue_input(KEY_DDOWN);
        dialogue_input(KEY_A);
        printf("real dialogue after choice: %s\n",
               dialogue_current()->nodes[0].text);
        CHECK(strlen(dialogue_current()->nodes[0].text) > 0);
        CHECK(gameplay_quest_running(0x0010A214));   /* VCG02 started */
    }
    dialogue_close();
    gameplay_unload();
}

int main(void)
{
    test_open();
    test_dead_and_nameless();
    test_navigation();
    test_lore_branch();
    test_end_reply();
    test_b_closes();
    test_trader_has_trade();
    test_hurt_offers_heal();
    test_hostile_offers_attack();
    test_guard_greeting();
    test_append();
    test_goto();
    test_draw();
    test_real_pack();
    printf("test_dialogue: %d checks, %d failures\n", s_checks, s_failures);
    return s_failures ? 1 : 0;
}
