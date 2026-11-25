/* audio: OpenDSP-backed sound for the playable slice.
 *
 * Two paths:
 *   - one-shots: a WAV is decoded into linear memory once and replayed on an
 *     ndsp channel, so gunfire costs no SD read;
 *   - streams: music and voice lines go through OpenDSP's streaming decoders,
 *     which handle WAV, Ogg Vorbis, Opus and MP3 on the DSP.
 *
 * The DSP does the mixing, so the ARM11 cost is a channel setup per sound and
 * a listener update per frame.  audio_mix.c holds the parts that are testable
 * without libctru.
 */
#ifndef FNV_AUDIO_H
#define FNV_AUDIO_H

#include <stdbool.h>

#include "audio_mix.h"

/* Reverb presets.  Interior and cave use the DSP aux bus, which costs about
 * 13% of DSP time while a tail is audible and nothing once it decays. */
typedef enum {
    AUDIO_SPACE_NONE = 0,
    AUDIO_SPACE_INTERIOR,
    AUDIO_SPACE_CAVE
} AudioSpace;

typedef struct {
    unsigned caps;          /* opendspGetCapabilities bits */
    unsigned voices_used;
    unsigned voices_peak;
    unsigned clips;
    unsigned clip_bytes;
    unsigned streams;
    float dsp_load;         /* last frame, share of the frame time */
    float dsp_load_max;
    unsigned late_frames;
    unsigned underruns;
} AudioStats;

/* Starts OpenDSP and reserves the voice pool.  Safe to call twice. */
bool audio_init(void);
void audio_exit(void);
bool audio_ready(void);

/* Loads a WAV into linear memory and returns a clip id, or -1.  Loading the
 * same path twice returns the existing id. */
int audio_load(const char* path);
int audio_find(const char* path);
void audio_unload_all(void);

/* Reads `<dir>/index.txt` and loads every clip it names.  The index is one
 * line per logical name: `name<TAB>count<TAB>file1,file2,...`.  Returns the
 * number of names loaded, or -1 when the index is missing. */
int audio_bank_load(const char* dir);

/* Plays a named sound, picking a variant deterministically from the frame
 * counter so a repeated shot does not sound identical every time.  Returns
 * the voice index, or -1. */
int audio_play_named(const char* name, AudioBus bus, float volume);
int audio_play_named_3d(const char* name, AudioBus bus, const float pos[3],
                        float volume);

/* Plays a clip.  Returns the voice index, or -1 when nothing could be
 * allocated.  `volume` is 0..1 and multiplies the bus gain. */
int audio_play(int clip, AudioBus bus, float volume);
int audio_play_3d(int clip, AudioBus bus, const float pos[3], float volume);

/* Listener state, refreshed once per frame before audio_update. */
void audio_set_listener(const float pos[3], float yaw);

/* Retires finished voices and pumps the streaming decoders. */
void audio_update(float dt);

/* Streamed music.  Replaces the current track. */
bool audio_music(const char* path, bool loop, float volume);
void audio_music_stop(void);
bool audio_music_playing(void);

/* Streamed one-shot voice line, used for NPC dialogue. */
bool audio_voice(const char* path, float volume);
void audio_voice_stop(void);

void audio_set_space(AudioSpace space);
AudioSpace audio_space(void);

/* Bus gains, 0..1.  Applied to every voice on the bus at play time. */
void audio_set_bus_gain(AudioBus bus, float gain);
float audio_bus_gain(AudioBus bus);

void audio_stats(AudioStats* out);

/* Distance at which a 3D sound is at full volume and where it goes silent. */
#define AUDIO_NEAR_DIST 96.0f
#define AUDIO_FAR_DIST 2400.0f

#endif
