/* Dialogue-tier body loader; see character_detail.h. */

#include <stdio.h>
#include <string.h>

#include "character_detail.h"

#define CHQ_MAGIC "CHQ1"
#define CHQ_VERSION 1u
#define CHQ_HEADER 8u
#define CHQ_ROW 48u

static u16 rd_u16(const u8* p)
{
    return (u16)((u16)p[0] | ((u16)p[1] << 8));
}

static u32 rd_u32(const u8* p)
{
    return (u32)p[0] | ((u32)p[1] << 8) | ((u32)p[2] << 16) |
           ((u32)p[3] << 24);
}

static void detail_fail(CharacterDetail* detail, const char* message)
{
    detail->state = CHARACTER_DETAIL_FAILED;
    snprintf(detail->error, sizeof detail->error, "%s",
             message ? message : "detail asset failed");
    detail->ready_character = NULL;
}

void character_detail_init(CharacterDetail* detail)
{
    if (!detail)
        return;
    memset(detail, 0, sizeof *detail);
    detail->slot = -1;
    detail->state = CHARACTER_DETAIL_IDLE;
}

void character_detail_free(CharacterDetail* detail, CharacterPool* pool)
{
    if (!detail)
        return;
    character_detail_release(detail, pool);
    memset(detail, 0, sizeof *detail);
    detail->slot = -1;
    detail->state = CHARACTER_DETAIL_IDLE;
}

bool character_detail_load_index(CharacterDetail* detail, const char* path)
{
    FILE* f;
    u8 header[CHQ_HEADER];
    u8 row[CHQ_ROW];
    int count, i;

    if (!detail)
        return false;
    memset(&detail->index, 0, sizeof detail->index);
    detail->index_loaded = false;
    if (!path || !path[0])
        return false;
    f = fopen(path, "rb");
    if (!f)
        return false;
    if (fread(header, 1, sizeof header, f) != sizeof header ||
        memcmp(header, CHQ_MAGIC, 4) != 0 ||
        rd_u16(header + 4) != CHQ_VERSION)
    {
        fclose(f);
        return false;
    }
    count = rd_u16(header + 6);
    if (count > CHARACTER_DETAIL_MAX_LINKS)
    {
        fclose(f);
        return false;
    }
    for (i = 0; i < count; ++i)
    {
        CharacterHqLink* link;
        if (fread(row, 1, sizeof row, f) != sizeof row)
            break;
        link = &detail->index.links[detail->index.count];
        link->base_form_id = rd_u32(row);
        memcpy(link->key, row + 4, CHARACTER_SET_KEY_MAX - 1);
        link->key[CHARACTER_SET_KEY_MAX - 1] = 0;
        link->appearance_hash = rd_u32(row + 36);
        link->outfit_hash = rd_u32(row + 40);
        link->max_texture = rd_u16(row + 44);
        link->flags = rd_u16(row + 46);
        if (link->base_form_id && link->key[0])
            ++detail->index.count;
    }
    fclose(f);
    detail->index_loaded = detail->index.count > 0;
    return detail->index_loaded;
}

const CharacterHqLink* character_detail_link(const CharacterDetail* detail,
                                             u32 base_form_id)
{
    if (!detail || !base_form_id)
        return NULL;
    for (int i = 0; i < detail->index.count; ++i)
        if (detail->index.links[i].base_form_id == base_form_id)
            return &detail->index.links[i];
    return NULL;
}

bool character_detail_active(const CharacterDetail* detail)
{
    return detail && (detail->state == CHARACTER_DETAIL_LOADING ||
                      detail->state == CHARACTER_DETAIL_READY);
}

bool character_detail_ready(const CharacterDetail* detail)
{
    return detail && detail->state == CHARACTER_DETAIL_READY;
}

const char* character_detail_key(const CharacterDetail* detail)
{
    return character_detail_ready(detail) && detail->hq_key[0]
               ? detail->hq_key
               : NULL;
}

const Character* character_detail_character(const CharacterDetail* detail)
{
    return character_detail_ready(detail) ? detail->ready_character : NULL;
}

float character_detail_head_height(const CharacterDetail* detail)
{
    return character_detail_ready(detail) ? detail->head_height : 0.0f;
}

u32 character_detail_generation(const CharacterDetail* detail)
{
    return detail ? detail->generation : 0;
}

const char* character_detail_error(const CharacterDetail* detail)
{
    return detail && detail->error[0] ? detail->error : NULL;
}

