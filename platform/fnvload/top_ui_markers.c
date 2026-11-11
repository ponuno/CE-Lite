/* Optional world-space markers on the top screen. */

#include <math.h>
#include <stdio.h>
#include <string.h>

#include "top_ui_markers.h"
#include "top_ui_assets.h"
#include "top_ui_draw.h"
#include "top_ui_text.h"

static WorldMarker s_markers[TOP_UI_MARKER_MAX];
static int s_count;

void top_markers_reset(void)
{
    memset(s_markers, 0, sizeof s_markers);
    s_count = 0;
}

bool top_markers_add(const WorldMarker* marker)
{
    if (!marker || s_count >= TOP_UI_MARKER_MAX)
        return false;
    s_markers[s_count++] = *marker;
    return true;
}

void top_markers_clear(void)
{
    s_count = 0;
}

int top_markers_count(void)
{
    return s_count;
}

const WorldMarker* top_markers_at(int index)
{
    if (index < 0 || index >= s_count)
        return NULL;
    return &s_markers[index];
}

bool top_markers_project(const WorldMarker* marker, const float eye[3],
                         float yaw, float pitch, float max_distance,
                         TopMarkerProjection* out)
{
    float cp, sp, cy, sy;
    float dx, dy, dz;
    float fwd[3], right[3], up[3];
    float depth, x_cam, y_cam;
    float tan_v, tan_h;
    float ndc_x, ndc_y;
    if (!marker || !eye || !out)
        return false;
    memset(out, 0, sizeof *out);

    dx = marker->world_position[0] - eye[0];
    dy = marker->world_position[1] - eye[1];
    dz = marker->world_position[2] - eye[2];
    out->distance = sqrtf(dx * dx + dy * dy + dz * dz);
    if (max_distance > 0.0f && out->distance > max_distance)
        return false;

    cp = cosf(pitch);
    sp = sinf(pitch);
    cy = cosf(yaw);
    sy = sinf(yaw);
    fwd[0] = cp * cy;
    fwd[1] = cp * sy;
    fwd[2] = sp;
    /* Match Mtx_LookAt: view right = forward x up = (sin(yaw), -cos(yaw)). */
    right[0] = sy;
    right[1] = -cy;
    right[2] = 0.0f;
    up[0] = -sp * cy;
    up[1] = -sp * sy;
    up[2] = cp;

    depth = dx * fwd[0] + dy * fwd[1] + dz * fwd[2];
    if (depth <= 1.0f)
        return false;
    x_cam = dx * right[0] + dy * right[1] + dz * right[2];
    y_cam = dx * up[0] + dy * up[1] + dz * up[2];

    tan_v = tanf(55.0f * 3.14159265359f / 360.0f);
    tan_h = tan_v * ((float)TOP_UI_SCREEN_W / (float)TOP_UI_SCREEN_H);
    ndc_x = x_cam / (depth * tan_h);
    ndc_y = y_cam / (depth * tan_v);
    out->x = (ndc_x * 0.5f + 0.5f) * (float)TOP_UI_SCREEN_W;
    out->y = (0.5f - ndc_y * 0.5f) * (float)TOP_UI_SCREEN_H;
    out->visible = true;
    out->on_screen = out->x >= (float)TOP_UI_SAFE_MARGIN &&
                     out->x <= (float)(TOP_UI_SCREEN_W - TOP_UI_SAFE_MARGIN) &&
                     out->y >= (float)TOP_UI_SAFE_MARGIN &&
                     out->y <= (float)(TOP_UI_SCREEN_H - TOP_UI_SAFE_MARGIN);
    return true;
}

void top_markers_clamp(float x, float y, float* out_x, float* out_y)
{
    float cx = (float)TOP_UI_SCREEN_W * 0.5f;
    float cy = (float)TOP_UI_SCREEN_H * 0.5f;
    float dx = x - cx;
    float dy = y - cy;
    float margin = (float)TOP_UI_SAFE_MARGIN + 6.0f;
    float max_x = (float)TOP_UI_SCREEN_W - margin;
    float max_y = (float)TOP_UI_SCREEN_H - margin;
    float scale = 1.0f;
    if (out_x)
        *out_x = x;
    if (out_y)
        *out_y = y;
    if (x >= margin && x <= max_x && y >= margin && y <= max_y)
        return;
    /* Scale the ray from the centre until it hits the safe rectangle. */
    if (dx > 0.0f)
        scale = fminf(scale, (max_x - cx) / dx);
    else if (dx < 0.0f)
        scale = fminf(scale, (margin - cx) / dx);
    if (dy > 0.0f)
        scale = fminf(scale, (max_y - cy) / dy);
    else if (dy < 0.0f)
        scale = fminf(scale, (margin - cy) / dy);
    if (scale < 0.0f)
        scale = 0.0f;
    if (out_x)
        *out_x = cx + dx * scale;
    if (out_y)
        *out_y = cy + dy * scale;
}

static u32 marker_color(const WorldMarker* m, const TopUiTheme* th)
{
    if (m->color)
        return m->color;
    switch (m->kind)
    {
    case TOP_MARKER_DOOR:       return th->primary;
    case TOP_MARKER_LOCATION:   return th->friendly;
    case TOP_MARKER_NPC:        return th->friendly;
    case TOP_MARKER_LOOT:       return th->warning;
    case TOP_MARKER_TRANSITION: return th->primary_bright;
    case TOP_MARKER_QUEST:
    default:                    return th->primary_bright;
    }
}

int top_markers_draw(const TopUiTheme* th, const float eye[3], float yaw,
                     float pitch)
{
    int i, skipped = 0;
    if (!th)
        th = top_ui_theme_current();
    for (i = 0; i < s_count; ++i)
    {
        const WorldMarker* m = &s_markers[i];
        TopMarkerProjection p;
        u32 color;
        float x, y, dx, dy;
        char label[64];
        if (!top_markers_project(m, eye, yaw, pitch,
                                 TOP_UI_MARKER_MAX_DISTANCE, &p))
        {
            ++skipped;
            continue;
        }
        color = marker_color(m, th);
        if (m->occlusion_test)
            color = (color & 0xFFFFFF00u) | 160u;
        x = p.x;
        y = p.y;
        if (p.on_screen)
        {
            top_ui_assets_draw_marker(m->kind, x, y, 8.0f, color);
            /* Near markers carry text; distant icons stay unlabelled so the
             * batch and the screen do not fill with duplicate door names. */
            if (m->label[0] && p.distance < 2500.0f)
                top_ui_text_draw_clip(m->label, x + 7.0f, y - 3.0f, 1,
                                      color, 90.0f);
            if (m->show_distance && p.distance < 2500.0f)
            {
                snprintf(label, sizeof label, "%dU", (int)p.distance);
                top_ui_text_draw(label, x + 7.0f, y + 4.0f, 1, th->text_dim);
            }
        }
        else
        {
            int dir;
            top_markers_clamp(x, y, &x, &y);
            dx = p.x - (float)TOP_UI_SCREEN_W * 0.5f;
            dy = p.y - (float)TOP_UI_SCREEN_H * 0.5f;
            if (fabsf(dx) > fabsf(dy))
                dir = dx > 0.0f ? 1 : 3;
            else
                dir = dy > 0.0f ? 2 : 0;
            top_ui_assets_draw_arrow(dir, x, y, 8.0f, color);
        }
    }
    return skipped;
}
