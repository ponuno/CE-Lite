/* Dialogue voice lookup; see dialogue_voice.h. */

#include <stdio.h>
#include <string.h>

#include "dialogue_voice.h"

#define VOI_MAGIC "VOI1"
#define VOI_VERSION 1u
#define VOI_HEADER 8u
#define VOI_ROW 8u

static u16 rd_u16(const u8* p)
{
    return (u16)((u16)p[0] | ((u16)p[1] << 8));
}

static u32 rd_u32(const u8* p)
{
    return (u32)p[0] | ((u32)p[1] << 8) | ((u32)p[2] << 16) |
           ((u32)p[3] << 24);
}

void dialogue_voice_init(DialogueVoice* voice)
{
    if (!voice)
        return;
    memset(voice, 0, sizeof *voice);
    voice->status = DIALOGUE_VOICE_DISABLED;
    voice->current_response = -1;
}

bool dialogue_voice_load(DialogueVoice* voice, const char* index_path,
                         const char* root)
{
    FILE* f;
    u8 header[VOI_HEADER];
    u8 row[VOI_ROW];
    int count, i;
    if (!voice)
        return false;
    voice->loaded = false;
    voice->count = 0;
    voice->status = DIALOGUE_VOICE_DISABLED;
    if (!index_path || !index_path[0])
        return false;
    f = fopen(index_path, "rb");
    if (!f)
        return false;
    if (fread(header, 1, sizeof header, f) != sizeof header ||
        memcmp(header, VOI_MAGIC, 4) != 0 ||
        rd_u16(header + 4) != VOI_VERSION)
    {
        fclose(f);
        return false;
    }
    count = rd_u16(header + 6);
    if (count > DIALOGUE_VOICE_MAX)
    {
        fclose(f);
        return false;
    }
    for (i = 0; i < count; ++i)
    {
        DialogueVoiceLink* link = &voice->links[voice->count];
        u16 length;
        if (fread(row, 1, sizeof row, f) != sizeof row)
            break;
        link->info_form = rd_u32(row);
        link->response = rd_u16(row + 4);
        length = rd_u16(row + 6);
        if (length >= DIALOGUE_VOICE_PATH_MAX)
        {
            fseek(f, length, SEEK_CUR);
            continue;
        }
        if (fread(link->path, 1, length, f) != length)
            break;
        link->path[length] = '\0';
        if (link->info_form && link->path[0])
            ++voice->count;
    }
    fclose(f);
    snprintf(voice->root, sizeof voice->root, "%s", root ? root : "");
    voice->loaded = voice->count > 0;
    voice->status = voice->loaded ? DIALOGUE_VOICE_IDLE
                                  : DIALOGUE_VOICE_DISABLED;
    return voice->loaded;
}

void dialogue_voice_set_hooks(DialogueVoice* voice,
                              const DialogueVoiceBackend* hooks)
{
    if (!voice)
        return;
    if (hooks)
        voice->hooks = *hooks;
    else
        memset(&voice->hooks, 0, sizeof voice->hooks);
}

static const DialogueVoiceLink* find_link(const DialogueVoice* voice,
                                          u32 info_form, int response)
{
    for (int i = 0; i < voice->count; ++i)
    {
        if (voice->links[i].info_form == info_form &&
            (int)voice->links[i].response == response)
            return &voice->links[i];
    }
    return NULL;
}

void dialogue_voice_stop(DialogueVoice* voice)
{
    if (!voice)
        return;
    if (voice->status == DIALOGUE_VOICE_PLAYING && voice->hooks.stop)
        voice->hooks.stop(voice->hooks.user);
    voice->current_info = 0;
    voice->current_response = -1;
    voice->last_path[0] = '\0';
    if (voice->loaded)
        voice->status = DIALOGUE_VOICE_IDLE;
}

bool dialogue_voice_line(DialogueVoice* voice, u32 info_form, int response)
{
    const DialogueVoiceLink* link;
    char path[DIALOGUE_VOICE_ROOT_MAX + DIALOGUE_VOICE_PATH_MAX + 2];
    size_t root_len;
    if (!voice)
        return false;
    if (!voice->loaded || !info_form || response < 0)
    {
        dialogue_voice_stop(voice);
        if (!voice->loaded)
            voice->status = DIALOGUE_VOICE_DISABLED;
        return false;
    }
    if (voice->current_info == info_form &&
        voice->current_response == response)
        return false;                 /* the same line is already playing */
    /* A new line always stops the previous stream first: a stale voice must
     * not talk over the next response, even if the new line has no file. */
    dialogue_voice_stop(voice);
    link = find_link(voice, info_form, response);
    if (!link)
    {
        voice->current_info = info_form;
        voice->current_response = response;
        voice->status = DIALOGUE_VOICE_MISSING;
        return false;
    }
    root_len = strlen(voice->root);
    if (root_len > 0)
        snprintf(path, sizeof path, "%s/%s", voice->root, link->path);
    else
        snprintf(path, sizeof path, "%s", link->path);
    snprintf(voice->last_path, sizeof voice->last_path, "%s", path);
    voice->current_info = info_form;
    voice->current_response = response;
    if (!voice->hooks.play || !voice->hooks.play(voice->hooks.user, path, 1.0f))
    {
        voice->status = DIALOGUE_VOICE_ERROR;   /* text continues silently */
        return false;
    }
    voice->status = DIALOGUE_VOICE_PLAYING;
    return true;
}

DialogueVoiceStatus dialogue_voice_status(const DialogueVoice* voice)
{
    return voice ? voice->status : DIALOGUE_VOICE_DISABLED;
}

const char* dialogue_voice_last_path(const DialogueVoice* voice)
{
    if (!voice || !voice->last_path[0])
        return NULL;
    return voice->last_path;
}

void dialogue_voice_reset_line(DialogueVoice* voice)
{
    dialogue_voice_stop(voice);
}
