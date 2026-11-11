/* Host unit tests for the CES1 save format, slots and load bridge.
 *
 * Build with a host C compiler:
 *   make -C platform/fnvload/tests run
 * The 3DS build does not include this file. */

#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#ifdef _WIN32
#include <direct.h>
#define TEST_MKDIR(path) _mkdir(path)
#define TEST_RMDIR(path) _rmdir(path)
#else
#include <sys/stat.h>
#include <unistd.h>
#define TEST_MKDIR(path) mkdir(path, 0777)
#define TEST_RMDIR(path) rmdir(path)
#endif

#include "game_state.h"
#include "save_debug.h"
#include "save_format.h"
#include "save_game.h"
#include "save_inventory.h"
#include "save_metadata.h"
#include "save_physics.h"
#include "save_player.h"
#include "save_quests.h"
#include "save_world.h"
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

#define CHECK_NEAR(a, b, tol) do { \
    ++s_checks; \
    double _a = (a), _b = (b); \
    if (fabs(_a - _b) > (tol)) { \
        ++s_failures; \
        printf("FAIL %s:%d: %s = %.6f, expected %.6f\n", \
               __FILE__, __LINE__, #a, _a, _b); \
    } \
} while (0)

static const char* const TEST_ROOT = "save_test_out";

/* game_state.c is linked so the load path writes into the real GameState.
 * Its UI side effects are stubbed here. */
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

/* ---- little helpers ------------------------------------------------------ */

static void put_u32(u8* p, u32 value)
{
    p[0] = (u8)value;
    p[1] = (u8)(value >> 8);
    p[2] = (u8)(value >> 16);
    p[3] = (u8)(value >> 24);
}

static void repair_crcs(u8* data, u32 size)
{
    u32 payload = size - SAVE_HEADER_SIZE;
    put_u32(data + 32, payload);
    put_u32(data + 36, save_crc32(data + SAVE_HEADER_SIZE, payload));
    put_u32(data + 40, save_crc32(data, SAVE_HEADER_SIZE - 4u));
}

static u64 fixed_clock(void)
{
    return 1700000000u;
}

static bool read_all(const char* path, u8* buffer, u32 capacity, u32* size)
{
    FILE* f = fopen(path, "rb");
    long n;
    if (!f)
        return false;
    fseek(f, 0, SEEK_END);
    n = ftell(f);
    if (n < 0 || (u32)n > capacity)
    {
        fclose(f);
        return false;
    }
    fseek(f, 0, SEEK_SET);
    if (n > 0 && fread(buffer, 1, (size_t)n, f) != (size_t)n)
    {
        fclose(f);
        return false;
    }
    fclose(f);
    *size = (u32)n;
    return true;
}

static bool write_all(const char* path, const u8* buffer, u32 size)
{
    FILE* f = fopen(path, "wb");
    if (!f)
        return false;
    if (size > 0 && fwrite(buffer, 1, size, f) != size)
    {
        fclose(f);
        return false;
    }
    return fclose(f) == 0;
}

static void remove_slot_files(void)
{
    static const char* const names[] = {
        "slot0.sav", "slot0.tmp", "slot0.bak",
        "slot1.sav", "slot1.tmp", "slot1.bak",
        "slot2.sav", "slot2.tmp", "slot2.bak",
        "autosave.sav", "autosave.tmp", "autosave.bak"
    };
    char path[256];
    size_t i;
    for (i = 0; i < sizeof names / sizeof names[0]; ++i)
    {
        snprintf(path, sizeof path, "%s/%s", TEST_ROOT, names[i]);
        remove(path);
    }
    snprintf(path, sizeof path, "%s/slot0.bak", TEST_ROOT);
    TEST_RMDIR(path);
}

