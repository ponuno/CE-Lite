/* CES1 versioned save format: bounded writer, reader, CRC and parser. */

#include <math.h>
#include <string.h>

#include "save_format.h"

/* ---- little-endian helpers ---------------------------------------------- */

static void put_u16(u8* p, u16 v)
{
    p[0] = (u8)(v & 0xFFu);
    p[1] = (u8)((v >> 8) & 0xFFu);
}

static void put_u32(u8* p, u32 v)
{
    p[0] = (u8)(v & 0xFFu);
    p[1] = (u8)((v >> 8) & 0xFFu);
    p[2] = (u8)((v >> 16) & 0xFFu);
    p[3] = (u8)((v >> 24) & 0xFFu);
}

static void put_u64(u8* p, u64 v)
{
    put_u32(p, (u32)(v & 0xFFFFFFFFu));
    put_u32(p + 4, (u32)(v >> 32));
}

static u16 get_u16(const u8* p)
{
    return (u16)((u16)p[0] | ((u16)p[1] << 8));
}

static u32 get_u32(const u8* p)
{
    return (u32)p[0] | ((u32)p[1] << 8) | ((u32)p[2] << 16) |
           ((u32)p[3] << 24);
}

static u64 get_u64(const u8* p)
{
    return (u64)get_u32(p) | ((u64)get_u32(p + 4) << 32);
}

static void put_f32(u8* p, float v)
{
    u32 bits;
    memcpy(&bits, &v, sizeof bits);
    put_u32(p, bits);
}

static float get_f32(const u8* p)
{
    u32 bits = get_u32(p);
    float v;
    memcpy(&v, &bits, sizeof v);
    return v;
}

/* ---- CRC32 --------------------------------------------------------------- */

u32 save_crc32_update(u32 crc, const void* data, u32 size)
{
    const u8* p = (const u8*)data;
    u32 i;
    int bit;
    for (i = 0; i < size; ++i)
    {
        crc ^= p[i];
        for (bit = 0; bit < 8; ++bit)
            crc = (crc >> 1) ^ (0xEDB88320u & (u32)-(int)(crc & 1u));
    }
    return crc;
}

u32 save_crc32(const void* data, u32 size)
{
    return save_crc32_update(0xFFFFFFFFu, data, size) ^ 0xFFFFFFFFu;
}

/* ---- writer -------------------------------------------------------------- */

void save_writer_init(SaveWriter* w, u8* data, u32 capacity)
{
    if (!w)
        return;
    memset(w, 0, sizeof *w);
    w->data = data;
    w->capacity = capacity;
    w->error = SAVE_OK;
    /* Reserve the header.  A caller that passes a smaller buffer still gets a
     * clearly bounded failure instead of a partial header. */
    w->size = SAVE_HEADER_SIZE;
    if (!data || capacity < SAVE_HEADER_SIZE)
        w->error = SAVE_NO_SPACE;
}

bool save_writer_ok(const SaveWriter* w)
{
    return w != NULL && w->error == SAVE_OK && !w->in_section;
}

static bool writer_room(SaveWriter* w, u32 amount)
{
    if (!w || w->error != SAVE_OK)
        return false;
    if (amount > w->capacity - w->size)
    {
        w->error = SAVE_NO_SPACE;
        return false;
    }
    return true;
}

bool save_writer_section_begin(SaveWriter* w, u32 type, u32 version)
{
    u8* p;
    if (!w || w->error != SAVE_OK || w->in_section)
    {
        if (w && w->error == SAVE_OK)
            w->error = SAVE_INTERNAL_ERROR;
        return false;
    }
    if (w->section_count >= SAVE_MAX_SECTIONS)
    {
        w->error = SAVE_BAD_SECTION;
        return false;
    }
    if (!writer_room(w, SAVE_SECTION_HEADER_SIZE))
        return false;
    p = w->data + w->size;
    put_u32(p, type);
    put_u32(p + 4, version);
    put_u32(p + 8, 0);
    w->section_offset = w->size;
    w->size += SAVE_SECTION_HEADER_SIZE;
    w->in_section = true;
    ++w->section_count;
    return true;
}

bool save_writer_section_end(SaveWriter* w)
{
    u8* p;
    if (!w || !w->in_section)
    {
        if (w && w->error == SAVE_OK)
            w->error = SAVE_INTERNAL_ERROR;
        return false;
    }
    p = w->data + w->section_offset;
    put_u32(p + 8, w->size - w->section_offset - SAVE_SECTION_HEADER_SIZE);
    w->in_section = false;
    return w->error == SAVE_OK;
}