bool character_detail_release(CharacterDetail* detail, CharacterPool* pool)
{
    bool removed = false;
    if (!detail)
        return false;
    ++detail->generation;
    if (detail->state == CHARACTER_DETAIL_LOADING)
        character_stream_cancel(&detail->stream);
    if (detail->slot >= 0 && pool && detail->hq_key[0])
        removed = character_set_remove(pool, detail->hq_key);
    detail->slot = -1;
    detail->ready_character = NULL;
    character_unload(&detail->staging);
    detail->state = CHARACTER_DETAIL_IDLE;
    detail->head_height = 0.0f;
    detail->bytes_read = 0;
    detail->bytes_total = 0;
    detail->steps = 0;
    detail->hq_key[0] = '\0';
    detail->world_key[0] = '\0';
    detail->base_form_id = 0;
    return removed;
}

void character_detail_cancel(CharacterDetail* detail, CharacterPool* pool)
{
    character_detail_release(detail, pool);
}

bool character_detail_request(CharacterDetail* detail, CharacterPool* pool,
                              const char* root, u32 base_form_id,
                              const char* world_key)
{
    const CharacterHqLink* link;
    char path[512];
    if (!detail)
        return false;
    character_detail_release(detail, pool);
    detail->error[0] = '\0';
    detail->failure_logged = false;
    detail->base_form_id = base_form_id;
    if (world_key)
        snprintf(detail->world_key, sizeof detail->world_key, "%s", world_key);
    if (!detail->index_loaded || !root || !root[0])
    {
        detail_fail(detail, "no HQ character index");
        return false;
    }
    link = character_detail_link(detail, base_form_id);
    if (!link)
    {
        detail_fail(detail, "no HQ variant for this actor");
        return false;
    }
    snprintf(detail->hq_key, sizeof detail->hq_key, "hq:%s", link->key);
    snprintf(path, sizeof path, "%s/characters/%s.c3m", root, link->key);
    if (!character_stream_begin(&detail->stream, &detail->staging, path))
    {
        detail_fail(detail, "HQ asset missing or unreadable");
        return false;
    }
    snprintf(detail->root, sizeof detail->root, "%s", root);
    detail->state = CHARACTER_DETAIL_LOADING;
    detail->bytes_total = (u32)detail->stream.size;
    detail->bytes_read = 0;
    detail->steps = 0;
    detail->load_start_ms = 0;
    detail->load_ready_ms = 0;
    return true;
}

int character_detail_step(CharacterDetail* detail, CharacterPool* pool,
                          u32 budget_bytes, u32 now_ms)
{
    int result;
    if (!detail)
        return -1;
    if (detail->state == CHARACTER_DETAIL_READY)
        return 1;
    if (detail->state != CHARACTER_DETAIL_LOADING)
        return -1;
    if (detail->load_start_ms == 0)
        detail->load_start_ms = now_ms;
    ++detail->steps;
    result = character_stream_step(&detail->stream,
                                   budget_bytes ? budget_bytes
                                                : CHARACTER_DETAIL_BUDGET_DEFAULT);
    detail->bytes_read = (u32)detail->stream.read;
    if (result == 0)
        return 0;
    if (result < 0)
    {
        detail_fail(detail, "HQ asset read/parse failed");
        return -1;
    }
    /* The body is complete and validated; adopt it atomically.  The world
     * representation is still the fallback until this call succeeds. */
    detail->vertices = (u32)detail->staging.vertex_count;
    detail->indices = (u32)detail->staging.index_count;
    detail->meshes = (u32)detail->staging.mesh_count;
    detail->head_height = detail->staging.bounds_max[2];
    if (detail->head_height < 24.0f)
        detail->head_height = 72.0f;
    detail->slot = character_set_adopt(pool, detail->hq_key, detail->root,
                                       &detail->staging);
    if (detail->slot < 0)
    {
        detail->ready_character = NULL;
        character_unload(&detail->staging);
        detail_fail(detail, "HQ body did not fit the character cache");
        return -1;
    }
    detail->ready_character = character_set_at(pool, detail->slot);
    detail->load_ready_ms = now_ms;
    detail->state = CHARACTER_DETAIL_READY;
    return 1;
}

void character_detail_invalidate(CharacterDetail* detail, CharacterPool* pool,
                                 u32 base_form_id)
{
    if (!detail)
        return;
    if (base_form_id == 0 || base_form_id == detail->base_form_id)
    {
        character_detail_release(detail, pool);
        snprintf(detail->error, sizeof detail->error,
                 "HQ variant invalidated");
    }
}
