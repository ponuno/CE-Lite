/* MAP tab: world-to-screen conversion, pan/zoom and marker picking. */

#include <math.h>
#include <stdio.h>

#include "pipboy_map.h"

static int s_map_selected = -1;

static float clampf(float v, float lo, float hi)
{
    if (v < lo) return lo;
    if (v > hi) return hi;
    return v;
}

static float map_cx(void)
{
    return (float)PIPBOY_MAP_X + (float)PIPBOY_MAP_PANEL_W * 0.5f;
}

static float map_cy(void)
{
    return (float)PIPBOY_MAP_Y + (float)PIPBOY_MAP_PANEL_H * 0.5f;
}

void pipboy_map_reset(PipBoyMapView* v)
{
    if (!v)
        return;
    v->center_x = 0.0f;
    v->center_y = 0.0f;
    v->scale = 0.04f;
    v->follow = true;
    s_map_selected = -1;
}

void pipboy_map_center_on(PipBoyMapView* v, float x, float y)
{
    if (!v)
        return;
    v->center_x = clampf(x, -1000000.0f, 1000000.0f);
    v->center_y = clampf(y, -1000000.0f, 1000000.0f);
}

void pipboy_map_pan(PipBoyMapView* v, float dx_pixels, float dy_pixels)
{
    if (!v || v->scale <= 0.0f)
        return;
    v->center_x = clampf(v->center_x - dx_pixels / v->scale,
                         -1000000.0f, 1000000.0f);
    v->center_y = clampf(v->center_y + dy_pixels / v->scale,
                         -1000000.0f, 1000000.0f);
    v->follow = false;
}

void pipboy_map_zoom(PipBoyMapView* v, int dir)
{
    if (!v || dir == 0)
        return;
    if (dir > 0)
        v->scale *= 1.25f;
    else
        v->scale /= 1.25f;
    v->scale = clampf(v->scale, PIPBOY_MAP_MIN_SCALE, PIPBOY_MAP_MAX_SCALE);
}

void pipboy_map_world_to_screen(const PipBoyMapView* v, float wx, float wy,
                                float* sx, float* sy)
{
    if (!v || v->scale <= 0.0f)
    {
        if (sx) *sx = 0.0f;
        if (sy) *sy = 0.0f;
        return;
    }
    if (sx) *sx = map_cx() + (wx - v->center_x) * v->scale;
    if (sy) *sy = map_cy() - (wy - v->center_y) * v->scale;
}

void pipboy_map_screen_to_world(const PipBoyMapView* v, float sx, float sy,
                                float* wx, float* wy)
{
    if (!v || v->scale <= 0.0f)
    {
        if (wx) *wx = 0.0f;
        if (wy) *wy = 0.0f;
        return;
    }
    if (wx) *wx = v->center_x + (sx - map_cx()) / v->scale;
    if (wy) *wy = v->center_y - (sy - map_cy()) / v->scale;
}

int pipboy_map_pick(const PipBoyMapView* v, const PipBoySnapshot* snap,
                    int sx, int sy)
{
    int i, best = -1;
    float best_d = 12.0f * 12.0f;
    if (!v || !snap || !snap->markers)
        return -1;
    for (i = 0; i < snap->marker_count && i < PIPBOY_MARKER_MAX; ++i)
    {
        float mx, my, dx, dy, d;
        pipboy_map_world_to_screen(v, snap->markers[i].x, snap->markers[i].y,
                                   &mx, &my);
        dx = mx - (float)sx;
        dy = my - (float)sy;
        d = dx * dx + dy * dy;
        if (d < best_d)
        {
            best_d = d;
            best = i;
        }
    }
    return best;
}

PipBoyRect pipboy_map_zoom_in_rect(void)
{
    PipBoyRect r = { PIPBOY_MAP_X + PIPBOY_MAP_PANEL_W - 22, PIPBOY_MAP_Y + 4, 18, 16 };
    return r;
}

