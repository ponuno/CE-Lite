/* Save slots, attention-free atomic replacement and the load bridge. */

#include <errno.h>
#include <stdio.h>
#include <string.h>
#include <time.h>

#include "save_game.h"
#include "save_debug.h"
#include "save_inventory.h"
#include "save_metadata.h"
#include "save_npc.h"
#include "save_physics.h"
#include "save_player.h"
#include "save_quests.h"
#include "save_gameplay.h"

static u8 s_gameplay_payload[SAVE_MAX_GAMEPLAY];
static u32 s_gameplay_size;
static bool s_gameplay_present;
static bool s_gameplay_legacy;
#include "save_world.h"
#include "game_state.h"

static char s_root[192] = SAVE_DIR_DEFAULT;
static SaveGameHooks s_hooks;
static u64 (*s_clock)(void);
static SaveIoFaultFn s_io_fault;
static u32 s_max_file_size = SAVE_MAX_FILE_SIZE;
static bool s_verbose;

static u8 s_buffer[SAVE_MAX_FILE_SIZE];
static GameState s_staged;

/* ---- helpers ------------------------------------------------------------- */

static u64 default_clock(void)
{
    time_t now = time(NULL);
    return now < 0 ? 0u : (u64)now;
}

void save_game_set_root(const char* root)
{
    size_t n;
    if (!root || !root[0])
    {
        snprintf(s_root, sizeof s_root, "%s", SAVE_DIR_DEFAULT);
        return;
    }
    snprintf(s_root, sizeof s_root, "%s", root);
    n = strlen(s_root);
    while (n > 1 && (s_root[n - 1] == '/' || s_root[n - 1] == '\\'))
        s_root[--n] = 0;
}

const char* save_game_root(void)
{
    return s_root;
}

void save_game_set_hooks(const SaveGameHooks* hooks)
{
    if (hooks)
        s_hooks = *hooks;
    else
        memset(&s_hooks, 0, sizeof s_hooks);
}

const SaveGameHooks* save_game_hooks(void)
{
    return &s_hooks;
}

void save_game_set_clock(u64 (*clock)(void))
{
    s_clock = clock;
}

void save_game_set_io_fault(SaveIoFaultFn fn)
{
    s_io_fault = fn;
}

static bool io_fault(SaveIoStep step, int slot, const char* path)
{
    return s_io_fault && s_io_fault(step, slot, path);
}

void save_game_set_max_file_size(u32 size)
{
    if (size == 0)
        size = SAVE_MAX_FILE_SIZE;
    if (size < 16)
        size = 16;
    if (size > SAVE_MAX_FILE_SIZE)
        size = SAVE_MAX_FILE_SIZE;
    s_max_file_size = size;
}

u32 save_game_max_file_size(void)
{
    return s_max_file_size;
}

void save_game_set_verbose(bool verbose)
{
    s_verbose = verbose;
    save_debug_set_verbose(verbose);
}

const char* save_game_slot_name(int slot)
{
    static char name[16];
    if (slot == SAVE_SLOT_AUTOSAVE)
        return "autosave";
    if (slot < 0 || slot >= SAVE_SLOT_COUNT)
        return "invalid";
    snprintf(name, sizeof name, "slot%d", slot);
    return name;
}

bool save_game_slot_path(int slot, const char* extension, char* out,
                         u32 out_size)
{
    const char* name;
    if (!out || out_size == 0 || !extension)
        return false;
    if (slot < 0 && slot != SAVE_SLOT_AUTOSAVE)
        return false;
    if (slot >= SAVE_SLOT_COUNT)
        return false;
    name = save_game_slot_name(slot);
    if (snprintf(out, out_size, "%s/%s%s", s_root, name, extension) >=
        (int)out_size)
        return false;
    return true;
}

static bool slot_valid(int slot)
{
    return slot == SAVE_SLOT_AUTOSAVE ||
           (slot >= 0 && slot < SAVE_SLOT_COUNT);
}

