/* Top-screen damage feedback and notification queue.
 *
 * The queue is separate from the Pip-Boy list, bounded, and never allocates.
 * Expiry is frame-based and deterministic. */
#ifndef TOP_UI_FEEDBACK_H
#define TOP_UI_FEEDBACK_H

#include "top_ui_types.h"
#include "top_ui_theme.h"

#ifdef __cplusplus
extern "C" {
#endif

#define TOP_UI_DAMAGE_LIFETIME 45

typedef struct TopNotification
{
    u32 id;
    u32 start_frame;
    u32 duration_frames;
    u32 color;
    char text[TOP_UI_NOTIFY_TEXT];
} TopNotification;

void top_feedback_reset(void);
void top_feedback_push(const char* text, u32 color, u32 duration_frames,
                       u32 frame);
void top_feedback_update(u32 frame);
int top_feedback_count(void);
/* 0 = newest active notification. */
const TopNotification* top_feedback_at(int index);

void top_feedback_damage(u32 frame, int amount, float direction_angle,
                         bool critical, bool radiation);
int top_feedback_damage_count(void);
/* 0 = newest active damage event. */
const TopDamageEvent* top_feedback_damage_at(int index);
/* World damage angle -> angle relative to the camera, in [-pi, pi]. */
float top_feedback_relative_angle(float world_angle, float camera_yaw);
/* Remove expired damage events. */
void top_feedback_damage_update(u32 frame);
/* Draw notifications and screen-edge damage indicators. */
void top_feedback_draw(const TopUiTheme* theme, float camera_yaw, u32 frame);

#ifdef __cplusplus
}
#endif

#endif