PipBoyRect pipboy_map_zoom_out_rect(void)
{
    PipBoyRect r = { PIPBOY_MAP_X + PIPBOY_MAP_PANEL_W - 44, PIPBOY_MAP_Y + 4, 18, 16 };
    return r;
}

PipBoyRect pipboy_map_center_rect(void)
{
    PipBoyRect r = { PIPBOY_MAP_X + PIPBOY_MAP_PANEL_W - 66, PIPBOY_MAP_Y + 4, 18, 16 };
    return r;
}

void pipboy_map_frame(PipBoyMapView* v, const PipBoySnapshot* snap)
{
    if (!v || !snap)
        return;
    if (v->follow)
    {
        v->center_x = snap->pos[0];
        v->center_y = snap->pos[1];
    }
}

void pipboy_map_update(PipBoyMapView* v, const PipBoyInput* in,
                       const PipBoySnapshot* snap)
{
    if (!v || !in)
        return;
    if (in->touch_pressed)
    {
        if (pipboy_hit_test(in->touch_x, in->touch_y, pipboy_map_zoom_in_rect()))
        {
            pipboy_map_zoom(v, 1);
            return;
        }
        if (pipboy_hit_test(in->touch_x, in->touch_y, pipboy_map_zoom_out_rect()))
        {
            pipboy_map_zoom(v, -1);
            return;
        }
        if (pipboy_hit_test(in->touch_x, in->touch_y, pipboy_map_center_rect()))
        {
            v->follow = true;
            pipboy_map_frame(v, snap);
            return;
        }
        if (in->touch_x >= PIPBOY_MAP_X && in->touch_x < PIPBOY_MAP_X + PIPBOY_MAP_PANEL_W &&
            in->touch_y >= PIPBOY_MAP_Y && in->touch_y < PIPBOY_MAP_Y + PIPBOY_MAP_PANEL_H)
        {
            s_map_selected = pipboy_map_pick(v, snap, in->touch_x, in->touch_y);
            return;
        }
    }
    if (in->touch_down && (in->drag_dx || in->drag_dy))
        pipboy_map_pan(v, (float)in->drag_dx, (float)in->drag_dy);
}

int pipboy_map_selected(void)
{
    return s_map_selected;
}

#ifndef PIPBOY_HOST

#include "pipboy_draw.h"
#include "pipboy_text.h"
#include "pipboy_assets.h"
#include "pipboy_theme.h"

static int selected_marker(const PipBoyMapView* v, const PipBoySnapshot* snap)
{
    (void)v;
    (void)snap;
    return s_map_selected;
}

