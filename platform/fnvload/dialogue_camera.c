/* Dialogue camera pose; see dialogue_camera.h. */

#include <math.h>
#include <string.h>

#include "dialogue_camera.h"

static bool finite3(const float v[3])
{
    return isfinite(v[0]) && isfinite(v[1]) && isfinite(v[2]);
}

static float wrap_angle(float a)
{
    while (a > 3.14159265f) a -= 6.28318531f;
    while (a < -3.14159265f) a += 6.28318531f;
    return a;
}

static float smoothstep(float t)
{
    if (t <= 0.0f) return 0.0f;
    if (t >= 1.0f) return 1.0f;
    return t * t * (3.0f - 2.0f * t);
}

static float lerp(float a, float b, float t)
{
    return a + (b - a) * t;
}

static float lerp_angle(float a, float b, float t)
{
    return wrap_angle(a + wrap_angle(b - a) * t);
}

void dialogue_camera_reset(DialogueCamera* camera)
{
    if (!camera) return;
    memset(camera, 0, sizeof *camera);
    camera->duration = DIALOGUE_CAMERA_DURATION;
}

bool dialogue_camera_begin(DialogueCamera* camera, const float player_eye[3],
                           float yaw, float pitch,
                           const float speaker_feet[3],
                           float speaker_height)
{
    float cy, sy;
    float right[3], forward[3];
    float dx, dy, dz, horiz;
    float height;
    if (!camera || !player_eye || !speaker_feet)
        return false;
    if (!finite3(player_eye) || !finite3(speaker_feet) ||
        !isfinite(yaw) || !isfinite(pitch))
        return false;
    dialogue_camera_reset(camera);
    if (!(speaker_height > 1.0f))
        speaker_height = 72.0f;          /* creature/bounds fallback */
    height = speaker_height * DIALOGUE_CAMERA_HEAD_FRACTION;
    if (height < DIALOGUE_CAMERA_MIN_HEAD) height = DIALOGUE_CAMERA_MIN_HEAD;
    if (height > DIALOGUE_CAMERA_MAX_HEAD) height = DIALOGUE_CAMERA_MAX_HEAD;

    camera->head[0] = speaker_feet[0];
    camera->head[1] = speaker_feet[1];
    camera->head[2] = speaker_feet[2] + height;
    camera->base_eye[0] = player_eye[0];
    camera->base_eye[1] = player_eye[1];
    camera->base_eye[2] = player_eye[2];
    camera->base_yaw = yaw;
    camera->base_pitch = pitch;

    /* Over-the-shoulder framing, derived from the player's view direction.
     * The offset is small so the camera stays inside the capsule's free
     * space; the renderer still ray-checks it before the transition. */
    cy = cosf(yaw);
    sy = sinf(yaw);
    forward[0] = cy;
    forward[1] = sy;
    forward[2] = 0.0f;
    right[0] = -sy;
    right[1] = cy;
    right[2] = 0.0f;
    camera->target_eye[0] = player_eye[0] + right[0] * 18.0f -
                            forward[0] * 10.0f;
    camera->target_eye[1] = player_eye[1] + right[1] * 18.0f -
                            forward[1] * 10.0f;
    camera->target_eye[2] = player_eye[2];

    dx = camera->head[0] - camera->target_eye[0];
    dy = camera->head[1] - camera->target_eye[1];
    dz = camera->head[2] - camera->target_eye[2];
    horiz = sqrtf(dx * dx + dy * dy);
    if (horiz < 1.0f && fabsf(dz) < 1.0f)
        return false;
    camera->yaw = atan2f(dy, dx);
    camera->pitch = atan2f(dz, horiz);
    if (camera->pitch > 1.2f) camera->pitch = 1.2f;
    if (camera->pitch < -1.2f) camera->pitch = -1.2f;
    camera->target_yaw = camera->yaw;
    camera->target_pitch = camera->pitch;

    camera->t = 0.0f;
    camera->active = true;
    camera->fallback = false;
    camera->eye[0] = camera->base_eye[0];
    camera->eye[1] = camera->base_eye[1];
    camera->eye[2] = camera->base_eye[2];
    return true;
}

void dialogue_camera_end(DialogueCamera* camera)
{
    if (!camera) return;
    if (camera->active)
    {
        camera->eye[0] = camera->base_eye[0];
        camera->eye[1] = camera->base_eye[1];
        camera->eye[2] = camera->base_eye[2];
        camera->yaw = camera->base_yaw;
        camera->pitch = camera->base_pitch;
    }
    camera->active = false;
    camera->fallback = false;
    camera->t = 0.0f;
}

void dialogue_camera_set_blocked(DialogueCamera* camera)
{
    if (!camera) return;
    camera->fallback = true;
    camera->active = false;
    camera->t = 0.0f;
}

bool dialogue_camera_update(DialogueCamera* camera, float dt, float eye[3],
                            float* yaw, float* pitch)
{
    float s;
    if (!camera || !eye || !yaw || !pitch)
        return false;
    if (!camera->active || camera->fallback)
        return false;
    if (dt > 0.0f)
    {
        camera->t += dt / (camera->duration > 0.0f
                               ? camera->duration
                               : DIALOGUE_CAMERA_DURATION);
        if (camera->t > 1.0f) camera->t = 1.0f;
    }
    s = smoothstep(camera->t);
    camera->eye[0] = lerp(camera->base_eye[0], camera->target_eye[0], s);
    camera->eye[1] = lerp(camera->base_eye[1], camera->target_eye[1], s);
    camera->eye[2] = lerp(camera->base_eye[2], camera->target_eye[2], s);
    camera->yaw = lerp_angle(camera->base_yaw, camera->target_yaw, s);
    camera->pitch = lerp(camera->base_pitch, camera->target_pitch, s);
    eye[0] = camera->eye[0];
    eye[1] = camera->eye[1];
    eye[2] = camera->eye[2];
    *yaw = camera->yaw;
    *pitch = camera->pitch;
    return true;
}

const float* dialogue_camera_head(const DialogueCamera* camera)
{
    return camera ? camera->head : NULL;
}