static int build_complete_file(u8* buffer, u32 capacity, u32* out_size)
{
    SaveWriter writer;
    SavePlayerState player;
    SaveInventoryEntry inventory[2];
    SaveQuestState quest;
    SaveWorldReference refs[2];
    SaveTimeState time;
    SaveMetadata metadata;
    int i;

    memset(&player, 0, sizeof player);
    player.actor_form_id = 0x00000014u;
    player.world_id = 0x0000003Cu;
    player.cell_id = 0x0008A1B2u;
    player.position[0] = 100.0f;
    player.position[1] = -20.5f;
    player.position[2] = 42.0f;
    player.rotation[0] = 0.0f;
    player.rotation[1] = 0.0f;
    player.rotation[2] = 0.3826834f;
    player.rotation[3] = 0.9238795f;
    player.hp = 77.0f;
    player.max_hp = 100.0f;
    player.ap = 44.0f;
    player.max_ap = 100.0f;
    player.radiation = 12.0f;
    player.effect_count = 1;
    player.effects[0].id = 2;
    player.effects[0].magnitude = 25;
    player.effects[0].flags = SAVE_EFFECT_ACTIVE;

    memset(inventory, 0, sizeof inventory);
    inventory[0].base_form_id = 0x00000050u;
    inventory[0].instance_id = 0x01000001u;
    inventory[0].count = 2;
    inventory[0].condition = 88.5f;
    inventory[0].flags = SAVE_ITEM_FLAG_EQUIPPED | SAVE_ITEM_FLAG_FAVORITE;
    inventory[1].base_form_id = 0x00000051u;
    inventory[1].count = 12;

    memset(&quest, 0, sizeof quest);
    quest.quest_form_id = 0x00104C1Au;
    quest.stage = 30;
    quest.flags = SAVE_QUEST_ACTIVE;

    memset(refs, 0, sizeof refs);
    refs[0].form_id = 0x0010901Du;
    refs[0].cell_id = 0x0008A1B2u;
    refs[0].flags = SAVE_REF_OPEN | SAVE_REF_UNLOCKED;
    refs[0].state = 1;
    refs[1].form_id = 0x0010901Eu;
    refs[1].cell_id = 0x0008A1B2u;
    refs[1].flags = SAVE_REF_PICKED | SAVE_REF_FLAG_HAS_TRANSFORM;
    for (i = 0; i < 3; ++i)
        refs[1].position[i] = 1.0f + (float)i;
    refs[1].rotation[3] = 1.0f;

    memset(&time, 0, sizeof time);
    time.seconds = 8u * 3600u + 123u;
    time.day = 3;

    memset(&metadata, 0, sizeof metadata);
    metadata.player_level = 7;
    metadata.xp = 900;
    metadata.xp_next = 1000;
    metadata.caps = 321;
    for (i = 0; i < 7; ++i)
        metadata.special[i] = 4 + i;
    metadata.play_time_seconds = 555;
    snprintf(metadata.location, sizeof metadata.location, "GOODSPRINGS");

    save_writer_init(&writer, buffer, capacity);
    if (save_player_write(&writer, &player) != SAVE_OK) return 1;
    if (save_inventory_write(&writer, inventory, 2) != SAVE_OK) return 2;
    if (save_quest_write(&writer, &quest, 1) != SAVE_OK) return 3;
    if (save_world_write(&writer, refs, 2) != SAVE_OK) return 4;
    {
        PersistentObjectState object;
        memset(&object, 0, sizeof object);
        object.form_id = 0x00109020u;
        object.base_form_id = 0x00000052u;
        object.cell_id = 0x0008A1B2u;
        object.flags = SAVE_OBJECT_FLAG_PERSISTENT;
        object.object_state = 2;
        object.position[0] = 7.0f;
        object.rotation[3] = 1.0f;
        if (save_physics_write(&writer, &object, 1) != SAVE_OK) return 5;
    }
    if (save_time_write(&writer, &time) != SAVE_OK) return 6;
    if (save_metadata_write(&writer, &metadata) != SAVE_OK) return 7;
    if (!save_writer_finish(&writer, 0, SAVE_GAME_ID, 0x0000003Cu,
                            fixed_clock()))
        return 8;
    *out_size = writer.size;
    return 0;
}

/* ---- format tests -------------------------------------------------------- */

