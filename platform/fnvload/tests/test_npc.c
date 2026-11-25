/* Host unit tests for the platform-neutral NPC module.
 *
 *   make -C platform/fnvload/tests run
 */
#include <math.h>
#include <stdio.h>
#include <string.h>

#include "npc.h"
#include "pipboy_types.h"
#include "save_format.h"
#include "save_npc.h"

static int s_failures;
static int s_checks;

#define CHECK(cond) do { \
    ++s_checks; \
    if (!(cond)) { \
        ++s_failures; \
        printf("FAIL %s:%d: %s\n", __FILE__, __LINE__, #cond); \
    } \
} while (0)

/* The shipped human C3M is 128 units from the soles to the top of the hair, and
 * the converter now writes that height.  TEST_EYE_Z is chest height, 0.72 of
 * the body, which is where the weapon ray is aimed in the tests below. */
#define TEST_HEIGHT 128.0f
#define TEST_EYE_Z  92.0f

static void make_desc(NpcSpawnDesc* desc, u32 form_id, const char* name,
                      float x, float y, float z, u32 flags)
{
    memset(desc, 0, sizeof *desc);
    desc->form_id = form_id;
    desc->base_form_id = form_id + 1;
    desc->cell_id = 0x000DAEBB;
    desc->flags = flags | NPC_FLAG_HUMANOID;
    desc->pos[0] = x;
    desc->pos[1] = y;
    desc->pos[2] = z;
    desc->yaw = 0.0f;
    desc->health = 50.0f;
    desc->radius = 16.0f;
    desc->height = TEST_HEIGHT;
    snprintf(desc->name, sizeof desc->name, "%s", name);
}

static void test_spawn(void)
{
    NpcWorld world;
    NpcSpawnDesc descs[3];
    NpcSpawnDesc dup;
    NpcInfo info;
    int added;

    npc_world_init(&world);
    CHECK(npc_world_count(&world) == 0);
    make_desc(&descs[0], 0x00100001, "RINGO", 100.0f, 200.0f, 1000.0f,
              NPC_FLAG_FRIENDLY);
    make_desc(&descs[1], 0x00100002, "COYOTE", 300.0f, 200.0f, 1000.0f,
              NPC_FLAG_HOSTILE);
    make_desc(&descs[2], 0, "NOFORM", 0.0f, 0.0f, 0.0f, 0);
    added = npc_world_spawn(&world, descs, 3);
    CHECK(added == 2);
    CHECK(npc_world_count(&world) == 2);
    CHECK(npc_describe(&world, 0, &info));
    CHECK(info.form_id == 0x00100001);
    CHECK(strcmp(info.name, "RINGO") == 0);
    CHECK(!info.hostile);
    CHECK(!info.dead);
    CHECK(info.health == 50.0f);
    CHECK(info.max_health == 50.0f);

    /* A duplicate form ID replaces the actor instead of adding a second. */
    make_desc(&dup, 0x00100001, "RINGO2", 110.0f, 210.0f, 1000.0f,
              NPC_FLAG_FRIENDLY);
    CHECK(npc_world_spawn(&world, &dup, 1) == 0);
    CHECK(npc_world_count(&world) == 2);
    CHECK(npc_describe(&world, 0, &info));
    CHECK(strcmp(info.name, "RINGO2") == 0);
    CHECK(npc_world_at(&world, 0)->pos[0] == 110.0f);

    CHECK(!npc_describe(&world, 2, &info));
    CHECK(!npc_describe(&world, -1, &info));
    CHECK(npc_world_at(&world, 5) == NULL);
}

static void test_spawn_cap(void)
{
    NpcWorld world;
    NpcSpawnDesc descs[NPC_MAX + 8];
    int i, added;

    npc_world_init(&world);
    for (i = 0; i < NPC_MAX + 8; ++i)
        make_desc(&descs[i], 0x00200000u + (u32)i, "ACTOR",
                  (float)i, 0.0f, 0.0f, 0);
    added = npc_world_spawn(&world, descs, NPC_MAX + 8);
    CHECK(added == NPC_MAX);
    CHECK(npc_world_count(&world) == NPC_MAX);
}