static bool file_exists(const char* path)
{
    FILE* f = fopen(path, "rb");
    if (!f)
        return false;
    fclose(f);
    return true;
}

static SaveResult read_file(const char* path, u8* buffer, u32 capacity,
                            u32* out_size)
{
    FILE* f;
    long size;
    if (!path || !buffer || !out_size)
        return SAVE_INTERNAL_ERROR;
    *out_size = 0;
    f = fopen(path, "rb");
    if (!f)
        return SAVE_IO_ERROR;
    if (fseek(f, 0, SEEK_END) != 0)
    {
        fclose(f);
        return SAVE_IO_ERROR;
    }
    size = ftell(f);
    if (size < 0)
    {
        fclose(f);
        return SAVE_IO_ERROR;
    }
    *out_size = (u32)size;
    if ((u32)size > capacity)
    {
        fclose(f);
        return SAVE_BAD_SIZE;
    }
    if (fseek(f, 0, SEEK_SET) != 0)
    {
        fclose(f);
        return SAVE_IO_ERROR;
    }
    if (size > 0 && fread(buffer, 1, (size_t)size, f) != (size_t)size)
    {
        fclose(f);
        return SAVE_IO_ERROR;
    }
    if (fclose(f) != 0)
        return SAVE_IO_ERROR;
    return SAVE_OK;
}

static SaveResult write_file(const char* path, const u8* data, u32 size)
{
    FILE* f;
    int saved_errno = 0;
    if (!path || !data)
        return SAVE_INTERNAL_ERROR;
    f = fopen(path, "wb");
    if (!f)
        return errno == ENOSPC ? SAVE_NO_SPACE : SAVE_IO_ERROR;
    if (size != 0 && fwrite(data, 1, size, f) != size)
    {
        saved_errno = errno;
        fclose(f);
        remove(path);
        return saved_errno == ENOSPC ? SAVE_NO_SPACE : SAVE_IO_ERROR;
    }
    if (fflush(f) != 0)
    {
        saved_errno = errno;
        fclose(f);
        remove(path);
        return saved_errno == ENOSPC ? SAVE_NO_SPACE : SAVE_IO_ERROR;
    }
    if (fclose(f) != 0)
    {
        remove(path);
        return SAVE_IO_ERROR;
    }
    return SAVE_OK;
}

static SaveResult verify_file(const char* path, u32 expected_size,
                              u32 expected_crc, u32 expected_world,
                              u64 expected_timestamp)
{
    SaveFileView view;
    u32 size = 0;
    SaveResult result = read_file(path, s_buffer, s_max_file_size, &size);
    if (result != SAVE_OK)
        return result;
    if (size != expected_size)
        return SAVE_BAD_SIZE;
    result = save_format_parse(s_buffer, size, &view);
    if (result != SAVE_OK)
        return result;
    if (view.header.payload_crc32 != expected_crc)
        return SAVE_BAD_CRC;
    if (view.header.world_id != expected_world)
        return SAVE_BAD_CRC;
    if (view.header.save_timestamp != expected_timestamp)
        return SAVE_BAD_CRC;
    return SAVE_OK;
}

static void notify(bool error, const char* text)
{
    if (s_hooks.notify && text)
        s_hooks.notify(s_hooks.user, text, error);
}

static void notify_result(const char* prefix, SaveResult result)
{
    char text[64];
    snprintf(text, sizeof text, "%s: %s", prefix, save_result_name(result));
    notify(result != SAVE_OK, text);
}

static void emit_result(GameStateEvent event)
{
    game_state_emit(event, NULL);
}

/* ---- atomic replace ------------------------------------------------------ */

