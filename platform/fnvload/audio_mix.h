/* audio_mix: the parts of the audio subsystem that do not touch the DSP.
 *
 * Kept separate from audio.c so the host tests can exercise the attenuation
 * curve, the pan law, the WAV header parser and the voice-stealing policy
 * without libctru.  audio.c is the only file that calls ndsp or OpenDSP.
 */
#ifndef FNV_AUDIO_MIX_H
#define FNV_AUDIO_MIX_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

/* ---- limits ---- */

#define AUDIO_MAX_VOICES 24
#define AUDIO_MAX_CLIPS 96
#define AUDIO_PATH_MAX 96

/* ---- buses ---- */

typedef enum {
    AUDIO_BUS_SFX = 0,
    AUDIO_BUS_UI,
    AUDIO_BUS_VOICE,
    AUDIO_BUS_AMBIENCE,
    AUDIO_BUS_MUSIC,
    AUDIO_BUS_COUNT
} AudioBus;

/* ---- WAV ---- */

typedef struct {
    uint32_t data_offset;   /* byte offset of the first sample */
    uint32_t data_bytes;
    uint32_t rate;
    uint16_t channels;
    uint16_t bits;
    uint16_t format;        /* 1 = PCM, 3 = IEEE float, 0x11 = IMA ADPCM */
} AudioWavInfo;

/* Parses a RIFF/WAVE header.  Returns false when the buffer is not a WAV, the
 * header is truncated, or the data chunk runs past the buffer.  Only the
 * header is inspected, so `size` may be the header length alone. */
bool audio_wav_parse(const void* data, size_t size, AudioWavInfo* out);

/* True when the parsed format can be handed to the DSP without conversion. */
bool audio_wav_playable(const AudioWavInfo* info);

/* ---- spatialisation ---- */

/* Distance attenuation.  Full volume inside `near`, silent past `far`, and a
 * 1/x rolloff between them normalised so the curve is continuous at `near`.
 * `far` <= `near` disables the rolloff and returns 1 inside `near`. */
float audio_attenuation(float distance, float near_dist, float far_dist);

/* Constant-power pan.  `dx`/`dy` is the source position relative to the
 * listener, `yaw` the listener heading (0 along +X, increasing towards +Y).
 * Writes the left and right gains, each in 0..1, with left^2 + right^2 == 1
 * for a source at full volume. */
void audio_pan(float dx, float dy, float yaw, float* left, float* right);

/* ---- voice allocation ---- */

typedef struct {
    int clip;           /* -1 when the voice is free */
    AudioBus bus;
    uint32_t started_ms;
    uint32_t length_ms;
    bool looping;
    bool pinned;        /* music and ambience are never stolen */
} AudioVoiceState;

/* Picks the voice to use for a new sound on `bus`, or -1 when every voice is
 * pinned.  Preference order: a free voice, then the oldest unpinned voice on
 * the same bus, then the oldest unpinned voice overall.  `now_ms` is used to
 * age the candidates. */
int audio_voice_pick(const AudioVoiceState* voices, int count, AudioBus bus,
                     uint32_t now_ms);

/* True when a non-looping voice has outlived its clip. */
bool audio_voice_finished(const AudioVoiceState* voice, uint32_t now_ms);

#endif
