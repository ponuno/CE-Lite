#include "audio_mix.h"

#include <math.h>
#include <string.h>

/* ---- WAV ---- */

static uint32_t rd32(const uint8_t* p)
{
    return (uint32_t)p[0] | ((uint32_t)p[1] << 8) | ((uint32_t)p[2] << 16) |
           ((uint32_t)p[3] << 24);
}

static uint16_t rd16(const uint8_t* p)
{
    return (uint16_t)((uint16_t)p[0] | ((uint16_t)p[1] << 8));
}

bool audio_wav_parse(const void* data, size_t size, AudioWavInfo* out)
{
    const uint8_t* p = (const uint8_t*)data;
    size_t pos;
    bool have_fmt = false;
    bool have_data = false;

    if (!data || !out || size < 12)
        return false;
    memset(out, 0, sizeof *out);
    if (memcmp(p, "RIFF", 4) != 0 || memcmp(p + 8, "WAVE", 4) != 0)
        return false;

    pos = 12;
    while (pos + 8 <= size)
    {
        uint32_t chunk = rd32(p + pos + 4);
        const uint8_t* body = p + pos + 8;
        size_t avail = size - (pos + 8);
        if (chunk > avail)
            chunk = (uint32_t)avail;
        if (memcmp(p + pos, "fmt ", 4) == 0 && chunk >= 16)
        {
            out->format = rd16(body);
            out->channels = rd16(body + 2);
            out->rate = rd32(body + 4);
            out->bits = rd16(body + 14);
            have_fmt = true;
        }
        else if (memcmp(p + pos, "data", 4) == 0)
        {
            out->data_offset = (uint32_t)(pos + 8);
            out->data_bytes = chunk;
            have_data = true;
        }
        pos += 8 + (size_t)chunk + (chunk & 1u);
        if (have_fmt && have_data)
            break;
    }
    if (!have_fmt || !have_data)
        return false;
    if (out->channels == 0 || out->rate == 0)
        return false;
    return true;
}

bool audio_wav_playable(const AudioWavInfo* info)
{
    if (!info)
        return false;
    if (info->format != 1)
        return false;
    if (info->bits != 8 && info->bits != 16)
        return false;
    if (info->channels != 1 && info->channels != 2)
        return false;
    return info->data_bytes > 0;
}

/* ---- spatialisation ---- */

float audio_attenuation(float distance, float near_dist, float far_dist)
{
    if (distance <= near_dist)
        return 1.0f;
    if (far_dist <= near_dist)
        return 0.0f;
    if (distance >= far_dist)
        return 0.0f;
    /* 1/x rolloff, normalised so the curve is 1 at near_dist and 0 at
     * far_dist.  A plain 1/x would never reach zero, which leaves distant
     * gunfire audible across the whole cell. */
    {
        float inv = near_dist / distance;
        float floor_inv = near_dist / far_dist;
        float span = 1.0f - floor_inv;
        float t;
        if (span <= 1e-6f)
            return 0.0f;
        t = (inv - floor_inv) / span;
        if (t < 0.0f)
            t = 0.0f;
        if (t > 1.0f)
            t = 1.0f;
        return t;
    }
}

void audio_pan(float dx, float dy, float yaw, float* left, float* right)
{
    float c = cosf(yaw), s = sinf(yaw);
    /* Right vector for a yaw that turns towards +Y is (sin, -cos). */
    float side;
    float angle;
    float l, r;
    float len = sqrtf(dx * dx + dy * dy);
    if (!left || !right)
        return;
    if (len < 1e-4f)
    {
        *left = 0.70710678f;
        *right = 0.70710678f;
        return;
    }
    side = (dx * s - dy * c) / len;
    if (side < -1.0f)
        side = -1.0f;
    if (side > 1.0f)
        side = 1.0f;
    /* Constant power: angle 0 is centre, +-pi/2 is hard left or right. */
    angle = (side + 1.0f) * 0.25f * 3.14159265f;
    l = cosf(angle);
    r = sinf(angle);
    *left = l;
    *right = r;
}

/* ---- voice allocation ---- */

bool audio_voice_finished(const AudioVoiceState* voice, uint32_t now_ms)
{
    if (!voice || voice->clip < 0)
        return true;
    if (voice->looping)
        return false;
    if (voice->length_ms == 0)
        return false;
    return (uint32_t)(now_ms - voice->started_ms) >= voice->length_ms;
}

int audio_voice_pick(const AudioVoiceState* voices, int count, AudioBus bus,
                     uint32_t now_ms)
{
    int free_voice = -1;
    int same_bus = -1;
    int any = -1;
    uint32_t same_age = 0;
    uint32_t any_age = 0;
    int i;

    if (!voices || count <= 0)
        return -1;
    for (i = 0; i < count; ++i)
    {
        const AudioVoiceState* v = &voices[i];
        uint32_t age;
        if (v->clip < 0)
        {
            if (free_voice < 0)
                free_voice = i;
            continue;
        }
        if (v->pinned)
            continue;
        age = (uint32_t)(now_ms - v->started_ms);
        if (v->bus == bus && (same_bus < 0 || age > same_age))
        {
            same_bus = i;
            same_age = age;
        }
        if (any < 0 || age > any_age)
        {
            any = i;
            any_age = age;
        }
    }
    if (free_voice >= 0)
        return free_voice;
    if (same_bus >= 0)
        return same_bus;
    return any;
}
