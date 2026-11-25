/* Host tests for the G6M pack loader, quest state and script host.
 *
 * The pack is built in this file, so the test does not need the game's ESM.
 * The scripts are the same IR the converter emits; the commands are looked up
 * through script_host.h, so a change in the registry breaks this test only if
 * the pack format and the registry really disagree.
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "../gameplay.h"
#include "../script_host.h"

static int g_failures;
static int g_checks;

#define CHECK(cond)                                                            \
    do {                                                                       \
        ++g_checks;                                                            \
        if (!(cond)) {                                                         \
            ++g_failures;                                                      \
            printf("%s:%d: CHECK failed: %s\n", __FILE__, __LINE__, #cond);    \
        }                                                                      \
    } while (0)

/* --- tiny IR builder ---------------------------------------------------- */

typedef struct Builder
{
    uint8_t code[256];
    uint32_t len;
} Builder;

static void b_u8(Builder* b, uint8_t v) { b->code[b->len++] = v; }
static void b_u16(Builder* b, uint16_t v)
{
    b_u8(b, (uint8_t)(v & 0xFF));
    b_u8(b, (uint8_t)(v >> 8));
}
static void b_u32(Builder* b, uint32_t v)
{
    b_u16(b, (uint16_t)(v & 0xFFFF));
    b_u16(b, (uint16_t)(v >> 16));
}
static void b_op(Builder* b, uint8_t op) { b_u8(b, op); }
static void b_push_int(Builder* b, int32_t v)
{
    b_op(b, SCRIPT_OP_PUSH_INT);
    b_u32(b, (uint32_t)v);
}
static void b_push_form(Builder* b, uint32_t form)
{
    b_op(b, SCRIPT_OP_PUSH_FORM);
    b_u32(b, form);
}
static void b_call(Builder* b, uint16_t command, uint8_t argc, uint8_t flags)
{
    b_op(b, SCRIPT_OP_CALL);
    b_u16(b, command);
    b_u8(b, argc);
    b_u8(b, flags);
}
static void b_bin(Builder* b, uint8_t op)
{
    b_op(b, SCRIPT_OP_BINARY);
    b_u8(b, op);
}

/* --- pack writer -------------------------------------------------------- */

typedef struct Pack
{
    const char* strings[32];
    int string_count;
    FILE* f;
} Pack;

static int pack_string(Pack* p, const char* text)
{
    for (int i = 0; i < p->string_count; ++i)
        if (strcmp(p->strings[i], text) == 0) return i;
    p->strings[p->string_count] = text;
    return p->string_count++;
}

static void w_u8(FILE* f, uint8_t v) { fwrite(&v, 1, 1, f); }
static void w_u16(FILE* f, uint16_t v)
{
    w_u8(f, (uint8_t)(v & 0xFF));
    w_u8(f, (uint8_t)(v >> 8));
}
static void w_u32(FILE* f, uint32_t v)
{
    w_u16(f, (uint16_t)(v & 0xFFFF));
    w_u16(f, (uint16_t)(v >> 16));
}

typedef struct UnitSpec
{
    uint32_t uid;
    uint16_t local_count;
    uint16_t flags;
    const uint8_t* code;
    uint32_t code_size;
    const char* label;
} UnitSpec;

typedef struct StageSpec
{
    uint16_t index;
    uint8_t flags;
    const char* log;
    uint32_t script_uid;
} StageSpec;

typedef struct ObjectiveSpec
{
    uint32_t index;
    const char* text;
} ObjectiveSpec;

typedef struct InfoSpec
{
    uint32_t form;
    uint32_t topic;
    uint32_t speaker;
    uint32_t quest;
    uint8_t once;
    const char* responses[4];
    int response_count;
    const uint8_t* conditions;
    int condition_count;
    uint32_t links[4];
    int link_count;
    uint32_t next[4];
    int next_count;
    uint32_t begin_uid;
    uint32_t end_uid;
} InfoSpec;

typedef struct TopicSpec
{
    uint32_t form;
    const char* prompt;
    float priority;
    uint8_t type;
    uint8_t flags;
    const InfoSpec* infos;
    int info_count;
} TopicSpec;

typedef struct DialoguePack
{
    const TopicSpec* topics;
    int topic_count;
} DialoguePack;

