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
#include "script_host.h"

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
    CHECK(dialogue_text(&dialogue_current()->nodes[dialogue_current()->current])
              [0] != 0);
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
    CHECK(strstr(dialogue_text(&dialogue_current()->nodes[0]), "Move along")
          != NULL);
    dialogue_close();
}

static void test_append(void)
{
    DialogueActor a = settler();
    size_t before;
    CHECK(dialogue_open(&a));
    before = strlen(dialogue_text(&dialogue_current()->nodes[0]));
    dialogue_append("You are carrying 250 caps.");
    CHECK(strlen(dialogue_text(&dialogue_current()->nodes[0])) > before);
    CHECK(strstr(dialogue_text(&dialogue_current()->nodes[0]), "250 caps")
          != NULL);
    /* Appending to a closed conversation is a no-op. */
    dialogue_close();
    dialogue_append("ignored");
    CHECK(!dialogue_active());
}

static void test_long_text_pages(void)
{
    static u8 framebuffer[320 * 240 * 3];
    DialogueActor a = settler();
    char long_text[430];
    int i;
    CHECK(dialogue_open(&a));
    /* A settler's greeting is short: one page. */
    CHECK(dialogue_text_page_count() == 1);
    for (i = 0; i < (int)sizeof long_text - 1; ++i)
        long_text[i] = (i % 11 == 10) ? ' ' : (char)('a' + (i % 26));
    long_text[sizeof long_text - 1] = 0;
    memcpy(long_text, "Long ", 5);
    dialogue_append(long_text);
    CHECK(dialogue_text_page_count() > 1);
    CHECK(dialogue_text_page() == 0);
    CHECK(dialogue_input(KEY_DRIGHT) == DIALOGUE_ACTION_NONE);
    CHECK(dialogue_text_page() == 1);
    while (dialogue_text_page() + 1 < dialogue_text_page_count())
        dialogue_input(KEY_DRIGHT);
    CHECK(dialogue_input(KEY_DRIGHT) == DIALOGUE_ACTION_NONE);
    CHECK(dialogue_text_page() == dialogue_text_page_count() - 1);
    CHECK(dialogue_input(KEY_DLEFT) == DIALOGUE_ACTION_NONE);
    CHECK(dialogue_text_page() == dialogue_text_page_count() - 2);
    /* Paging never confirms a reply. */
    CHECK(dialogue_active());
    memset(framebuffer, 0, sizeof framebuffer);
    dialogue_draw(framebuffer);
    dialogue_close();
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
    CHECK(!dialogue_current()->degraded);
    dialogue_close();
}

/* --- synthetic pack: 3 response lines, a 700-character line, 17 links --- */

typedef struct Fixture
{
    const char* strings[96];
    int string_count;
} Fixture;

static int fixture_string(Fixture* f, const char* text)
{
    for (int i = 0; i < f->string_count; ++i)
        if (strcmp(f->strings[i], text) == 0) return i;
    f->strings[f->string_count] = text;
    return f->string_count++;
}

static void fw_u8(FILE* f, uint8_t v) { fwrite(&v, 1, 1, f); }
static void fw_u16(FILE* f, uint16_t v)
{
    fw_u8(f, (uint8_t)(v & 0xFF));
    fw_u8(f, (uint8_t)(v >> 8));
}
static void fw_u32(FILE* f, uint32_t v)
{
    fw_u16(f, (uint16_t)(v & 0xFFFF));
    fw_u16(f, (uint16_t)(v >> 16));
}

typedef struct FixtureInfo
{
    uint32_t form;
    uint32_t topic;
    uint8_t once;
    const char* responses[4];
    int response_count;
    uint32_t links[32];
    int link_count;
} FixtureInfo;

typedef struct FixtureTopic
{
    uint32_t form;
    const char* prompt;
    const FixtureInfo* infos;
    int info_count;
} FixtureTopic;

#define FIXTURE_LINKS 17

