/* ITEMS modal: category filtering, selection, equip/use, drop and favorite. */

#include <stdio.h>
#include <string.h>

#include "pipboy_items.h"
#include "pipboy_inventory.h"
#include "pipboy_state.h"
#include "pipboy_draw.h"
#include "pipboy_text.h"
#include "pipboy_assets.h"
#include "pipboy_theme.h"

#define ITEMS_LIST_Y 62
#define ITEMS_ROW_H 21
#define ITEMS_VISIBLE 4

static int s_category;
static int s_focus;
static int s_scroll;
static int s_filter;
static int s_sort;
static u32 s_selected_id;

static PipBoyItem s_view[PIPBOY_ITEM_VIEW_MAX];
static int s_view_count;

static PipBoyRect category_rect(int i)
{
    PipBoyRect r;
    r.x = 6 + i * 50;
    r.y = 42;
    r.w = 48;
    r.h = 18;
    return r;
}

static PipBoyRect row_rect(int visible_index)
{
    PipBoyRect r;
    r.x = 6;
    r.y = ITEMS_LIST_Y + visible_index * ITEMS_ROW_H;
    r.w = 290;
    r.h = ITEMS_ROW_H - 1;
    return r;
}

static PipBoyRect scroll_up_rect(void)
{
    PipBoyRect r = { 298, ITEMS_LIST_Y, 14, 14 };
    return r;
}

static PipBoyRect scroll_down_rect(void)
{
    PipBoyRect r = { 298, ITEMS_LIST_Y + ITEMS_VISIBLE * ITEMS_ROW_H - 14, 14, 14 };
    return r;
}

static const char* const s_category_short[PIPBOY_CAT_COUNT] =
{
    "WEAP", "ARM", "AID", "MISC", "AMMO", "FAV"
};

static void clamp_view(void)
{
    s_view_count = pipboy_inventory_build_view(pipboy_inventory_ops(), s_category,
                                               s_filter, s_sort, s_view,
                                               PIPBOY_ITEM_VIEW_MAX);
    if (s_view_count <= 0)
    {
        s_focus = 0;
        s_scroll = 0;
        s_selected_id = 0;
        return;
    }
    if (s_selected_id)
    {
        int i;
        for (i = 0; i < s_view_count; ++i)
        {
            if (s_view[i].id == s_selected_id)
            {
                s_focus = i;
                break;
            }
        }
    }
    s_focus = pipboy_focus_clamp(s_focus, s_view_count);
    pipboy_scroll_into_view(s_focus, &s_scroll, ITEMS_VISIBLE, s_view_count);
    s_selected_id = s_view[s_focus].id;
}

void pipboy_items_refresh(void)
{
    clamp_view();
}

void pipboy_items_reset(void)
{
    s_category = PIPBOY_CAT_WEAPONS;
    s_focus = 0;
    s_scroll = 0;
    s_filter = PIPBOY_FILTER_ALL;
    s_sort = PIPBOY_SORT_NAME;
    s_selected_id = 0;
    clamp_view();
}

static void notify_item(const char* verb, const PipBoyItem* item, u32 color)
{
    char buf[64];
    snprintf(buf, sizeof buf, "%s %s", verb, item ? item->name : "ITEM");
    pipboy_notify(buf, color, 90);
}

static void activate(void)
{
    const PipBoyItem* item;
    const PipBoyInventoryOps* ops = pipboy_inventory_ops();
    if (s_view_count <= 0 || !ops->equip)
        return;
    item = &s_view[s_focus];
    if (ops->equip(item->id))
    {
        if (item->category == PIPBOY_CAT_AID)
            notify_item("USED", item, pipboy_theme_current()->primary);
        else
            notify_item("EQUIPPED", item, pipboy_theme_current()->primary);
    }
    else
        pipboy_notify("INVALID ACTION", pipboy_theme_current()->warning, 90);
    clamp_view();
}

static void drop(void)
{
    const PipBoyItem* item;
    const PipBoyInventoryOps* ops = pipboy_inventory_ops();
    if (s_view_count <= 0 || !ops->drop)
        return;
    item = &s_view[s_focus];
    if (ops->drop(item->id))
        notify_item("DROPPED", item, pipboy_theme_current()->primary);
    else
        pipboy_notify("CANNOT DROP", pipboy_theme_current()->warning, 90);
    clamp_view();
}

static void favorite(void)
{
    const PipBoyItem* item;
    const PipBoyInventoryOps* ops = pipboy_inventory_ops();
    if (s_view_count <= 0 || !ops->toggle_favorite)
        return;
    item = &s_view[s_focus];
    if (ops->toggle_favorite(item->id))
        notify_item(item->favorite ? "UNFAVORITED" : "FAVORITED", item,
                    pipboy_theme_current()->primary_bright);
    clamp_view();
}

