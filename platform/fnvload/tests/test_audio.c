/* Host tests for audio_mix.c: the WAV header parser, the attenuation curve,
 * the pan law and the voice-stealing policy.  The DSP backend is not linked
 * here, so nothing in this file needs libctru. */

#include <math.h>
#include <stdio.h>
#include <string.h>

#include "../audio_mix.h"

static int s_checks;
static int s_failures;

#define CHECK(cond) do { \
    ++s_checks; \
    if (!(cond)) { \
        ++s_failures; \
        printf("FAIL %s:%d: %s\n", __FILE__, __LINE__, #cond); \
    } \
} while (0)

#define CHECK_NEAR(a, b, eps) do { \
    double _a = (double)(a), _b = (double)(b); \
    ++s_checks; \
    if (fabs(_a - _b) > (eps)) { \
        ++s_failures; \
        printf("FAIL %s:%d: %s = %.6f, want %.6f\n", __FILE__, __LINE__, #a, _a, _b); \
    } \
} while (0)

/* ---- WAV ---- */

static size_t build_wav(unsigned char* out, size_t cap, unsigned format,
                        unsigned channels, unsigned rate, unsigned bits,
                        unsigned data_bytes)
{
    size_t pos = 0;
    unsigned block = channels * (bits / 8u);
    unsigned byte_rate = rate * block;
    memset(out, 0, cap);
    memcpy(out + pos, "RIFF", 4); pos += 4;
    out[pos++] = (unsigned char)(36 + data_bytes);
    out[pos++] = 0; out[pos++] = 0; out[pos++] = 0;
    memcpy(out + pos, "WAVE", 4); pos += 4;
    memcpy(out + pos, "fmt ", 4); pos += 4;
    out[pos++] = 16; out[pos++] = 0; out[pos++] = 0; out[pos++] = 0;
    out[pos++] = (unsigned char)(format & 0xFF);
    out[pos++] = (unsigned char)(format >> 8);
    out[pos++] = (unsigned char)(channels & 0xFF);
    out[pos++] = (unsigned char)(channels >> 8);
    out[pos++] = (unsigned char)(rate & 0xFF);
    out[pos++] = (unsigned char)((rate >> 8) & 0xFF);
    out[pos++] = (unsigned char)((rate >> 16) & 0xFF);
    out[pos++] = (unsigned char)((rate >> 24) & 0xFF);
    out[pos++] = (unsigned char)(byte_rate & 0xFF);
    out[pos++] = (unsigned char)((byte_rate >> 8) & 0xFF);
    out[pos++] = (unsigned char)((byte_rate >> 16) & 0xFF);
    out[pos++] = (unsigned char)((byte_rate >> 24) & 0xFF);
    out[pos++] = (unsigned char)(block & 0xFF);
    out[pos++] = (unsigned char)(block >> 8);
    out[pos++] = (unsigned char)(bits & 0xFF);
    out[pos++] = (unsigned char)(bits >> 8);
    memcpy(out + pos, "data", 4); pos += 4;
    out[pos++] = (unsigned char)(data_bytes & 0xFF);
    out[pos++] = (unsigned char)((data_bytes >> 8) & 0xFF);
    out[pos++] = (unsigned char)((data_bytes >> 16) & 0xFF);
    out[pos++] = (unsigned char)((data_bytes >> 24) & 0xFF);
    return pos;
}

