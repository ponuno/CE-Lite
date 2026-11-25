/* Dialogue voice lookup and playback policy (D7).
 *
 * The voice files stay in the user's game data; `tools/gameref/voice_index.py`
 * writes a small VOI1 manifest (INFO FormID + response number -> relative OGG
 * path) and extracts the chosen files.  This module maps the current imported
 * line to that manifest and asks the platform backend to stream it.  Missing
 * files, a missing decoder or a playback failure make the line silent; the
 * text and choices are unaffected.
 *
 * It is platform-neutral: `audio.c` is the only file that talks to OpenDSP.
 */
#ifndef FNVLOAD_DIALOGUE_VOICE_H
#define FNVLOAD_DIALOGUE_VOICE_H

#include <stdbool.h>
#include "pipboy_types.h"

#ifdef __cplusplus
extern "C" {
#endif

#define DIALOGUE_VOICE_MAX 1024
#define DIALOGUE_VOICE_PATH_MAX 160
#define DIALOGUE_VOICE_ROOT_MAX 256
#define DIALOGUE_VOICE_LAST_MAX \
    (DIALOGUE_VOICE_ROOT_MAX + DIALOGUE_VOICE_PATH_MAX + 2)

typedef enum DialogueVoiceStatus
{
    DIALOGUE_VOICE_DISABLED = 0,
    DIALOGUE_VOICE_IDLE,
    DIALOGUE_VOICE_PLAYING,
    DIALOGUE_VOICE_MISSING,
    DIALOGUE_VOICE_ERROR
} DialogueVoiceStatus;

typedef struct DialogueVoiceLink
{
    u32 info_form;
    u16 response;
    char path[DIALOGUE_VOICE_PATH_MAX];
} DialogueVoiceLink;

typedef struct DialogueVoiceBackend
{
    void* user;
    /* Start streaming `path` (UTF-8, already rooted).  Returns false when the
     * decoder or the DSP is unavailable. */
    bool (*play)(void* user, const char* path, float volume);
    void (*stop)(void* user);
} DialogueVoiceBackend;

typedef struct DialogueVoice
{
    bool loaded;
    int count;
    DialogueVoiceLink links[DIALOGUE_VOICE_MAX];
    char root[DIALOGUE_VOICE_ROOT_MAX];
    DialogueVoiceBackend hooks;
    u32 current_info;
    int current_response;
    DialogueVoiceStatus status;
    char last_path[DIALOGUE_VOICE_LAST_MAX];
} DialogueVoice;

void dialogue_voice_init(DialogueVoice* voice);
/* Reads a VOI1 manifest.  The root is prefixed to every relative path. */
bool dialogue_voice_load(DialogueVoice* voice, const char* index_path,
                         const char* root);
void dialogue_voice_set_hooks(DialogueVoice* voice,
                              const DialogueVoiceBackend* hooks);
/* Play the line for an INFO/response, or stop when there is no matching file.
 * Calling it again for the same line is a no-op (it must not restart a voice
 * every frame).  Returns true only when a stream was started this call. */
bool dialogue_voice_line(DialogueVoice* voice, u32 info_form, int response);
void dialogue_voice_stop(DialogueVoice* voice);
DialogueVoiceStatus dialogue_voice_status(const DialogueVoice* voice);
const char* dialogue_voice_last_path(const DialogueVoice* voice);
/* Clear the last-played line so re-opening a conversation can play it again. */
void dialogue_voice_reset_line(DialogueVoice* voice);

#ifdef __cplusplus
}
#endif

#endif