static SaveResult atomic_write(int slot, const u8* data, u32 size, u32 crc,
                               u32 world_id, u64 timestamp)
{
    char tmp[256], sav[256], bak[256];
    SaveResult result;
    bool had_previous;
    if (!save_game_slot_path(slot, SAVE_TMP_EXT, tmp, sizeof tmp) ||
        !save_game_slot_path(slot, SAVE_EXT, sav, sizeof sav) ||
        !save_game_slot_path(slot, SAVE_BAK_EXT, bak, sizeof bak))
        return SAVE_INTERNAL_ERROR;

    if (io_fault(SAVE_IO_WRITE_TMP, slot, tmp))
        return SAVE_IO_ERROR;
    result = write_file(tmp, data, size);
    if (result != SAVE_OK)
        return result;

    /* Do not report success before the bytes on disk have been read back and
     * their header, size and CRC checked. */
    if (io_fault(SAVE_IO_VERIFY_TMP, slot, tmp))
    {
        remove(tmp);
        return SAVE_IO_ERROR;
    }
    result = verify_file(tmp, size, crc, world_id, timestamp);
    if (result != SAVE_OK)
    {
        remove(tmp);
        return result;
    }

    had_previous = file_exists(sav);
    if (had_previous)
    {
        if (io_fault(SAVE_IO_REMOVE_BAK, slot, bak))
        {
            remove(tmp);
            return SAVE_IO_ERROR;
        }
        remove(bak);
        if (io_fault(SAVE_IO_RENAME_BAK, slot, bak) || rename(sav, bak) != 0)
        {
            remove(tmp);
            return SAVE_IO_ERROR;
        }
    }
    if (io_fault(SAVE_IO_RENAME_PUBLISH, slot, sav) || rename(tmp, sav) != 0)
    {
        /* Put the previous slot back.  If even the rollback fails the old
         * bytes still exist as slotN.bak; the caller sees a failure and the
         * live state is never replaced by a partial file. */
        if (had_previous && !io_fault(SAVE_IO_ROLLBACK, slot, sav))
            rename(bak, sav);
        remove(tmp);
        return SAVE_IO_ERROR;
    }
    return SAVE_OK;
}

/* ---- write --------------------------------------------------------------- */

static SaveResult write_sections(int slot, SaveWriter* w, GameState* gs)
{
    SavePlayerState player;
    SaveTimeState time;
    SaveMetadata metadata;
    SaveResult result;

    game_state_player_to_save(gs, &player);
    result = save_player_write(w, &player);
    if (result != SAVE_OK) return result;

    result = save_inventory_write(w, gs->inventory, gs->inventory_count);
    if (result != SAVE_OK) return result;

    result = save_quest_write(w, gs->quests, gs->quest_count);
    if (result != SAVE_OK) return result;

    result = save_world_write(w, gs->world_refs, gs->world_ref_count);
    if (result != SAVE_OK) return result;

    result = save_physics_write(w, gs->dynamic_objects,
                                gs->dynamic_object_count);
    if (result != SAVE_OK) return result;

    result = save_npc_write(w, gs->npcs, gs->npc_count);
    if (result != SAVE_OK) return result;

    memset(&time, 0, sizeof time);
    time.seconds = game_state_seconds();
    time.day = gs->game_day;
    result = save_time_write(w, &time);
    if (result != SAVE_OK) return result;

    game_state_metadata_to_save(gs, &metadata);
    result = save_metadata_write(w, &metadata);
    if (result != SAVE_OK) return result;

    /* Format 2 always carries the gameplay section, even when no pack is
     * loaded (the payload is then empty).  That keeps "missing section" a
     * corruption signal rather than a normal state. */
    {
        u32 size = 0;
        if (s_hooks.collect_gameplay)
        {
            if (!s_hooks.collect_gameplay(s_hooks.user, NULL, 0, &size))
                return SAVE_INTERNAL_ERROR;
            if (size > SAVE_MAX_GAMEPLAY)
                return SAVE_BAD_SECTION;
            if (size > 0 &&
                !s_hooks.collect_gameplay(s_hooks.user, s_gameplay_payload,
                                          sizeof s_gameplay_payload, &size))
                return SAVE_INTERNAL_ERROR;
        }
        result = save_gameplay_write(w, size > 0 ? s_gameplay_payload : NULL,
                                     size);
        if (result != SAVE_OK)
            return result;
    }
    return SAVE_OK;
}