static void test_raycast(void)
{
    NpcWorld world;
    NpcSpawnDesc descs[2];
    float eye[3] = { 0.0f, 0.0f, 1000.0f + TEST_EYE_Z };
    float dist = -1.0f;
    int hit;

    npc_world_init(&world);
    make_desc(&descs[0], 0x00100001, "NEAR", 100.0f, 0.0f, 1000.0f,
              NPC_FLAG_FRIENDLY);
    make_desc(&descs[1], 0x00100002, "FAR", 200.0f, 0.0f, 1000.0f,
              NPC_FLAG_FRIENDLY);
    npc_world_spawn(&world, descs, 2);

    /* Looking straight down +X at chest height. */
    hit = npc_raycast(&world, eye, 0.0f, 0.0f, NPC_REACH, &dist);
    CHECK(hit == 0);
    CHECK(dist > 80.0f && dist < 100.0f);

    /* Looking away misses. */
    hit = npc_raycast(&world, eye, 3.14159265f, 0.0f, NPC_REACH, &dist);
    CHECK(hit == -1);

    /* A short reach cannot touch the far actor. */
    eye[0] = 150.0f;
    hit = npc_raycast(&world, eye, 0.0f, 0.0f, 20.0f, &dist);
    CHECK(hit == -1);
    hit = npc_raycast(&world, eye, 0.0f, 0.0f, NPC_REACH, &dist);
    CHECK(hit == 1);

    /* A dead actor is not a target. */
    CHECK(npc_damage(&world, 1, 1000.0f));
    hit = npc_raycast(&world, eye, 0.0f, 0.0f, NPC_REACH, &dist);
    CHECK(hit == -1);

    /* The eye inside the capsule still hits at zero range. */
    eye[0] = 100.0f;
    eye[1] = 0.0f;
    eye[2] = 1000.0f + TEST_EYE_Z;
    hit = npc_raycast(&world, eye, 0.0f, 0.0f, NPC_REACH, &dist);
    CHECK(hit == 0);
    CHECK(dist == 0.0f);
}

static void test_damage(void)
{
    NpcWorld world;
    NpcSpawnDesc descs[2];
    NpcInfo info;

    npc_world_init(&world);
    make_desc(&descs[0], 0x00100001, "SETTLER", 0.0f, 0.0f, 0.0f, 0);
    make_desc(&descs[1], 0x00100002, "GUARD", 0.0f, 0.0f, 0.0f,
              NPC_FLAG_ESSENTIAL);
    npc_world_spawn(&world, descs, 2);

    CHECK(!npc_damage(&world, 0, 10.0f));
    CHECK(npc_describe(&world, 0, &info));
    CHECK(info.health == 40.0f);
    CHECK(!info.dead);

    CHECK(npc_damage(&world, 0, 40.0f));
    CHECK(npc_describe(&world, 0, &info));
    CHECK(info.dead);
    CHECK(info.health == 0.0f);
    CHECK((npc_world_at(&world, 0)->flags & NPC_FLAG_DEAD) != 0);

    /* A dead actor takes no further damage. */
    CHECK(!npc_damage(&world, 0, 10.0f));

    /* An essential actor is left at 1 HP. */
    CHECK(!npc_damage(&world, 1, 500.0f));
    CHECK(npc_describe(&world, 1, &info));
    CHECK(!info.dead);
    CHECK(info.health == 1.0f);

    CHECK(!npc_damage(&world, 5, 10.0f));
    CHECK(!npc_damage(&world, 0, 0.0f));
    CHECK(!npc_damage(&world, 0, -5.0f));
}