void pipboy_map_draw(const PipBoyMapView* v, const PipBoySnapshot* snap)
{
    const PipBoyTheme* th = pipboy_theme_current();
    float left, right, top, bottom;
    int gx0, gx1, gy0, gy1, gx, gy;
    int i;
    char buf[80];
    if (!v || !snap)
        return;

    pipboy_draw_rect((float)PIPBOY_MAP_X, (float)PIPBOY_MAP_Y,
                     (float)PIPBOY_MAP_PANEL_W, (float)PIPBOY_MAP_PANEL_H, th->panel);
    pipboy_draw_frame((float)PIPBOY_MAP_X, (float)PIPBOY_MAP_Y,
                      (float)PIPBOY_MAP_PANEL_W, (float)PIPBOY_MAP_PANEL_H, th->border);
    pipboy_draw_corners((float)PIPBOY_MAP_X, (float)PIPBOY_MAP_Y,
                        (float)PIPBOY_MAP_PANEL_W, (float)PIPBOY_MAP_PANEL_H,
                        th->primary, 10.0f);

    /* Visible world bounds. */
    left = v->center_x - (map_cx() - (float)PIPBOY_MAP_X) / v->scale;
    right = v->center_x + ((float)(PIPBOY_MAP_X + PIPBOY_MAP_PANEL_W) - map_cx()) / v->scale;
    top = v->center_y + (map_cy() - (float)PIPBOY_MAP_Y) / v->scale;
    bottom = v->center_y - ((float)(PIPBOY_MAP_Y + PIPBOY_MAP_PANEL_H) - map_cy()) / v->scale;

    gx0 = (int)floorf(left / PIPBOY_MAP_CELL);
    gx1 = (int)floorf(right / PIPBOY_MAP_CELL);
    gy0 = (int)floorf(bottom / PIPBOY_MAP_CELL);
    gy1 = (int)floorf(top / PIPBOY_MAP_CELL);
    if (gx1 - gx0 > 64) gx1 = gx0 + 64;
    if (gy1 - gy0 > 64) gy1 = gy0 + 64;

    /* Sub-grid (1024 units) first, then cell boundaries. */
    for (gx = gx0 * 4; gx <= gx1 * 4; ++gx)
    {
        float sx;
        pipboy_map_world_to_screen(v, (float)gx * 1024.0f, 0.0f, &sx, NULL);
        if (sx > (float)PIPBOY_MAP_X && sx < (float)(PIPBOY_MAP_X + PIPBOY_MAP_PANEL_W))
            pipboy_draw_rect(sx, (float)PIPBOY_MAP_Y, 1.0f, (float)PIPBOY_MAP_PANEL_H,
                             th->disabled);
    }
    for (gy = gy0 * 4; gy <= gy1 * 4; ++gy)
    {
        float sy;
        pipboy_map_world_to_screen(v, 0.0f, (float)gy * 1024.0f, NULL, &sy);
        if (sy > (float)PIPBOY_MAP_Y && sy < (float)(PIPBOY_MAP_Y + PIPBOY_MAP_PANEL_H))
            pipboy_draw_rect((float)PIPBOY_MAP_X, sy, (float)PIPBOY_MAP_PANEL_W, 1.0f,
                             th->disabled);
    }
    for (gx = gx0; gx <= gx1; ++gx)
    {
        float sx;
        pipboy_map_world_to_screen(v, (float)gx * PIPBOY_MAP_CELL, 0.0f, &sx, NULL);
        if (sx > (float)PIPBOY_MAP_X && sx < (float)(PIPBOY_MAP_X + PIPBOY_MAP_PANEL_W))
            pipboy_draw_rect(sx, (float)PIPBOY_MAP_Y, 1.0f, (float)PIPBOY_MAP_PANEL_H,
                             th->secondary);
    }
    for (gy = gy0; gy <= gy1; ++gy)
    {
        float sy;
        pipboy_map_world_to_screen(v, 0.0f, (float)gy * PIPBOY_MAP_CELL, NULL, &sy);
        if (sy > (float)PIPBOY_MAP_Y && sy < (float)(PIPBOY_MAP_Y + PIPBOY_MAP_PANEL_H))
            pipboy_draw_rect((float)PIPBOY_MAP_X, sy, (float)PIPBOY_MAP_PANEL_W, 1.0f,
                             th->secondary);
    }

    /* Current cell highlight. */
    {
        float sx0, sy0, sx1, sy1;
        pipboy_map_world_to_screen(v, (float)snap->cell_gx * PIPBOY_MAP_CELL,
                                   (float)snap->cell_gy * PIPBOY_MAP_CELL,
                                   &sx0, &sy0);
        pipboy_map_world_to_screen(v, (float)(snap->cell_gx + 1) * PIPBOY_MAP_CELL,
                                   (float)(snap->cell_gy + 1) * PIPBOY_MAP_CELL,
                                   &sx1, &sy1);
        pipboy_draw_frame(sx0, sy1, sx1 - sx0, sy0 - sy1, th->primary);
    }

    /* Markers. */
    for (i = 0; i < snap->marker_count && i < PIPBOY_MARKER_MAX; ++i)
    {
        float mx, my;
        pipboy_map_world_to_screen(v, snap->markers[i].x, snap->markers[i].y,
                                   &mx, &my);
        if (mx < (float)PIPBOY_MAP_X || mx >= (float)(PIPBOY_MAP_X + PIPBOY_MAP_PANEL_W) ||
            my < (float)PIPBOY_MAP_Y || my >= (float)(PIPBOY_MAP_Y + PIPBOY_MAP_PANEL_H))
            continue;
        if (snap->markers[i].type == 1)
        {
            pipboy_draw_rect(mx - 3.0f, my - 3.0f, 6.0f, 6.0f, th->warning);
            pipboy_draw_rect(mx - 1.0f, my - 1.0f, 2.0f, 2.0f, th->panel);
        }
        else if (snap->markers[i].type == 2)
        {
            pipboy_draw_rect(mx - 3.0f, my - 1.0f, 6.0f, 2.0f, th->primary_bright);
            pipboy_draw_rect(mx - 1.0f, my - 3.0f, 2.0f, 6.0f, th->primary_bright);
        }
    }

    /* Player marker: dot plus a short heading line. */
    {
        float px, py, hx, hy;
        pipboy_map_world_to_screen(v, snap->pos[0], snap->pos[1], &px, &py);
        hx = px + cosf(snap->yaw) * 9.0f;
        hy = py - sinf(snap->yaw) * 9.0f;
        pipboy_draw_rect(px - 2.0f, py - 2.0f, 5.0f, 5.0f, th->primary_bright);
        for (i = 0; i < 6; ++i)
        {
            float t = (float)i / 6.0f;
            pipboy_draw_rect(px + (hx - px) * t, py + (hy - py) * t, 2.0f, 2.0f,
                             th->primary_bright);
        }
    }

    /* Compass and zoom buttons. */
    pipboy_text_draw("N", (float)PIPBOY_MAP_X + 5.0f,
                     (float)PIPBOY_MAP_Y + 4.0f, PIPBOY_TEXT_SCALE, th->primary);
    {
        PipBoyRect r = pipboy_map_zoom_in_rect();
        pipboy_draw_rect((float)r.x, (float)r.y, (float)r.w, (float)r.h, th->panel);
        pipboy_draw_frame((float)r.x, (float)r.y, (float)r.w, (float)r.h, th->secondary);
        pipboy_text_draw_center("+", (float)r.x + (float)r.w * 0.5f,
                                (float)r.y + 4.0f, PIPBOY_TEXT_SCALE, th->primary);
        r = pipboy_map_zoom_out_rect();
        pipboy_draw_rect((float)r.x, (float)r.y, (float)r.w, (float)r.h, th->panel);
        pipboy_draw_frame((float)r.x, (float)r.y, (float)r.w, (float)r.h, th->secondary);
        pipboy_text_draw_center("-", (float)r.x + (float)r.w * 0.5f,
                                (float)r.y + 4.0f, PIPBOY_TEXT_SCALE, th->primary);
        r = pipboy_map_center_rect();
        pipboy_draw_rect((float)r.x, (float)r.y, (float)r.w, (float)r.h, th->panel);
        pipboy_draw_frame((float)r.x, (float)r.y, (float)r.w, (float)r.h, th->secondary);
        pipboy_text_draw_center("C", (float)r.x + (float)r.w * 0.5f,
                                (float)r.y + 4.0f, PIPBOY_TEXT_SCALE, th->primary);
    }

    /* Info line. */
    snprintf(buf, sizeof buf, "CELL %d,%d   X %.0f Y %.0f   ZOOM %.2f",
             snap->cell_gx, snap->cell_gy, (double)snap->pos[0],
             (double)snap->pos[1], (double)v->scale);
    pipboy_text_draw(buf, (float)PIPBOY_MAP_X, (float)(PIPBOY_MAP_Y + PIPBOY_MAP_PANEL_H + 4),
                     PIPBOY_TEXT_SCALE, th->text_dim);
    {
        int sel = selected_marker(v, snap);
        if (sel >= 0 && sel < snap->marker_count && snap->markers[sel].label)
            pipboy_text_draw_right(snap->markers[sel].label,
                                   (float)(PIPBOY_MAP_X + PIPBOY_MAP_PANEL_W),
                                   (float)(PIPBOY_MAP_Y + PIPBOY_MAP_PANEL_H + 4),
                                   PIPBOY_TEXT_SCALE, th->warning);
    }
}

#endif /* !PIPBOY_HOST */
