/* Host tests for the dialogue voice manifest and playback policy. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "dialogue_voice.h"

static int s_checks;
static int s_failures;

#define CHECK(cond) do { \
    ++s_checks; \
    if (!(cond)) { \
        ++s_failures; \
        printf("FAIL %s:%d: %s\n", __FILE__, __LINE__, #cond); \
    } \
} while (0)

typedef struct Fake
{
    int play_calls;
    int stop_calls;
    int fail_play;
    char last[512];
} Fake;

static bool fake_play(void* user, const char* path, float volume)
{
    Fake* f = (Fake*)user;
    (void)volume;
    ++f->play_calls;
    snprintf(f->last, sizeof f->last, "%s", path ? path : "");
    return !f->fail_play;
}

static void fake_stop(void* user)
{
    Fake* f = (Fake*)user;
    ++f->stop_calls;
}

static void put_u16(u8* p, unsigned v)
{
    p[0] = (u8)(v & 0xFF);
    p[1] = (u8)((v >> 8) & 0xFF);
}

static void put_u32(u8* p, unsigned v)
{
    put_u16(p, v & 0xFFFF);
    put_u16(p + 2, v >> 16);
}

static bool write_manifest(const char* path)
{
    static const struct { unsigned info; unsigned resp; const char* p; } rows[] = {
        { 0x1000, 0, "falloutnv.esm/femaleadult01default/a_1.ogg" },
        { 0x1000, 1, "falloutnv.esm/femaleadult01default/a_2.ogg" },
        { 0x2000, 0, "falloutnv.esm/maleadult01default/b_1.ogg" },
    };
    size_t size = 8;
    u8* data;
    u8* p;
    FILE* f;
    for (int i = 0; i < 3; ++i)
        size += 8 + strlen(rows[i].p);
    data = (u8*)calloc(1, size);
    if (!data)
        return false;
    p = data;
    memcpy(p, "VOI1", 4);
    put_u16(p + 4, 1);
    put_u16(p + 6, 3);
    p += 8;
    for (int i = 0; i < 3; ++i)
    {
        size_t n = strlen(rows[i].p);
        put_u32(p, rows[i].info);
        put_u16(p + 4, rows[i].resp);
        put_u16(p + 6, (unsigned)n);
        memcpy(p + 8, rows[i].p, n);
        p += 8 + n;
    }
    f = fopen(path, "wb");
    if (!f)
    {
        free(data);
        return false;
    }
    if (fwrite(data, 1, size, f) != size)
    {
        fclose(f);
        free(data);
        return false;
    }
    fclose(f);
    free(data);
    return true;
}

static void test_manifest_and_playback(void)
{
    DialogueVoice voice;
    DialogueVoiceBackend hooks;
    Fake fake;
    memset(&fake, 0, sizeof fake);
    dialogue_voice_init(&voice);
    CHECK(dialogue_voice_load(&voice, "voice_test.idx", "/sdcard/voice"));
    CHECK(voice.loaded);
    CHECK(voice.count == 3);
    CHECK(strcmp(voice.links[0].path,
                 "falloutnv.esm/femaleadult01default/a_1.ogg") == 0);
    hooks.user = &fake;
    hooks.play = fake_play;
    hooks.stop = fake_stop;
    dialogue_voice_set_hooks(&voice, &hooks);

    CHECK(dialogue_voice_line(&voice, 0x1000, 0));
    CHECK(fake.play_calls == 1);
    CHECK(dialogue_voice_status(&voice) == DIALOGUE_VOICE_PLAYING);
    CHECK(strstr(dialogue_voice_last_path(&voice), "/sdcard/voice/") != NULL);
    CHECK(strstr(dialogue_voice_last_path(&voice), "a_1.ogg") != NULL);

    /* The same frame/line must not restart the stream. */
    CHECK(!dialogue_voice_line(&voice, 0x1000, 0));
    CHECK(fake.play_calls == 1);

    /* A new response line stops the old stream and starts the new file. */
    CHECK(dialogue_voice_line(&voice, 0x1000, 1));
    CHECK(fake.stop_calls == 1);
    CHECK(fake.play_calls == 2);
    CHECK(strstr(fake.last, "a_2.ogg") != NULL);

    /* A line with no OGG stops the previous voice and stays silent. */
    CHECK(!dialogue_voice_line(&voice, 0x3000, 0));
    CHECK(fake.stop_calls == 2);
    CHECK(fake.play_calls == 2);
    CHECK(dialogue_voice_status(&voice) == DIALOGUE_VOICE_MISSING);

    /* A decoder failure is reported but does not throw the text away. */
    fake.fail_play = 1;
    CHECK(!dialogue_voice_line(&voice, 0x2000, 0));
    CHECK(dialogue_voice_status(&voice) == DIALOGUE_VOICE_ERROR);
    fake.fail_play = 0;

    /* Re-opening the conversation can replay the same line. */
    dialogue_voice_reset_line(&voice);
    CHECK(dialogue_voice_line(&voice, 0x2000, 0));
    CHECK(fake.play_calls == 4);
    dialogue_voice_stop(&voice);
    CHECK(dialogue_voice_status(&voice) == DIALOGUE_VOICE_IDLE);
    dialogue_voice_init(&voice);
    CHECK(dialogue_voice_status(&voice) == DIALOGUE_VOICE_DISABLED);
    CHECK(!dialogue_voice_line(&voice, 0x1000, 0));
}

static void test_bad_manifest(void)
{
    DialogueVoice voice;
    dialogue_voice_init(&voice);
    CHECK(!dialogue_voice_load(&voice, "does-not-exist.idx", ""));
    CHECK(!voice.loaded);
    CHECK(!dialogue_voice_load(&voice, NULL, ""));
    {
        FILE* f = fopen("bad_voice.idx", "wb");
        CHECK(f != NULL);
        if (f)
        {
            fwrite("NOPE", 1, 4, f);
            fclose(f);
        }
    }
    CHECK(!dialogue_voice_load(&voice, "bad_voice.idx", ""));
    remove("bad_voice.idx");
}

int main(void)
{
    CHECK(write_manifest("voice_test.idx"));
    test_manifest_and_playback();
    test_bad_manifest();
    remove("voice_test.idx");
    printf("test_dialogue_voice: %d checks, %d failures\n", s_checks,
           s_failures);
    return s_failures ? 1 : 0;
}