static void test_talk(void)
{
    NpcWorld world;
    NpcSpawnDesc descs[4];
    char line[64];

    npc_world_init(&world);
    make_desc(&descs[0], 0x00100001, "FRIEND", 0.0f, 0.0f, 0.0f,
              NPC_FLAG_FRIENDLY);
    make_desc(&descs[1], 0x00100002, "RAIDER", 0.0f, 0.0f, 0.0f,
              NPC_FLAG_HOSTILE);
    make_desc(&descs[2], 0x00100003, "TRADER", 0.0f, 0.0f, 0.0f,
              NPC_FLAG_TRADER);
    make_desc(&descs[3], 0x00100004, "GUARD", 0.0f, 0.0f, 0.0f,
              NPC_FLAG_GUARD);
    npc_world_spawn(&world, descs, 4);

    CHECK(npc_talk(&world, 0, line, sizeof line));
    CHECK(strcmp(line, "Hey there, wanderer.") == 0);
    CHECK(npc_talk(&world, 1, line, sizeof line));
    CHECK(strcmp(line, "Get away from me.") == 0);
    CHECK(npc_talk(&world, 2, line, sizeof line));
    CHECK(strcmp(line, "What are you buying?") == 0);
    CHECK(npc_talk(&world, 3, line, sizeof line));
    CHECK(strcmp(line, "Move along, citizen.") == 0);

    CHECK(npc_damage(&world, 0, 100.0f));
    CHECK(npc_talk(&world, 0, line, sizeof line));
    CHECK(strcmp(line, "...") == 0);

    CHECK(!npc_talk(&world, 9, line, sizeof line));
    CHECK(!npc_talk(&world, 0, NULL, sizeof line));
    CHECK(!npc_talk(&world, 0, line, 0));
}

static void test_wander(void)
{
    NpcWorld world;
    NpcSpawnDesc desc;
    float player[3] = { 100000.0f, 100000.0f, 0.0f };
    const Npc* npc;
    float dx, dy;
    int i;

    npc_world_init(&world);
    make_desc(&desc, 0x00100001, "WANDERER", 500.0f, 500.0f, 1000.0f, 0);
    npc_world_spawn(&world, &desc, 1);

    for (i = 0; i < 600; ++i)
        npc_world_update(&world, 1.0f / 60.0f, player, 0.0f, false, NULL, 0);
    npc = npc_world_at(&world, 0);
    CHECK(npc != NULL);
    dx = npc->pos[0] - npc->home[0];
    dy = npc->pos[1] - npc->home[1];
    CHECK(sqrtf(dx * dx + dy * dy) <= NPC_WANDER_RADIUS + 1.0f);
    CHECK(npc->pos[2] == 1000.0f);

    /* Paused freezes the actor. */
    {
        float before[3];
        memcpy(before, npc->pos, sizeof before);
        for (i = 0; i < 60; ++i)
            npc_world_update(&world, 1.0f / 60.0f, player, 0.0f, true, NULL, 0);
        CHECK(npc->pos[0] == before[0]);
        CHECK(npc->pos[1] == before[1]);
    }
}

static void test_hostile_approach(void)
{
    NpcWorld world;
    NpcSpawnDesc desc;
    float player[3] = { 0.0f, 0.0f, 1000.0f };
    const Npc* npc;
    float dist;
    int i;

    npc_world_init(&world);
    make_desc(&desc, 0x00100001, "RAIDER", 200.0f, 0.0f, 1000.0f,
              NPC_FLAG_HOSTILE);
    npc_world_spawn(&world, &desc, 1);
    for (i = 0; i < 600; ++i)
        npc_world_update(&world, 1.0f / 60.0f, player, 0.0f, false, NULL, 0);
    npc = npc_world_at(&world, 0);
    dist = sqrtf(npc->pos[0] * npc->pos[0] + npc->pos[1] * npc->pos[1]);
    CHECK(dist <= NPC_APPROACH_DISTANCE + 2.0f);
    CHECK(dist >= NPC_APPROACH_DISTANCE - 2.0f);
    /* It faces the player: -X. */
    CHECK(fabsf(npc->yaw - 3.14159265f) < 0.2f);

    /* A friendly actor never closes in. */
    npc_world_clear(&world);
    make_desc(&desc, 0x00100002, "FRIEND", 200.0f, 0.0f, 1000.0f,
              NPC_FLAG_FRIENDLY);
    npc_world_spawn(&world, &desc, 1);
    for (i = 0; i < 600; ++i)
        npc_world_update(&world, 1.0f / 60.0f, player, 0.0f, false, NULL, 0);
    npc = npc_world_at(&world, 0);
    dist = sqrtf(npc->pos[0] * npc->pos[0] + npc->pos[1] * npc->pos[1]);
    CHECK(dist > NPC_APPROACH_DISTANCE);
}

