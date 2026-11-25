/* audio: OpenDSP-backed sound.  See audio.h for the contract.
 *
 * This is the only file that talks to ndsp or OpenDSP.  Everything that can be
 * tested without libctru lives in audio_mix.c.
 */

#include <3ds.h>
#include <opendsp.h>
#include <opendsp/audio.h>
#include <opendsp/effects.h>

#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "audio.h"
#include "plat.h"

/* One ndsp channel per voice.  OpenDSP keeps the same 24 channels; the
 * streaming decoders reserve theirs on top of this pool. */
#define AUDIO_CHANNELS AUDIO_MAX_VOICES
/* Channels handed to the streaming decoders.  Music and a voice line can play
 * at once, so two is the minimum that does not cut one off. */
#define AUDIO_STREAM_CHANNELS 2

typedef struct {
    char path[AUDIO_PATH_MAX];
    void* pcm;              /* linear memory, DSP-ready */
    size_t bytes;
    u32 frames;
    u32 rate;
    u16 channels;
    u16 bits;
    bool used;
} AudioClip;

typedef struct {
    ndspWaveBuf wave;
    AudioVoiceState state;
    int channel;
} AudioVoice;

#define AUDIO_BANK_NAMES 32
#define AUDIO_BANK_VARIANTS 8

typedef struct {
    char name[32];
    int clips[AUDIO_BANK_VARIANTS];
    int count;
} AudioBankEntry;

static AudioBankEntry s_bank[AUDIO_BANK_NAMES];
static int s_bank_count;
static u32 s_variant_rng = 0x2545F491u;

static AudioClip s_clips[AUDIO_MAX_CLIPS];
static AudioVoice s_voices[AUDIO_CHANNELS];
static float s_bus_gain[AUDIO_BUS_COUNT];
static float s_listener[3];
static float s_listener_yaw;
static bool s_ready;
static bool s_dsp_up;
static u32 s_caps;
static unsigned s_voices_peak;
static unsigned s_underruns;
static AudioSpace s_space = AUDIO_SPACE_NONE;
static opendspAudioStream* s_music;
static opendspAudioStream* s_voice;
static float s_music_volume = 1.0f;
static float s_voice_volume = 1.0f;
static bool s_music_loop;

/* ---- helpers ---- */

static u32 now_ms(void)
{
    return (u32)(osGetTime() & 0xFFFFFFFFu);
}

static void apply_mix(int channel, float left, float right, float volume)
{
    float mix[12];
    int i;
    for (i = 0; i < 12; ++i)
        mix[i] = 0.0f;
    /* Gains 0 and 1 are the front left and right speakers.  The DSP clamps
     * beyond +-1, so the caller keeps volume in range. */
    mix[0] = left * volume;
    mix[1] = right * volume;
    ndspChnSetMix(channel, mix);
}

static void voice_release(int index)
{
    AudioVoice* v = &s_voices[index];
    if (v->state.clip < 0)
        return;
    ndspChnWaveBufClear(v->channel);
    ndspChnReset(v->channel);
    v->state.clip = -1;
    v->state.looping = false;
    v->state.pinned = false;
    v->state.length_ms = 0;
}

static void voice_start(int index, int clip, AudioBus bus, float volume,
                        float left, float right, bool looping)
{
    AudioVoice* v = &s_voices[index];
    AudioClip* c = &s_clips[clip];
    u16 format = (c->channels == 2) ? NDSP_FORMAT_STEREO_PCM16
                                    : NDSP_FORMAT_MONO_PCM16;
    if (c->bits == 8)
        format = (c->channels == 2) ? NDSP_FORMAT_STEREO_PCM8
                                    : NDSP_FORMAT_MONO_PCM8;

    ndspChnReset(v->channel);
    ndspChnSetFormat(v->channel, format);
    ndspChnSetRate(v->channel, (float)c->rate);
    ndspChnSetInterp(v->channel, NDSP_INTERP_LINEAR);
    apply_mix(v->channel, left, right, volume * s_bus_gain[bus]);

    memset(&v->wave, 0, sizeof v->wave);
    v->wave.data_vaddr = c->pcm;
    v->wave.nsamples = c->frames;
    v->wave.looping = looping;
    v->wave.status = NDSP_WBUF_FREE;
    DSP_FlushDataCache(c->pcm, c->bytes);
    ndspChnWaveBufAdd(v->channel, &v->wave);

    v->state.clip = clip;
    v->state.bus = bus;
    v->state.started_ms = now_ms();
    v->state.length_ms = c->rate
        ? (u32)((u64)c->frames * 1000u / c->rate) : 0u;
    v->state.looping = looping;
    v->state.pinned = looping;
}