static bool write_pack(const char* path, const UnitSpec* units, int unit_count,
                       uint32_t quest_form, const char* quest_name,
                       uint32_t quest_script_uid, const StageSpec* stages,
                       int stage_count, const ObjectiveSpec* objectives,
                       int objective_count, const DialoguePack* dialogue)
{
    Pack p = { { 0 }, 0, NULL };
    /* Intern every string first: the table is written before the records. */
    pack_string(&p, quest_name);
    for (int i = 0; i < unit_count; ++i) pack_string(&p, units[i].label);
    for (int i = 0; i < stage_count; ++i) pack_string(&p, stages[i].log);
    for (int i = 0; i < objective_count; ++i)
        pack_string(&p, objectives[i].text);
    if (dialogue)
    {
        for (int t = 0; t < dialogue->topic_count; ++t)
        {
            pack_string(&p, dialogue->topics[t].prompt);
            for (int i = 0; i < dialogue->topics[t].info_count; ++i)
            {
                const InfoSpec* info = &dialogue->topics[t].infos[i];
                for (int r = 0; r < info->response_count; ++r)
                    pack_string(&p, info->responses[r]);
            }
        }
    }

    FILE* f = fopen(path, "wb");
    if (!f) return false;
    w_u8(f, 'G'); w_u8(f, '6'); w_u8(f, 'M'); w_u8(f, '1');
    w_u32(f, 2);                 /* version */
    w_u32(f, 0);                 /* flags */
    w_u32(f, (uint32_t)p.string_count);
    w_u32(f, 0);                 /* forms */
    w_u32(f, (uint32_t)unit_count);
    w_u32(f, 1);                 /* quests */
    w_u32(f, dialogue ? (uint32_t)dialogue->topic_count : 0);
    w_u32(f, script_command_count());
    w_u32(f, script_command_hash());
    for (int i = 0; i < p.string_count; ++i)
    {
        size_t len = strlen(p.strings[i]);
        w_u16(f, (uint16_t)len);
        fwrite(p.strings[i], 1, len, f);
        w_u8(f, 0);
    }
    for (int i = 0; i < unit_count; ++i)
    {
        w_u32(f, units[i].uid);
        w_u16(f, units[i].local_count);
        w_u16(f, units[i].flags);
        w_u32(f, units[i].code_size);
        w_u32(f, (uint32_t)pack_string(&p, units[i].label));
        fwrite(units[i].code, 1, units[i].code_size, f);
    }
    w_u32(f, quest_form);
    w_u32(f, 0);                 /* name string index: quest_name is first */
    w_u8(f, 0);                  /* flags */
    w_u8(f, 0);
    w_u16(f, 50);                /* priority */
    w_u32(f, quest_script_uid);
    w_u16(f, (uint16_t)stage_count);
    for (int i = 0; i < stage_count; ++i)
    {
        w_u16(f, stages[i].index);
        w_u8(f, stages[i].flags);
        w_u8(f, 0);
        w_u32(f, (uint32_t)pack_string(&p, stages[i].log));
        w_u32(f, stages[i].script_uid);
        w_u16(f, 0);             /* conditions */
    }
    w_u16(f, (uint16_t)objective_count);
    for (int i = 0; i < objective_count; ++i)
    {
        w_u32(f, objectives[i].index);
        w_u32(f, (uint32_t)pack_string(&p, objectives[i].text));
        w_u16(f, 0);             /* targets */
        w_u16(f, 0);             /* conditions */
    }
    if (dialogue)
    {
        for (int t = 0; t < dialogue->topic_count; ++t)
        {
            const TopicSpec* topic = &dialogue->topics[t];
            w_u32(f, topic->form);
            w_u32(f, (uint32_t)pack_string(&p, topic->prompt));
            uint32_t bits;
            memcpy(&bits, &topic->priority, 4);
            w_u32(f, bits);
            w_u8(f, topic->type);
            w_u8(f, topic->flags);
            w_u16(f, (uint16_t)topic->info_count);
            for (int i = 0; i < topic->info_count; ++i)
            {
                const InfoSpec* info = &topic->infos[i];
                w_u32(f, info->form);
                w_u32(f, info->topic);
                w_u32(f, info->speaker);
                w_u32(f, info->quest);
                w_u8(f, info->once);
                w_u8(f, 0);
                w_u16(f, (uint16_t)info->response_count);
                for (int r = 0; r < info->response_count; ++r)
                    w_u32(f, (uint32_t)pack_string(&p, info->responses[r]));
                w_u16(f, (uint16_t)info->condition_count);
                for (int c = 0; c < info->condition_count; ++c)
                    fwrite(info->conditions + c * 28, 1, 28, f);
                w_u16(f, (uint16_t)info->link_count);
                for (int l = 0; l < info->link_count; ++l)
                    w_u32(f, info->links[l]);
                w_u16(f, (uint16_t)info->next_count);
                for (int n = 0; n < info->next_count; ++n)
                    w_u32(f, info->next[n]);
                w_u32(f, info->begin_uid);
                w_u32(f, info->end_uid);
            }
        }
    }
    fclose(f);
    return true;
}