static void test_wav_parse(void)
{
    unsigned char buf[128];
    AudioWavInfo info;
    size_t header;

    header = build_wav(buf, sizeof buf, 1, 1, 48000, 16, 64);
    CHECK(audio_wav_parse(buf, sizeof buf, &info));
    CHECK(info.format == 1);
    CHECK(info.channels == 1);
    CHECK(info.rate == 48000);
    CHECK(info.bits == 16);
    CHECK(info.data_bytes == 64);
    CHECK(info.data_offset == header);
    CHECK(audio_wav_playable(&info));

    /* Stereo 8-bit is playable too. */
    header = build_wav(buf, sizeof buf, 1, 2, 22050, 8, 32);
    CHECK(audio_wav_parse(buf, sizeof buf, &info));
    CHECK(info.channels == 2);
    CHECK(info.bits == 8);
    CHECK(audio_wav_playable(&info));

    /* IMA ADPCM is not handed to the DSP. */
    header = build_wav(buf, sizeof buf, 0x11, 1, 44100, 4, 32);
    CHECK(audio_wav_parse(buf, sizeof buf, &info));
    CHECK(!audio_wav_playable(&info));

    /* 24-bit PCM is rejected: the DSP has no 24-bit format. */
    header = build_wav(buf, sizeof buf, 1, 1, 44100, 24, 48);
    CHECK(audio_wav_parse(buf, sizeof buf, &info));
    CHECK(!audio_wav_playable(&info));

    /* Not a RIFF file. */
    memset(buf, 0, sizeof buf);
    memcpy(buf, "RIFX", 4);
    memcpy(buf + 8, "WAVE", 4);
    CHECK(!audio_wav_parse(buf, sizeof buf, &info));

    /* Truncated header. */
    CHECK(!audio_wav_parse(buf, 8, &info));

    /* A data chunk that claims more than the buffer holds is clamped, not
     * trusted: a corrupt length must not make the loader read past the end. */
    header = build_wav(buf, sizeof buf, 1, 1, 48000, 16, 64);
    CHECK(audio_wav_parse(buf, header, &info));
    CHECK(info.data_bytes == 0);

    CHECK(!audio_wav_parse(NULL, 0, &info));
}

/* ---- attenuation ---- */

static void test_attenuation(void)
{
    CHECK_NEAR(audio_attenuation(0.0f, 96.0f, 2400.0f), 1.0, 1e-6);
    CHECK_NEAR(audio_attenuation(96.0f, 96.0f, 2400.0f), 1.0, 1e-6);
    CHECK_NEAR(audio_attenuation(2400.0f, 96.0f, 2400.0f), 0.0, 1e-6);
    CHECK_NEAR(audio_attenuation(5000.0f, 96.0f, 2400.0f), 0.0, 1e-6);

    /* Monotonic between the two ends. */
    {
        float prev = 1.0f;
        float d;
        for (d = 100.0f; d < 2400.0f; d += 100.0f)
        {
            float a = audio_attenuation(d, 96.0f, 2400.0f);
            CHECK(a <= prev + 1e-6f);
            CHECK(a >= 0.0f && a <= 1.0f);
            prev = a;
        }
    }

    /* Halfway is quieter than a plain 1/x would be at the near end but still
     * audible. */
    CHECK(audio_attenuation(1200.0f, 96.0f, 2400.0f) > 0.0f);
    CHECK(audio_attenuation(1200.0f, 96.0f, 2400.0f) < 0.5f);

    /* A degenerate range silences everything past the near distance. */
    CHECK_NEAR(audio_attenuation(200.0f, 96.0f, 96.0f), 0.0, 1e-6);
    CHECK_NEAR(audio_attenuation(50.0f, 96.0f, 96.0f), 1.0, 1e-6);
}

/* ---- pan ---- */

static void test_pan(void)
{
    float l, r;

    /* A source straight ahead is centred. */
    audio_pan(100.0f, 0.0f, 0.0f, &l, &r);
    CHECK_NEAR(l, 0.70710678, 1e-4);
    CHECK_NEAR(r, 0.70710678, 1e-4);

    /* A source to the listener's right is louder on the right.  With yaw 0
     * the right vector is (0, -1), so a source at -Y is to the right. */
    audio_pan(0.0f, -100.0f, 0.0f, &l, &r);
    CHECK(r > l);
    CHECK_NEAR(l * l + r * r, 1.0, 1e-4);

    /* And a source at +Y is to the left. */
    audio_pan(0.0f, 100.0f, 0.0f, &l, &r);
    CHECK(l > r);

    /* Turning the listener by 90 degrees swaps them: facing +Y, a source at
     * +X is now on the right. */
    audio_pan(100.0f, 0.0f, 1.5707963f, &l, &r);
    CHECK(r > l);

    /* A source directly behind the listener is centred, not hard-panned. */
    audio_pan(0.0f, -100.0f, 1.5707963f, &l, &r);
    CHECK_NEAR(l, r, 1e-4);

    /* Constant power holds at every angle. */
    {
        float a;
        for (a = 0.0f; a < 6.28f; a += 0.3f)
        {
            audio_pan(cosf(a) * 50.0f, sinf(a) * 50.0f, 0.7f, &l, &r);
            CHECK_NEAR(l * l + r * r, 1.0, 1e-4);
            CHECK(l >= 0.0f && l <= 1.0f);
            CHECK(r >= 0.0f && r <= 1.0f);
        }
    }

    /* A source on top of the listener is centred, not silent. */
    audio_pan(0.0f, 0.0f, 2.0f, &l, &r);
    CHECK_NEAR(l, 0.70710678, 1e-4);
    CHECK_NEAR(r, 0.70710678, 1e-4);
}