static bool write_fixture(const char* path, const char* long_line)
{
    Fixture fx;
    FixtureInfo greeting;
    FixtureInfo replies[FIXTURE_LINKS];
    FixtureTopic topics[1 + FIXTURE_LINKS];
    char prompts[FIXTURE_LINKS][24];
    char answers[FIXTURE_LINKS][80];
    FILE* f;
    memset(&fx, 0, sizeof fx);
    memset(&greeting, 0, sizeof greeting);
    memset(replies, 0, sizeof replies);
    memset(topics, 0, sizeof topics);

    greeting.form = 0x100;
    greeting.topic = 0xC8;
    greeting.response_count = 3;
    greeting.responses[0] = long_line;
    greeting.responses[1] = "Second line of the same reply.";
    greeting.responses[2] = "Third line, still the same reply.";
    greeting.link_count = FIXTURE_LINKS;
    for (int i = 0; i < FIXTURE_LINKS; ++i)
    {
        snprintf(prompts[i], sizeof prompts[i], "Choice number %d", i + 1);
        snprintf(answers[i], sizeof answers[i],
                 "Reply %d: the imported text survives and is readable.", i + 1);
        replies[i].form = 0x200u + (uint32_t)i;
        replies[i].topic = 0x3000u + (uint32_t)i;
        replies[i].response_count = 1;
        replies[i].responses[0] = answers[i];
        topics[1 + i].form = 0x3000u + (uint32_t)i;
        topics[1 + i].prompt = prompts[i];
        topics[1 + i].infos = &replies[i];
        topics[1 + i].info_count = 1;
        greeting.links[i] = 0x3000u + (uint32_t)i;
    }
    topics[0].form = 0xC8;
    topics[0].prompt = "GREETING";
    topics[0].infos = &greeting;
    topics[0].info_count = 1;

    /* Intern every string before the table is written. */
    for (int t = 0; t < 1 + FIXTURE_LINKS; ++t)
    {
        fixture_string(&fx, topics[t].prompt);
        for (int i = 0; i < topics[t].info_count; ++i)
            for (int r = 0; r < topics[t].infos[i].response_count; ++r)
                fixture_string(&fx, topics[t].infos[i].responses[r]);
    }
    f = fopen(path, "wb");
    if (!f) return false;
    fwrite("G6M1", 1, 4, f);
    fw_u32(f, 2);                       /* version */
    fw_u32(f, 0);                       /* flags */
    fw_u32(f, (uint32_t)fx.string_count);
    fw_u32(f, 0);                       /* forms */
    fw_u32(f, 0);                       /* units */
    fw_u32(f, 0);                       /* quests */
    fw_u32(f, 1 + FIXTURE_LINKS);       /* topics */
    fw_u32(f, script_command_count());
    fw_u32(f, script_command_hash());
    for (int i = 0; i < fx.string_count; ++i)
    {
        size_t len = strlen(fx.strings[i]);
        fw_u16(f, (uint16_t)len);
        fwrite(fx.strings[i], 1, len, f);
        fw_u8(f, 0);
    }
    for (int t = 0; t < 1 + FIXTURE_LINKS; ++t)
    {
        fw_u32(f, topics[t].form);
        fw_u32(f, (uint32_t)fixture_string(&fx, topics[t].prompt));
        fw_u32(f, 0);                   /* priority: 0.0f */
        fw_u8(f, 0);
        fw_u8(f, 0);
        fw_u16(f, (uint16_t)topics[t].info_count);
        for (int i = 0; i < topics[t].info_count; ++i)
        {
            const FixtureInfo* info = &topics[t].infos[i];
            fw_u32(f, info->form);
            fw_u32(f, info->topic);
            fw_u32(f, 0);               /* speaker: any */
            fw_u32(f, 0);               /* quest */
            fw_u8(f, info->once);
            fw_u8(f, 0);
            fw_u16(f, (uint16_t)info->response_count);
            for (int r = 0; r < info->response_count; ++r)
                fw_u32(f, (uint32_t)fixture_string(&fx,
                                                   info->responses[r]));
            fw_u16(f, 0);               /* conditions */
            fw_u16(f, (uint16_t)info->link_count);
            for (int l = 0; l < info->link_count; ++l)
                fw_u32(f, info->links[l]);
            fw_u16(f, 0);               /* next */
            fw_u32(f, 0xFFFFFFFFu);
            fw_u32(f, 0xFFFFFFFFu);
        }
    }
    fclose(f);
    return true;
}

typedef struct VoiceFake
{
    int plays;
    int stops;
    u32 info;
    int response;
} VoiceFake;

static void voice_play(void* user, u32 info_form, int response)
{
    VoiceFake* f = (VoiceFake*)user;
    ++f->plays;
    f->info = info_form;
    f->response = response;
}

static void voice_stop(void* user)
{
    VoiceFake* f = (VoiceFake*)user;
    ++f->stops;
}

