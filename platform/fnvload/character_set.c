/* The actors' skinned bodies: a small cache of loaded C3M assets. */

#include <stdio.h>
#include <string.h>

#include "character_set.h"

/* characters.idx: "CHR1", u16 version, u16 count, then one row per base
 * FormID.  Keep in sync with tools/assets/character_index.py. */
#define CHARACTER_INDEX_MAGIC "CHR1"
#define CHARACTER_INDEX_VERSION 1
#define CHARACTER_INDEX_HEADER 8
#define CHARACTER_INDEX_ROW (4 + CHARACTER_SET_KEY_MAX)

static u16 read_u16(const u8* p)
{
    return (u16)((u16)p[0] | ((u16)p[1] << 8));
}

static u32 read_u32(const u8* p)
{
    return (u32)p[0] | ((u32)p[1] << 8) | ((u32)p[2] << 16) |
           ((u32)p[3] << 24);
}

void character_set_init(CharacterPool* set)
{
    if (!set)
        return;
    memset(set, 0, sizeof *set);
}

void character_set_free(CharacterPool* set)
{
    int i;
    if (!set)
        return;
    for (i = 0; i < CHARACTER_SET_MAX; ++i)
    {
        if (set->entries[i].used)
            character_unload(&set->entries[i].character);
    }
    memset(set, 0, sizeof *set);
}

bool character_set_load_index(CharacterPool* set, const char* path)
{
    FILE* f;
    u8 header[CHARACTER_INDEX_HEADER];
    u8 row[CHARACTER_INDEX_ROW];
    int count, i;

    if (!set)
        return false;
    set->link_count = 0;
    if (!path || !path[0])
        return false;
    f = fopen(path, "rb");
    if (!f)
        return false;
    if (fread(header, 1, sizeof header, f) != sizeof header ||
        memcmp(header, CHARACTER_INDEX_MAGIC, 4) != 0 ||
        read_u16(header + 4) != CHARACTER_INDEX_VERSION)
    {
        fclose(f);
        return false;
    }
    count = read_u16(header + 6);
    for (i = 0; i < count; ++i)
    {
        CharacterSetLink* link;
        if (set->link_count >= CHARACTER_SET_INDEX_MAX)
            break;
        if (fread(row, 1, sizeof row, f) != sizeof row)
            break;
        link = &set->links[set->link_count];
        link->base_form_id = read_u32(row);
        memcpy(link->key, row + 4, CHARACTER_SET_KEY_MAX - 1);
        link->key[CHARACTER_SET_KEY_MAX - 1] = 0;
        if (link->base_form_id && link->key[0])
            ++set->link_count;
    }
    fclose(f);
    return set->link_count > 0;
}

const char* character_set_key_for(const CharacterPool* set, u32 base_form_id)
{
    int i;
    if (!set || !base_form_id)
        return NULL;
    for (i = 0; i < set->link_count; ++i)
    {
        if (set->links[i].base_form_id == base_form_id)
            return set->links[i].key;
    }
    return NULL;
}

int character_set_find(const CharacterPool* set, const char* key)
{
    int i;
    if (!set || !key || !key[0])
        return -1;
    for (i = 0; i < CHARACTER_SET_MAX; ++i)
    {
        if (set->entries[i].used && !strcmp(set->entries[i].key, key))
            return i;
    }
    return -1;
}

const Character* character_set_at(const CharacterPool* set, int slot)
{
    if (!set || slot < 0 || slot >= CHARACTER_SET_MAX)
        return NULL;
    if (!set->entries[slot].used)
        return NULL;
    return &set->entries[slot].character;
}

Character* character_set_at_mut(CharacterPool* set, int slot)
{
    if (!set || slot < 0 || slot >= CHARACTER_SET_MAX)
        return NULL;
    if (!set->entries[slot].used)
        return NULL;
    return &set->entries[slot].character;
}

/* The slot to load into: a free one, else the least recently used.  Bodies
 * acquired during the current prepare pass are pinned, so a slot that the
 * caller already holds is never reused under it. */