static void test_header_and_sections(void)
{
    static u8 buffer[SAVE_MAX_FILE_SIZE];
    u32 size = 0;
    SaveFileView view;
    const SaveSectionView* section;
    SaveReader reader;
    SavePlayerState player;
    SaveInventoryEntry inventory[2];
    SaveQuestState quest;
    SaveWorldReference refs[2];
    SaveTimeState time;
    SaveMetadata metadata;
    PersistentObjectState object;
    int count;
    int i;

    CHECK(build_complete_file(buffer, sizeof buffer, &size) == 0);
    CHECK(size > SAVE_HEADER_SIZE);
    CHECK(save_format_parse(buffer, size, &view) == SAVE_OK);
    CHECK(memcmp(view.header.magic, SAVE_MAGIC, 4) == 0);
    CHECK(view.header.format_version == SAVE_FORMAT_VERSION);
    CHECK(view.header.header_size == SAVE_HEADER_SIZE);
    CHECK(view.header.game_id == SAVE_GAME_ID);
    CHECK(view.header.world_id == 0x0000003Cu);
    CHECK(view.header.save_timestamp == fixed_clock());
    CHECK(view.section_count == 7);

    section = (SaveSectionView*)save_format_find_section(&view,
                                                         SAVE_SECTION_PLAYER);
    CHECK(section != NULL);
    save_reader_init(&reader, buffer + section->payload_offset, section->size);
    CHECK(save_player_read(&reader, section->version, section->size,
                           &player) == SAVE_OK);
    CHECK(player.actor_form_id == 0x00000014u);
    CHECK(player.effect_count == 1);
    CHECK_NEAR(player.position[0], 100.0f, 0.0001f);
    CHECK_NEAR(player.hp, 77.0f, 0.0001f);

    section = save_format_find_section(&view, SAVE_SECTION_INVENTORY);
    CHECK(section != NULL);
    save_reader_init(&reader, buffer + section->payload_offset, section->size);
    count = 0;
    CHECK(save_inventory_read(&reader, section->version, section->size,
                              inventory, 2, &count) == SAVE_OK);
    CHECK(count == 2);
    CHECK(inventory[0].instance_id == 0x01000001u);
    CHECK(inventory[0].flags & SAVE_ITEM_FLAG_EQUIPPED);

    section = save_format_find_section(&view, SAVE_SECTION_QUEST);
    CHECK(section != NULL);
    save_reader_init(&reader, buffer + section->payload_offset, section->size);
    count = 0;
    CHECK(save_quest_read(&reader, section->version, section->size, &quest, 1,
                          &count) == SAVE_OK);
    CHECK(count == 1);
    CHECK(quest.stage == 30);

    section = save_format_find_section(&view, SAVE_SECTION_WORLD);
    CHECK(section != NULL);
    save_reader_init(&reader, buffer + section->payload_offset, section->size);
    count = 0;
    CHECK(save_world_read(&reader, section->version, section->size, refs, 2,
                          &count) == SAVE_OK);
    CHECK(count == 2);
    CHECK(refs[1].flags & SAVE_REF_FLAG_HAS_TRANSFORM);
    CHECK_NEAR(refs[1].position[2], 3.0f, 0.0001f);

    section = save_format_find_section(&view, SAVE_SECTION_DYNAMIC_OBJECTS);
    CHECK(section != NULL);
    save_reader_init(&reader, buffer + section->payload_offset, section->size);
    count = 0;
    CHECK(save_physics_read(&reader, section->version, section->size, &object,
                            1, &count) == SAVE_OK);
    CHECK(count == 1);
    CHECK(object.form_id == 0x00109020u);
    CHECK(object.object_state == 2);

    section = save_format_find_section(&view, SAVE_SECTION_TIME);
    CHECK(section != NULL);
    save_reader_init(&reader, buffer + section->payload_offset, section->size);
    CHECK(save_time_read(&reader, section->version, section->size, &time) ==
          SAVE_OK);
    CHECK(time.day == 3);
    CHECK(time.seconds == 8u * 3600u + 123u);

    section = save_format_find_section(&view, SAVE_SECTION_METADATA);
    CHECK(section != NULL);
    save_reader_init(&reader, buffer + section->payload_offset, section->size);
    CHECK(save_metadata_read(&reader, section->version, section->size,
                             &metadata) == SAVE_OK);
    CHECK(metadata.player_level == 7);
    CHECK(strcmp(metadata.location, "GOODSPRINGS") == 0);
    for (i = 0; i < 7; ++i)
        CHECK(metadata.special[i] == (u32)(4 + i));
}