SaveResult save_game_write_result(int slot)
{
    SaveWriter writer;
    GameState* gs;
    SaveResult result;
    u64 timestamp;
    u32 crc;
    u32 world_id;
    char path[256];

    if (!slot_valid(slot))
        return SAVE_INTERNAL_ERROR;
    gs = game_state();
    timestamp = s_clock ? s_clock() : default_clock();
    world_id = gs->world_id;

    save_writer_init(&writer, s_buffer, s_max_file_size);
    if (!save_writer_ok(&writer))
    {
        result = writer.error;
        goto failed;
    }
    result = write_sections(slot, &writer, gs);
    if (result != SAVE_OK)
        goto failed;
    if (!save_writer_finish(&writer, 0, SAVE_GAME_ID, world_id, timestamp))
    {
        result = writer.error != SAVE_OK ? writer.error : SAVE_INTERNAL_ERROR;
        goto failed;
    }
    crc = save_crc32(s_buffer + SAVE_HEADER_SIZE,
                     writer.size - SAVE_HEADER_SIZE);
    result = atomic_write(slot, s_buffer, writer.size, crc, world_id,
                          timestamp);
    if (result != SAVE_OK)
        goto failed;

    if (s_verbose && save_game_slot_path(slot, SAVE_EXT, path, sizeof path))
        save_debug_log("slot %d wrote %u bytes to %s", slot,
                       (unsigned)writer.size, path);
    else
        save_debug_log("slot %d wrote %u bytes", slot,
                       (unsigned)writer.size);
    notify(false, "GAME SAVED");
    emit_result(GAME_STATE_EVENT_SAVE_WRITTEN);
    return SAVE_OK;

failed:
    save_debug_log("slot %d write failed: %s", slot,
                   save_result_name(result));
    notify_result("SAVE FAILED", result);
    emit_result(GAME_STATE_EVENT_SAVE_FAILED);
    return result;
}

bool save_game_write(int slot)
{
    return save_game_write_result(slot) == SAVE_OK;
}

/* ---- read / load --------------------------------------------------------- */

static SaveResult read_section(const SaveFileView* view, const u8* data,
                               u32 type, SaveReader* reader,
                               const SaveSectionView** out_section)
{
    const SaveSectionView* section = save_format_find_section(view, type);
    if (!section)
        return SAVE_BAD_SECTION;
    save_reader_init(reader, data + section->payload_offset, section->size);
    if (out_section)
        *out_section = section;
    return SAVE_OK;
}

static void rebuild_equipped(GameState* state)
{
    int i;
    state->equipped_weapon = 0;
    state->equipped_apparel_count = 0;
    for (i = 0; i < state->inventory_count; ++i)
    {
        SaveInventoryEntry* e = &state->inventory[i];
        if ((e->flags & SAVE_ITEM_FLAG_EQUIPPED) == 0)
            continue;
        if (state->equipped_weapon == 0)
            state->equipped_weapon = e->base_form_id;
        else if (state->equipped_apparel_count < SAVE_MAX_APPAREL)
            state->equipped_apparel[state->equipped_apparel_count++] =
                e->base_form_id;
    }
}