/* --- fake world --------------------------------------------------------- */

#define MAX_ITEMS 4

typedef struct TestWorld
{
    uint32_t item_form[MAX_ITEMS];
    int32_t item_count[MAX_ITEMS];
    int items_used;
    int notify_count;
    int set_stage_events;
    char last_event[40];
    uint32_t last_a;
    uint32_t last_b;
    int enabled_count;
    int dead;
    uint32_t base_ref[4];
    uint32_t base_form[4];
    int base_count;
} TestWorld;

static int find_item(TestWorld* w, uint32_t form)
{
    for (int i = 0; i < w->items_used; ++i)
        if (w->item_form[i] == form) return i;
    if (w->items_used >= MAX_ITEMS) return -1;
    w->item_form[w->items_used] = form;
    w->item_count[w->items_used] = 0;
    return w->items_used++;
}

static bool w_item_count(void* user, uint32_t owner, uint32_t item, int32_t* out)
{
    (void)owner;
    TestWorld* w = (TestWorld*)user;
    int i = find_item(w, item);
    if (i < 0) return false;
    *out = w->item_count[i];
    return true;
}

static bool w_item_add(void* user, uint32_t owner, uint32_t item, int32_t count)
{
    (void)owner;
    TestWorld* w = (TestWorld*)user;
    int i = find_item(w, item);
    if (i < 0) return false;
    w->item_count[i] += count;
    return true;
}

static bool w_item_remove(void* user, uint32_t owner, uint32_t item,
                          int32_t count)
{
    (void)owner;
    TestWorld* w = (TestWorld*)user;
    int i = find_item(w, item);
    if (i < 0) return false;
    if (count < 0 || count > w->item_count[i]) count = w->item_count[i];
    w->item_count[i] -= count;
    return true;
}

static bool w_item_equip(void* user, uint32_t owner, uint32_t item)
{
    (void)user; (void)owner; (void)item;
    return true;
}

static bool w_get_dead(void* user, uint32_t form, bool* out)
{
    (void)form;
    *out = ((TestWorld*)user)->dead != 0;
    return true;
}

static bool w_base_form(void* user, uint32_t form, uint32_t* out)
{
    TestWorld* w = (TestWorld*)user;
    for (int i = 0; i < w->base_count; ++i)
        if (w->base_ref[i] == form)
        {
            *out = w->base_form[i];
            return true;
        }
    return false;
}

static bool w_set_enabled(void* user, uint32_t form, bool enabled)
{
    TestWorld* w = (TestWorld*)user;
    (void)form;
    (void)enabled;
    w->enabled_count++;
    return true;
}

static void w_notify(void* user, const char* event, uint32_t a, uint32_t b,
                     int32_t c)
{
    TestWorld* w = (TestWorld*)user;
    w->notify_count++;
    snprintf(w->last_event, sizeof(w->last_event), "%s", event);
    if (strcmp(event, "SetStage") == 0) w->set_stage_events++;
    w->last_a = a;
    w->last_b = b;
    (void)c;
}

/* --- tests -------------------------------------------------------------- */