bool save_writer_finish(SaveWriter* w, u32 flags, u32 game_id, u32 world_id,
                        u64 timestamp)
{
    u8* p;
    u32 payload_size;
    if (!w || w->error != SAVE_OK || w->in_section)
    {
        if (w && w->error == SAVE_OK)
            w->error = SAVE_INTERNAL_ERROR;
        return false;
    }
    if (w->size < SAVE_HEADER_SIZE)
    {
        w->error = SAVE_BAD_SIZE;
        return false;
    }
    payload_size = w->size - SAVE_HEADER_SIZE;
    p = w->data;
    memcpy(p, SAVE_MAGIC, 4);
    put_u32(p + 4, SAVE_FORMAT_VERSION);
    put_u32(p + 8, SAVE_HEADER_SIZE);
    put_u32(p + 12, flags);
    put_u32(p + 16, game_id);
    put_u32(p + 20, world_id);
    put_u64(p + 24, timestamp);
    put_u32(p + 32, payload_size);
    put_u32(p + 36, save_crc32(p + SAVE_HEADER_SIZE, payload_size));
    put_u32(p + 40, save_crc32(p, SAVE_HEADER_SIZE - 4u));
    return true;
}

void save_writer_u8(SaveWriter* w, u8 value)
{
    if (!writer_room(w, 1))
        return;
    w->data[w->size++] = value;
}

void save_writer_u16(SaveWriter* w, u16 value)
{
    if (!writer_room(w, 2))
        return;
    put_u16(w->data + w->size, value);
    w->size += 2;
}

void save_writer_u32(SaveWriter* w, u32 value)
{
    if (!writer_room(w, 4))
        return;
    put_u32(w->data + w->size, value);
    w->size += 4;
}

void save_writer_i32(SaveWriter* w, s32 value)
{
    save_writer_u32(w, (u32)value);
}

void save_writer_u64(SaveWriter* w, u64 value)
{
    if (!writer_room(w, 8))
        return;
    put_u64(w->data + w->size, value);
    w->size += 8;
}

void save_writer_f32(SaveWriter* w, float value)
{
    if (!writer_room(w, 4))
        return;
    put_f32(w->data + w->size, value);
    w->size += 4;
}

void save_writer_bytes(SaveWriter* w, const void* data, u32 size)
{
    if (!writer_room(w, size))
        return;
    if (size != 0)
        memcpy(w->data + w->size, data, size);
    w->size += size;
}

void save_writer_string(SaveWriter* w, const char* text, u32 field_size)
{
    u32 n = 0;
    if (!writer_room(w, field_size))
        return;
    if (text)
    {
        while (n + 1 < field_size && text[n] != 0)
            ++n;
        memcpy(w->data + w->size, text, n);
    }
    if (n < field_size)
        memset(w->data + w->size + n, 0, field_size - n);
    w->size += field_size;
}

/* ---- reader -------------------------------------------------------------- */

void save_reader_init(SaveReader* r, const u8* data, u32 size)
{
    if (!r)
        return;
    memset(r, 0, sizeof *r);
    r->data = data;
    r->size = size;
    r->error = SAVE_OK;
}

bool save_reader_ok(const SaveReader* r)
{
    return r != NULL && r->error == SAVE_OK;
}

bool save_reader_exhausted(const SaveReader* r)
{
    return r != NULL && r->error == SAVE_OK && r->pos == r->size;
}

static bool reader_room(SaveReader* r, u32 amount)
{
    if (!r || r->error != SAVE_OK)
        return false;
    if (amount > r->size - r->pos)
    {
        r->error = SAVE_BAD_SIZE;
        return false;
    }
    return true;
}

bool save_reader_u8(SaveReader* r, u8* out)
{
    if (!out || !reader_room(r, 1))
        return false;
    *out = r->data[r->pos++];
    return true;
}

bool save_reader_u16(SaveReader* r, u16* out)
{
    if (!out || !reader_room(r, 2))
        return false;
    *out = get_u16(r->data + r->pos);
    r->pos += 2;
    return true;
}

bool save_reader_u32(SaveReader* r, u32* out)
{
    if (!out || !reader_room(r, 4))
        return false;
    *out = get_u32(r->data + r->pos);
    r->pos += 4;
    return true;
}

bool save_reader_i32(SaveReader* r, s32* out)
{
    u32 value;
    if (!out || !save_reader_u32(r, &value))
        return false;
    *out = (s32)value;
    return true;
}

bool save_reader_u64(SaveReader* r, u64* out)
{
    if (!out || !reader_room(r, 8))
        return false;
    *out = get_u64(r->data + r->pos);
    r->pos += 8;
    return true;
}

bool save_reader_f32(SaveReader* r, float* out)
{
    if (!out || !reader_room(r, 4))
        return false;
    *out = get_f32(r->data + r->pos);
    r->pos += 4;
    return true;
}

bool save_reader_bytes(SaveReader* r, void* out, u32 size)
{
    if (!out || !reader_room(r, size))
        return false;
    if (size != 0)
        memcpy(out, r->data + r->pos, size);
    r->pos += size;
    return true;
}

bool save_reader_string(SaveReader* r, char* out, u32 field_size,
                        u32 out_size)
{
    u32 i;
    if (!out || out_size == 0 || !reader_room(r, field_size))
        return false;
    for (i = 0; i < field_size; ++i)
        if (r->data[r->pos + i] == 0)
            break;
    if (i == field_size)
    {
        r->error = SAVE_BAD_SECTION;
        return false;
    }
    if (i >= out_size)
        i = out_size - 1;
    if (i != 0)
        memcpy(out, r->data + r->pos, i);
    out[i] = 0;
    r->pos += field_size;
    return true;
}