static void test_unknown_section_and_errors(void)
{
    static u8 original[SAVE_MAX_FILE_SIZE];
    static u8 buffer[SAVE_MAX_FILE_SIZE];
    u32 size = 0;
    SaveFileView view;
    SaveWriter writer;
    u32 pos;
    u32 section_size_offset = 0;

    CHECK(build_complete_file(original, sizeof original, &size) == 0);

    /* An optional unknown section is skipped when its size is valid. */
    memcpy(buffer, original, size);
    save_writer_init(&writer, buffer, sizeof buffer);
    writer.size = size;
    CHECK(save_writer_section_begin(&writer, 0x00001234u, 99) == true);
    save_writer_bytes(&writer, "future", 6);
    CHECK(save_writer_section_end(&writer) == true);
    CHECK(save_writer_finish(&writer, 0, SAVE_GAME_ID, 0x0000003Cu,
                             fixed_clock()) == true);
    CHECK(save_format_parse(buffer, writer.size, &view) == SAVE_OK);
    CHECK(view.section_count == 8);

    /* An unknown section with the required bit must fail. */
    memcpy(buffer, original, size);
    save_writer_init(&writer, buffer, sizeof buffer);
    writer.size = size;
    CHECK(save_writer_section_begin(&writer, 0x80001234u, 1) == true);
    CHECK(save_writer_section_end(&writer) == true);
    CHECK(save_writer_finish(&writer, 0, SAVE_GAME_ID, 0x0000003Cu,
                             fixed_clock()) == true);
    CHECK(save_format_parse(buffer, writer.size, &view) == SAVE_BAD_SECTION);

    /* Bad magic. */
    memcpy(buffer, original, size);
    buffer[0] = 'X';
    CHECK(save_format_parse(buffer, size, &view) == SAVE_BAD_MAGIC);

    /* Unsupported format version, with a repaired header CRC so the version
     * check is the one that fires. */
    memcpy(buffer, original, size);
    put_u32(buffer + 4, 99);
    repair_crcs(buffer, size);
    CHECK(save_format_parse(buffer, size, &view) == SAVE_BAD_VERSION);

    /* Payload corruption. */
    memcpy(buffer, original, size);
    buffer[size - 1] ^= 0x5Au;
    CHECK(save_format_parse(buffer, size, &view) == SAVE_BAD_CRC);

    /* Truncated file. */
    CHECK(save_format_parse(original, size - 1, &view) == SAVE_BAD_SIZE);

    /* A section size past the payload end. */
    memcpy(buffer, original, size);
    pos = SAVE_HEADER_SIZE;
    while (pos + SAVE_SECTION_HEADER_SIZE <= size)
    {
        u32 type = (u32)buffer[pos] | ((u32)buffer[pos + 1] << 8) |
                   ((u32)buffer[pos + 2] << 16) |
                   ((u32)buffer[pos + 3] << 24);
        u32 section_len = (u32)buffer[pos + 8] |
                          ((u32)buffer[pos + 9] << 8) |
                          ((u32)buffer[pos + 10] << 16) |
                          ((u32)buffer[pos + 11] << 24);
        if (type == SAVE_SECTION_INVENTORY)
        {
            section_size_offset = pos + 8;
            break;
        }
        pos += SAVE_SECTION_HEADER_SIZE + section_len;
    }
    CHECK(section_size_offset != 0);
    put_u32(buffer + section_size_offset, size * 2u);
    repair_crcs(buffer, size);
    CHECK(save_format_parse(buffer, size, &view) == SAVE_BAD_SECTION);
}

