/* DATA tab: quests, objectives, the event log, discovered locations and
 * simple statistics. */

#include <stdio.h>
#include <string.h>

#include "pipboy_data.h"

static PipBoyQuest s_quests[PIPBOY_QUEST_MAX];
static int s_quest_count;
static PipBoyLogEntry s_logs[PIPBOY_LOG_MAX];
static int s_log_count;
static u32 s_next_log_id = 1;
static int s_selected;

static char s_visited_names[PIPBOY_VISITED_MAX][32];
static int s_visited_gx[PIPBOY_VISITED_MAX];
static int s_visited_gy[PIPBOY_VISITED_MAX];
static int s_visited_count;

static int s_doors;
static float s_distance;

static void add_quest(u32 id, const char* title, const char* location,
                      const char* const* objectives, const bool* done, int n)
{
    PipBoyQuest* q;
    int i;
    if (s_quest_count >= PIPBOY_QUEST_MAX)
        return;
    q = &s_quests[s_quest_count++];
    memset(q, 0, sizeof *q);
    q->id = id;
    q->title = title;
    q->location = location;
    q->active = true;
    q->objective_count = n > PIPBOY_OBJECTIVE_MAX ? PIPBOY_OBJECTIVE_MAX : n;
    for (i = 0; i < q->objective_count; ++i)
    {
        q->objectives[i].text = objectives[i];
        q->objectives[i].done = done[i];
    }
}

void pipboy_data_reset(void)
{
    static const char* const q1[] = {
        "REACH THE MARKER", "RECOVER THE PACKAGE", "RETURN TO CAMP"
    };
    static const bool q1_done[] = { true, false, false };
    static const char* const q2[] = {
        "FIND THE SUPPLY CACHE", "CLEAR THE ROAD"
    };
    static const bool q2_done[] = { false, false };
    static const char* const q3[] = {
        "TALK TO THE TRADER"
    };
    static const bool q3_done[] = { false };
    memset(s_quests, 0, sizeof s_quests);
    s_quest_count = 0;
    memset(s_logs, 0, sizeof s_logs);
    s_log_count = 0;
    s_next_log_id = 1;
    s_selected = 0;
    memset(s_visited_names, 0, sizeof s_visited_names);
    s_visited_count = 0;
    s_doors = 0;
    s_distance = 0.0f;
    add_quest(1, "SIGNAL LOST", "GOODSPRINGS", q1, q1_done, 3);
    add_quest(2, "SUPPLY RUN", "HIGHWAY 95", q2, q2_done, 2);
    add_quest(3, "FIRST STEPS", "GOODSPRINGS", q3, q3_done, 1);
}

void pipboy_data_log(const char* text, u32 frame)
{
    int i;
    if (!text || !text[0])
        return;
    if (s_log_count >= PIPBOY_LOG_MAX)
        s_log_count = PIPBOY_LOG_MAX - 1;
    for (i = s_log_count; i > 0; --i)
        s_logs[i] = s_logs[i - 1];
    ++s_log_count;
    s_logs[0].id = s_next_log_id++;
    s_logs[0].frame = frame;
    snprintf(s_logs[0].text, sizeof s_logs[0].text, "%s", text);
}

const PipBoyQuest* pipboy_data_quests(int* count)
{
    if (count)
        *count = s_quest_count;
    return s_quests;
}

const PipBoyLogEntry* pipboy_data_logs(int* count)
{
    if (count)
        *count = s_log_count;
    return s_logs;
}

int pipboy_data_selected(void)
{
    return s_selected;
}

void pipboy_data_select(int index)
{
    if (index < 0)
        index = 0;
    if (index >= s_quest_count)
        index = s_quest_count > 0 ? s_quest_count - 1 : 0;
    s_selected = index;
}

bool pipboy_data_placeholder(void)
{
    return true;
}

void pipboy_data_visit(const char* name, int gx, int gy)
{
    int i;
    if (!name || !name[0])
        return;
    for (i = 0; i < s_visited_count; ++i)
        if (s_visited_gx[i] == gx && s_visited_gy[i] == gy)
            return;
    if (s_visited_count >= PIPBOY_VISITED_MAX)
        return;
    snprintf(s_visited_names[s_visited_count], sizeof s_visited_names[0], "%s", name);
    s_visited_gx[s_visited_count] = gx;
    s_visited_gy[s_visited_count] = gy;
    ++s_visited_count;
}

int pipboy_data_visited_count(void)
{
    return s_visited_count;
}

const char* pipboy_data_visited(int index)
{
    if (index < 0 || index >= s_visited_count)
        return NULL;
    return s_visited_names[index];
}

void pipboy_data_note_door(void)
{
    ++s_doors;
}

void pipboy_data_note_distance(float units)
{
    if (units > 0.0f)
        s_distance += units;
}

int pipboy_data_doors(void)
{
    return s_doors;
}

float pipboy_data_distance(void)
{
    return s_distance;
}

#ifndef PIPBOY_HOST

#include "pipboy_draw.h"
#include "pipboy_text.h"
#include "pipboy_assets.h"
#include "pipboy_theme.h"

#define DATA_QUEST_ROW_H 20
#define DATA_QUEST_Y 44
#define DATA_QUEST_VISIBLE 4