static bool ground_cb(float x, float y, float* out_z, void* user)
{
    int* calls = (int*)user;
    (void)x;
    (void)y;
    ++*calls;
    *out_z = 1234.0f;
    return true;
}

static void test_ground_snap(void)
{
    NpcWorld world;
    NpcSpawnDesc desc;
    int calls = 0;

    npc_world_init(&world);
    make_desc(&desc, 0x00100001, "SNAPPED", 10.0f, 20.0f, 0.0f, 0);
    npc_world_spawn(&world, &desc, 1);
    npc_world_snap_ground(&world, ground_cb, &calls);
    CHECK(calls == 1);
    CHECK(npc_world_at(&world, 0)->pos[2] == 1234.0f);
    CHECK(npc_world_at(&world, 0)->home[2] == 1234.0f);
}

static void test_save_roundtrip(void)
{
    NpcWorld world;
    NpcSpawnDesc descs[2];
    SaveNpcState states[SAVE_MAX_NPCS];
    int count;

    npc_world_init(&world);
    make_desc(&descs[0], 0x00100001, "DEADGUY", 10.0f, 20.0f, 1000.0f, 0);
    make_desc(&descs[1], 0x00100002, "ALIVE", 30.0f, 40.0f, 1000.0f,
              NPC_FLAG_HOSTILE);
    npc_world_spawn(&world, descs, 2);
    CHECK(npc_damage(&world, 0, 100.0f));
    CHECK(!npc_damage(&world, 1, 15.0f));

    count = npc_world_collect_save(&world, states, SAVE_MAX_NPCS);
    CHECK(count == 2);
    CHECK(states[0].form_id == 0x00100001);
    CHECK((states[0].flags & NPC_FLAG_DEAD) != 0);
    CHECK(states[0].health == 0.0f);
    CHECK(states[1].health == 35.0f);
    CHECK(states[1].position[0] == 30.0f);

    /* A fresh world (as after a door transition) restores the state. */
    npc_world_clear(&world);
    npc_world_spawn(&world, descs, 2);
    CHECK(npc_world_apply_save(&world, states, count) == 2);
    CHECK(npc_world_at(&world, 0)->dead);
    CHECK(npc_world_at(&world, 1)->health == 35.0f);
    CHECK((npc_world_at(&world, 1)->flags & NPC_FLAG_HOSTILE) != 0);

    /* Unknown form IDs are ignored, not fatal. */
    states[0].form_id = 0x00ABCDEF;
    CHECK(npc_world_apply_save(&world, states, 1) == 0);

    CHECK(npc_world_collect_save(&world, states, 0) == 0);
    CHECK(npc_world_collect_save(NULL, states, 4) == 0);
}

