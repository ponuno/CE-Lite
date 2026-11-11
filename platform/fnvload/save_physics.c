/* DYNAMIC_OBJECTS section serialization. */

#include <math.h>
#include <string.h>

#include "save_physics.h"

static bool object_valid(const PersistentObjectState* o)
{
    if (!o || o->form_id == 0)
        return false;
    if (o->object_state >= SAVE_OBJECT_STATE_MAX)
        return false;
    if (!save_format_finite(o->position, 3) ||
        !save_format_finite(o->rotation, 4) ||
        !save_format_finite(o->linear_velocity, 3))
        return false;
    return true;
}

SaveResult save_physics_write(SaveWriter* w,
                              const PersistentObjectState* objects,
                              int count)
{
    int i;
    if (!w || count < 0 || count > SAVE_MAX_DYNAMIC_OBJECTS)
        return SAVE_INTERNAL_ERROR;
    if (count > 0 && !objects)
        return SAVE_INTERNAL_ERROR;
    if (!save_writer_section_begin(w, SAVE_SECTION_DYNAMIC_OBJECTS,
                                   SAVE_PHYSICS_VERSION))
        return w->error;
    save_writer_u32(w, (u32)count);
    for (i = 0; i < count; ++i)
    {
        const PersistentObjectState* o = &objects[i];
        int k;
        if (!object_valid(o))
        {
            w->error = SAVE_BAD_SECTION;
            return w->error;
        }
        save_writer_u32(w, o->form_id);
        save_writer_u32(w, o->base_form_id);
        save_writer_u32(w, o->cell_id);
        save_writer_u32(w, o->flags);
        save_writer_u32(w, o->object_state);
        for (k = 0; k < 3; ++k)
            save_writer_f32(w, o->position[k]);
        for (k = 0; k < 4; ++k)
            save_writer_f32(w, o->rotation[k]);
        for (k = 0; k < 3; ++k)
            save_writer_f32(w, o->linear_velocity[k]);
    }
    if (!save_writer_section_end(w))
        return w->error;
    return SAVE_OK;
}

SaveResult save_physics_read(SaveReader* r, u32 section_version,
                             u32 section_size, PersistentObjectState* out,
                             int capacity, int* out_count)
{
    u32 count;
    u32 i;
    if (!r || !out_count)
        return SAVE_INTERNAL_ERROR;
    *out_count = 0;
    if (section_version != SAVE_PHYSICS_VERSION)
        return SAVE_BAD_VERSION;
    if (section_size < 4u)
        return SAVE_BAD_SECTION;
    if (!save_reader_u32(r, &count))
        return r->error != SAVE_OK ? r->error : SAVE_BAD_SECTION;
    if (count > SAVE_MAX_DYNAMIC_OBJECTS || (int)count > capacity)
        return SAVE_BAD_SECTION;
    if (r->size - r->pos != count * SAVE_PHYSICS_RECORD_SIZE)
        return SAVE_BAD_SECTION;
    if (count > 0 && !out)
        return SAVE_INTERNAL_ERROR;
    for (i = 0; i < count; ++i)
    {
        PersistentObjectState* o = &out[i];
        int k;
        memset(o, 0, sizeof *o);
        save_reader_u32(r, &o->form_id);
        save_reader_u32(r, &o->base_form_id);
        save_reader_u32(r, &o->cell_id);
        save_reader_u32(r, &o->flags);
        save_reader_u32(r, &o->object_state);
        for (k = 0; k < 3; ++k)
            save_reader_f32(r, &o->position[k]);
        for (k = 0; k < 4; ++k)
            save_reader_f32(r, &o->rotation[k]);
        for (k = 0; k < 3; ++k)
            save_reader_f32(r, &o->linear_velocity[k]);
        if (!object_valid(o))
            return SAVE_BAD_SECTION;
        {
            float len2 = 0.0f;
            for (k = 0; k < 4; ++k)
                len2 += o->rotation[k] * o->rotation[k];
            if (!(len2 > 0.000001f))
            {
                o->rotation[0] = 0.0f;
                o->rotation[1] = 0.0f;
                o->rotation[2] = 0.0f;
                o->rotation[3] = 1.0f;
            }
            else
            {
                float inv = 1.0f / sqrtf(len2);
                for (k = 0; k < 4; ++k)
                    o->rotation[k] *= inv;
            }
        }
    }
    if (!save_reader_exhausted(r))
        return r->error != SAVE_OK ? r->error : SAVE_BAD_SECTION;
    *out_count = (int)count;
    return SAVE_OK;
}