static int pick_slot(CharacterPool* set)
{
    int i, best = -1;
    for (i = 0; i < CHARACTER_SET_MAX; ++i)
    {
        if (!set->entries[i].used)
            return i;
    }
    for (i = 0; i < CHARACTER_SET_MAX; ++i)
    {
        if (set->entries[i].pinned)
            continue;
        if (set->pin_frame && set->entries[i].frame == set->frame)
            continue;
        if (best < 0 || set->entries[i].last_used < set->entries[best].last_used)
            best = i;
    }
    if (best < 0)
        return -1;
    character_unload(&set->entries[best].character);
    memset(&set->entries[best], 0, sizeof set->entries[best]);
    ++set->evictions;
    return best;
}

void character_set_begin_frame(CharacterPool* set)
{
    if (!set)
        return;
    ++set->frame;
    set->pin_frame = true;
}

int character_set_acquire(CharacterPool* set, const char* dir, const char* key)
{
    char path[320];
    int slot;
    size_t length;

    if (!set || !key || !key[0])
        return -1;
    slot = character_set_find(set, key);
    if (slot >= 0)
    {
        set->entries[slot].last_used = ++set->clock;
        set->entries[slot].frame = set->frame;
        return slot;
    }
    slot = pick_slot(set);
    if (slot < 0)
        return -1;
    length = dir ? strlen(dir) : 0;
    if (length > 200)
        length = 200;
    if (length > 0 && (dir[length - 1] == '/' || dir[length - 1] == '\\'))
        snprintf(path, sizeof path, "%.*scharacters/%s.c3m", (int)length, dir,
                 key);
    else
        snprintf(path, sizeof path, "%.*s/characters/%s.c3m", (int)length,
                 dir ? dir : "", key);
    if (!character_load(&set->entries[slot].character, path))
    {
        ++set->failures;
        memset(&set->entries[slot], 0, sizeof set->entries[slot]);
        return -1;
    }
    snprintf(set->entries[slot].key, sizeof set->entries[slot].key, "%s", key);
    snprintf(set->entries[slot].root, sizeof set->entries[slot].root, "%s",
             dir ? dir : "");
    set->entries[slot].used = true;
    set->entries[slot].pinned = false;
    set->entries[slot].last_used = ++set->clock;
    set->entries[slot].frame = set->frame;
    ++set->loads;
    if (slot >= set->count)
        set->count = slot + 1;
    return slot;
}

int character_set_adopt(CharacterPool* set, const char* key, const char* root,
                        Character* source)
{
    int slot;
    if (!set || !source || !key || !key[0])
        return -1;
    slot = character_set_find(set, key);
    if (slot >= 0)
    {
        character_unload(&set->entries[slot].character);
        memset(&set->entries[slot], 0, sizeof set->entries[slot]);
    }
    else
    {
        slot = pick_slot(set);
        if (slot < 0)
            return -1;
    }
    set->entries[slot].character = *source;
    memset(source, 0, sizeof *source);
    snprintf(set->entries[slot].key, sizeof set->entries[slot].key, "%s", key);
    snprintf(set->entries[slot].root, sizeof set->entries[slot].root, "%s",
             root ? root : "");
    set->entries[slot].used = true;
    set->entries[slot].pinned = true;
    set->entries[slot].last_used = ++set->clock;
    set->entries[slot].frame = set->frame;
    ++set->adopts;
    if (slot >= set->count)
        set->count = slot + 1;
    return slot;
}

bool character_set_remove(CharacterPool* set, const char* key)
{
    int slot;
    if (!set || !key)
        return false;
    slot = character_set_find(set, key);
    if (slot < 0)
        return false;
    character_unload(&set->entries[slot].character);
    memset(&set->entries[slot], 0, sizeof set->entries[slot]);
    ++set->removals;
    return true;
}

const char* character_set_root(const CharacterPool* set, int slot)
{
    if (!set || slot < 0 || slot >= CHARACTER_SET_MAX ||
        !set->entries[slot].used)
        return NULL;
    return set->entries[slot].root;
}