static void test_player_missing_reference(void)
{
    u8 buffer[512];
    SaveWriter writer;
    SaveFileView view;
    SaveReader reader;
    SavePlayerState player;
    const SaveSectionView* section;

    memset(&player, 0, sizeof player);
    player.actor_form_id = 0;
    player.max_hp = 100.0f;
    player.max_ap = 100.0f;
    save_writer_init(&writer, buffer, sizeof buffer);
    CHECK(save_player_write(&writer, &player) == SAVE_OK);
    CHECK(save_writer_finish(&writer, 0, SAVE_GAME_ID, 1, 2) == true);
    CHECK(save_format_parse(buffer, writer.size, &view) == SAVE_OK);
    section = save_format_find_section(&view, SAVE_SECTION_PLAYER);
    CHECK(section != NULL);
    save_reader_init(&reader, buffer + section->payload_offset, section->size);
    CHECK(save_player_read(&reader, section->version, section->size,
                           &player) == SAVE_MISSING_REFERENCE);
}

/* ---- slot / bridge tests ------------------------------------------------- */

static void reset_state_for_save(void)
{
    SaveInventoryEntry item;
    SaveQuestState quest;
    SaveWorldReference ref;
    PersistentObjectState object;

    game_state_init();
    game_state_set_world(0x0000003Cu, 0x0008A1B2u);
    game_state_set_location("GOODSPRINGS", 10.0f, 20.0f, 30.0f, 0.5f, 0, 0);
    game_state_set_position(10.0f, 20.0f, 30.0f, 0.5f, 0, 0);
    game_state_set_player_view(0.5f, 0.1f);
    game_state()->hp = 66;
    game_state()->ap = 33;
    game_state()->radiation = 7;
    game_state()->level = 4;

    memset(&item, 0, sizeof item);
    item.base_form_id = 0x00000050u;
    item.instance_id = 0x01000002u;
    item.count = 3;
    item.condition = 90.0f;
    item.flags = SAVE_ITEM_FLAG_EQUIPPED;
    CHECK(game_state_inventory_add(&item));

    memset(&quest, 0, sizeof quest);
    quest.quest_form_id = 0x00104C1Au;
    quest.stage = 20;
    quest.flags = SAVE_QUEST_ACTIVE;
    CHECK(game_state_quest_set(quest.quest_form_id, quest.stage, quest.flags));

    memset(&ref, 0, sizeof ref);
    ref.form_id = 0x0010901Du;
    ref.cell_id = 0x0008A1B2u;
    ref.flags = SAVE_REF_OPEN | SAVE_REF_UNLOCKED;
    ref.state = 0;
    CHECK(game_state_world_set(&ref));

    memset(&object, 0, sizeof object);
    object.form_id = 0x00109020u;
    object.base_form_id = 0x00000052u;
    object.cell_id = 0x0008A1B2u;
    object.flags = SAVE_OBJECT_FLAG_PERSISTENT;
    object.object_state = 2;
    object.position[0] = 5.0f;
    object.rotation[3] = 1.0f;
    CHECK(game_state_register_dynamic_object(&object));
}