/* ---- init ---- */

/* The emulator has no DSP firmware, and OpenDSP's image leaves its DSP service
 * in a state where the next command blocks.  `fnv/audio.txt` holding `off`
 * skips the whole subsystem so a headless run still measures the frame loop.
 * The console build leaves the file absent and gets sound. */
static bool audio_disabled_by_config(void)
{
    char path[160];
    FILE* f;
    char line[32];
    bool off = false;
    snprintf(path, sizeof path, "%saudio.txt", os_game_root());
    f = fopen(path, "rb");
    if (!f)
        return false;
    if (fgets(line, sizeof line, f) && strstr(line, "off"))
        off = true;
    fclose(f);
    return off;
}

bool audio_init(void)
{
    Result rc;
    int i;

    if (s_ready)
        return true;
    if (audio_disabled_by_config())
    {
        plat_log("audio: disabled by audio.txt\n");
        return false;
    }

    for (i = 0; i < AUDIO_BUS_COUNT; ++i)
        s_bus_gain[i] = 1.0f;
    s_bus_gain[AUDIO_BUS_MUSIC] = 0.7f;
    s_bus_gain[AUDIO_BUS_AMBIENCE] = 0.5f;
    s_bus_gain[AUDIO_BUS_UI] = 0.8f;

    for (i = 0; i < AUDIO_CHANNELS; ++i)
    {
        s_voices[i].channel = i;
        s_voices[i].state.clip = -1;
    }

    rc = opendspInit();
    if (R_FAILED(rc))
    {
        plat_log("audio: opendspInit failed 0x%08lX\n", (unsigned long)rc);
        return false;
    }
    s_dsp_up = true;

    s_caps = 0;
    if (R_SUCCEEDED(opendspGetCapabilities(&s_caps)))
        plat_log("audio: opendsp caps 0x%08X%s%s%s%s\n", s_caps,
                 (s_caps & OPENDSP_CAP_FIRMWARE) ? " firmware" : "",
                 (s_caps & OPENDSP_CAP_REVERB) ? " reverb" : "",
                 (s_caps & OPENDSP_CAP_DELAY) ? " delay" : "",
                 (s_caps & OPENDSP_CAP_MP3_STREAM) ? " mp3stream" : "");
    else
        plat_log("audio: opendsp caps unavailable\n");

    /* Reserve the top channels for the streaming decoders.  The mask is one
     * bit per channel, so the last AUDIO_STREAM_CHANNELS bits are set.
     * opendspAudioInit blocks when the OpenDSP firmware is not the running
     * one, so it is only called when the capability bit says it is. */
    if (s_caps & OPENDSP_CAP_FIRMWARE)
    {
        u32 mask = 0;
        for (i = 0; i < AUDIO_STREAM_CHANNELS; ++i)
            mask |= 1u << (AUDIO_CHANNELS - 1 - i);
        rc = opendspAudioInit(mask);
        if (R_FAILED(rc))
            plat_log("audio: opendspAudioInit failed 0x%08lX\n",
                     (unsigned long)rc);
    }
    else
    {
        /* The image loaded but the DSP did not come up as OpenDSP: an
         * emulator without DSP firmware, or a firmware mismatch.  Every later
         * DSP command would block, so shut the service down and stay silent
         * instead of hanging the frame loop. */
        plat_log("audio: OpenDSP firmware not running; audio disabled\n");
        opendspExit();
        s_dsp_up = false;
        return false;
    }

    ndspSetOutputMode(NDSP_OUTPUT_STEREO);
    ndspSetClippingMode(NDSP_CLIP_SOFT);
    ndspSetMasterVol(1.0f);

    s_ready = true;
    {
        char dir[160];
        snprintf(dir, sizeof dir, "%ssound", os_game_root());
        audio_bank_load(dir);
    }
    plat_log("audio: ready, %d voices, %d stream channels\n", AUDIO_CHANNELS,
             AUDIO_STREAM_CHANNELS);
    return true;
}