static void build_units(Builder* quest_script, Builder* stage10,
                        Builder* stage20, Builder* stage50, Builder* info_end)
{
    /* Quest script: if TESTQ.var0 == 5 -> SetStage TESTQ 40. */
    b_op(quest_script, SCRIPT_OP_LOAD_MEMBER);
    b_u32(quest_script, 0x1000);
    b_u16(quest_script, 0);
    b_push_int(quest_script, 5);
    b_bin(quest_script, SCRIPT_BINOP_EQ);
    b_op(quest_script, SCRIPT_OP_JUMP_IF_ZERO);
    uint32_t patch = quest_script->len;
    b_u32(quest_script, 0);
    b_push_form(quest_script, 0x1000);
    b_push_int(quest_script, 40);
    b_call(quest_script, SCRIPT_CMD_SET_STAGE, 2, 0);
    b_op(quest_script, SCRIPT_OP_POP);
    uint32_t end = quest_script->len;
    memcpy(&quest_script->code[patch], &end, sizeof(end));
    b_op(quest_script, SCRIPT_OP_HALT);

    /* Stage 10: AddItem 0x200 2; TESTQ.var0 = 5; display objective 10. */
    b_push_form(stage10, 0x200);
    b_push_int(stage10, 2);
    b_call(stage10, SCRIPT_CMD_ADD_ITEM, 2, 0);
    b_op(stage10, SCRIPT_OP_POP);
    b_push_int(stage10, 5);
    b_op(stage10, SCRIPT_OP_STORE_MEMBER);
    b_u32(stage10, 0x1000);
    b_u16(stage10, 0);
    b_push_form(stage10, 0x1000);
    b_push_int(stage10, 10);
    b_push_int(stage10, 1);
    b_call(stage10, SCRIPT_CMD_SET_OBJECTIVE_DISPLAYED, 3, 0);
    b_op(stage10, SCRIPT_OP_POP);
    b_op(stage10, SCRIPT_OP_HALT);

    /* Stage 20: if GetItemCount(0x200) >= 2 -> complete 10, SetStage 30. */
    b_push_form(stage20, 0x200);
    b_call(stage20, SCRIPT_CMD_GET_ITEM_COUNT, 1, 0);
    b_push_int(stage20, 2);
    b_bin(stage20, SCRIPT_BINOP_GE);
    b_op(stage20, SCRIPT_OP_JUMP_IF_ZERO);
    patch = stage20->len;
    b_u32(stage20, 0);
    b_push_form(stage20, 0x1000);
    b_push_int(stage20, 10);
    b_push_int(stage20, 1);
    b_call(stage20, SCRIPT_CMD_SET_OBJECTIVE_COMPLETED, 3, 0);
    b_op(stage20, SCRIPT_OP_POP);
    b_push_form(stage20, 0x1000);
    b_push_int(stage20, 30);
    b_call(stage20, SCRIPT_CMD_SET_STAGE, 2, 0);
    b_op(stage20, SCRIPT_OP_POP);
    end = stage20->len;
    memcpy(&stage20->code[patch], &end, sizeof(end));
    b_op(stage20, SCRIPT_OP_HALT);

    /* Stage 50: a command the world cannot satisfy. */
    b_call(stage50, SCRIPT_CMD_GET_HEALTH_PERCENTAGE, 0, 0);
    b_op(stage50, SCRIPT_OP_POP);
    b_op(stage50, SCRIPT_OP_HALT);

    /* Dialogue result: SetStage TESTQ 60. */
    b_push_form(info_end, 0x1000);
    b_push_int(info_end, 60);
    b_call(info_end, SCRIPT_CMD_SET_STAGE, 2, 0);
    b_op(info_end, SCRIPT_OP_POP);
    b_op(info_end, SCRIPT_OP_HALT);
}

static void make_cond(uint8_t raw[28], uint8_t flags, float value,
                      uint16_t function, uint32_t p1, uint32_t p2,
                      int32_t run_on, uint32_t run_ref)
{
    memset(raw, 0, 28);
    raw[0] = flags;
    memcpy(raw + 4, &value, 4);
    memcpy(raw + 8, &function, 2);
    memcpy(raw + 12, &p1, 4);
    memcpy(raw + 16, &p2, 4);
    memcpy(raw + 20, &run_on, 4);
    memcpy(raw + 24, &run_ref, 4);
}