static void test_slots_and_roundtrip(void)
{
    SaveInfo info[SAVE_SLOT_COUNT + 1];
    int count;

    reset_state_for_save();
    CHECK(save_game_write(0) == true);
    CHECK(save_game_exists(0) == true);
    CHECK(save_game_read_info(0, &info[0]) == SAVE_OK);
    CHECK(info[0].valid == true);
    CHECK(info[0].player_level == 4);
    CHECK(info[0].world_id == 0x0000003Cu);
    CHECK(info[0].timestamp == fixed_clock());
    CHECK(strcmp(info[0].location, "UNKNOWN") != 0);

    /* Scramble the live state, then load the slot. */
    game_state()->hp = 1;
    game_state()->ap = 0;
    game_state()->inventory_count = 0;
    game_state()->world_ref_count = 0;
    game_state()->quest_count = 0;
    game_state()->dynamic_object_count = 0;
    CHECK(save_game_load(0) == true);
    CHECK(game_state()->hp == 66);
    CHECK(game_state()->ap == 33);
    CHECK(game_state()->radiation == 7);
    CHECK(game_state()->level == 4);
    CHECK(game_state()->inventory_count == 1);
    CHECK(game_state()->world_ref_count == 1);
    CHECK(game_state()->quest_count == 1);
    CHECK(game_state()->dynamic_object_count == 1);
    CHECK(game_state_world_has_flag(0x0010901Du, SAVE_REF_OPEN));
    CHECK(game_state_dynamic_find(0x00109020u) != NULL);
    CHECK_NEAR(game_state()->pos[0], 10.0f, 0.01f);
    CHECK_NEAR(game_state()->pitch, 0.1f, 0.01f);

    /* Multiple slots survive independently. */
    game_state()->hp = 9;
    game_state()->level = 9;
    CHECK(save_game_write(1) == true);
    count = save_game_list(info, SAVE_SLOT_COUNT + 1);
    CHECK(count >= 2);
    CHECK(info[0].slot == 0);
    CHECK(info[1].slot == 1);
    CHECK(save_game_load(0) == true);
    CHECK(game_state()->hp == 66);
    CHECK(save_game_load(1) == true);
    CHECK(game_state()->hp == 9);
    CHECK(save_game_delete(1) == true);
    CHECK(!save_game_exists(1));

    /* Autosave slot. */
    CHECK(save_game_write(SAVE_SLOT_AUTOSAVE) == true);
    CHECK(save_game_exists(SAVE_SLOT_AUTOSAVE) == true);
    CHECK(save_game_load(SAVE_SLOT_AUTOSAVE) == true);
    CHECK(save_game_delete(SAVE_SLOT_AUTOSAVE) == true);
}

static void test_corrupt_file_keeps_state(void)
{
    static u8 buffer[SAVE_MAX_FILE_SIZE];
    char path[256];
    u32 size = 0;
    int hp;

    reset_state_for_save();
    CHECK(save_game_write(0) == true);
    CHECK(save_game_slot_path(0, SAVE_EXT, path, sizeof path) == true);
    CHECK(read_all(path, buffer, sizeof buffer, &size));
    buffer[size / 2] ^= 0x33u;
    CHECK(write_all(path, buffer, size));
    hp = game_state()->hp;
    CHECK(save_game_load(0) == false);
    CHECK(game_state()->hp == hp);
}

static void test_atomic_failure_keeps_previous(void)
{
    char bak[256];
    int hp;

    reset_state_for_save();
    CHECK(save_game_write(0) == true);
    hp = game_state()->hp;

    /* A directory at the backup path makes the backup rename fail.  The old
     * slot must stay intact and the temporary file must not become visible. */
    CHECK(save_game_slot_path(0, SAVE_BAK_EXT, bak, sizeof bak) == true);
    remove(bak);
    CHECK(TEST_MKDIR(bak) == 0);
    game_state()->hp = 11;
    CHECK(save_game_write(0) == false);
    CHECK(save_game_load(0) == true);
    CHECK(game_state()->hp == hp);
    CHECK(TEST_RMDIR(bak) == 0);
}

static void test_no_space_and_limits(void)
{
    reset_state_for_save();
    save_game_set_max_file_size(16);
    CHECK(save_game_write_result(2) == SAVE_NO_SPACE);
    CHECK(!save_game_exists(2));
    save_game_set_max_file_size(0);
    CHECK(save_game_max_file_size() == SAVE_MAX_FILE_SIZE);
}

static bool hook_prepare_ok(void* user, u32 world_id, u32 cell_id)
{
    (void)user;
    (void)world_id;
    (void)cell_id;
    return true;
}

static bool hook_prepare_fail(void* user, u32 world_id, u32 cell_id)
{
    (void)user;
    (void)world_id;
    (void)cell_id;
    return false;
}

static int s_applied_player;
static int s_applied_inventory;
static int s_applied_world;
static int s_restored_dynamic;

static void hook_apply_player(void* user, const SavePlayerState* player)
{
    (void)user;
    if (player && player->actor_form_id == 0x00000014u)
        ++s_applied_player;
}

static void hook_apply_inventory(void* user, int count)
{
    (void)user;
    s_applied_inventory = count;
}

static void hook_apply_world(void* user, int count)
{
    (void)user;
    s_applied_world = count;
}

