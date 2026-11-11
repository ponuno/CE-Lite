/* NPCS section serialization. */

#include <string.h>

#include "save_npc.h"

static bool npc_valid(const SaveNpcState* npc)
{
    return npc && npc->form_id != 0;
}

SaveResult save_npc_write(SaveWriter* w, const SaveNpcState* npcs, int count)
{
    int i;
    if (!w || count < 0 || count > SAVE_MAX_NPCS)
        return SAVE_INTERNAL_ERROR;
    if (count > 0 && !npcs)
        return SAVE_INTERNAL_ERROR;
    if (!save_writer_section_begin(w, SAVE_SECTION_NPCS, SAVE_NPC_VERSION))
        return w->error;
    save_writer_u32(w, (u32)count);
    for (i = 0; i < count; ++i)
    {
        const SaveNpcState* npc = &npcs[i];
        int k;
        if (!npc_valid(npc))
        {
            w->error = SAVE_BAD_SECTION;
            return w->error;
        }
        save_writer_u32(w, npc->form_id);
        save_writer_u32(w, npc->cell_id);
        save_writer_u32(w, npc->flags);
        save_writer_f32(w, npc->health);
        for (k = 0; k < 3; ++k)
            save_writer_f32(w, npc->position[k]);
        save_writer_f32(w, npc->yaw);
    }
    if (!save_writer_section_end(w))
        return w->error;
    return SAVE_OK;
}

SaveResult save_npc_read(SaveReader* r, u32 section_version, u32 section_size,
                         SaveNpcState* out, int capacity, int* out_count)
{
    u32 count;
    u32 i;
    if (!r || !out_count)
        return SAVE_INTERNAL_ERROR;
    *out_count = 0;
    if (section_version != SAVE_NPC_VERSION)
        return SAVE_BAD_VERSION;
    if (section_size < 4u)
        return SAVE_BAD_SECTION;
    if (!save_reader_u32(r, &count))
        return r->error != SAVE_OK ? r->error : SAVE_BAD_SECTION;
    if (count > SAVE_MAX_NPCS || (int)count > capacity)
        return SAVE_BAD_SECTION;
    if (count > 0 && !out)
        return SAVE_INTERNAL_ERROR;
    for (i = 0; i < count; ++i)
    {
        SaveNpcState* npc = &out[i];
        int k;
        memset(npc, 0, sizeof *npc);
        save_reader_u32(r, &npc->form_id);
        save_reader_u32(r, &npc->cell_id);
        save_reader_u32(r, &npc->flags);
        save_reader_f32(r, &npc->health);
        for (k = 0; k < 3; ++k)
            save_reader_f32(r, &npc->position[k]);
        save_reader_f32(r, &npc->yaw);
        if (!npc_valid(npc))
            return SAVE_BAD_SECTION;
        if (!save_format_finite(npc->position, 3) ||
            !save_format_finite(&npc->yaw, 1))
            return SAVE_BAD_SECTION;
        if (npc->health < 0.0f)
            npc->health = 0.0f;
    }
    if (!save_reader_exhausted(r))
        return r->error != SAVE_OK ? r->error : SAVE_BAD_SECTION;
    *out_count = (int)count;
    return SAVE_OK;
}