static void run_tests(const char* path)
{
    Builder qs = { { 0 }, 0 }, s10 = { { 0 }, 0 }, s20 = { { 0 }, 0 },
            s50 = { { 0 }, 0 }, iend = { { 0 }, 0 };
    build_units(&qs, &s10, &s20, &s50, &iend);
    UnitSpec units[] = {
        { 100, 1, 1, qs.code, qs.len, "TESTQ:script" },
        { 1, 1, 1, s10.code, s10.len, "TESTQ:stage10" },
        { 2, 1, 1, s20.code, s20.len, "TESTQ:stage20" },
        { 3, 1, 1, s50.code, s50.len, "TESTQ:stage50" },
        { 4, 1, 1, iend.code, iend.len, "INFO:test:end" },
    };
    StageSpec stages[] = {
        { 10, 0, "start", 1 },
        { 20, 0, "check", 2 },
        { 30, 0, "middle", 0xFFFFFFFFu },
        { 40, 0, "tick", 0xFFFFFFFFu },
        { 50, 0, "unsupported", 3 },
        { 60, 0, "dialogue", 0xFFFFFFFFu },
    };
    ObjectiveSpec objectives[] = {
        { 10, "Find the thing." },
        { 20, "Bring it back." },
    };

    uint8_t cond_speaker[28];
    uint8_t cond_wrong[28];
    uint8_t cond_item[28];
    make_cond(cond_speaker, 0x00, 1.0f, 72, 0x900, 0, 0, 0);
    make_cond(cond_wrong, 0x00, 1.0f, 72, 0x901, 0, 0, 0);
    make_cond(cond_item, 0x40, 0.0f, 47, 0x200, 0, 1, 0);   /* count > 0 */
    InfoSpec greeting_infos[] = {
        { 0x3001, 0xC8, 0, 0x1000, 0, { "Hello there." }, 1,
          cond_speaker, 1, { 0x2000 }, 1, { 0 }, 0,
          0xFFFFFFFFu, 0xFFFFFFFFu },
        { 0x3003, 0xC8, 0, 0x1000, 0, { "Wrong speaker." }, 1,
          cond_wrong, 1, { 0 }, 0, { 0 }, 0,
          0xFFFFFFFFu, 0xFFFFFFFFu },
    };
    InfoSpec more_infos[] = {
        { 0x3002, 0x2000, 0, 0x1000, 1,
          { "Here is more.", "Second line." }, 2,
          cond_item, 1, { 0 }, 0, { 0 }, 0,
          0xFFFFFFFFu, 4 },
    };
    TopicSpec topics[] = {
        { 0xC8, "GREETING", 50.0f, 0, 0, greeting_infos, 2 },
        { 0x2000, "Tell me more.", 50.0f, 0, 0, more_infos, 1 },
    };
    DialoguePack dialogue = { topics, 2 };

    CHECK(write_pack(path, units, 5, 0x1000, "Test Quest", 100, stages, 6,
                     objectives, 2, &dialogue));

    TestWorld world;
    memset(&world, 0, sizeof(world));
    GmpWorld ops;
    memset(&ops, 0, sizeof(ops));
    ops.user = &world;
    ops.item_count = w_item_count;
    ops.item_add = w_item_add;
    ops.item_remove = w_item_remove;
    ops.item_equip = w_item_equip;
    ops.ref_get_dead = w_get_dead;
    ops.ref_set_enabled = w_set_enabled;
    ops.ref_base_form = w_base_form;
    ops.notify = w_notify;
    world.base_ref[0] = 0x500;
    world.base_form[0] = 0x900;
    world.base_count = 1;

    CHECK(gameplay_load(path));
    if (!gameplay_loaded())
        printf("gameplay_load: %s\n", gameplay_error());
    CHECK(gameplay_loaded());
    CHECK(gameplay_error()[0] == '\0');
    CHECK(gameplay_quest_count() == 1);
    const GmpQuest* quest = gameplay_find(0x1000);
    CHECK(quest != NULL);
    CHECK(quest && strcmp(quest->name, "Test Quest") == 0);
    CHECK(quest && quest->stage_count == 6);
    CHECK(quest && quest->objective_count == 2);
    CHECK(gameplay_find(0x9999) == NULL);
    gameplay_set_world(&ops);

    CHECK(gameplay_start_quest(0x1000));
    CHECK(gameplay_quest_running(0x1000));
    CHECK(gameplay_get_stage(0x1000) == 0);

    CHECK(gameplay_set_stage(0x1000, 10));
    CHECK(gameplay_get_stage(0x1000) == 10);
    CHECK(gameplay_stage_done(0x1000, 10));
    CHECK(gameplay_objective_displayed(0x1000, 10));
    CHECK(world.items_used == 1);
    CHECK(world.item_count[0] == 2);
    CHECK(gameplay_find_quest(0x1000) == 0);
    CHECK(world.set_stage_events == 1);

    /* Stage 20 reads the item count through the world, completes objective
     * 10 and recurses into stage 30. */
    CHECK(gameplay_set_stage(0x1000, 20));
    CHECK(gameplay_objective_completed(0x1000, 10));
    CHECK(gameplay_get_stage(0x1000) == 30);
    CHECK(gameplay_stage_done(0x1000, 30));

    /* The quest script runs on a cadence and sees var0 == 5.  The tick clamps
     * its step to 0.1 s, so three calls cross the 0.25 s interval. */
    gameplay_tick(0.1f);
    CHECK(gameplay_get_stage(0x1000) == 30);
    gameplay_tick(0.1f);
    CHECK(gameplay_get_stage(0x1000) == 30);
    gameplay_tick(0.1f);
    CHECK(gameplay_get_stage(0x1000) == 40);

    /* A command with no world implementation stops the script but does not
     * undo the stage change that ran it. */
    CHECK(!gameplay_set_stage(0x1000, 50));
    CHECK(gameplay_get_stage(0x1000) == 50);

    CHECK(!gameplay_set_stage(0x1000, 99));
    CHECK(!gameplay_start_quest(0x9999));

    CHECK(gameplay_complete_quest(0x1000));
    CHECK(gameplay_quest_completed(0x1000));
    CHECK(!gameplay_quest_running(0x1000));

    /* Dialogue: the greeting is selected by its GetIsID condition, the choice
     * comes from the TCLT link, and the reply's end script runs when the last
     * line is dismissed. */
    CHECK(w_item_add(&world, 0x14, 0x200, 1));
    CHECK(gameplay_dialogue_begin(0x500, 0x900, 0x14));
    CHECK(gameplay_dialogue_active());
    CHECK(strcmp(gameplay_dialogue_line(), "Hello there.") == 0);
    CHECK(gameplay_dialogue_advance());          /* ends the line, builds choices */
    CHECK(gameplay_dialogue_choice_count() == 1);
    CHECK(strcmp(gameplay_dialogue_choice(0), "Tell me more.") == 0);
    CHECK(gameplay_dialogue_choose(0));
    CHECK(strcmp(gameplay_dialogue_line(), "Here is more.") == 0);
    CHECK(gameplay_dialogue_advance());
    CHECK(strcmp(gameplay_dialogue_line(), "Second line.") == 0);
    CHECK(!gameplay_dialogue_advance());         /* runs the end script */
    CHECK(gameplay_get_stage(0x1000) == 60);
    CHECK(gameplay_dialogue_ended());
    CHECK(!gameplay_dialogue_active());

    /* The reply is say-once: a second conversation offers no choice. */
    CHECK(gameplay_dialogue_begin(0x500, 0x900, 0x14));
    CHECK(strcmp(gameplay_dialogue_line(), "Hello there.") == 0);
    CHECK(!gameplay_dialogue_advance());
    CHECK(gameplay_dialogue_choice_count() == 0);
    CHECK(gameplay_dialogue_ended());

    /* A speaker whose base does not match any condition gets no conversation. */
    CHECK(!gameplay_dialogue_begin(0x501, 0x901, 0x14));

    /* Diagnostic entry point starts at a known reply even if it was said. */
    CHECK(gameplay_dialogue_begin_at(0x3002, 0x500, 0x900, 0x14));
    CHECK(strcmp(gameplay_dialogue_line(), "Here is more.") == 0);
    gameplay_dialogue_end();
    CHECK(!gameplay_dialogue_active());

    /* --- persistent state round trip ------------------------------------ */
    {
        static uint8_t buffer[GMP_SAVE_MAX_BYTES];
        static uint8_t bad[GMP_SAVE_MAX_BYTES];
        uint32_t size = 0;
        int32_t items_before = world.item_count[0];
        int events_before = world.set_stage_events;

        CHECK(gameplay_pack_fingerprint() != 0);
        CHECK(gameplay_pack_size() > 0);
        CHECK(gameplay_state_size() > 0);
        CHECK(gameplay_state_write(buffer, sizeof buffer, &size));
        CHECK(size == gameplay_state_size());

        /* Applying the same state must not re-run stage or INFO scripts. */
        CHECK(gameplay_state_read(buffer, size));
        CHECK(world.item_count[0] == items_before);
        CHECK(world.set_stage_events == events_before);

        gameplay_reset_state();
        CHECK(gameplay_get_stage(0x1000) == 0);
        CHECK(!gameplay_quest_completed(0x1000));
        CHECK(gameplay_state_read(buffer, size));
        CHECK(gameplay_quest_completed(0x1000));
        CHECK(gameplay_get_stage(0x1000) == 60);
        CHECK(gameplay_objective_displayed(0x1000, 10));
        CHECK(gameplay_objective_completed(0x1000, 10));
        CHECK(world.item_count[0] == items_before);
        CHECK(world.set_stage_events == events_before);

        /* Said-once replies survive: the second topic is still unavailable. */
        CHECK(gameplay_dialogue_begin(0x500, 0x900, 0x14));
        CHECK(strcmp(gameplay_dialogue_line(), "Hello there.") == 0);
        CHECK(!gameplay_dialogue_advance());
        CHECK(gameplay_dialogue_choice_count() == 0);
        CHECK(gameplay_dialogue_ended());

        /* Truncated and foreign-pack payloads are rejected with a reason and
         * leave the live state alone. */
        CHECK(!gameplay_state_prepare(buffer, size - 1));
        CHECK(gameplay_state_error()[0] != 0);
        memcpy(bad, buffer, size);
        bad[8] ^= 0x01;                 /* pack fingerprint */
        CHECK(!gameplay_state_prepare(bad, size));
        CHECK(strstr(gameplay_state_error(), "pack") != NULL);
        CHECK(gameplay_get_stage(0x1000) == 60);
        CHECK(gameplay_quest_completed(0x1000));
        CHECK(!gameplay_state_apply());
    }

    gameplay_unload();
    CHECK(!gameplay_loaded());
}