void audio_exit(void)
{
    int i;
    if (!s_ready)
        return;
    audio_music_stop();
    audio_voice_stop();
    for (i = 0; i < AUDIO_CHANNELS; ++i)
        voice_release(i);
    audio_unload_all();
    if (s_dsp_up)
    {
        opendspAudioExit();
        opendspExit();
        s_dsp_up = false;
    }
    s_ready = false;
}

bool audio_ready(void) { return s_ready; }

/* ---- clips ---- */

static int clip_find(const char* path)
{
    int i;
    if (!path)
        return -1;
    for (i = 0; i < AUDIO_MAX_CLIPS; ++i)
    {
        if (s_clips[i].used && strcmp(s_clips[i].path, path) == 0)
            return i;
    }
    return -1;
}

int audio_find(const char* path) { return clip_find(path); }

int audio_load(const char* path)
{
    FILE* f;
    long size;
    unsigned char* raw;
    AudioWavInfo info;
    int slot;
    int i;

    if (!path || !path[0])
        return -1;
    slot = clip_find(path);
    if (slot >= 0)
        return slot;
    for (slot = 0; slot < AUDIO_MAX_CLIPS; ++slot)
    {
        if (!s_clips[slot].used)
            break;
    }
    if (slot >= AUDIO_MAX_CLIPS)
    {
        plat_log("audio: clip table full, dropping %s\n", path);
        return -1;
    }

    f = fopen(path, "rb");
    if (!f)
    {
        plat_log("audio: cannot open %s\n", path);
        return -1;
    }
    if (fseek(f, 0, SEEK_END) != 0 || (size = ftell(f)) <= 0 ||
        fseek(f, 0, SEEK_SET) != 0)
    {
        fclose(f);
        return -1;
    }
    raw = (unsigned char*)malloc((size_t)size);
    if (!raw)
    {
        fclose(f);
        plat_log("audio: out of memory for %s (%ld bytes)\n", path, size);
        return -1;
    }
    if (fread(raw, 1, (size_t)size, f) != (size_t)size)
    {
        free(raw);
        fclose(f);
        return -1;
    }
    fclose(f);

    if (!audio_wav_parse(raw, (size_t)size, &info) || !audio_wav_playable(&info))
    {
        plat_log("audio: unsupported wav %s (fmt %u, %u ch, %u bit)\n", path,
                 (unsigned)info.format, (unsigned)info.channels,
                 (unsigned)info.bits);
        free(raw);
        return -1;
    }

    {
        size_t bytes = info.data_bytes;
        void* pcm = linearAlloc(bytes);
        if (!pcm)
        {
            plat_log("audio: linearAlloc %u failed for %s\n",
                     (unsigned)bytes, path);
            free(raw);
            return -1;
        }
        memcpy(pcm, raw + info.data_offset, bytes);
        free(raw);

        s_clips[slot].pcm = pcm;
        s_clips[slot].bytes = bytes;
        s_clips[slot].rate = info.rate;
        s_clips[slot].channels = info.channels;
        s_clips[slot].bits = info.bits;
        s_clips[slot].frames = (u32)(bytes / (info.channels *
                                             (info.bits / 8u)));
        s_clips[slot].used = true;
        snprintf(s_clips[slot].path, sizeof s_clips[slot].path, "%s", path);
    }
    for (i = 0; i < AUDIO_MAX_CLIPS; ++i)
    {
        if (s_clips[i].used)
            continue;
    }
    return slot;
}

