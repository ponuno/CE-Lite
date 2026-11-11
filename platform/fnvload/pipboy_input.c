/* Pip-Boy input routing and layout hit targets. */

#include "pipboy_input.h"

void pipboy_input_begin(PipBoyInput* in, const PipBoyInputRaw* raw,
                        const u32 bindings[PIPBOY_ACTION_COUNT])
{
    int i;
    if (!in || !raw)
        return;
    for (i = 0; i < PIPBOY_ACTION_COUNT; ++i)
    {
        u32 mask = bindings ? bindings[i] : 0;
        in->down[i] = mask && (raw->keys_down & mask);
        in->held[i] = mask && (raw->keys_held & mask);
    }
    in->raw_down = raw->keys_down;
    in->raw_held = raw->keys_held;
    in->touch_x = raw->touch_x;
    in->touch_y = raw->touch_y;
    in->touch_down = raw->touch_down;
    in->touch_pressed = raw->touch_pressed;
    in->drag_dx = raw->drag_dx;
    in->drag_dy = raw->drag_dy;
}

bool pipboy_input_down(const PipBoyInput* in, PipBoyAction action)
{
    if (!in || action >= PIPBOY_ACTION_COUNT)
        return false;
    return in->down[action];
}

bool pipboy_input_held(const PipBoyInput* in, PipBoyAction action)
{
    if (!in || action >= PIPBOY_ACTION_COUNT)
        return false;
    return in->held[action];
}

bool pipboy_hit_test(int px, int py, PipBoyRect r)
{
    return px >= r.x && py >= r.y && px < r.x + r.w && py < r.y + r.h;
}

PipBoyRect pipboy_tab_rect(int tab)
{
    PipBoyRect r;
    r.x = tab * (PIPBOY_SCREEN_W / 4);
    r.y = PIPBOY_TAB_Y;
    r.w = PIPBOY_SCREEN_W / 4;
    r.h = PIPBOY_TAB_H;
    return r;
}

PipBoyRect pipboy_gear_rect(void)
{
    PipBoyRect r = { PIPBOY_SCREEN_W - 22, 2, 20, 18 };
    return r;
}

PipBoyRect pipboy_modal_close_rect(void)
{
    PipBoyRect r = { PIPBOY_SCREEN_W - 22, PIPBOY_STATUS_H + 2, 18, 14 };
    return r;
}

PipBoyRect pipboy_modal_action_rect(int index, int count)
{
    PipBoyRect r = { 0, 0, 0, 0 };
    int margin = 6, gap = 4, total, w;
    if (count <= 0)
        return r;
    total = PIPBOY_SCREEN_W - margin * 2;
    w = (total - gap * (count - 1)) / count;
    r.x = margin + index * (w + gap);
    r.y = PIPBOY_HINT_Y - 22;
    r.w = w;
    r.h = 20;
    return r;
}

int pipboy_focus_clamp(int focus, int count)
{
    if (count <= 0)
        return 0;
    if (focus < 0)
        return 0;
    if (focus >= count)
        return count - 1;
    return focus;
}

int pipboy_focus_move(int focus, int count, int dx, int dy, int cols)
{
    int row, col;
    if (count <= 0)
        return 0;
    focus = pipboy_focus_clamp(focus, count);
    if (cols <= 1)
    {
        focus += dy;
        return pipboy_focus_clamp(focus, count);
    }
    row = focus / cols;
    col = focus % cols;
    if (dx)
    {
        col += dx;
        if (col < 0)
            col = 0;
        if (col >= cols)
            col = cols - 1;
    }
    if (dy)
        row += dy;
    if (row < 0)
        row = 0;
    focus = row * cols + col;
    if (focus >= count)
    {
        /* Last row may be partial: clamp to the last item. */
        focus = count - 1;
    }
    return pipboy_focus_clamp(focus, count);
}

void pipboy_scroll_into_view(int focus, int* scroll, int visible, int count)
{
    if (!scroll || visible <= 0 || count <= 0)
        return;
    focus = pipboy_focus_clamp(focus, count);
    if (focus < *scroll)
        *scroll = focus;
    else if (focus >= *scroll + visible)
        *scroll = focus - visible + 1;
    if (*scroll < 0)
        *scroll = 0;
    if (*scroll > count - visible)
        *scroll = count - visible;
    if (*scroll < 0)
        *scroll = 0;
}
