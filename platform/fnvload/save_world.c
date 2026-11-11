/* WORLD section serialization. */

#include <string.h>

#include "save_world.h"

static bool compact_valid(const SaveWorldReference* ref)
{
    return ref && ref->form_id != 0;
}

SaveResult save_world_write(SaveWriter* w, const SaveWorldReference* refs,
                            int count)
{
    int i;
    if (!w || count < 0 || count > SAVE_MAX_WORLD_REFERENCES)
        return SAVE_INTERNAL_ERROR;
    if (count > 0 && !refs)
        return SAVE_INTERNAL_ERROR;
    if (!save_writer_section_begin(w, SAVE_SECTION_WORLD, SAVE_WORLD_VERSION))
        return w->error;
    save_writer_u32(w, (u32)count);
    for (i = 0; i < count; ++i)
    {
        const SaveWorldReference* ref = &refs[i];
        u32 transform = ref->flags & SAVE_REF_FLAG_HAS_TRANSFORM;
        if (!compact_valid(ref))
        {
            w->error = SAVE_BAD_SECTION;
            return w->error;
        }
        save_writer_u32(w, ref->form_id);
        save_writer_u32(w, ref->cell_id);
        save_writer_u32(w, ref->flags);
        save_writer_u32(w, ref->state);
        if (transform)
        {
            int k;
            for (k = 0; k < 3; ++k)
                save_writer_f32(w, ref->position[k]);
            for (k = 0; k < 4; ++k)
                save_writer_f32(w, ref->rotation[k]);
        }
    }
    if (!save_writer_section_end(w))
        return w->error;
    return SAVE_OK;
}

SaveResult save_world_read(SaveReader* r, u32 section_version,
                           u32 section_size, SaveWorldReference* out,
                           int capacity, int* out_count)
{
    u32 count;
    u32 i;
    if (!r || !out_count)
        return SAVE_INTERNAL_ERROR;
    *out_count = 0;
    if (section_version != SAVE_WORLD_VERSION)
        return SAVE_BAD_VERSION;
    if (section_size < 4u)
        return SAVE_BAD_SECTION;
    if (!save_reader_u32(r, &count))
        return r->error != SAVE_OK ? r->error : SAVE_BAD_SECTION;
    if (count > SAVE_MAX_WORLD_REFERENCES || (int)count > capacity)
        return SAVE_BAD_SECTION;
    if (count > 0 && !out)
        return SAVE_INTERNAL_ERROR;
    for (i = 0; i < count; ++i)
    {
        SaveWorldReference* ref = &out[i];
        u32 state_flags;
        memset(ref, 0, sizeof *ref);
        save_reader_u32(r, &ref->form_id);
        save_reader_u32(r, &ref->cell_id);
        save_reader_u32(r, &state_flags);
        save_reader_u32(r, &ref->state);
        ref->flags = state_flags;
        if (!compact_valid(ref))
            return SAVE_BAD_SECTION;
        if ((state_flags & SAVE_REF_FLAG_HAS_TRANSFORM) != 0)
        {
            int k;
            for (k = 0; k < 3; ++k)
                save_reader_f32(r, &ref->position[k]);
            for (k = 0; k < 4; ++k)
                save_reader_f32(r, &ref->rotation[k]);
            if (!save_format_finite(ref->position, 3) ||
                !save_format_finite(ref->rotation, 4))
                return SAVE_BAD_SECTION;
        }
    }
    if (!save_reader_exhausted(r))
        return r->error != SAVE_OK ? r->error : SAVE_BAD_SECTION;
    *out_count = (int)count;
    return SAVE_OK;
}