static void test_save_section(void)
{
    u8 buffer[512];
    SaveWriter writer;
    SaveReader reader;
    SaveNpcState in[2];
    SaveNpcState out[2];
    int count = 0;
    SaveResult result;

    memset(in, 0, sizeof in);
    in[0].form_id = 0x00100001;
    in[0].cell_id = 0x000DAEBB;
    in[0].flags = NPC_FLAG_DEAD;
    in[0].health = 0.0f;
    in[0].position[0] = 1.0f;
    in[0].position[1] = 2.0f;
    in[0].position[2] = 3.0f;
    in[0].yaw = 0.5f;
    in[1].form_id = 0x00100002;
    in[1].cell_id = 0x000DAEBB;
    in[1].flags = NPC_FLAG_HOSTILE;
    in[1].health = 12.5f;
    in[1].position[0] = -4.0f;
    in[1].position[1] = -5.0f;
    in[1].position[2] = -6.0f;
    in[1].yaw = -0.5f;

    save_writer_init(&writer, buffer, sizeof buffer);
    result = save_npc_write(&writer, in, 2);
    CHECK(result == SAVE_OK);
    CHECK(save_writer_finish(&writer, 0, SAVE_GAME_ID, 0x000DA726, 0));

    {
        SaveFileView view;
        const SaveSectionView* section;
        CHECK(save_format_parse(buffer, writer.size, &view) == SAVE_OK);
        section = save_format_find_section(&view, SAVE_SECTION_NPCS);
        CHECK(section != NULL);
        if (section)
        {
            save_reader_init(&reader, buffer + section->payload_offset,
                             section->size);
            result = save_npc_read(&reader, section->version, section->size,
                                   out, 2, &count);
            CHECK(result == SAVE_OK);
        }
    }
    CHECK(count == 2);
    CHECK(out[0].form_id == in[0].form_id);
    CHECK(out[0].flags == in[0].flags);
    CHECK(out[0].position[2] == 3.0f);
    CHECK(out[1].health == 12.5f);
    CHECK(out[1].yaw == -0.5f);

    /* A zero form ID is rejected on write. */
    in[0].form_id = 0;
    save_writer_init(&writer, buffer, sizeof buffer);
    CHECK(save_npc_write(&writer, in, 2) == SAVE_BAD_SECTION);
}

/* ---- melee combat -------------------------------------------------------- */

static int run_frames(NpcWorld* world, int frames, const float player[3],
                      NpcAttackEvent* events, int capacity)
{
    int i, total = 0;
    for (i = 0; i < frames; ++i)
        total += npc_world_update(world, 1.0f / 60.0f, player, 0.0f, false,
                                  events, capacity);
    return total;
}

static void test_attack_lands(void)
{
    NpcWorld world;
    NpcSpawnDesc desc;
    NpcAttackEvent events[4];
    float player[3] = { 0.0f, 0.0f, 1000.0f };
    int landed;

    npc_world_init(&world);
    /* Inside NPC_ATTACK_RANGE, so the actor stops and strikes. */
    make_desc(&desc, 0x00100001, "RAIDER", 40.0f, 0.0f, 1000.0f,
              NPC_FLAG_HOSTILE);
    npc_world_spawn(&world, &desc, 1);

    /* The first strike lands after the wind-up, well inside one second. */
    landed = run_frames(&world, 60, player, events, 4);
    CHECK(landed == 1);
    CHECK(events[0].form_id == 0x00100001);
    CHECK(events[0].base_form_id == 0x00100002);
    CHECK(strcmp(events[0].name, "RAIDER") == 0);
    CHECK(events[0].damage == NPC_ATTACK_DAMAGE);
    CHECK(events[0].from[0] == 40.0f);
    CHECK(events[0].from[2] == 1000.0f);

    /* The next strike waits out NPC_ATTACK_INTERVAL plus the wind-up. */
    landed = run_frames(&world, 140, player, events, 4);
    CHECK(landed == 1);
    CHECK(events[0].damage == NPC_ATTACK_DAMAGE);

    /* Nothing lands in the gap between two strikes. */
    landed = run_frames(&world, 60, player, events, 4);
    CHECK(landed == 0);
}

static void test_attack_range(void)
{
    NpcWorld world;
    NpcSpawnDesc desc;
    NpcAttackEvent events[4];
    float player[3] = { 0.0f, 0.0f, 1000.0f };
    const Npc* npc;

    npc_world_init(&world);
    make_desc(&desc, 0x00100001, "RAIDER", 40.0f, 0.0f, 1000.0f,
              NPC_FLAG_HOSTILE);
    npc_world_spawn(&world, &desc, 1);

    /* Start a wind-up, then step out of reach: the strike is cancelled. */
    CHECK(run_frames(&world, 10, player, events, 4) == 0);
    npc = npc_world_at(&world, 0);
    CHECK(npc->attacking);
    CHECK(npc->windup > 0.0f);

    player[0] = 200.0f;
    CHECK(run_frames(&world, 60, player, events, 4) == 0);
    CHECK(!npc->attacking);
    CHECK(npc->windup == 0.0f);

    /* Walking back into reach resumes the attack. */
    player[0] = 0.0f;
    CHECK(run_frames(&world, 120, player, events, 4) >= 1);
}