static SaveResult load_sections(const SaveFileView* view, const u8* data,
                                GameState* state)
{
    SaveReader reader;
    const SaveSectionView* section;
    SaveResult result;

    /* PLAYER is the anchor: it selects the world, cell and transform. */
    result = read_section(view, data, SAVE_SECTION_PLAYER, &reader, &section);
    if (result != SAVE_OK)
        return result;
    {
        SavePlayerState player;
        result = save_player_read(&reader, section->version, section->size,
                                  &player);
        if (result != SAVE_OK)
            return result;
        game_state_player_from_save(state, &player);
    }

    section = save_format_find_section(view, SAVE_SECTION_INVENTORY);
    if (section)
    {
        int count = 0;
        save_reader_init(&reader, data + section->payload_offset, section->size);
        result = save_inventory_read(&reader, section->version, section->size,
                                     state->inventory, SAVE_MAX_INVENTORY,
                                     &count);
        if (result != SAVE_OK)
            return result;
        state->inventory_count = count;
        rebuild_equipped(state);
    }

    section = save_format_find_section(view, SAVE_SECTION_QUEST);
    if (section)
    {
        int count = 0;
        save_reader_init(&reader, data + section->payload_offset, section->size);
        result = save_quest_read(&reader, section->version, section->size,
                                 state->quests, SAVE_MAX_QUESTS, &count);
        if (result != SAVE_OK)
            return result;
        state->quest_count = count;
    }

    section = save_format_find_section(view, SAVE_SECTION_WORLD);
    if (section)
    {
        int count = 0;
        save_reader_init(&reader, data + section->payload_offset, section->size);
        result = save_world_read(&reader, section->version, section->size,
                                 state->world_refs,
                                 SAVE_MAX_WORLD_REFERENCES, &count);
        if (result != SAVE_OK)
            return result;
        state->world_ref_count = count;
    }

    section = save_format_find_section(view, SAVE_SECTION_DYNAMIC_OBJECTS);
    if (section)
    {
        int count = 0;
        save_reader_init(&reader, data + section->payload_offset, section->size);
        result = save_physics_read(&reader, section->version, section->size,
                                   state->dynamic_objects,
                                   SAVE_MAX_DYNAMIC_OBJECTS, &count);
        if (result != SAVE_OK)
            return result;
        state->dynamic_object_count = count;
    }

    section = save_format_find_section(view, SAVE_SECTION_NPCS);
    if (section)
    {
        int count = 0;
        save_reader_init(&reader, data + section->payload_offset, section->size);
        result = save_npc_read(&reader, section->version, section->size,
                               state->npcs, SAVE_MAX_NPCS, &count);
        if (result != SAVE_OK)
            return result;
        state->npc_count = count;
    }

    section = save_format_find_section(view, SAVE_SECTION_TIME);
    if (!section)
        return SAVE_BAD_SECTION;
    save_reader_init(&reader, data + section->payload_offset, section->size);
    {
        SaveTimeState time;
        result = save_time_read(&reader, section->version, section->size,
                                &time);
        if (result != SAVE_OK)
            return result;
        state->game_day = time.day;
        state->game_hours = (float)(time.seconds % 86400u) / 3600.0f;
    }

    section = save_format_find_section(view, SAVE_SECTION_METADATA);
    if (section)
    {
        SaveMetadata metadata;
        save_reader_init(&reader, data + section->payload_offset, section->size);
        result = save_metadata_read(&reader, section->version, section->size,
                                    &metadata);
        if (result != SAVE_OK)
            return result;
        game_state_metadata_from_save(state, &metadata);
    }

    if (state->world_id == 0)
        state->world_id = view->header.world_id;
    if (state->world_id != 0 && view->header.world_id != 0 &&
        state->world_id != view->header.world_id)
        return SAVE_BAD_SECTION;

    /* GAMEPLAY is opaque to this layer.  A version-1 file predates imported
     * quest state, so its absence is a documented legacy migration, not a
     * corrupt file; a version-2 file must carry the section. */
    s_gameplay_present = false;
    s_gameplay_legacy = false;
    s_gameplay_size = 0;
    section = save_format_find_section(view, SAVE_SECTION_GAMEPLAY);
    if (section)
    {
        save_reader_init(&reader, data + section->payload_offset, section->size);
        result = save_gameplay_read(&reader, section->version, section->size,
                                    s_gameplay_payload,
                                    sizeof s_gameplay_payload,
                                    &s_gameplay_size);
        if (result != SAVE_OK)
            return result;
        s_gameplay_present = true;
    }
    else if (view->header.format_version >= SAVE_FORMAT_VERSION)
    {
        return SAVE_BAD_SECTION;
    }
    else
    {
        s_gameplay_legacy = true;
    }
    return SAVE_OK;
}

static SaveResult finish_load_failure(int slot, SaveResult result,
                                      const char* stage)
{
    save_debug_log("slot %d load failed at %s: %s", slot,
                   stage ? stage : "?", save_result_name(result));
    notify_result("LOAD FAILED", result);
    emit_result(GAME_STATE_EVENT_LOAD_FAILED);
    return result;
}

