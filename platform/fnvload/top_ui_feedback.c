/* Top-screen damage feedback and notification queue. */

#include <math.h>
#include <stdio.h>
#include <string.h>

#include "top_ui_feedback.h"
#include "top_ui_draw.h"
#include "top_ui_text.h"

static TopNotification s_notifications[TOP_UI_NOTIFY_MAX];
static int s_notify_count;
static u32 s_next_id = 1;

static TopDamageEvent s_damage[TOP_UI_DAMAGE_MAX];
static int s_damage_count;

void top_feedback_reset(void)
{
    memset(s_notifications, 0, sizeof s_notifications);
    memset(s_damage, 0, sizeof s_damage);
    s_notify_count = 0;
    s_damage_count = 0;
    s_next_id = 1;
}

void top_feedback_push(const char* text, u32 color, u32 duration_frames,
                       u32 frame)
{
    TopNotification* n;
    int i;
    if (!text || !text[0])
        return;
    if (duration_frames == 0)
        duration_frames = 120;
    if (s_notify_count >= TOP_UI_NOTIFY_MAX)
        s_notify_count = TOP_UI_NOTIFY_MAX - 1;
    for (i = s_notify_count; i > 0; --i)
        s_notifications[i] = s_notifications[i - 1];
    ++s_notify_count;
    n = &s_notifications[0];
    n->id = s_next_id++;
    n->start_frame = frame;
    n->duration_frames = duration_frames;
    n->color = color;
    snprintf(n->text, sizeof n->text, "%s", text);
}

static bool notify_expired(const TopNotification* n, u32 frame)
{
    if (n->duration_frames == 0)
        return true;
    return (u32)(frame - n->start_frame) >= n->duration_frames;
}

void top_feedback_update(u32 frame)
{
    int i, kept = 0;
    for (i = 0; i < s_notify_count; ++i)
    {
        if (notify_expired(&s_notifications[i], frame))
            continue;
        if (kept != i)
            s_notifications[kept] = s_notifications[i];
        ++kept;
    }
    if (kept < s_notify_count)
        memset(&s_notifications[kept], 0,
               sizeof s_notifications[0] * (size_t)(s_notify_count - kept));
    s_notify_count = kept;
    top_feedback_damage_update(frame);
}

int top_feedback_count(void)
{
    return s_notify_count;
}

const TopNotification* top_feedback_at(int index)
{
    if (index < 0 || index >= s_notify_count)
        return NULL;
    return &s_notifications[index];
}

void top_feedback_damage(u32 frame, int amount, float direction_angle,
                         bool critical, bool radiation)
{
    int i;
    if (s_damage_count >= TOP_UI_DAMAGE_MAX)
        s_damage_count = TOP_UI_DAMAGE_MAX - 1;
    for (i = s_damage_count; i > 0; --i)
        s_damage[i] = s_damage[i - 1];
    ++s_damage_count;
    s_damage[0].frame = frame;
    s_damage[0].amount = amount;
    s_damage[0].direction_angle = direction_angle;
    s_damage[0].critical = critical;
    s_damage[0].radiation = radiation;
}

int top_feedback_damage_count(void)
{
    return s_damage_count;
}

const TopDamageEvent* top_feedback_damage_at(int index)
{
    if (index < 0 || index >= s_damage_count)
        return NULL;
    return &s_damage[index];
}

void top_feedback_damage_update(u32 frame)
{
    int i, kept = 0;
    for (i = 0; i < s_damage_count; ++i)
    {
        if ((u32)(frame - s_damage[i].frame) >= TOP_UI_DAMAGE_LIFETIME)
            continue;
        if (kept != i)
            s_damage[kept] = s_damage[i];
        ++kept;
    }
    if (kept < s_damage_count)
        memset(&s_damage[kept], 0,
               sizeof s_damage[0] * (size_t)(s_damage_count - kept));
    s_damage_count = kept;
}

float top_feedback_relative_angle(float world_angle, float camera_yaw)
{
    const float two_pi = 6.28318530718f;
    const float pi = 3.14159265359f;
    float rel = world_angle - camera_yaw;
    while (rel > pi)
        rel -= two_pi;
    while (rel < -pi)
        rel += two_pi;
    return rel;
}

static u32 with_alpha(u32 color, u32 alpha)
{
    return (color & 0xFFFFFF00u) | (alpha & 0xFFu);
}

static void draw_notifications(const TopUiTheme* th, u32 frame)
{
    int i, n = s_notify_count;
    if (n > 3)
        n = 3;
    for (i = 0; i < n; ++i)
    {
        const TopNotification* note = &s_notifications[i];
        char text[TOP_UI_NOTIFY_TEXT];
        float w, x, y;
        u32 age = (u32)(frame - note->start_frame);
        u32 alpha = 255;
        if (note->duration_frames > 0 && age + 20u > note->duration_frames)
        {
            u32 left = note->duration_frames > age
                     ? note->duration_frames - age : 0;
            alpha = left * 255u / 20u;
            if (alpha > 255u) alpha = 255u;
        }
        snprintf(text, sizeof text, "%s", note->text);
        w = (float)top_ui_text_width(text, 1) + 8.0f;
        if (w > 214.0f)
            w = 214.0f;
        x = 392.0f - w;
        y = 52.0f + (float)i * 14.0f;
        top_ui_text_draw_clip(text, x + 1.0f, y + 1.0f, 1, 0x000000B0,
                              w - 8.0f);
        top_ui_text_draw_clip(text, x, y, 1,
                              with_alpha(note->color, alpha), w - 8.0f);
        top_ui_draw_hline(x, y + 12.0f, w - 4.0f, with_alpha(th->secondary,
                                                              alpha));
    }
}

static void draw_damage(const TopUiTheme* th, float camera_yaw, u32 frame)
{
    int i;
    for (i = 0; i < s_damage_count; ++i)
    {
        const TopDamageEvent* ev = &s_damage[i];
        u32 age = (u32)(frame - ev->frame);
        u32 alpha;
        float rel, cx, cy, x, y;
        u32 color;
        if (age >= TOP_UI_DAMAGE_LIFETIME)
            continue;
        alpha = 255u - age * 255u / TOP_UI_DAMAGE_LIFETIME;
        if (ev->critical)
            color = th->critical;
        else if (ev->radiation)
            color = th->warning;
        else
            color = th->hostile;
        color = with_alpha(color, alpha);
        rel = top_feedback_relative_angle(ev->direction_angle, camera_yaw);
        cx = (float)TOP_UI_SCREEN_W * 0.5f;
        cy = (float)TOP_UI_SCREEN_H * 0.5f;
        /* Player right is -sin(yaw), so a positive relative angle is to the
         * left on screen. */
        x = cx - sinf(rel) * 64.0f;
        y = cy - cosf(rel) * 64.0f;
        top_ui_draw_line(cx - sinf(rel) * 48.0f, cy - cosf(rel) * 48.0f,
                         x, y, 2.0f, color);
        top_ui_draw_rect(x - 3.0f, y - 3.0f, 6.0f, 6.0f, color);
        if (ev->critical)
            top_ui_text_draw_center("!", x, y - 12.0f, 1, color);
    }
}

void top_feedback_draw(const TopUiTheme* th, float camera_yaw, u32 frame)
{
    if (!th)
        th = top_ui_theme_current();
    draw_damage(th, camera_yaw, frame);
    draw_notifications(th, frame);
}