static void test_attack_only_hostile(void)
{
    NpcWorld world;
    NpcSpawnDesc desc;
    NpcAttackEvent events[4];
    float player[3] = { 0.0f, 0.0f, 1000.0f };

    /* A friendly actor in reach never strikes. */
    npc_world_init(&world);
    make_desc(&desc, 0x00100001, "FRIEND", 40.0f, 0.0f, 1000.0f,
              NPC_FLAG_FRIENDLY);
    npc_world_spawn(&world, &desc, 1);
    CHECK(run_frames(&world, 300, player, events, 4) == 0);

    /* A dead hostile never strikes either. */
    npc_world_init(&world);
    make_desc(&desc, 0x00100002, "CORPSE", 40.0f, 0.0f, 1000.0f,
              NPC_FLAG_HOSTILE);
    npc_world_spawn(&world, &desc, 1);
    CHECK(npc_damage(&world, 0, 1000.0f));
    CHECK(run_frames(&world, 300, player, events, 4) == 0);

    /* A hostile outside NPC_NOTICE_RADIUS ignores the player entirely. */
    npc_world_init(&world);
    make_desc(&desc, 0x00100003, "DISTANT", 2000.0f, 0.0f, 1000.0f,
              NPC_FLAG_HOSTILE);
    npc_world_spawn(&world, &desc, 1);
    CHECK(run_frames(&world, 300, player, events, 4) == 0);
}

static void test_attack_damage_scaling(void)
{
    NpcWorld world;
    NpcSpawnDesc desc;
    NpcAttackEvent events[4];
    float player[3] = { 0.0f, 0.0f, 1000.0f };

    /* A tougher actor hits harder, clamped at NPC_ATTACK_DAMAGE_MAX. */
    npc_world_init(&world);
    make_desc(&desc, 0x00100001, "BOSS", 40.0f, 0.0f, 1000.0f,
              NPC_FLAG_HOSTILE);
    desc.health = 200.0f;
    npc_world_spawn(&world, &desc, 1);
    CHECK(run_frames(&world, 60, player, events, 4) == 1);
    CHECK(events[0].damage == NPC_ATTACK_DAMAGE_MAX);

    /* A frail actor still hurts, clamped at NPC_ATTACK_DAMAGE_MIN. */
    npc_world_init(&world);
    make_desc(&desc, 0x00100002, "WEAK", 40.0f, 0.0f, 1000.0f,
              NPC_FLAG_HOSTILE);
    desc.health = 10.0f;
    npc_world_spawn(&world, &desc, 1);
    CHECK(run_frames(&world, 60, player, events, 4) == 1);
    CHECK(events[0].damage == NPC_ATTACK_DAMAGE_MIN);
}

static void test_attack_event_capacity(void)
{
    NpcWorld world;
    NpcSpawnDesc descs[3];
    NpcAttackEvent events[4];
    float player[3] = { 0.0f, 0.0f, 1000.0f };

    npc_world_init(&world);
    make_desc(&descs[0], 0x00100001, "A", 40.0f, 0.0f, 1000.0f,
              NPC_FLAG_HOSTILE);
    make_desc(&descs[1], 0x00100002, "B", 0.0f, 40.0f, 1000.0f,
              NPC_FLAG_HOSTILE);
    make_desc(&descs[2], 0x00100003, "C", -40.0f, 0.0f, 1000.0f,
              NPC_FLAG_HOSTILE);
    npc_world_spawn(&world, descs, 3);

    /* Three actors land in the same window; the capacity caps the report. */
    CHECK(run_frames(&world, 60, player, events, 1) == 1);
    CHECK(run_frames(&world, 200, player, events, 4) == 3);

    /* A NULL buffer is allowed and simply reports nothing. */
    CHECK(run_frames(&world, 200, player, NULL, 0) == 0);
}