static void cycle_filter(void)
{
    s_filter = (s_filter + 1) % PIPBOY_FILTER_COUNT;
    s_focus = 0;
    s_scroll = 0;
    s_selected_id = 0;
    clamp_view();
    {
        char buf[48];
        snprintf(buf, sizeof buf, "FILTER: %s",
                 pipboy_inventory_filter_name(s_filter));
        pipboy_notify(buf, pipboy_theme_current()->primary, 90);
    }
}

static void cycle_sort(void)
{
    s_sort = (s_sort + 1) % PIPBOY_SORT_COUNT;
    clamp_view();
    {
        char buf[48];
        snprintf(buf, sizeof buf, "SORT: %s", pipboy_inventory_sort_name(s_sort));
        pipboy_notify(buf, pipboy_theme_current()->primary, 90);
    }
}

static void set_category(int category)
{
    if (category < 0 || category >= PIPBOY_CAT_COUNT)
        return;
    if (category == s_category)
        return;
    s_category = category;
    s_focus = 0;
    s_scroll = 0;
    s_selected_id = 0;
    clamp_view();
}

void pipboy_items_update(const PipBoyInput* in)
{
    int i;
    if (!in)
        return;
    if (pipboy_input_down(in, PIPBOY_ACTION_BACK))
    {
        pipboy_state_close();
        return;
    }
    if (pipboy_input_down(in, PIPBOY_ACTION_SELECT))
        activate();
    if (pipboy_input_down(in, PIPBOY_ACTION_FILTER))
        cycle_filter();
    if (pipboy_input_down(in, PIPBOY_ACTION_FAVORITE))
        favorite();
    if (pipboy_input_down(in, PIPBOY_ACTION_PREV_TAB))
        set_category((s_category + PIPBOY_CAT_COUNT - 1) % PIPBOY_CAT_COUNT);
    if (pipboy_input_down(in, PIPBOY_ACTION_NEXT_TAB))
        set_category((s_category + 1) % PIPBOY_CAT_COUNT);
    if (pipboy_input_down(in, PIPBOY_ACTION_UP))
        s_focus = pipboy_focus_move(s_focus, s_view_count, 0, -1, 1);
    if (pipboy_input_down(in, PIPBOY_ACTION_DOWN))
        s_focus = pipboy_focus_move(s_focus, s_view_count, 0, 1, 1);
    if (pipboy_input_down(in, PIPBOY_ACTION_LEFT))
        set_category((s_category + PIPBOY_CAT_COUNT - 1) % PIPBOY_CAT_COUNT);
    if (pipboy_input_down(in, PIPBOY_ACTION_RIGHT))
        set_category((s_category + 1) % PIPBOY_CAT_COUNT);
    pipboy_scroll_into_view(s_focus, &s_scroll, ITEMS_VISIBLE, s_view_count);
    if (s_view_count > 0)
        s_selected_id = s_view[s_focus].id;

    if (!in->touch_pressed)
        return;

    /* Close button. */
    if (pipboy_hit_test(in->touch_x, in->touch_y, pipboy_modal_close_rect()))
    {
        pipboy_state_close();
        return;
    }
    /* Category buttons. */
    for (i = 0; i < PIPBOY_CAT_COUNT; ++i)
    {
        if (pipboy_hit_test(in->touch_x, in->touch_y, category_rect(i)))
        {
            set_category(i);
            return;
        }
    }
    /* Scroll arrows. */
    if (pipboy_hit_test(in->touch_x, in->touch_y, scroll_up_rect()))
    {
        s_focus = pipboy_focus_move(s_focus, s_view_count, 0, -1, 1);
        pipboy_scroll_into_view(s_focus, &s_scroll, ITEMS_VISIBLE, s_view_count);
        return;
    }
    if (pipboy_hit_test(in->touch_x, in->touch_y, scroll_down_rect()))
    {
        s_focus = pipboy_focus_move(s_focus, s_view_count, 0, 1, 1);
        pipboy_scroll_into_view(s_focus, &s_scroll, ITEMS_VISIBLE, s_view_count);
        return;
    }
    /* Action buttons. */
    {
        PipBoyRect r = pipboy_modal_action_rect(0, 4);
        if (pipboy_hit_test(in->touch_x, in->touch_y, r)) { activate(); return; }
        r = pipboy_modal_action_rect(1, 4);
        if (pipboy_hit_test(in->touch_x, in->touch_y, r)) { drop(); return; }
        r = pipboy_modal_action_rect(2, 4);
        if (pipboy_hit_test(in->touch_x, in->touch_y, r)) { favorite(); return; }
        r = pipboy_modal_action_rect(3, 4);
        if (pipboy_hit_test(in->touch_x, in->touch_y, r)) { cycle_sort(); return; }
    }
    /* List rows: first tap selects, second tap activates. */
    for (i = 0; i < ITEMS_VISIBLE; ++i)
    {
        int index = s_scroll + i;
        if (index >= s_view_count)
            break;
        if (pipboy_hit_test(in->touch_x, in->touch_y, row_rect(i)))
        {
            if (index == s_focus)
                activate();
            else
            {
                s_focus = index;
                s_selected_id = s_view[index].id;
            }
            return;
        }
    }
}

