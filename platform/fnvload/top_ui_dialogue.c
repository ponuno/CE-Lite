/* Compact dialogue overlay state. */

#include <stdio.h>
#include <string.h>

#include "top_ui_dialogue.h"
#include "top_ui_draw.h"
#include "top_ui_text.h"
#include "game_pause.h"

static TopDialogue s_dialogue;

void top_dialogue_reset(void)
{
    memset(&s_dialogue, 0, sizeof s_dialogue);
}

static void copy_text(char* dst, size_t size, const char* src)
{
    if (!dst || size == 0)
        return;
    if (!src)
        src = "";
    snprintf(dst, size, "%s", src);
}

void top_dialogue_set(const char* speaker, const char* const* lines,
                      int line_count, const char* const* choices,
                      int choice_count)
{
    int i;
    copy_text(s_dialogue.speaker, sizeof s_dialogue.speaker, speaker);
    if (line_count < 0) line_count = 0;
    if (line_count > TOP_UI_DIALOGUE_LINES) line_count = TOP_UI_DIALOGUE_LINES;
    s_dialogue.line_count = line_count;
    for (i = 0; i < line_count; ++i)
        copy_text(s_dialogue.lines[i], sizeof s_dialogue.lines[i],
                  lines ? lines[i] : "");
    if (choice_count < 0) choice_count = 0;
    if (choice_count > TOP_UI_DIALOGUE_CHOICES)
        choice_count = TOP_UI_DIALOGUE_CHOICES;
    s_dialogue.choice_count = choice_count;
    for (i = 0; i < choice_count; ++i)
        copy_text(s_dialogue.choices[i], sizeof s_dialogue.choices[i],
                  choices ? choices[i] : "");
    if (s_dialogue.selected >= choice_count)
        s_dialogue.selected = choice_count > 0 ? choice_count - 1 : 0;
}

void top_dialogue_open(const char* speaker, const char* const* lines,
                       int line_count, const char* const* choices,
                       int choice_count, bool pause_world)
{
    if (s_dialogue.active)
        top_dialogue_close();
    memset(&s_dialogue, 0, sizeof s_dialogue);
    s_dialogue.active = true;
    s_dialogue.pause_world = pause_world;
    s_dialogue.selected = 0;
    top_dialogue_set(speaker, lines, line_count, choices, choice_count);
    if (pause_world)
        game_push_pause(PIPBOY_PAUSE_DIALOGUE);
}

void top_dialogue_close(void)
{
    if (!s_dialogue.active)
        return;
    if (s_dialogue.pause_world)
        game_pop_pause(PIPBOY_PAUSE_DIALOGUE);
    memset(&s_dialogue, 0, sizeof s_dialogue);
}

bool top_dialogue_active(void)
{
    return s_dialogue.active;
}

const TopDialogue* top_dialogue(void)
{
    return &s_dialogue;
}

int top_dialogue_selected(void)
{
    return s_dialogue.selected;
}

TopDialogueResult top_dialogue_input(u32 down)
{
    if (!s_dialogue.active)
        return TOP_DIALOGUE_NONE;
    if (down & KEY_B)
    {
        top_dialogue_close();
        return TOP_DIALOGUE_CLOSED;
    }
    if (down & KEY_DUP)
    {
        if (s_dialogue.choice_count > 0)
            s_dialogue.selected = (s_dialogue.selected + s_dialogue.choice_count - 1) %
                                  s_dialogue.choice_count;
        return TOP_DIALOGUE_NONE;
    }
    if (down & KEY_DDOWN)
    {
        if (s_dialogue.choice_count > 0)
            s_dialogue.selected = (s_dialogue.selected + 1) %
                                  s_dialogue.choice_count;
        return TOP_DIALOGUE_NONE;
    }
    if (down & KEY_A)
        return TOP_DIALOGUE_CONFIRM;
    return TOP_DIALOGUE_NONE;
}

void top_dialogue_draw(const TopDialogue* d, const TopUiTheme* th, u32 frame)
{
    float x = 12.0f, y = 104.0f, w = 376.0f, h = 130.0f;
    int i;
    if (!d || !d->active)
        return;
    if (!th)
        th = top_ui_theme_current();

    top_ui_draw_rect(x, y, w, h, top_ui_theme_panel(th));
    top_ui_draw_frame(x, y, w, h, th->secondary);
    top_ui_draw_corners(x, y, w, h, th->primary, 12.0f);

    /* Speaker portrait placeholder (converted speaker icon slot). */
    top_ui_draw_rect(x + 8.0f, y + 6.0f, 22.0f, 22.0f, th->secondary);
    top_ui_draw_frame(x + 8.0f, y + 6.0f, 22.0f, 22.0f, th->primary);
    top_ui_draw_rect(x + 16.0f, y + 11.0f, 6.0f, 6.0f, th->primary);
    top_ui_draw_rect(x + 12.0f, y + 18.0f, 14.0f, 7.0f, th->primary);

    top_ui_text_draw_clip(d->speaker, x + 38.0f, y + 10.0f, 2,
                          th->primary_bright, w - 50.0f);
    top_ui_draw_hline(x + 8.0f, y + 32.0f, w - 16.0f, th->secondary);

    for (i = 0; i < d->line_count && i < 2; ++i)
        top_ui_text_draw_clip(d->lines[i], x + 10.0f,
                              y + 38.0f + (float)i * 12.0f, 2,
                              th->primary, w - 20.0f);

    for (i = 0; i < d->choice_count; ++i)
    {
        float cy = y + 66.0f + (float)i * 12.0f;
        bool selected = i == d->selected;
        if (selected)
        {
            top_ui_draw_rect(x + 8.0f, cy - 2.0f, w - 16.0f, 12.0f,
                             th->secondary);
            top_ui_text_draw(">", x + 12.0f, cy, 1, th->primary_bright);
        }
        top_ui_text_draw_clip(d->choices[i], x + 24.0f, cy, 1,
                              selected ? th->primary_bright : th->primary,
                              w - 36.0f);
    }

    top_ui_text_draw_right("A SELECT   B BACK", x + w - 8.0f, y + h - 12.0f,
                           1, th->text_dim);
    (void)frame;
}