void audio_unload_all(void)
{
    int i;
    s_bank_count = 0;
    for (i = 0; i < AUDIO_MAX_CLIPS; ++i)
    {
        if (!s_clips[i].used)
            continue;
        if (s_clips[i].pcm)
            linearFree(s_clips[i].pcm);
        s_clips[i].pcm = NULL;
        s_clips[i].bytes = 0;
        s_clips[i].used = false;
    }
}

/* ---- named bank ---- */

static AudioBankEntry* bank_find(const char* name)
{
    int i;
    if (!name)
        return NULL;
    for (i = 0; i < s_bank_count; ++i)
    {
        if (strcmp(s_bank[i].name, name) == 0)
            return &s_bank[i];
    }
    return NULL;
}

int audio_bank_load(const char* dir)
{
    char path[160];
    FILE* f;
    char line[256];

    if (!dir || !dir[0])
        return -1;
    snprintf(path, sizeof path, "%s/index.txt", dir);
    f = fopen(path, "rb");
    if (!f)
    {
        plat_log("audio: no bank index at %s\n", path);
        return -1;
    }
    s_bank_count = 0;
    while (s_bank_count < AUDIO_BANK_NAMES && fgets(line, sizeof line, f))
    {
        char* tab1;
        char* tab2;
        AudioBankEntry* e = &s_bank[s_bank_count];
        char* cursor;
        size_t len = strlen(line);
        while (len > 0 && (line[len - 1] == '\n' || line[len - 1] == '\r'))
            line[--len] = '\0';
        if (len == 0 || line[0] == '#')
            continue;
        tab1 = strchr(line, '\t');
        if (!tab1)
            continue;
        *tab1 = '\0';
        tab2 = strchr(tab1 + 1, '\t');
        if (!tab2)
            continue;
        *tab2 = '\0';
        memset(e, 0, sizeof *e);
        snprintf(e->name, sizeof e->name, "%s", line);
        cursor = tab2 + 1;
        while (cursor && *cursor && e->count < AUDIO_BANK_VARIANTS)
        {
            char* comma = strchr(cursor, ',');
            char full[192];
            if (comma)
                *comma = '\0';
            snprintf(full, sizeof full, "%s/%s", dir, cursor);
            {
                int clip = audio_load(full);
                if (clip >= 0)
                    e->clips[e->count++] = clip;
            }
            cursor = comma ? comma + 1 : NULL;
        }
        if (e->count > 0)
            ++s_bank_count;
    }
    fclose(f);
    plat_log("audio: bank %d names\n", s_bank_count);
    return s_bank_count;
}

static int bank_variant(const AudioBankEntry* e)
{
    if (!e || e->count <= 0)
        return -1;
    if (e->count == 1)
        return e->clips[0];
    s_variant_rng = (s_variant_rng * 1664525u) + 1013904223u;
    return e->clips[(s_variant_rng >> 16) % (u32)e->count];
}

int audio_play_named(const char* name, AudioBus bus, float volume)
{
    int clip = bank_variant(bank_find(name));
    if (clip < 0)
        return -1;
    return audio_play(clip, bus, volume);
}

int audio_play_named_3d(const char* name, AudioBus bus, const float pos[3],
                        float volume)
{
    int clip = bank_variant(bank_find(name));
    if (clip < 0)
        return -1;
    return audio_play_3d(clip, bus, pos, volume);
}

/* ---- playback ---- */

static int voice_alloc(AudioBus bus)
{
    AudioVoiceState states[AUDIO_CHANNELS];
    int i;
    int pick;
    for (i = 0; i < AUDIO_CHANNELS; ++i)
        states[i] = s_voices[i].state;
    pick = audio_voice_pick(states, AUDIO_CHANNELS, bus, now_ms());
    if (pick < 0)
        return -1;
    if (s_voices[pick].state.clip >= 0)
        voice_release(pick);
    return pick;
}