/* ---- voices ---- */

static void test_voice_pick(void)
{
    AudioVoiceState voices[4];

    memset(voices, 0, sizeof voices);
    voices[0].clip = -1;
    voices[1].clip = -1;
    voices[2].clip = -1;
    voices[3].clip = -1;
    CHECK(audio_voice_pick(voices, 4, AUDIO_BUS_SFX, 1000) == 0);

    /* A free voice always wins over a busy one. */
    voices[0].clip = 7;
    voices[0].bus = AUDIO_BUS_SFX;
    voices[0].started_ms = 0;
    CHECK(audio_voice_pick(voices, 4, AUDIO_BUS_SFX, 1000) == 1);

    /* With no free voice, the oldest on the same bus is stolen. */
    voices[1].clip = 8;
    voices[1].bus = AUDIO_BUS_SFX;
    voices[1].started_ms = 900;
    voices[2].clip = 9;
    voices[2].bus = AUDIO_BUS_UI;
    voices[2].started_ms = 100;
    voices[3].clip = 10;
    voices[3].bus = AUDIO_BUS_SFX;
    voices[3].started_ms = 500;
    CHECK(audio_voice_pick(voices, 4, AUDIO_BUS_SFX, 1000) == 0);

    /* A pinned voice is never stolen. */
    voices[0].pinned = true;
    CHECK(audio_voice_pick(voices, 4, AUDIO_BUS_SFX, 1000) == 3);

    /* When every voice is pinned there is nothing to take. */
    voices[1].pinned = true;
    voices[2].pinned = true;
    voices[3].pinned = true;
    CHECK(audio_voice_pick(voices, 4, AUDIO_BUS_SFX, 1000) == -1);

    /* A different bus with no free voice falls back to the oldest overall,
     * which is voice 0 at age 1000. */
    voices[0].pinned = false;
    voices[1].pinned = false;
    voices[2].pinned = false;
    voices[3].pinned = false;
    CHECK(audio_voice_pick(voices, 4, AUDIO_BUS_MUSIC, 1000) == 0);

    CHECK(audio_voice_pick(NULL, 4, AUDIO_BUS_SFX, 0) == -1);
    CHECK(audio_voice_pick(voices, 0, AUDIO_BUS_SFX, 0) == -1);
}

static void test_voice_finished(void)
{
    AudioVoiceState v;

    memset(&v, 0, sizeof v);
    v.clip = 1;
    v.started_ms = 1000;
    v.length_ms = 500;
    CHECK(!audio_voice_finished(&v, 1200));
    CHECK(audio_voice_finished(&v, 1500));
    CHECK(audio_voice_finished(&v, 9000));

    /* A looping voice never finishes on its own. */
    v.looping = true;
    CHECK(!audio_voice_finished(&v, 9000));

    /* An unknown length is left to the DSP status. */
    v.looping = false;
    v.length_ms = 0;
    CHECK(!audio_voice_finished(&v, 9000));

    /* A free voice counts as finished. */
    v.clip = -1;
    CHECK(audio_voice_finished(&v, 9000));
    CHECK(audio_voice_finished(NULL, 0));
}

int main(void)
{
    test_wav_parse();
    test_attenuation();
    test_pan();
    test_voice_pick();
    test_voice_finished();
    printf("%d checks, %d failed\n", s_checks, s_failures);
    return s_failures == 0 ? 0 : 1;
}
