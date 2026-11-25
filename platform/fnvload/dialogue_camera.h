/* Dialogue camera pose, kept separate from the renderer.
 *
 * It needs no libctru and no world pointers: the caller hands in the player's
 * current eye/yaw/pitch and the speaker's feet/height, then applies the pose
 * to the render camera.  The player's physical position is never modified.
 *
 * The transition is one-shot: the target is computed at begin() and the pose
 * blends to it over `duration`.  Head animation or a speaker turning does not
 * move the camera after the transition.  The caller owns obstacle checks; if
 * the shot is blocked (or the speaker disappeared), set_blocked() returns the
 * normal camera and the conversation continues. */
#ifndef FNVLOAD_DIALOGUE_CAMERA_H
#define FNVLOAD_DIALOGUE_CAMERA_H

#include <stdbool.h>

#ifdef __cplusplus
extern "C" {
#endif

#define DIALOGUE_CAMERA_DURATION 0.35f
#define DIALOGUE_CAMERA_HEAD_FRACTION 0.88f
#define DIALOGUE_CAMERA_MIN_HEAD 24.0f
#define DIALOGUE_CAMERA_MAX_HEAD 160.0f

typedef struct DialogueCamera
{
    bool active;
    bool fallback;
    float t;
    float duration;
    float base_eye[3];
    float base_yaw;
    float base_pitch;
    float target_eye[3];
    float target_yaw;
    float target_pitch;
    float head[3];
    float eye[3];
    float yaw;
    float pitch;
} DialogueCamera;

void dialogue_camera_reset(DialogueCamera* camera);
/* Returns false for a missing/invalid speaker; the caller then keeps the
 * normal camera and does not open a blocked conversation. */
bool dialogue_camera_begin(DialogueCamera* camera, const float player_eye[3],
                           float yaw, float pitch,
                           const float speaker_feet[3],
                           float speaker_height);
void dialogue_camera_end(DialogueCamera* camera);
/* Permanent fallback for this conversation (blocked ray, load, teleport). */
void dialogue_camera_set_blocked(DialogueCamera* camera);
/* Advance the transition and publish the pose.  Returns false when the caller
 * must use its normal camera. */
bool dialogue_camera_update(DialogueCamera* camera, float dt, float eye[3],
                            float* yaw, float* pitch);
const float* dialogue_camera_head(const DialogueCamera* camera);

#ifdef __cplusplus
}
#endif

#endif
