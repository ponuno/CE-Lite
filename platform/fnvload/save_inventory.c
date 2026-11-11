/* INVENTORY section serialization. */

#include <string.h>

#include "save_inventory.h"

static bool entry_valid(const SaveInventoryEntry* e)
{
    if (!e)
        return false;
    if (e->base_form_id == 0)
        return false;
    if (e->count <= 0 || e->count > SAVE_INVENTORY_MAX_COUNT)
        return false;
    if (!save_format_finite(&e->condition, 1))
        return false;
    return true;
}

SaveResult save_inventory_write(SaveWriter* w,
                                const SaveInventoryEntry* entries, int count)
{
    int i;
    if (!w || count < 0 || count > SAVE_MAX_INVENTORY)
        return SAVE_INTERNAL_ERROR;
    if (count > 0 && !entries)
        return SAVE_INTERNAL_ERROR;
    if (!save_writer_section_begin(w, SAVE_SECTION_INVENTORY,
                                   SAVE_INVENTORY_VERSION))
        return w->error;
    save_writer_u32(w, (u32)count);
    for (i = 0; i < count; ++i)
    {
        if (!entry_valid(&entries[i]))
        {
            w->error = SAVE_BAD_SECTION;
            return w->error;
        }
        save_writer_u32(w, entries[i].base_form_id);
        save_writer_u32(w, entries[i].instance_id);
        save_writer_i32(w, entries[i].count);
        save_writer_f32(w, entries[i].condition);
        save_writer_u32(w, entries[i].flags);
    }
    if (!save_writer_section_end(w))
        return w->error;
    return SAVE_OK;
}

SaveResult save_inventory_read(SaveReader* r, u32 section_version,
                               u32 section_size, SaveInventoryEntry* out,
                               int capacity, int* out_count)
{
    u32 count;
    u32 i;
    if (!r || !out_count)
        return SAVE_INTERNAL_ERROR;
    *out_count = 0;
    if (section_version != SAVE_INVENTORY_VERSION)
        return SAVE_BAD_VERSION;
    if (section_size < 4u)
        return SAVE_BAD_SECTION;
    if (!save_reader_u32(r, &count))
        return r->error != SAVE_OK ? r->error : SAVE_BAD_SECTION;
    if (count > SAVE_MAX_INVENTORY || (int)count > capacity)
        return SAVE_BAD_SECTION;
    if (r->size - r->pos != count * SAVE_INVENTORY_ENTRY_SIZE)
        return SAVE_BAD_SECTION;
    if (count > 0 && !out)
        return SAVE_INTERNAL_ERROR;
    for (i = 0; i < count; ++i)
    {
        SaveInventoryEntry* e = &out[i];
        memset(e, 0, sizeof *e);
        save_reader_u32(r, &e->base_form_id);
        save_reader_u32(r, &e->instance_id);
        save_reader_i32(r, &e->count);
        save_reader_f32(r, &e->condition);
        save_reader_u32(r, &e->flags);
        if (!entry_valid(e))
            return SAVE_BAD_SECTION;
    }
    if (!save_reader_exhausted(r))
        return r->error != SAVE_OK ? r->error : SAVE_BAD_SECTION;
    *out_count = (int)count;
    return SAVE_OK;
}