static void test_raycast_corpse(void)
{
    NpcWorld world;
    NpcSpawnDesc descs[2];
    float eye[3] = { 0.0f, 0.0f, 1000.0f + TEST_EYE_Z };
    float dist = -1.0f;

    npc_world_init(&world);
    make_desc(&descs[0], 0x00100001, "LIVE", 100.0f, 0.0f, 1000.0f,
              NPC_FLAG_FRIENDLY);
    make_desc(&descs[1], 0x00100002, "DEAD", 200.0f, 0.0f, 1000.0f,
              NPC_FLAG_FRIENDLY);
    npc_world_spawn(&world, descs, 2);
    CHECK(npc_damage(&world, 1, 1000.0f));

    /* The live actor is the weapon target; the corpse is not. */
    CHECK(npc_raycast(&world, eye, 0.0f, 0.0f, NPC_REACH, &dist) == 0);
    CHECK(npc_raycast_corpse(&world, eye, 0.0f, 0.0f, 512.0f, &dist) == 1);
    CHECK(dist > 180.0f && dist < 200.0f);

    /* Kill the near actor too: the corpse ray now finds it first. */
    CHECK(npc_damage(&world, 0, 1000.0f));
    CHECK(npc_raycast(&world, eye, 0.0f, 0.0f, NPC_REACH, &dist) == -1);
    CHECK(npc_raycast_corpse(&world, eye, 0.0f, 0.0f, 512.0f, &dist) == 0);

    /* Looking away finds nothing. */
    CHECK(npc_raycast_corpse(&world, eye, 3.14159265f, 0.0f, 512.0f,
                             &dist) == -1);
}

static void test_raycast_dir(void)
{
    NpcWorld world;
    NpcSpawnDesc descs[2];
    float eye[3] = { 0.0f, 0.0f, 1000.0f + TEST_EYE_Z };
    float dir[3] = { 1.0f, 0.0f, 0.0f };
    float dist = -1.0f;

    npc_world_init(&world);
    make_desc(&descs[0], 0x00100001, "NEAR", 100.0f, 0.0f, 1000.0f,
              NPC_FLAG_FRIENDLY);
    make_desc(&descs[1], 0x00100002, "FAR", 200.0f, 0.0f, 1000.0f,
              NPC_FLAG_FRIENDLY);
    npc_world_spawn(&world, descs, 2);

    /* The weapon path uses an explicit direction, not yaw/pitch. */
    CHECK(npc_raycast_dir(&world, eye, dir, NPC_REACH, &dist) == 0);
    CHECK(dist > 80.0f && dist < 100.0f);

    /* A direction that misses returns -1. */
    dir[0] = -1.0f;
    CHECK(npc_raycast_dir(&world, eye, dir, NPC_REACH, &dist) == -1);

    /* A short reach cannot touch the far actor. */
    dir[0] = 1.0f;
    eye[0] = 150.0f;
    CHECK(npc_raycast_dir(&world, eye, dir, 20.0f, &dist) == -1);
    CHECK(npc_raycast_dir(&world, eye, dir, NPC_REACH, &dist) == 1);

    /* A dead actor is not a target. */
    CHECK(npc_damage(&world, 1, 1000.0f));
    CHECK(npc_raycast_dir(&world, eye, dir, NPC_REACH, &dist) == -1);

    /* A zero direction must not divide by zero or hit anything. */
    dir[0] = 0.0f;
    CHECK(npc_raycast_dir(&world, eye, dir, NPC_REACH, &dist) == -1);
}

/* The reason the hitbox module exists: a shot at the head must report HEAD and
 * do double damage, and a shot at the chest must not.  Before the change the
 * actor was one capsule 72 tall, so the head sat outside it entirely. */