/* ---- file view ----------------------------------------------------------- */

bool save_format_is_known_section(u32 type)
{
    switch (type)
    {
    case SAVE_SECTION_PLAYER:
    case SAVE_SECTION_INVENTORY:
    case SAVE_SECTION_QUEST:
    case SAVE_SECTION_WORLD:
    case SAVE_SECTION_DYNAMIC_OBJECTS:
    case SAVE_SECTION_NPCS:
    case SAVE_SECTION_TIME:
    case SAVE_SECTION_METADATA:
    case SAVE_SECTION_GAMEPLAY:
        return true;
    default:
        return false;
    }
}

SaveResult save_format_parse(const u8* data, u32 size, SaveFileView* out)
{
    SaveFileView view;
    u32 payload_offset;
    u32 payload_size;
    u32 pos;
    if (!data || !out)
        return SAVE_INTERNAL_ERROR;
    memset(&view, 0, sizeof view);
    view.size = size;
    if (size < SAVE_HEADER_SIZE)
        return SAVE_BAD_SIZE;
    if (memcmp(data, SAVE_MAGIC, 4) != 0)
        return SAVE_BAD_MAGIC;

    view.header.format_version = get_u32(data + 4);
    view.header.header_size = get_u32(data + 8);
    view.header.flags = get_u32(data + 12);
    view.header.game_id = get_u32(data + 16);
    view.header.world_id = get_u32(data + 20);
    view.header.save_timestamp = get_u64(data + 24);
    view.header.payload_size = get_u32(data + 32);
    view.header.payload_crc32 = get_u32(data + 36);
    view.header.header_crc32 = get_u32(data + 40);
    memcpy(view.header.magic, data, 4);

    if (view.header.format_version != SAVE_FORMAT_VERSION &&
        view.header.format_version != SAVE_FORMAT_VERSION_LEGACY)
        return SAVE_BAD_VERSION;
    if (view.header.header_size != SAVE_HEADER_SIZE)
        return SAVE_BAD_SIZE;
    if (get_u32(data + 40) != save_crc32(data, SAVE_HEADER_SIZE - 4u))
        return SAVE_BAD_CRC;

    payload_offset = SAVE_HEADER_SIZE;
    payload_size = size - payload_offset;
    if (view.header.payload_size != payload_size)
        return SAVE_BAD_SIZE;
    if (get_u32(data + 36) != save_crc32(data + payload_offset, payload_size))
        return SAVE_BAD_CRC;

    pos = payload_offset;
    while (pos < size)
    {
        u32 type;
        u32 version;
        u32 section_size;
        if (size - pos < SAVE_SECTION_HEADER_SIZE)
            return SAVE_BAD_SECTION;
        type = get_u32(data + pos);
        version = get_u32(data + pos + 4);
        section_size = get_u32(data + pos + 8);
        pos += SAVE_SECTION_HEADER_SIZE;
        if (section_size > size - pos)
            return SAVE_BAD_SECTION;
        if (!save_format_is_known_section(type) &&
            (type & SAVE_SECTION_REQUIRED) != 0)
            return SAVE_BAD_SECTION;
        if (view.section_count >= SAVE_MAX_SECTIONS)
            return SAVE_BAD_SECTION;
        view.sections[view.section_count].type = type;
        view.sections[view.section_count].version = version;
        view.sections[view.section_count].size = section_size;
        view.sections[view.section_count].payload_offset = pos;
        ++view.section_count;
        pos += section_size;
    }
    if (pos != size)
        return SAVE_BAD_SECTION;
    *out = view;
    return SAVE_OK;
}

const SaveSectionView* save_format_find_section(const SaveFileView* view,
                                                u32 type)
{
    int i;
    if (!view)
        return NULL;
    for (i = 0; i < view->section_count; ++i)
        if (view->sections[i].type == type)
            return &view->sections[i];
    return NULL;
}

const char* save_result_name(SaveResult result)
{
    switch (result)
    {
    case SAVE_OK: return "ok";
    case SAVE_NO_SPACE: return "no space";
    case SAVE_IO_ERROR: return "i/o error";
    case SAVE_BAD_MAGIC: return "bad magic";
    case SAVE_BAD_VERSION: return "bad version";
    case SAVE_BAD_SIZE: return "bad size";
    case SAVE_BAD_CRC: return "bad crc";
    case SAVE_BAD_SECTION: return "bad section";
    case SAVE_MISSING_WORLD: return "missing world";
    case SAVE_MISSING_REFERENCE: return "missing reference";
    case SAVE_INTERNAL_ERROR: return "internal error";
    default: return "unknown";
    }
}

/* Called by the tests and by save_game after a round trip.  Kept here so the
 * finite-value policy for transforms is in one place. */
bool save_format_finite(const float* values, int count)
{
    int i;
    for (i = 0; i < count; ++i)
        if (!(values[i] == values[i]) || isinf(values[i]))
            return false;
    return true;
}