SaveResult save_game_load_result(int slot)
{
    char path[256];
    u32 file_size = 0;
    SaveFileView view;
    SaveResult result;
    int i;

    if (!slot_valid(slot))
        return SAVE_INTERNAL_ERROR;
    if (!save_game_slot_path(slot, SAVE_EXT, path, sizeof path))
        return SAVE_INTERNAL_ERROR;
    if (!file_exists(path))
        return finish_load_failure(slot, SAVE_IO_ERROR, "open");
    result = read_file(path, s_buffer, s_max_file_size, &file_size);
    if (result != SAVE_OK)
        return finish_load_failure(slot, result, "read");
    result = save_format_parse(s_buffer, file_size, &view);
    if (result != SAVE_OK)
        return finish_load_failure(slot, result, "header");
    if (view.header.game_id != SAVE_GAME_ID)
        return finish_load_failure(slot, SAVE_BAD_MAGIC, "game id");

    game_state_init_instance(&s_staged);
    result = load_sections(&view, s_buffer, &s_staged);
    if (result != SAVE_OK)
        return finish_load_failure(slot, result, "section");

    /* Validate the imported gameplay payload against the loaded pack before
     * any live state changes.  A mismatch aborts the whole load. */
    if (s_gameplay_present && s_hooks.prepare_gameplay)
    {
        char message[128];
        message[0] = '\0';
        if (!s_hooks.prepare_gameplay(s_hooks.user, s_gameplay_payload,
                                      s_gameplay_size, message,
                                      sizeof message))
        {
            save_debug_log("slot %d gameplay state rejected: %s", slot,
                           message[0] ? message : "incompatible");
            if (message[0])
                notify(true, message);
            return finish_load_failure(slot, SAVE_BAD_SECTION, "gameplay");
        }
    }
    if (s_gameplay_legacy)
        save_debug_log("slot %d legacy save: no imported gameplay state",
                       slot);

    /* The destination world must be ready before any live state changes. */
    if (s_hooks.prepare_world &&
        !s_hooks.prepare_world(s_hooks.user, s_staged.world_id,
                               s_staged.cell_id))
        return finish_load_failure(slot, SAVE_MISSING_WORLD, "world");

    game_state_commit(&s_staged);

    if (s_gameplay_present && s_hooks.apply_gameplay)
        s_hooks.apply_gameplay(s_hooks.user, s_gameplay_payload,
                               s_gameplay_size);

    if (s_hooks.apply_player)
    {
        SavePlayerState player;
        game_state_player_to_save(&s_staged, &player);
        s_hooks.apply_player(s_hooks.user, &player);
    }
    if (s_hooks.apply_inventory)
        s_hooks.apply_inventory(s_hooks.user, s_staged.inventory_count);
    if (s_hooks.apply_world)
        s_hooks.apply_world(s_hooks.user, s_staged.world_ref_count);
    if (s_hooks.restore_dynamic)
        for (i = 0; i < s_staged.dynamic_object_count; ++i)
            s_hooks.restore_dynamic(s_hooks.user,
                                    &s_staged.dynamic_objects[i]);

    save_debug_log("slot %d loaded %u bytes, %d inventory, %d refs, "
                   "%d dynamic", slot, (unsigned)file_size,
                   s_staged.inventory_count, s_staged.world_ref_count,
                   s_staged.dynamic_object_count);
    notify(false, "GAME LOADED");
    return SAVE_OK;
}

bool save_game_load(int slot)
{
    return save_game_load_result(slot) == SAVE_OK;
}

/* ---- info / delete ------------------------------------------------------- */