static void test_raycast_parts(void)
{
    NpcWorld world;
    NpcSpawnDesc descs[1];
    float eye[3] = { 0.0f, 0.0f, 1000.0f };
    float dir[3] = { 1.0f, 0.0f, 0.0f };
    float dist = -1.0f;
    u8 part = HITBOX_PART_NONE;

    npc_world_init(&world);
    make_desc(&descs[0], 0x00100001, "SETTLER", 100.0f, 0.0f, 1000.0f,
              NPC_FLAG_FRIENDLY);
    npc_world_spawn(&world, descs, 1);

    /* Head height: 0.91 of the 128-unit body. */
    eye[2] = 1000.0f + TEST_HEIGHT * 0.91f;
    CHECK(npc_raycast_hit(&world, eye, dir, NPC_REACH, &dist, &part) == 0);
    CHECK(part == HITBOX_PART_HEAD);
    CHECK(hitbox_damage_multiplier(part) == 2.0f);

    /* Chest height. */
    eye[2] = 1000.0f + TEST_HEIGHT * 0.72f;
    CHECK(npc_raycast_hit(&world, eye, dir, NPC_REACH, &dist, &part) == 0);
    CHECK(part == HITBOX_PART_TORSO);
    CHECK(hitbox_damage_multiplier(part) == 1.0f);

    /* Above the head is a clean miss, which the old 72-tall capsule could not
     * distinguish from a headshot. */
    eye[2] = 1000.0f + TEST_HEIGHT * 1.05f;
    CHECK(npc_raycast_hit(&world, eye, dir, NPC_REACH, &dist, &part) == -1);

    /* The head is nearer than the chest, so the headshot wins the tie. */
    eye[2] = 1000.0f + TEST_HEIGHT * 0.91f;
    CHECK(npc_raycast_hit(&world, eye, dir, NPC_REACH, &dist, &part) == 0);
    CHECK(dist > 80.0f && dist < 100.0f);

    /* npc_set_height rebuilds the layout, so a shorter actor's head drops. */
    CHECK(npc_set_height(&world, 0, TEST_HEIGHT * 0.5f));
    eye[2] = 1000.0f + TEST_HEIGHT * 0.91f;
    CHECK(npc_raycast_hit(&world, eye, dir, NPC_REACH, &dist, &part) == -1);
    eye[2] = 1000.0f + TEST_HEIGHT * 0.5f * 0.91f;
    CHECK(npc_raycast_hit(&world, eye, dir, NPC_REACH, &dist, &part) == 0);
    CHECK(part == HITBOX_PART_HEAD);

    /* A creature is a body plus a head, not a humanoid. */
    npc_world_init(&world);
    make_desc(&descs[0], 0x00100002, "BIGHORNER", 100.0f, 0.0f, 1000.0f,
              NPC_FLAG_HOSTILE);
    descs[0].flags &= ~NPC_FLAG_HUMANOID;
    descs[0].height = 121.0f;
    descs[0].radius = 24.0f;
    npc_world_spawn(&world, descs, 1);
    /* A bighorner is 145 long, so its head sits 137 units from its origin --
     * past NPC_REACH.  The weapon ray uses a longer range than the interaction
     * ray for exactly this reason. */
    eye[2] = 1000.0f + 121.0f * 0.70f;
    CHECK(npc_raycast_hit(&world, eye, dir, 512.0f, &dist, &part) == 0);
    CHECK(part == HITBOX_PART_HEAD);
    eye[2] = 1000.0f + 121.0f * 0.55f;
    CHECK(npc_raycast_hit(&world, eye, dir, 512.0f, &dist, &part) == 0);
    CHECK(part == HITBOX_PART_TORSO);
}

int main(void)
{
    test_spawn();
    test_spawn_cap();
    test_raycast();
    test_damage();
    test_talk();
    test_wander();
    test_hostile_approach();
    test_ground_snap();
    test_save_roundtrip();
    test_save_section();
    test_attack_lands();
    test_attack_range();
    test_attack_only_hostile();
    test_attack_damage_scaling();
    test_attack_event_capacity();
    test_raycast_corpse();
    test_raycast_dir();
    test_raycast_parts();
    printf("%d checks, %d failed\n", s_checks, s_failures);
    return s_failures == 0 ? 0 : 1;
}
