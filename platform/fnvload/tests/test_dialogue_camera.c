/* Host tests for the platform-neutral dialogue camera pose. */
#include <math.h>
#include <stdio.h>
#include <string.h>

#include "dialogue_camera.h"

static int s_checks;
static int s_failures;

#define CHECK(cond) do { \
    ++s_checks; \
    if (!(cond)) { \
        ++s_failures; \
        printf("FAIL %s:%d: %s\n", __FILE__, __LINE__, #cond); \
    } \
} while (0)

static void test_basic_shot(void)
{
    DialogueCamera cam;
    float player[3] = { 0.0f, 0.0f, 64.0f };
    float speaker[3] = { 200.0f, 0.0f, 0.0f };
    float eye[3], yaw = 0.0f, pitch = 0.0f;
    dialogue_camera_reset(&cam);
    CHECK(!dialogue_camera_update(&cam, 0.016f, eye, &yaw, &pitch));
    CHECK(dialogue_camera_begin(&cam, player, 0.0f, 0.0f, speaker, 72.0f));
    CHECK(cam.active);
    CHECK(!cam.fallback);
    CHECK(fabsf(cam.head[2] - 63.36f) < 0.01f);
    CHECK(dialogue_camera_head(&cam) != NULL);

    /* The first frame starts at the original view, then blends. */
    CHECK(dialogue_camera_update(&cam, 0.0f, eye, &yaw, &pitch));
    CHECK(fabsf(eye[0] - player[0]) < 0.001f);
    CHECK(fabsf(eye[1] - player[1]) < 0.001f);
    CHECK(fabsf(yaw) < 0.001f);
    CHECK(dialogue_camera_update(&cam, DIALOGUE_CAMERA_DURATION * 0.5f, eye,
                                 &yaw, &pitch));
    CHECK(eye[0] > player[0] - 10.0f && eye[0] < player[0]);
    CHECK(dialogue_camera_update(&cam, DIALOGUE_CAMERA_DURATION, eye, &yaw,
                                 &pitch));
    CHECK(fabsf(eye[0] - cam.target_eye[0]) < 0.01f);
    CHECK(fabsf(eye[1] - cam.target_eye[1]) < 0.01f);
    CHECK(fabsf(yaw - cam.target_yaw) < 0.01f);
    CHECK(fabsf(pitch - cam.target_pitch) < 0.01f);
    /* The final view actually points at the head. */
    {
        float dx = cam.head[0] - eye[0];
        float dy = cam.head[1] - eye[1];
        float dz = cam.head[2] - eye[2];
        float len = sqrtf(dx * dx + dy * dy + dz * dz);
        float fx = cosf(yaw) * cosf(pitch);
        float fy = sinf(yaw) * cosf(pitch);
        float fz = sinf(pitch);
        CHECK(len > 0.0f);
        CHECK(fabsf((dx * fx + dy * fy + dz * fz) / len - 1.0f) < 0.001f);
    }
    CHECK(fabsf(player[2] - 64.0f) < 0.001f);

    /* The target is fixed: extra updates cannot chase head animation. */
    {
        float eye2[3], yaw2 = 0.0f, pitch2 = 0.0f;
        CHECK(dialogue_camera_update(&cam, 1.0f, eye2, &yaw2, &pitch2));
        CHECK(fabsf(eye2[0] - eye[0]) < 0.001f);
        CHECK(fabsf(yaw2 - yaw) < 0.001f);
    }
    dialogue_camera_end(&cam);
    CHECK(!cam.active);
    CHECK(!dialogue_camera_update(&cam, 0.016f, eye, &yaw, &pitch));
}

static void test_creature_and_degenerate(void)
{
    DialogueCamera cam;
    float player[3] = { 0.0f, 0.0f, 50.0f };
    float speaker[3] = { 40.0f, 0.0f, 0.0f };
    float eye[3], yaw = 0.0f, pitch = 0.0f;
    /* A short creature still gets a bounds-derived head target. */
    CHECK(dialogue_camera_begin(&cam, player, 0.0f, 0.0f, speaker, 30.0f));
    CHECK(fabsf(cam.head[2] - 26.4f) < 0.01f);
    /* Missing height falls back to 72 units. */
    CHECK(dialogue_camera_begin(&cam, player, 0.0f, 0.0f, speaker, 0.0f));
    CHECK(fabsf(cam.head[2] - 63.36f) < 0.01f);
    /* A speaker exactly at the computed camera pose has no usable shot. */
    {
        float same[3] = { player[0] - 10.0f, player[1] + 18.0f,
                          player[2] - 72.0f * DIALOGUE_CAMERA_HEAD_FRACTION };
        CHECK(!dialogue_camera_begin(&cam, player, 0.0f, 0.0f, same, 72.0f));
    }
    /* Non-finite input is refused, not guessed. */
    {
        float bad[3] = { NAN, 0.0f, 0.0f };
        CHECK(!dialogue_camera_begin(&cam, bad, 0.0f, 0.0f, speaker, 72.0f));
        CHECK(!dialogue_camera_begin(&cam, player, NAN, 0.0f, speaker, 72.0f));
    }
    CHECK(!dialogue_camera_update(&cam, 1.0f, eye, &yaw, &pitch));
}

static void test_blocked_and_wrap(void)
{
    DialogueCamera cam;
    float player[3] = { 0.0f, 0.0f, 64.0f };
    float speaker[3] = { -60.0f, 0.0f, 0.0f };
    float eye[3], yaw = 3.0f, pitch = 0.0f;
    CHECK(dialogue_camera_begin(&cam, player, 3.0f, 0.0f, speaker, 72.0f));
    /* Halfway between +3.0 and -pi is a short arc, not a 5-radian spin. */
    CHECK(dialogue_camera_update(&cam, DIALOGUE_CAMERA_DURATION * 0.5f, eye,
                                 &yaw, &pitch));
    CHECK(fabsf(yaw) <= 3.14159265f + 0.001f);
    dialogue_camera_set_blocked(&cam);
    CHECK(cam.fallback);
    CHECK(!cam.active);
    CHECK(!dialogue_camera_update(&cam, 0.016f, eye, &yaw, &pitch));
    CHECK(!dialogue_camera_begin(NULL, player, 0.0f, 0.0f, speaker, 72.0f));
}

int main(void)
{
    test_basic_shot();
    test_creature_and_degenerate();
    test_blocked_and_wrap();
    printf("test_dialogue_camera: %d checks, %d failures\n", s_checks,
           s_failures);
    return s_failures ? 1 : 0;
}