static u32 condition_color(const PipBoyTheme* th, int condition)
{
    if (condition < 0) return th->disabled;
    if (condition < 30) return th->critical;
    if (condition < 60) return th->warning;
    return th->primary;
}

void pipboy_items_draw(void)
{
    const PipBoyTheme* th = pipboy_theme_current();
    const PipBoyInventoryOps* ops = pipboy_inventory_ops();
    int i;
    char buf[64];

    /* Title bar. */
    pipboy_draw_rect(0, PIPBOY_STATUS_H, PIPBOY_SCREEN_W, PIPBOY_MODAL_TITLE_H, th->panel);
    pipboy_draw_hline(0, PIPBOY_STATUS_H + PIPBOY_MODAL_TITLE_H - 1, PIPBOY_SCREEN_W, th->border);
    pipboy_text_draw("ITEMS", 6, PIPBOY_STATUS_H + 4, PIPBOY_TEXT_SCALE,
                     th->primary_bright);
    pipboy_text_draw(pipboy_inventory_category_name(s_category), 64,
                     PIPBOY_STATUS_H + 4, PIPBOY_TEXT_SCALE, th->primary);
    if (ops->placeholder)
        pipboy_text_draw("DEMO", 190, PIPBOY_STATUS_H + 4, PIPBOY_TEXT_SCALE,
                         th->warning);
    pipboy_text_draw_right(pipboy_inventory_filter_name(s_filter), 286,
                           PIPBOY_STATUS_H + 4, PIPBOY_TEXT_SCALE, th->text_dim);
    pipboy_icon_draw(PIPBOY_ICON_CLOSE, PIPBOY_SCREEN_W - 20, PIPBOY_STATUS_H + 3, 14,
                     th->primary, th->panel);

    /* Category buttons. */
    for (i = 0; i < PIPBOY_CAT_COUNT; ++i)
    {
        PipBoyRect r = category_rect(i);
        bool selected = i == s_category;
        pipboy_draw_rect((float)r.x, (float)r.y, (float)r.w, (float)r.h,
                         selected ? th->primary : th->panel);
        pipboy_draw_frame((float)r.x, (float)r.y, (float)r.w, (float)r.h,
                          selected ? th->primary_bright : th->secondary);
        pipboy_text_draw_center(s_category_short[i],
                                (float)r.x + (float)r.w * 0.5f,
                                (float)r.y + 4.0f, PIPBOY_TEXT_SCALE,
                                selected ? th->background : th->primary);
    }

    /* List. */
    pipboy_draw_rect(6, ITEMS_LIST_Y, 290, ITEMS_VISIBLE * ITEMS_ROW_H, th->panel);
    pipboy_draw_frame(6, ITEMS_LIST_Y, 290, ITEMS_VISIBLE * ITEMS_ROW_H, th->border);
    if (s_view_count <= 0)
        pipboy_text_draw("NO ITEMS", 12, ITEMS_LIST_Y + 20, PIPBOY_TEXT_SCALE,
                         th->text_dim);
    for (i = 0; i < ITEMS_VISIBLE; ++i)
    {
        int index = s_scroll + i;
        PipBoyRect r;
        const PipBoyItem* item;
        u32 color;
        if (index >= s_view_count)
            break;
        item = &s_view[index];
        r = row_rect(i);
        color = index == s_focus ? th->primary_bright : th->primary;
        if (index == s_focus)
        {
            pipboy_draw_rect((float)r.x, (float)r.y, (float)r.w, (float)r.h,
                             th->selection_bg);
            pipboy_draw_focus((float)r.x, (float)r.y, (float)r.w, (float)r.h,
                              th->primary_bright);
        }
        if (item->favorite)
            pipboy_icon_draw(PIPBOY_ICON_STAR, 8, (float)r.y + 4, 10,
                             th->primary_bright, th->panel);
        pipboy_text_draw_clip(item->name, 20, (float)r.y + 6, PIPBOY_TEXT_SCALE,
                              color, 128.0f);
        if (item->equipped)
            pipboy_text_draw("E", 154, (float)r.y + 6, PIPBOY_TEXT_SCALE,
                             th->primary_bright);
        pipboy_text_drawf(190, (float)r.y + 6, PIPBOY_TEXT_SCALE, color, "X%d",
                          item->quantity);
        pipboy_text_drawf(224, (float)r.y + 6, PIPBOY_TEXT_SCALE, th->text_dim,
                          "%.1f", (double)item->weight);
        if (item->condition >= 0)
            pipboy_draw_bar(256, (float)r.y + 7, 36, 6,
                            (float)item->condition / 100.0f,
                            condition_color(th, item->condition), th->disabled);
        pipboy_draw_hline(20, (float)r.y + (float)r.h - 1.0f, 268,
                          th->secondary);
    }

    /* Scroll arrows and bar. */
    {
        PipBoyRect r = scroll_up_rect();
        pipboy_draw_rect((float)r.x, (float)r.y, (float)r.w, (float)r.h, th->panel);
        pipboy_draw_frame((float)r.x, (float)r.y, (float)r.w, (float)r.h, th->secondary);
        pipboy_icon_draw(PIPBOY_ICON_ARROW_UP, (float)r.x + 2, (float)r.y + 2, 10,
                         th->primary, th->panel);
        r = scroll_down_rect();
        pipboy_draw_rect((float)r.x, (float)r.y, (float)r.w, (float)r.h, th->panel);
        pipboy_draw_frame((float)r.x, (float)r.y, (float)r.w, (float)r.h, th->secondary);
        pipboy_icon_draw(PIPBOY_ICON_ARROW_DOWN, (float)r.x + 2, (float)r.y + 2, 10,
                         th->primary, th->panel);
    }
    if (s_view_count > ITEMS_VISIBLE)
    {
        float track_y = (float)ITEMS_LIST_Y;
        float track_h = (float)(ITEMS_VISIBLE * ITEMS_ROW_H);
        float thumb_h = track_h * (float)ITEMS_VISIBLE / (float)s_view_count;
        float thumb_y = track_y + (track_h - thumb_h) * (float)s_scroll /
                        (float)(s_view_count - ITEMS_VISIBLE);
        pipboy_draw_rect(314, track_y, 2, track_h, th->disabled);
        pipboy_draw_rect(314, thumb_y, 2, thumb_h, th->primary);
    }

    /* Details. */
    pipboy_draw_hline(6, 150, 308, th->secondary);
    if (s_view_count > 0)
    {
        const PipBoyItem* item = &s_view[s_focus];
        pipboy_text_draw_clip(item->name, 8, 154, PIPBOY_TEXT_SCALE,
                              th->primary_bright, 300.0f);
        if (item->category == PIPBOY_CAT_WEAPONS)
            snprintf(buf, sizeof buf, "DMG %d  WG %.1f  COND %d%%  AMMO %s",
                     item->value, (double)item->weight, item->condition,
                     item->ammo_type ? item->ammo_type : "-");
        else if (item->category == PIPBOY_CAT_APPAREL)
            snprintf(buf, sizeof buf, "ARM %d  WG %.1f  COND %d%%",
                     item->value, (double)item->weight, item->condition);
        else
            snprintf(buf, sizeof buf, "WG %.1f  VAL %d  QTY %d",
                     (double)item->weight, item->value, item->quantity);
        pipboy_text_draw(buf, 8, 168, PIPBOY_TEXT_SCALE, th->primary);
        pipboy_text_draw_clip(item->description ? item->description : "",
                              8, 182, PIPBOY_TEXT_SCALE, th->text_dim, 300.0f);
    }

    /* Action buttons. */
    {
        static const char* const labels[4] = { "USE", "DROP", "FAV", "SORT" };
        for (i = 0; i < 4; ++i)
        {
            PipBoyRect r = pipboy_modal_action_rect(i, 4);
            pipboy_draw_rect((float)r.x, (float)r.y, (float)r.w, (float)r.h, th->panel);
            pipboy_draw_frame((float)r.x, (float)r.y, (float)r.w, (float)r.h,
                              th->secondary);
            pipboy_text_draw_center(labels[i], (float)r.x + (float)r.w * 0.5f,
                                    (float)r.y + 5, PIPBOY_TEXT_SCALE, th->primary);
        }
    }

    pipboy_text_draw("A USE   X FILTER   Y FAV   B BACK", 6, PIPBOY_HINT_Y + 4,
                     PIPBOY_TEXT_SCALE, th->text_dim);
}
