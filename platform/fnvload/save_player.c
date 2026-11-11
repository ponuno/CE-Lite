/* PLAYER section serialization. */

#include <math.h>
#include <string.h>

#include "save_player.h"

SaveResult save_player_write(SaveWriter* w, const SavePlayerState* state)
{
    u32 i;
    if (!w || !state)
        return SAVE_INTERNAL_ERROR;
    if (state->effect_count > SAVE_MAX_STATUS_EFFECTS)
        return SAVE_BAD_SECTION;
    if (!save_writer_section_begin(w, SAVE_SECTION_PLAYER, SAVE_PLAYER_VERSION))
        return w->error;
    save_writer_u32(w, state->actor_form_id);
    save_writer_u32(w, state->world_id);
    save_writer_u32(w, state->cell_id);
    for (i = 0; i < 3; ++i)
        save_writer_f32(w, state->position[i]);
    for (i = 0; i < 4; ++i)
        save_writer_f32(w, state->rotation[i]);
    save_writer_f32(w, state->hp);
    save_writer_f32(w, state->max_hp);
    save_writer_f32(w, state->ap);
    save_writer_f32(w, state->max_ap);
    save_writer_f32(w, state->radiation);
    save_writer_u32(w, state->flags);
    save_writer_u32(w, state->effect_count);
    for (i = 0; i < state->effect_count; ++i)
    {
        save_writer_u32(w, state->effects[i].id);
        save_writer_i32(w, state->effects[i].magnitude);
        save_writer_u32(w, state->effects[i].flags);
    }
    if (!save_writer_section_end(w))
        return w->error;
    return SAVE_OK;
}

SaveResult save_player_read(SaveReader* r, u32 section_version,
                            u32 section_size, SavePlayerState* out)
{
    u32 i;
    u32 count;
    if (!r || !out)
        return SAVE_INTERNAL_ERROR;
    if (section_version != SAVE_PLAYER_VERSION)
        return SAVE_BAD_VERSION;
    if (section_size < SAVE_PLAYER_BASE_SIZE + 4u)
        return SAVE_BAD_SECTION;
    memset(out, 0, sizeof *out);
    save_reader_u32(r, &out->actor_form_id);
    save_reader_u32(r, &out->world_id);
    save_reader_u32(r, &out->cell_id);
    for (i = 0; i < 3; ++i)
        save_reader_f32(r, &out->position[i]);
    for (i = 0; i < 4; ++i)
        save_reader_f32(r, &out->rotation[i]);
    save_reader_f32(r, &out->hp);
    save_reader_f32(r, &out->max_hp);
    save_reader_f32(r, &out->ap);
    save_reader_f32(r, &out->max_ap);
    save_reader_f32(r, &out->radiation);
    save_reader_u32(r, &out->flags);
    if (!save_reader_u32(r, &count))
        return r->error != SAVE_OK ? r->error : SAVE_BAD_SECTION;
    if (count > SAVE_MAX_STATUS_EFFECTS)
        return SAVE_BAD_SECTION;
    if (r->size - r->pos != count * SAVE_EFFECT_SIZE)
        return SAVE_BAD_SECTION;
    for (i = 0; i < count; ++i)
    {
        save_reader_u32(r, &out->effects[i].id);
        save_reader_i32(r, &out->effects[i].magnitude);
        save_reader_u32(r, &out->effects[i].flags);
    }
    if (!save_reader_exhausted(r))
        return r->error != SAVE_OK ? r->error : SAVE_BAD_SECTION;
    out->effect_count = count;
    if (out->actor_form_id == 0)
        return SAVE_MISSING_REFERENCE;
    if (!save_format_finite(out->position, 3) ||
        !save_format_finite(out->rotation, 4))
        return SAVE_BAD_SECTION;
    if (!(out->hp == out->hp) || !(out->max_hp == out->max_hp) ||
        !(out->ap == out->ap) || !(out->max_ap == out->max_ap) ||
        !(out->radiation == out->radiation))
        return SAVE_BAD_SECTION;
    if (!save_format_finite(&out->hp, 1) ||
        !save_format_finite(&out->max_hp, 1) ||
        !save_format_finite(&out->ap, 1) ||
        !save_format_finite(&out->max_ap, 1) ||
        !save_format_finite(&out->radiation, 1))
        return SAVE_BAD_SECTION;
    if (out->max_hp < 0.0f || out->max_ap < 0.0f || out->hp < 0.0f ||
        out->ap < 0.0f || out->radiation < 0.0f)
        return SAVE_BAD_SECTION;
    return SAVE_OK;
}

void save_player_rotation_from_yaw_pitch(float yaw, float pitch,
                                         float rotation[4])
{
    float hy = yaw * 0.5f;
    float hp = pitch * 0.5f;
    float sz = sinf(hy), cz = cosf(hy);
    float sx = sinf(hp), cx = cosf(hp);
    rotation[0] = cz * sx;
    rotation[1] = sz * sx;
    rotation[2] = sz * cx;
    rotation[3] = cz * cx;
}

void save_player_yaw_pitch_from_rotation(const float rotation[4], float* yaw,
                                         float* pitch)
{
    float x, y, z, w;
    float sin_pitch;
    float norm = 0.0f;
    int i;
    if (!rotation)
    {
        if (yaw) *yaw = 0.0f;
        if (pitch) *pitch = 0.0f;
        return;
    }
    x = rotation[0];
    y = rotation[1];
    z = rotation[2];
    w = rotation[3];
    for (i = 0; i < 4; ++i)
        norm += rotation[i] * rotation[i];
    if (!(norm > 0.000001f))
    {
        x = 0.0f;
        y = 0.0f;
        z = 0.0f;
        w = 1.0f;
    }
    else
    {
        float inv = 1.0f / sqrtf(norm);
        x *= inv;
        y *= inv;
        z *= inv;
        w *= inv;
    }
    sin_pitch = 2.0f * (w * x + y * z);
    if (sin_pitch > 1.0f) sin_pitch = 1.0f;
    if (sin_pitch < -1.0f) sin_pitch = -1.0f;
    if (yaw)
        *yaw = atan2f(2.0f * (w * z + x * y),
                      1.0f - 2.0f * (y * y + z * z));
    if (pitch)
        *pitch = asinf(sin_pitch);
}