static int s_focus;

void pipboy_data_ui_reset(void)
{
    s_focus = 0;
}

void pipboy_data_ui_update(const PipBoyInput* in)
{
    int count = 0;
    const PipBoyQuest* quests = pipboy_data_quests(&count);
    (void)quests;
    if (!in)
        return;
    if (!in->touch_pressed)
        return;
    if (in->touch_x >= 6 && in->touch_x < 156 &&
        in->touch_y >= DATA_QUEST_Y && in->touch_y < DATA_QUEST_Y + DATA_QUEST_VISIBLE * DATA_QUEST_ROW_H)
    {
        int row = (in->touch_y - DATA_QUEST_Y) / DATA_QUEST_ROW_H;
        if (row >= 0 && row < count)
        {
            s_focus = row;
            pipboy_data_select(row);
        }
    }
}

static void draw_quests(void)
{
    const PipBoyTheme* th = pipboy_theme_current();
    const PipBoyQuest* quests;
    int count = 0, i, j;
    quests = pipboy_data_quests(&count);
    pipboy_draw_rect(6, 26, 150, 168, th->panel);
    pipboy_draw_frame(6, 26, 150, 168, th->border);
    pipboy_text_draw("QUESTS", 10, 30, PIPBOY_TEXT_SCALE, th->primary_bright);
    if (pipboy_data_placeholder())
        pipboy_text_draw_right("DEMO", 152, 30, PIPBOY_TEXT_SCALE, th->warning);
    for (i = 0; i < count && i < DATA_QUEST_VISIBLE; ++i)
    {
        float y = (float)(DATA_QUEST_Y + i * DATA_QUEST_ROW_H);
        u32 color = i == s_focus ? th->primary_bright : th->primary;
        if (i == s_focus)
        {
            pipboy_draw_rect(8, y - 1, 146, (float)(DATA_QUEST_ROW_H - 2),
                             th->selection_bg);
            pipboy_draw_focus(8, y - 1, 146, (float)(DATA_QUEST_ROW_H - 2),
                              th->primary_bright);
        }
        pipboy_icon_draw(PIPBOY_ICON_QUEST, 10, y + 3, 12, color, th->panel);
        pipboy_text_draw_clip(quests[i].title, 26, y + 5, PIPBOY_TEXT_SCALE, color,
                              126.0f);
    }
    pipboy_draw_hline(10, 128, 142, th->secondary);
    if (count > 0)
    {
        const PipBoyQuest* q = &quests[s_focus < count ? s_focus : 0];
        pipboy_text_draw("OBJECTIVES", 10, 134, PIPBOY_TEXT_SCALE, th->text_dim);
        for (j = 0; j < q->objective_count; ++j)
        {
            float y = (float)(148 + j * 12);
            if (q->objectives[j].done)
                pipboy_icon_draw(PIPBOY_ICON_CHECK, 10, y - 1, 10, th->primary, th->panel);
            else
                pipboy_draw_frame(10, y, 8, 8, th->secondary);
            pipboy_text_draw_clip(q->objectives[j].text, 22, y, PIPBOY_TEXT_SCALE,
                                  q->objectives[j].done ? th->text_dim : th->primary,
                                  132.0f);
        }
    }
}

static void draw_log(const PipBoySnapshot* snap)
{
    const PipBoyTheme* th = pipboy_theme_current();
    const PipBoyLogEntry* logs;
    int count = 0, i;
    float y;
    logs = pipboy_data_logs(&count);
    pipboy_draw_rect(160, 26, 154, 168, th->panel);
    pipboy_draw_frame(160, 26, 154, 168, th->border);
    pipboy_text_draw("LOG", 164, 30, PIPBOY_TEXT_SCALE, th->primary_bright);
    for (i = 0; i < count && i < 6; ++i)
    {
        y = (float)(44 + i * 12);
        pipboy_text_draw_clip(logs[i].text, 164, y, PIPBOY_TEXT_SCALE,
                              i == 0 ? th->primary_bright : th->text_dim, 146.0f);
    }
    pipboy_draw_hline(164, 120, 146, th->secondary);
    pipboy_text_draw("LOCATION", 164, 126, PIPBOY_TEXT_SCALE, th->text_dim);
    pipboy_text_draw_clip(snap && snap->location ? snap->location : "UNKNOWN",
                          164, 138, PIPBOY_TEXT_SCALE, th->primary, 146.0f);
    pipboy_text_draw("STATS", 164, 154, PIPBOY_TEXT_SCALE, th->text_dim);
    pipboy_text_drawf(164, 166, PIPBOY_TEXT_SCALE, th->primary, "DOORS %d",
                      pipboy_data_doors());
    pipboy_text_drawf(164, 178, PIPBOY_TEXT_SCALE, th->primary, "DIST %d",
                      (int)pipboy_data_distance());
    pipboy_text_drawf(164, 190, PIPBOY_TEXT_SCALE, th->primary, "VISITED %d",
                      pipboy_data_visited_count());
}

void pipboy_data_ui_draw(const PipBoySnapshot* snap)
{
    draw_quests();
    draw_log(snap);
}

#endif /* !PIPBOY_HOST */