static void test_corrupt_pack(const char* path)
{
    FILE* f = fopen(path, "wb");
    CHECK(f != NULL);
    if (!f) return;
    fwrite("NOPE", 1, 4, f);
    fclose(f);
    CHECK(!gameplay_load(path));
    CHECK(!gameplay_loaded());
    CHECK(gameplay_error()[0] != 0);

    f = fopen(path, "wb");
    if (f)
    {
        fwrite("G6M1", 1, 4, f);
        fclose(f);
    }
    CHECK(!gameplay_load(path));
    CHECK(!gameplay_loaded());
}

static void world_add_base(TestWorld* w, uint32_t ref, uint32_t base)
{
    if (w->base_count >= 4) return;
    w->base_ref[w->base_count] = ref;
    w->base_form[w->base_count] = base;
    ++w->base_count;
}

static void run_real_pack(const char* path)
{
    if (!gameplay_load(path))
    {
        printf("real pack %s: %s\n", path, gameplay_error());
        return;
    }
    TestWorld world;
    memset(&world, 0, sizeof(world));
    GmpWorld ops;
    memset(&ops, 0, sizeof(ops));
    ops.user = &world;
    ops.item_count = w_item_count;
    ops.item_add = w_item_add;
    ops.item_remove = w_item_remove;
    ops.item_equip = w_item_equip;
    ops.ref_get_dead = w_get_dead;
    ops.ref_set_enabled = w_set_enabled;
    ops.ref_base_form = w_base_form;
    ops.notify = w_notify;
    gameplay_set_world(&ops);

    printf("real pack: %d quests\n", gameplay_quest_count());
    for (int i = 0; i < gameplay_quest_count(); ++i)
    {
        const GmpQuest* q = gameplay_quest_at(i);
        printf("  %-22s 0x%08X %u stages %u objectives\n", q->name, q->form,
               q->stage_count, q->objective_count);
    }

    /* Run the Goodsprings stage scripts that are expected to be complete. */
    const uint32_t vms16b = 0x0015EC5B;
    if (gameplay_find(vms16b))
    {
        int enabled_before = world.enabled_count;
        CHECK(gameplay_start_quest(vms16b));
        CHECK(gameplay_set_stage(vms16b, 10));
        CHECK(gameplay_objective_displayed(vms16b, 10));
        CHECK(gameplay_set_stage(vms16b, 20));
        CHECK(gameplay_objective_displayed(vms16b, 20));
        CHECK(world.enabled_count == enabled_before + 1);
        CHECK(gameplay_set_stage(vms16b, 70));
        CHECK(gameplay_objective_completed(vms16b, 60));
        CHECK(world.items_used > 0);
        CHECK(gameplay_set_stage(vms16b, 100));
        CHECK(!gameplay_quest_running(vms16b));
        CHECK(gameplay_quest_completed(vms16b));
    }
    else
    {
        printf("VMS16b missing from the real pack\n");
        ++g_failures;
    }

    const uint32_t vcg03 = 0x0015D912;
    if (gameplay_find(vcg03))
    {
        int enabled_before = world.enabled_count;
        CHECK(gameplay_start_quest(vcg03));
        CHECK(gameplay_set_stage(vcg03, 10));
        CHECK(world.enabled_count >= enabled_before + 6);
        CHECK(gameplay_get_stage(vcg03) == 10);
    }
    else
    {
        printf("VCG03 missing from the real pack\n");
        ++g_failures;
    }

    const uint32_t vcg02 = 0x0010A214;
    if (gameplay_find(vcg02))
    {
        CHECK(gameplay_start_quest(vcg02));
        CHECK(gameplay_set_stage(vcg02, 10));
        CHECK(gameplay_get_stage(vcg02) == 10);
    }
    else
    {
        printf("VCG02 missing from the real pack\n");
        ++g_failures;
    }

    /* The imported Sunny campfire chain, starting at the quest-transition line:
     * 0x15D97F -> TCFU 0x15F507 -> TCLT "Couldn't hurt." -> INFO 0x15D97E,
     * whose end script completes VCG02 and starts VCG03. */
    const uint32_t sunny_ref = 0x00104E85;
    const uint32_t sunny_base = 0x00104E84;
    world_add_base(&world, sunny_ref, sunny_base);
    world_add_base(&world, sunny_base, sunny_base);
    if (gameplay_dialogue_begin_at(0x15D97F, sunny_ref, sunny_base, 0x14))
    {
        CHECK(strstr(gameplay_dialogue_line(), "One more thing") != NULL);
        CHECK(gameplay_dialogue_advance());
        CHECK(strstr(gameplay_dialogue_line(), "Thought I might teach") != NULL);
        CHECK(gameplay_dialogue_advance());
        CHECK(gameplay_dialogue_choice_count() == 2);
        int choice = -1;
        for (int i = 0; i < gameplay_dialogue_choice_count(); ++i)
            if (strstr(gameplay_dialogue_choice(i), "Couldn't hurt"))
                choice = i;
        CHECK(choice >= 0);
        if (choice >= 0)
        {
            CHECK(gameplay_dialogue_choose(choice));
            CHECK(strstr(gameplay_dialogue_line(), "All right, then") != NULL);
            CHECK(gameplay_dialogue_advance());
            CHECK(gameplay_dialogue_advance());
            CHECK(!gameplay_dialogue_advance());   /* runs the end script */
            CHECK(strcmp(gameplay_dialogue_line(), "") == 0);
        }
        CHECK(gameplay_get_stage(0x0015D912) == 10);
        CHECK(gameplay_objective_displayed(0x0015D912, 10));
        CHECK(gameplay_quest_completed(0x0010A214));
        CHECK(gameplay_xp() >= 50);
    }
    else
    {
        printf("Sunny transition reply missing from the real pack\n");
        ++g_failures;
    }

    gameplay_unload();
}

int main(void)
{
    const char* path = "gameplay_test.g6m";
    run_tests(path);
    test_corrupt_pack(path);
    remove(path);
    const char* real = getenv("G6M_REAL_PACK");
    if (real && real[0]) run_real_pack(real);
    printf("%d checks, %d failures\n", g_checks, g_failures);
    return g_failures ? 1 : 0;
}