int audio_play(int clip, AudioBus bus, float volume)
{
    int index;
    if (!s_ready || clip < 0 || clip >= AUDIO_MAX_CLIPS || !s_clips[clip].used)
        return -1;
    if (volume <= 0.0f)
        return -1;
    if (volume > 1.0f)
        volume = 1.0f;
    index = voice_alloc(bus);
    if (index < 0)
        return -1;
    voice_start(index, clip, bus, volume, 0.70710678f, 0.70710678f, false);
    return index;
}

int audio_play_3d(int clip, AudioBus bus, const float pos[3], float volume)
{
    float dx, dy, dz, dist, att, left, right;
    int index;
    if (!s_ready || clip < 0 || clip >= AUDIO_MAX_CLIPS || !s_clips[clip].used)
        return -1;
    if (!pos)
        return audio_play(clip, bus, volume);
    dx = pos[0] - s_listener[0];
    dy = pos[1] - s_listener[1];
    dz = pos[2] - s_listener[2];
    dist = sqrtf(dx * dx + dy * dy + dz * dz);
    att = audio_attenuation(dist, AUDIO_NEAR_DIST, AUDIO_FAR_DIST);
    if (att <= 0.0f)
        return -1;
    audio_pan(dx, dy, s_listener_yaw, &left, &right);
    if (volume > 1.0f)
        volume = 1.0f;
    index = voice_alloc(bus);
    if (index < 0)
        return -1;
    voice_start(index, clip, bus, volume * att, left, right, false);
    return index;
}

void audio_set_listener(const float pos[3], float yaw)
{
    if (!pos)
        return;
    s_listener[0] = pos[0];
    s_listener[1] = pos[1];
    s_listener[2] = pos[2];
    s_listener_yaw = yaw;
}

void audio_update(float dt)
{
    int i;
    unsigned used = 0;
    (void)dt;
    if (!s_ready)
        return;
    for (i = 0; i < AUDIO_CHANNELS; ++i)
    {
        AudioVoice* v = &s_voices[i];
        if (v->state.clip < 0)
            continue;
        if (v->state.looping)
        {
            ++used;
            continue;
        }
        if (v->wave.status == NDSP_WBUF_DONE ||
            audio_voice_finished(&v->state, now_ms()))
        {
            voice_release(i);
            continue;
        }
        ++used;
    }
    if (used > s_voices_peak)
        s_voices_peak = used;

    /* The streaming decoders need a per-frame nudge to refill their rings. */
    opendspAudioNotifyFrame();

    if (s_music && opendspAudioGetState(s_music) == OPENDSP_AUDIO_ERROR)
    {
        plat_log("audio: music stream error\n");
        audio_music_stop();
    }
    if (s_voice && opendspAudioGetState(s_voice) == OPENDSP_AUDIO_ERROR)
    {
        plat_log("audio: voice stream error\n");
        audio_voice_stop();
    }
}

/* ---- streaming ---- */

static bool stream_open(opendspAudioStream** slot, const char* path, bool loop,
                        float volume)
{
    opendspAudioConfig config = OPENDSP_AUDIO_CONFIG_INIT;
    opendspAudioStream* stream = NULL;
    Result rc;

    if (!s_ready || !path || !path[0])
        return false;
    if (!(s_caps & OPENDSP_CAP_FIRMWARE))
    {
        plat_log("audio: streaming needs the OpenDSP firmware\n");
        return false;
    }
    if (*slot)
    {
        opendspAudioStop(*slot);
        opendspAudioClose(slot);
    }
    rc = opendspAudioOpen(&stream, path, &config);
    if (R_FAILED(rc) || !stream)
    {
        plat_log("audio: open %s failed 0x%08lX\n", path, (unsigned long)rc);
        return false;
    }
    opendspAudioSetLoop(stream, loop);
    opendspAudioSetVolume(stream, volume);
    rc = opendspAudioPlay(stream);
    if (R_FAILED(rc))
    {
        plat_log("audio: play %s failed 0x%08lX\n", path, (unsigned long)rc);
        opendspAudioClose(&stream);
        return false;
    }
    *slot = stream;
    return true;
}

bool audio_music(const char* path, bool loop, float volume)
{
    if (!stream_open(&s_music, path, loop, volume))
        return false;
    s_music_loop = loop;
    s_music_volume = volume;
    plat_log("audio: music %s loop=%d\n", path, loop ? 1 : 0);
    return true;
}