SaveResult save_game_read_info(int slot, SaveInfo* out)
{
    char path[256];
    u32 file_size = 0;
    SaveFileView view;
    SaveResult result;
    if (!out)
        return SAVE_INTERNAL_ERROR;
    memset(out, 0, sizeof *out);
    out->slot = slot;
    out->valid = false;
    out->status = SAVE_INTERNAL_ERROR;
    if (!out || !slot_valid(slot))
        return SAVE_INTERNAL_ERROR;
    if (!save_game_slot_path(slot, SAVE_EXT, path, sizeof path))
        return SAVE_INTERNAL_ERROR;
    if (!file_exists(path))
    {
        out->status = SAVE_IO_ERROR;
        return SAVE_IO_ERROR;
    }
    result = read_file(path, s_buffer, s_max_file_size, &file_size);
    out->file_size = file_size;
    if (result != SAVE_OK)
    {
        out->status = result;
        return result;
    }
    result = save_format_parse(s_buffer, file_size, &view);
    if (result != SAVE_OK)
    {
        out->status = result;
        return result;
    }
    out->timestamp = view.header.save_timestamp;
    out->format_version = view.header.format_version;
    out->world_id = view.header.world_id;
    if (!save_format_find_section(&view, SAVE_SECTION_PLAYER))
    {
        out->status = SAVE_BAD_SECTION;
        return SAVE_BAD_SECTION;
    }
    {
        const SaveSectionView* section =
            save_format_find_section(&view, SAVE_SECTION_METADATA);
        if (section)
        {
            SaveMetadata metadata;
            SaveReader reader;
            save_reader_init(&reader, s_buffer + section->payload_offset,
                             section->size);
            result = save_metadata_read(&reader, section->version,
                                        section->size, &metadata);
            if (result == SAVE_OK)
            {
                out->player_level = (int)metadata.player_level;
                out->play_time_seconds = metadata.play_time_seconds;
                snprintf(out->location, sizeof out->location, "%s",
                         metadata.location);
            }
        }
    }
    if (out->location[0] == 0)
        snprintf(out->location, sizeof out->location, "UNKNOWN");
    out->valid = true;
    out->status = SAVE_OK;
    return SAVE_OK;
}

int save_game_list(SaveInfo* out, int capacity)
{
    int i, count = 0;
    int slots[SAVE_SLOT_COUNT + 1];
    if (!out || capacity <= 0)
        return 0;
    for (i = 0; i < SAVE_SLOT_COUNT; ++i)
        slots[i] = i;
    slots[SAVE_SLOT_COUNT] = SAVE_SLOT_AUTOSAVE;
    for (i = 0; i < SAVE_SLOT_COUNT + 1 && count < capacity; ++i)
    {
        char path[256];
        if (!save_game_slot_path(slots[i], SAVE_EXT, path, sizeof path))
            continue;
        if (!file_exists(path))
            continue;
        save_game_read_info(slots[i], &out[count++]);
    }
    return count;
}

bool save_game_exists(int slot)
{
    char path[256];
    if (!slot_valid(slot))
        return false;
    if (!save_game_slot_path(slot, SAVE_EXT, path, sizeof path))
        return false;
    return file_exists(path);
}

SaveResult save_game_delete_result(int slot)
{
    char sav[256], tmp[256], bak[256];
    bool existed = false;
    if (!slot_valid(slot))
        return SAVE_INTERNAL_ERROR;
    if (!save_game_slot_path(slot, SAVE_EXT, sav, sizeof sav) ||
        !save_game_slot_path(slot, SAVE_TMP_EXT, tmp, sizeof tmp) ||
        !save_game_slot_path(slot, SAVE_BAK_EXT, bak, sizeof bak))
        return SAVE_INTERNAL_ERROR;
    if (file_exists(sav)) existed = true;
    if (file_exists(tmp)) existed = true;
    if (file_exists(bak)) existed = true;
    if (!existed)
        return SAVE_IO_ERROR;
    if (file_exists(sav) && remove(sav) != 0)
        return SAVE_IO_ERROR;
    remove(tmp);
    remove(bak);
    notify(false, "GAME DELETED");
    save_debug_log("slot %d deleted", slot);
    return SAVE_OK;
}

bool save_game_delete(int slot)
{
    return save_game_delete_result(slot) == SAVE_OK;
}