static void test_large_reply_list(const char* path)
{
    char long_line[720];
    DialogueActor actor;
    const DialogueNode* node;
    memset(long_line, 'x', sizeof long_line);
    /* Spaces keep the line wrappable; the tail is a distinctive marker. */
    for (int i = 0; i < 700; ++i)
        long_line[i] = (i % 9 == 8) ? ' ' : (char)('a' + (i % 23));
    long_line[699] = 0;
    memcpy(long_line + 680, "TAIL-MARKER", 11);
    long_line[691] = 0;

    CHECK(write_fixture(path, long_line));
    CHECK(gameplay_load(path));
    if (!gameplay_loaded())
        printf("fixture load: %s\n", gameplay_error());
    CHECK(gameplay_loaded());

    memset(&actor, 0, sizeof actor);
    actor.name = "Fixture Speaker";
    actor.form_id = 0x500;
    actor.base_form_id = 0x900;
    actor.health = 100;
    actor.max_health = 100;
    {
        VoiceFake voice;
        DialogueVoiceHooks hooks;
        memset(&voice, 0, sizeof voice);
        memset(&hooks, 0, sizeof hooks);
        hooks.user = &voice;
        hooks.play = voice_play;
        hooks.stop = voice_stop;
        dialogue_set_voice_hooks(&hooks);
        CHECK(dialogue_open(&actor));
        CHECK(voice.plays == 1);
        CHECK(voice.info == 0x100);
        CHECK(voice.response == 0);
        node = &dialogue_current()->nodes[0];
        CHECK(strstr(dialogue_text(node), "TAIL-MARKER") != NULL);
        CHECK(dialogue_text_page_count() > 1);
        CHECK(node->choice_count == 0);  /* the reply still has lines to play */

        /* Response lines play in order; the reply list only appears after the
         * last line is dismissed. */
        CHECK(dialogue_input(KEY_A) == DIALOGUE_ACTION_NONE);
        CHECK(strstr(dialogue_text(node), "Second line") != NULL);
        CHECK(dialogue_text_page() == 0);
        CHECK(voice.plays == 2 && voice.response == 1);
        CHECK(dialogue_input(KEY_A) == DIALOGUE_ACTION_NONE);
        CHECK(strstr(dialogue_text(node), "Third line") != NULL);
        CHECK(voice.plays == 3 && voice.response == 2);
        CHECK(dialogue_input(KEY_A) == DIALOGUE_ACTION_NONE);
        CHECK(node->choice_count == FIXTURE_LINKS);
        CHECK(dialogue_visible_count() > 0);
        CHECK(dialogue_visible_count() < FIXTURE_LINKS);
        CHECK(voice.stops == 2);            /* open + the choice list is silent */

        /* Selecting the last reply scrolls it into the visible window. */
        CHECK(dialogue_input(KEY_DUP) == DIALOGUE_ACTION_NONE);
        CHECK(dialogue_current()->selected == FIXTURE_LINKS - 1);
        CHECK(dialogue_visible_first() > 0);
        CHECK(dialogue_visible_first() + dialogue_visible_count() ==
              FIXTURE_LINKS);
        CHECK(strcmp(dialogue_choice_text(node, FIXTURE_LINKS - 1),
                     "Choice number 17") == 0);

        /* A confirms exactly the selected reply. */
        CHECK(dialogue_input(KEY_A) == DIALOGUE_ACTION_NONE);
        CHECK(strstr(dialogue_text(node), "Reply 17") != NULL);
        CHECK(dialogue_current()->selected == 0);
        CHECK(voice.plays == 4);
        CHECK(voice.info == 0x200u + FIXTURE_LINKS - 1u);
        CHECK(voice.response == 0);
        dialogue_close();
        CHECK(voice.stops == 3);
        dialogue_set_voice_hooks(NULL);
    }
    gameplay_unload();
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

/* End-to-end conversation against the real pack.  This is the only test that
 * exercises the live dialogue path with the shipped data: open -> advance ->
 * choose -> quest script.  CI skips it; the release check sets the env var.
 * The Doc Mitchell answer and its quest effect are required, not optional. */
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
    const DialogueNode* node = &dialogue_current()->nodes[0];
    printf("real dialogue: %s\n", dialogue_text(node));
    CHECK(strlen(dialogue_text(node)) > 0);
    for (int i = 0; i < 20 && gameplay_dialogue_active() &&
                    gameplay_dialogue_choice_count() == 0; ++i)
        dialogue_input(KEY_A);
    int choices = node->choice_count;
    printf("real dialogue choices: %d\n", choices);
    for (int i = 0; i < choices; ++i)
        printf("  [%d] %s\n", i, dialogue_choice_text(node, i));
    CHECK(choices > 0);

    int select = -1;
    for (int i = 0; i < choices; ++i)
        if (strstr(dialogue_choice_text(node, i), "Doc Mitchell"))
            select = i;
    CHECK(select >= 0);
    if (select >= 0)
    {
        for (int i = 0; i < select; ++i) dialogue_input(KEY_DDOWN);
        dialogue_input(KEY_A);
        printf("real dialogue after choice: %s\n", dialogue_text(node));
        CHECK(strlen(dialogue_text(node)) > 0);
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
    test_long_text_pages();
    test_goto();
    test_draw();
    test_large_reply_list("dialogue_fixture.g6m");
    test_real_pack();
    printf("test_dialogue: %d checks, %d failures\n", s_checks, s_failures);
    return s_failures ? 1 : 0;
}