void audio_music_stop(void)
{
    if (!s_music)
        return;
    opendspAudioStop(s_music);
    opendspAudioClose(&s_music);
    s_music = NULL;
}

bool audio_music_playing(void)
{
    if (!s_music)
        return false;
    return opendspAudioGetState(s_music) == OPENDSP_AUDIO_PLAYING;
}

bool audio_voice(const char* path, float volume)
{
    if (!stream_open(&s_voice, path, false, volume))
        return false;
    s_voice_volume = volume;
    return true;
}

void audio_voice_stop(void)
{
    if (!s_voice)
        return;
    opendspAudioStop(s_voice);
    opendspAudioClose(&s_voice);
    s_voice = NULL;
}

/* ---- space ---- */

void audio_set_space(AudioSpace space)
{
    opendspReverbConfig reverb;
    if (space == s_space)
        return;
    s_space = space;
    if (!s_ready || !(s_caps & OPENDSP_CAP_REVERB))
        return;
    if (space == AUDIO_SPACE_NONE)
    {
        opendspReverbSet(0, NULL);
        ndspAuxSetVolume(0, 0.0f);
        return;
    }
    memset(&reverb, 0, sizeof reverb);
    reverb.struct_size = sizeof reverb;
    if (space == AUDIO_SPACE_CAVE)
    {
        reverb.room_size = 0.9f;
        reverb.decay_time = 3.2f;
        reverb.damping = 0.35f;
        reverb.diffusion = 0.85f;
        reverb.width = 0.9f;
        reverb.level = 0.55f;
    }
    else
    {
        reverb.room_size = 0.45f;
        reverb.decay_time = 1.1f;
        reverb.damping = 0.6f;
        reverb.diffusion = 0.6f;
        reverb.width = 0.6f;
        reverb.level = 0.35f;
    }
    if (R_FAILED(opendspReverbSet(0, &reverb)))
        plat_log("audio: reverb preset %d rejected\n", (int)space);
    else
        ndspAuxSetVolume(0, 1.0f);
}

AudioSpace audio_space(void) { return s_space; }

/* ---- buses ---- */

void audio_set_bus_gain(AudioBus bus, float gain)
{
    if (bus < 0 || bus >= AUDIO_BUS_COUNT)
        return;
    if (gain < 0.0f)
        gain = 0.0f;
    if (gain > 1.0f)
        gain = 1.0f;
    s_bus_gain[bus] = gain;
}

float audio_bus_gain(AudioBus bus)
{
    if (bus < 0 || bus >= AUDIO_BUS_COUNT)
        return 0.0f;
    return s_bus_gain[bus];
}

/* ---- stats ---- */

void audio_stats(AudioStats* out)
{
    int i;
    unsigned used = 0;
    unsigned bytes = 0;
    unsigned clips = 0;
    opendspStats stats;
    if (!out)
        return;
    memset(out, 0, sizeof *out);
    out->caps = s_caps;
    for (i = 0; i < AUDIO_CHANNELS; ++i)
    {
        if (s_voices[i].state.clip >= 0)
            ++used;
    }
    for (i = 0; i < AUDIO_MAX_CLIPS; ++i)
    {
        if (!s_clips[i].used)
            continue;
        ++clips;
        bytes += (unsigned)s_clips[i].bytes;
    }
    out->voices_used = used;
    out->voices_peak = s_voices_peak;
    out->clips = clips;
    out->clip_bytes = bytes;
    out->streams = (s_music ? 1u : 0u) + (s_voice ? 1u : 0u);
    out->underruns = s_underruns;
    memset(&stats, 0, sizeof stats);
    stats.struct_size = sizeof stats;
    if (s_dsp_up && R_SUCCEEDED(opendspGetStats(&stats, false)))
    {
        out->dsp_load = stats.load;
        out->dsp_load_max = stats.load_max;
        out->late_frames = stats.late_frames;
        out->underruns += stats.fifo_empty;
    }
}