static void hook_restore_dynamic(void* user, const PersistentObjectState* object)
{
    (void)user;
    if (object)
        ++s_restored_dynamic;
}

static void test_hooks_and_missing_world(void)
{
    SaveGameHooks hooks;
    int hp;

    reset_state_for_save();
    CHECK(save_game_write(0) == true);
    hp = game_state()->hp;

    memset(&hooks, 0, sizeof hooks);
    hooks.prepare_world = hook_prepare_fail;
    save_game_set_hooks(&hooks);
    CHECK(save_game_load_result(0) == SAVE_MISSING_WORLD);
    CHECK(game_state()->hp == hp);

    memset(&hooks, 0, sizeof hooks);
    hooks.prepare_world = hook_prepare_ok;
    hooks.apply_player = hook_apply_player;
    hooks.apply_inventory = hook_apply_inventory;
    hooks.apply_world = hook_apply_world;
    hooks.restore_dynamic = hook_restore_dynamic;
    save_game_set_hooks(&hooks);
    s_applied_player = 0;
    s_applied_inventory = 0;
    s_applied_world = 0;
    s_restored_dynamic = 0;
    CHECK(save_game_load(0) == true);
    CHECK(s_applied_player == 1);
    CHECK(s_applied_inventory == 1);
    CHECK(s_applied_world == 1);
    CHECK(s_restored_dynamic == 1);
    save_game_set_hooks(NULL);
}

static void test_dynamic_object_interface(void)
{
    PersistentObjectState object;
    PersistentObjectState collected[4];
    int count;

    game_state_init();
    memset(&object, 0, sizeof object);
    object.form_id = 0x00000100u;
    object.base_form_id = 0x00000101u;
    object.cell_id = 5;
    object.flags = SAVE_OBJECT_FLAG_PERSISTENT;
    object.object_state = 1;
    object.position[0] = 1.0f;
    object.rotation[3] = 1.0f;
    CHECK(game_state_register_dynamic_object(&object));
    CHECK(!game_state_register_dynamic_object(&object) ||
          game_state()->dynamic_object_count == 1);

    game_state_collect_dynamic_objects(collected, 4);
    CHECK(collected[0].form_id == 0x00000100u);

    object.object_state = 3;
    object.position[0] = 9.0f;
    CHECK(game_state_update_dynamic_object(&object));
    CHECK_NEAR(game_state_dynamic_find(object.form_id)->position[0], 9.0f,
               0.0001f);

    object.form_id = 0x00000102u;
    CHECK(game_state_restore_dynamic_object(&object));
    count = game_state_collect_dynamic_objects(collected, 4);
    CHECK(count == 2);
    CHECK(game_state_remove_dynamic_object(0x00000100u));
    CHECK(game_state_dynamic_find(0x00000100u) == NULL);
}

static void test_malformed_settings_does_not_affect_saves(void)
{
    char path[256];
    static const char garbage[] = "not a settings file\n";
    u8 buffer[32];
    u32 size = 0;

    snprintf(path, sizeof path, "%s/pipboy_bad.cfg", TEST_ROOT);
    CHECK(write_all(path, (const u8*)garbage, (u32)(sizeof garbage - 1)));
    CHECK(read_all(path, buffer, sizeof buffer, &size));
    reset_state_for_save();
    CHECK(save_game_write(0) == true);
    CHECK(save_game_load(0) == true);
    remove(path);
}

int main(void)
{
    TEST_MKDIR(TEST_ROOT);
    remove_slot_files();
    save_game_set_root(TEST_ROOT);
    save_game_set_clock(fixed_clock);

    test_header_and_sections();
    test_unknown_section_and_errors();
    test_player_missing_reference();
    test_slots_and_roundtrip();
    test_corrupt_file_keeps_state();
    test_atomic_failure_keeps_previous();
    test_no_space_and_limits();
    test_hooks_and_missing_world();
    test_dynamic_object_interface();
    test_malformed_settings_does_not_affect_saves();

    remove_slot_files();
    TEST_RMDIR(TEST_ROOT);

    printf("test_save: %d checks, %d failures\n", s_checks, s_failures);
    return s_failures == 0 ? 0 : 1;
}
