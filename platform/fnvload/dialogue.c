/* NPC conversation tree and its lower-screen renderer. */

#include <stdio.h>
#include <string.h>

#include "dialogue.h"
#include "gameplay.h"
#include "pipboy_draw.h"
#include "pipboy_input.h"
#include "pipboy_text.h"
#include "pipboy_theme.h"

static Dialogue s_dialogue;
static DialogueVoiceHooks s_voice_hooks;

/* --- layout -------------------------------------------------------------- */

#define DLG_W ((float)PIPBOY_SCREEN_W)
#define DLG_H ((float)PIPBOY_SCREEN_H)
#define DLG_MARGIN 8.0f
#define DLG_HEADER_H 22.0f
#define DLG_FOOTER_H 16.0f
#define DLG_CONTENT_TOP (DLG_HEADER_H + 6.0f)
#define DLG_CONTENT_BOTTOM (DLG_H - DLG_FOOTER_H - 4.0f)
#define DLG_CHOICE_AREA_H 100.0f
#define DLG_CHOICE_PAD 3.0f
#define DLG_MAX_WRAP_LINES 64

typedef struct DialogueLayout
{
    int has_choices;
    float body_bottom;
    float choice_top;
    float choice_bottom;
    int line_height;
    int line_capacity;
    int text_lines;
    int pages;
    int first;
    int last;
    int scroll;
} DialogueLayout;

static int dialogue_line_height(void)
{
    int h = pipboy_text_line_height(1);
    return h > 0 ? h : 12;
}

static float dialogue_body_width(void)
{
    return DLG_W - 2.0f * DLG_MARGIN;
}

static float dialogue_choice_width(void)
{
    return DLG_W - 2.0f * DLG_MARGIN - 12.0f;
}

static int choice_line_count(const DialogueNode* node, int index)
{
    const char* text = dialogue_choice_text(node, index);
    int lines = pipboy_text_wrap(text, dialogue_choice_width(), 1, NULL, 0);
    return lines > 0 ? lines : 1;
}

static int choice_row_height(const DialogueNode* node, int index)
{
    return choice_line_count(node, index) * dialogue_line_height() +
           (int)DLG_CHOICE_PAD;
}

static void dialogue_layout(const DialogueNode* node, DialogueLayout* out)
{
    int count = node ? node->choice_count : 0;
    int total;
    memset(out, 0, sizeof *out);
    out->line_height = dialogue_line_height();
    out->has_choices = count > 0;
    out->body_bottom = out->has_choices
                           ? DLG_CONTENT_BOTTOM - DLG_CHOICE_AREA_H
                           : DLG_CONTENT_BOTTOM;
    out->choice_top = out->body_bottom + 4.0f;
    out->choice_bottom = DLG_CONTENT_BOTTOM;
    out->line_capacity =
        (int)((out->body_bottom - DLG_CONTENT_TOP) / out->line_height);
    if (out->line_capacity < 1)
        out->line_capacity = 1;

    total = pipboy_text_wrap(node ? dialogue_text(node) : "",
                             dialogue_body_width(), 1, NULL, 0);
    out->text_lines = total;
    out->pages = total > 0
                     ? (total + out->line_capacity - 1) / out->line_capacity
                     : 1;
    if (out->pages < 1)
        out->pages = 1;

    out->first = 0;
    out->last = -1;
    out->scroll = s_dialogue.choice_scroll;
    if (count > 0)
    {
        float y = out->choice_top;
        int i;
        if (out->scroll < 0)
            out->scroll = 0;
        if (out->scroll > count - 1)
            out->scroll = count - 1;
        out->first = out->scroll;
        for (i = out->scroll; i < count; ++i)
        {
            int h = choice_row_height(node, i);
            if (i > out->scroll && y + (float)h > out->choice_bottom)
                break;
            out->last = i;
            y += (float)h;
        }
        if (out->last < out->scroll)
            out->last = out->scroll;
    }
}

static void dialogue_publish_layout(const DialogueLayout* layout)
{
    s_dialogue.text_page_count = layout->pages;
    s_dialogue.visible_first = layout->first;
    s_dialogue.visible_last = layout->last;
    s_dialogue.visible_count =
        layout->last >= layout->first ? layout->last - layout->first + 1 : 0;
}

void dialogue_layout_update(void)
{
    DialogueLayout layout;
    const DialogueNode* node;
    if (!s_dialogue.active || s_dialogue.current < 0 ||
        s_dialogue.current >= s_dialogue.node_count)
    {
        s_dialogue.text_page_count = 1;
        s_dialogue.text_page = 0;
        s_dialogue.visible_first = 0;
        s_dialogue.visible_last = -1;
        s_dialogue.visible_count = 0;
        return;
    }
    node = &s_dialogue.nodes[s_dialogue.current];
    dialogue_layout(node, &layout);
    if (s_dialogue.text_page >= layout.pages)
        s_dialogue.text_page = layout.pages - 1;
    if (s_dialogue.text_page < 0)
        s_dialogue.text_page = 0;
    if (s_dialogue.selected >= node->choice_count)
        s_dialogue.selected = node->choice_count > 0 ? node->choice_count - 1 : 0;
    if (s_dialogue.selected < 0)
        s_dialogue.selected = 0;
    if (node->choice_count > 0)
    {
        int guard = 0;
        /* Move the scroll window until the selected reply is visible, then
         * keep the selected row inside the window after a shrink. */
        while (guard++ < DIALOGUE_MAX_CHOICES)
        {
            dialogue_layout(node, &layout);
            if (s_dialogue.selected < layout.first)
            {
                s_dialogue.choice_scroll = s_dialogue.selected;
                continue;
            }
            if (s_dialogue.selected > layout.last &&
                layout.last < node->choice_count - 1)
            {
                s_dialogue.choice_scroll = layout.first + 1;
                continue;
            }
            break;
        }
        dialogue_layout(node, &layout);
    }
    dialogue_publish_layout(&layout);
}

static void dialogue_clamp_page(void)
{
    dialogue_layout_update();
}

int dialogue_text_page_count(void)
{
    dialogue_layout_update();
    return s_dialogue.text_page_count;
}

int dialogue_text_page(void)
{
    return s_dialogue.text_page;
}

int dialogue_visible_first(void)
{
    dialogue_layout_update();
    return s_dialogue.visible_first;
}

int dialogue_visible_count(void)
{
    dialogue_layout_update();
    return s_dialogue.visible_count;
}

/* --- text helpers -------------------------------------------------------- */

const char* dialogue_text(const DialogueNode* node)
{
    if (!node)
        return "";
    return node->external_text ? node->external_text : node->text;
}

const char* dialogue_choice_text(const DialogueNode* node, int index)
{
    if (!node || index < 0 || index >= node->choice_count)
        return "";
    return node->choices[index] ? node->choices[index] : "";
}

void dialogue_note_error(const char* message)
{
    s_dialogue.degraded = true;
    if (!message || !message[0])
        message = "SCRIPT ERROR";
    snprintf(s_dialogue.status, sizeof s_dialogue.status, "%s", message);
}

/* --- tree construction --------------------------------------------------- */

void dialogue_reset(void)
{
    memset(&s_dialogue, 0, sizeof s_dialogue);
}

void dialogue_set_voice_hooks(const DialogueVoiceHooks* hooks)
{
    if (hooks)
        s_voice_hooks = *hooks;
    else
        memset(&s_voice_hooks, 0, sizeof s_voice_hooks);
}

static void copy_text(char* dst, size_t size, const char* src)
{
    if (!dst || size == 0)
        return;
    if (!src)
        src = "";
    snprintf(dst, size, "%s", src);
}

static DialogueNode* add_node(const char* text)
{
    DialogueNode* node;
    if (s_dialogue.node_count >= DIALOGUE_MAX_NODES)
        return NULL;
    node = &s_dialogue.nodes[s_dialogue.node_count++];
    memset(node, 0, sizeof *node);
    copy_text(node->text, sizeof node->text, text);
    return node;
}

static void add_choice(DialogueNode* node, const char* text, int next,
                       DialogueAction action)
{
    int i;
    if (!node || node->choice_count >= DIALOGUE_MAX_CHOICES)
        return;
    i = node->choice_count++;
    node->choices[i] = text ? text : "";
    node->next[i] = next;
    node->action[i] = action;
}

/* Rebuilds the single node the renderer shows from the imported conversation.
 * The node text is the NPC's current line; the choices are the player's topic
 * links in the pack's order, with the full count (not just the visible window).
 * When a line is playing there are no choices, so A advances it. */
static void sync_live_node(void)
{
    DialogueNode* node = &s_dialogue.nodes[0];
    const char* line = gameplay_dialogue_line();
    int choices;
    memset(s_dialogue.nodes, 0, sizeof s_dialogue.nodes);
    s_dialogue.node_count = 1;
    s_dialogue.current = 0;
    s_dialogue.selected = 0;
    s_dialogue.choice_scroll = 0;
    s_dialogue.text_page = 0;
    node->external_text = line;
    choices = gameplay_dialogue_choice_count();
    if (choices > DIALOGUE_MAX_CHOICES)
    {
        choices = DIALOGUE_MAX_CHOICES;
        dialogue_note_error("REPLY LIST EXCEEDS RUNTIME LIMIT");
    }
    for (int i = 0; i < choices; ++i)
        add_choice(node, gameplay_dialogue_choice(i), -1, DIALOGUE_ACTION_NONE);
    if (gameplay_dialogue_error())
        dialogue_note_error(gameplay_dialogue_error());
    /* Voice follows the visible line, not the topic: a reply with several
     * responses starts a new OGG for each one, and the choices are silent. */
    if (s_voice_hooks.play && s_voice_hooks.stop)
    {
        if (line && line[0] && choices == 0)
            s_voice_hooks.play(s_voice_hooks.user,
                               gameplay_dialogue_info_form(),
                               gameplay_dialogue_response_index());
        else
            s_voice_hooks.stop(s_voice_hooks.user);
    }
    dialogue_clamp_page();
}

/* A settler's small talk.  ``root`` is the greeting node; the replies lead to
 * one lore node and back, so the player can ask twice without the tree
 * running out. */
static void build_settler(const DialogueActor* actor, DialogueNode* root)
{
    DialogueNode* lore;
    DialogueNode* work;
    int lore_index = s_dialogue.node_count;
    lore = add_node("Not much worth telling. Sand, radscorpions and the "
                    "occasional caravan. The road south is the only way out.");
    work = add_node("I fix what I can and trade what I cannot. Nobody here "
                    "has the caps to do more than that.");
    if (!lore || !work)
        return;
    add_choice(root, "What do you know about this place?", lore_index,
               DIALOGUE_ACTION_NONE);
    add_choice(root, "What do you do around here?", lore_index + 1,
               DIALOGUE_ACTION_NONE);
    if (actor->trader)
        add_choice(root, "Let me see your stock.", -1, DIALOGUE_ACTION_TRADE);
    if (actor->health < actor->max_health)
        add_choice(root, "You look hurt. Let me patch you up.", -1,
                   DIALOGUE_ACTION_HEAL);
    else
        add_choice(root, "Goodbye.", -1, DIALOGUE_ACTION_END);

    add_choice(lore, "Anything else?", lore_index, DIALOGUE_ACTION_NONE);
    add_choice(lore, "Goodbye.", -1, DIALOGUE_ACTION_END);
    add_choice(work, "Goodbye.", -1, DIALOGUE_ACTION_END);
}

static void build_guard(const DialogueActor* actor, DialogueNode* root)
{
    DialogueNode* trouble;
    int trouble_index = s_dialogue.node_count;
    trouble = add_node("Raiders out of the hills, and travellers who think "
                       "the law stops at the town sign. Keep your weapon "
                       "holstered and we will get along.");
    if (!trouble)
        return;
    add_choice(root, "What is the trouble?", trouble_index,
               DIALOGUE_ACTION_NONE);
    if (actor->trader)
        add_choice(root, "Let me see your stock.", -1, DIALOGUE_ACTION_TRADE);
    add_choice(root, "Understood.", -1, DIALOGUE_ACTION_END);
    add_choice(trouble, "Understood.", -1, DIALOGUE_ACTION_END);
}

static void build_hostile(const DialogueActor* actor, DialogueNode* root)
{
    (void)actor;
    add_choice(root, "Back off.", -1, DIALOGUE_ACTION_END);
    add_choice(root, "Draw.", -1, DIALOGUE_ACTION_ATTACK);
}

bool dialogue_open(const DialogueActor* actor)
{
    DialogueNode* root;
    const char* greeting;
    char imported[DIALOGUE_TEXT_MAX];

    imported[0] = 0;
    dialogue_reset();
    if (s_voice_hooks.stop)
        s_voice_hooks.stop(s_voice_hooks.user);
    if (!actor || actor->dead || !actor->name || !actor->name[0])
        return false;

    copy_text(s_dialogue.speaker, sizeof s_dialogue.speaker, actor->name);

    /* With a gameplay pack loaded, use the shipped conversation when it has
     * real branches.  Many Goodsprings actors have a single imported line and
     * no choices; returning immediately made them impossible to talk to.  A
     * one-line pack entry is used as the greeting, then the hand-written topic
     * tree supplies the choices. */
    if (gameplay_loaded() && actor->form_id)
    {
        if (gameplay_dialogue_begin(actor->form_id, actor->base_form_id,
                                    0x00000014u))
        {
            int choices = gameplay_dialogue_choice_count();
            if (choices > 0)
            {
                s_dialogue.live = true;
                sync_live_node();
                s_dialogue.active = true;
                s_dialogue.pending = DIALOGUE_ACTION_NONE;
                return true;
            }
            {
                const char* line = gameplay_dialogue_line();
                if (line && line[0])
                    snprintf(imported, sizeof imported, "%s", line);
            }
            gameplay_dialogue_end();
        }
    }


    if (imported[0])
        greeting = imported;
    else if (actor->hostile)
        greeting = "Get away from me. Last warning.";
    else if (actor->guard)
        greeting = "Move along, citizen. Nothing to see.";
    else if (actor->trader)
        greeting = "Caps up front, friend. What are you after?";
    else if (actor->friendly)
        greeting = "Hey there, wanderer. You picked a fine day to walk in.";
    else
        greeting = "Need something?";

    root = add_node(greeting);
    if (!root)
        return false;

    if (actor->hostile)
        build_hostile(actor, root);
    else if (actor->guard)
        build_guard(actor, root);
    else
        build_settler(actor, root);

    s_dialogue.active = true;
    s_dialogue.current = 0;
    s_dialogue.selected = 0;
    s_dialogue.pending = DIALOGUE_ACTION_NONE;
    dialogue_clamp_page();
    return true;
}

void dialogue_close(void)
{
    if (s_voice_hooks.stop)
        s_voice_hooks.stop(s_voice_hooks.user);
    if (s_dialogue.live && s_dialogue.active)
        gameplay_dialogue_end();
    memset(&s_dialogue, 0, sizeof s_dialogue);
}

bool dialogue_active(void)
{
    return s_dialogue.active;
}

const Dialogue* dialogue_current(void)
{
    return &s_dialogue;
}

void dialogue_goto(int node)
{
    if (node < 0 || node >= s_dialogue.node_count)
        return;
    s_dialogue.current = node;
    s_dialogue.selected = 0;
    s_dialogue.choice_scroll = 0;
    s_dialogue.text_page = 0;
    dialogue_clamp_page();
}

void dialogue_append(const char* text)
{
    DialogueNode* node;
    size_t used;
    int written;
    if (!s_dialogue.active || !text || !text[0])
        return;
    if (s_dialogue.current < 0 || s_dialogue.current >= s_dialogue.node_count)
        return;
    node = &s_dialogue.nodes[s_dialogue.current];
    if (node->external_text)
    {
        /* Imported text lives in the pack; copy it before appending a result. */
        copy_text(node->text, sizeof node->text, node->external_text);
        node->external_text = NULL;
        if (strlen(node->text) >= sizeof node->text - 1)
            dialogue_note_error("TEXT TRUNCATED");
    }
    used = strlen(node->text);
    if (used + 2 >= sizeof node->text)
    {
        dialogue_note_error("TEXT TRUNCATED");
        return;
    }
    written = snprintf(node->text + used, sizeof node->text - used, " %s", text);
    if (written < 0 || (size_t)written >= sizeof node->text - used)
        dialogue_note_error("TEXT TRUNCATED");
    dialogue_clamp_page();
}

static DialogueAction live_input(u32 down)
{
    int choices = gameplay_dialogue_choice_count();
    if (choices > s_dialogue.nodes[0].choice_count)
        choices = s_dialogue.nodes[0].choice_count;
    dialogue_clamp_page();

    if (down & KEY_B)
    {
        gameplay_dialogue_end();
        dialogue_close();
        return DIALOGUE_ACTION_END;
    }
    if (down & KEY_DUP)
    {
        if (choices > 0)
            s_dialogue.selected = (s_dialogue.selected + choices - 1) % choices;
        dialogue_clamp_page();
        return DIALOGUE_ACTION_NONE;
    }
    if (down & KEY_DDOWN)
    {
        if (choices > 0)
            s_dialogue.selected = (s_dialogue.selected + 1) % choices;
        dialogue_clamp_page();
        return DIALOGUE_ACTION_NONE;
    }
    if (down & KEY_DLEFT)
    {
        if (s_dialogue.text_page > 0)
            --s_dialogue.text_page;
        return DIALOGUE_ACTION_NONE;
    }
    if (down & KEY_DRIGHT)
    {
        if (s_dialogue.text_page + 1 < s_dialogue.text_page_count)
            ++s_dialogue.text_page;
        return DIALOGUE_ACTION_NONE;
    }
    if (!(down & KEY_A))
        return DIALOGUE_ACTION_NONE;
    if (choices > 0)
    {
        if (!gameplay_dialogue_choose(s_dialogue.selected))
        {
            dialogue_note_error("REPLY IS NO LONGER AVAILABLE");
            sync_live_node();
            return DIALOGUE_ACTION_NONE;
        }
    }
    else if (!gameplay_dialogue_advance())
    {
        dialogue_close();
        return DIALOGUE_ACTION_END;
    }
    sync_live_node();
    return DIALOGUE_ACTION_NONE;
}

DialogueAction dialogue_input(u32 down)
{
    DialogueNode* node;
    int choice;
    DialogueAction action;

    if (!s_dialogue.active)
        return DIALOGUE_ACTION_NONE;
    if (s_dialogue.current < 0 || s_dialogue.current >= s_dialogue.node_count)
        return DIALOGUE_ACTION_NONE;
    node = &s_dialogue.nodes[s_dialogue.current];

    if (s_dialogue.live)
        return live_input(down);

    if (down & KEY_B)
    {
        dialogue_close();
        return DIALOGUE_ACTION_END;
    }
    if (down & KEY_DUP)
    {
        if (node->choice_count > 0)
            s_dialogue.selected = (s_dialogue.selected + node->choice_count -
                                   1) % node->choice_count;
        dialogue_clamp_page();
        return DIALOGUE_ACTION_NONE;
    }
    if (down & KEY_DDOWN)
    {
        if (node->choice_count > 0)
            s_dialogue.selected = (s_dialogue.selected + 1) %
                                  node->choice_count;
        dialogue_clamp_page();
        return DIALOGUE_ACTION_NONE;
    }
    if (down & KEY_DLEFT)
    {
        if (s_dialogue.text_page > 0)
            --s_dialogue.text_page;
        return DIALOGUE_ACTION_NONE;
    }
    if (down & KEY_DRIGHT)
    {
        if (s_dialogue.text_page + 1 < s_dialogue.text_page_count)
            ++s_dialogue.text_page;
        return DIALOGUE_ACTION_NONE;
    }
    if (!(down & KEY_A))
        return DIALOGUE_ACTION_NONE;

    choice = s_dialogue.selected;
    if (choice < 0 || choice >= node->choice_count)
        return DIALOGUE_ACTION_NONE;
    action = node->action[choice];
    s_dialogue.pending = action;
    if (action == DIALOGUE_ACTION_NONE)
    {
        if (node->next[choice] >= 0)
            dialogue_goto(node->next[choice]);
        return DIALOGUE_ACTION_NONE;
    }
    if (action == DIALOGUE_ACTION_END)
        dialogue_close();
    return action;
}

/* ---- renderer ------------------------------------------------------------ */

static void draw_choice_row(const DialogueNode* node, int index, float y,
                            bool selected, const PipBoyTheme* th)
{
    PipboyTextLine lines[16];
    int count = pipboy_text_wrap(dialogue_choice_text(node, index),
                                 dialogue_choice_width(), 1, lines, 16);
    int h = choice_row_height(node, index);
    int drawn = count < 16 ? count : 16;
    if (selected)
    {
        pipboy_draw_rect(DLG_MARGIN - 2.0f, y - 2.0f,
                         DLG_W - 2.0f * DLG_MARGIN + 4.0f, (float)h,
                         th->selection_bg);
        pipboy_text_draw(">", DLG_MARGIN, y, 1, th->primary_bright);
    }
    for (int l = 0; l < drawn; ++l)
        pipboy_text_draw_span(dialogue_choice_text(node, index),
                              lines[l].start, lines[l].length,
                              DLG_MARGIN + 10.0f,
                              y + (float)(l * dialogue_line_height()), 1,
                              selected ? th->primary_bright : th->primary);
    if (count > 16)
        dialogue_note_error("REPLY TEXT TRUNCATED ON SCREEN");
}

void dialogue_draw(u8* framebuffer)
{
    const PipBoyTheme* th = pipboy_theme_current();
    const DialogueNode* node;
    DialogueLayout layout;
    PipboyTextLine lines[DLG_MAX_WRAP_LINES];
    int line_count;
    float y;

    if (!framebuffer)
        return;
    if (!s_dialogue.active || s_dialogue.current < 0 ||
        s_dialogue.current >= s_dialogue.node_count)
        return;
    node = &s_dialogue.nodes[s_dialogue.current];
    dialogue_layout_update();
    dialogue_layout(node, &layout);
    dialogue_publish_layout(&layout);

    pipboy_draw_begin(framebuffer);
    pipboy_draw_clear(th->background);

    /* Header: speaker name in a bracketed bar, as in the original. */
    pipboy_draw_rect(0.0f, 0.0f, DLG_W, DLG_HEADER_H, th->panel);
    pipboy_draw_hline(0.0f, DLG_HEADER_H - 1.0f, DLG_W, th->secondary);
    pipboy_text_draw_clip(s_dialogue.speaker, DLG_MARGIN, 7.0f, 1,
                          th->primary_bright, DLG_W - 2.0f * DLG_MARGIN -
                                                   52.0f);
    if (node->choice_count > 0)
        pipboy_text_drawf(DLG_W - DLG_MARGIN - 52.0f, 7.0f, 1, th->text_dim,
                          "%d/%d", s_dialogue.selected + 1,
                          node->choice_count);
    else
        pipboy_text_draw_right("TALK", DLG_W - DLG_MARGIN, 7.0f, 1,
                               th->text_dim);

    /* Body: the speaker's current line, wrapped and paged.  The full text is
     * kept; L/R move `text_page` and the footer says where the page is. */
    line_count = pipboy_text_wrap(dialogue_text(node), dialogue_body_width(),
                                  1, lines, DLG_MAX_WRAP_LINES);
    if (line_count > DLG_MAX_WRAP_LINES)
        dialogue_note_error("LINE TOO LONG FOR RENDERING");
    {
        int first_line = s_dialogue.text_page * layout.line_capacity;
        int last_line = first_line + layout.line_capacity;
        if (last_line > line_count)
            last_line = line_count;
        if (first_line > line_count)
            first_line = line_count;
        y = DLG_CONTENT_TOP;
        for (int l = first_line; l < last_line; ++l)
        {
            pipboy_text_draw_span(dialogue_text(node), lines[l].start,
                                  lines[l].length, DLG_MARGIN, y, 1,
                                  th->primary);
            y += (float)dialogue_line_height();
        }
    }

    /* Replies: a scrollable window over the full list. */
    if (node->choice_count > 0)
    {
        pipboy_draw_hline(0.0f, layout.choice_top - 4.0f, DLG_W,
                          th->secondary);
        y = layout.choice_top;
        for (int i = layout.first; i <= layout.last; ++i)
        {
            draw_choice_row(node, i, y, i == s_dialogue.selected, th);
            y += (float)choice_row_height(node, i);
        }
        if (layout.first > 0)
            pipboy_text_draw_right("^", DLG_W - DLG_MARGIN,
                                   layout.choice_top, 1, th->text_dim);
        if (layout.last < node->choice_count - 1)
            pipboy_text_draw_right("v", DLG_W - DLG_MARGIN,
                                   layout.choice_bottom -
                                       (float)dialogue_line_height(),
                                   1, th->text_dim);
    }

    /* Footer hint.  A degraded conversation replaces the hint with the
     * reason: never pretend the result script ran. */
    pipboy_draw_hline(0.0f, DLG_H - DLG_FOOTER_H, DLG_W, th->secondary);
    if (s_dialogue.degraded)
        pipboy_text_draw_clip(s_dialogue.status, DLG_MARGIN,
                              DLG_H - DLG_FOOTER_H + 4.0f, 1, th->warning,
                              DLG_W - 2.0f * DLG_MARGIN);
    else if (s_dialogue.text_page_count > 1)
        pipboy_text_drawf(DLG_MARGIN, DLG_H - DLG_FOOTER_H + 4.0f, 1,
                          th->text_dim, "L/R TEXT %d/%d",
                          s_dialogue.text_page + 1,
                          s_dialogue.text_page_count);
    else if (node->choice_count > 0)
        pipboy_text_draw("A SELECT", DLG_MARGIN, DLG_H - DLG_FOOTER_H + 4.0f,
                         1, th->text_dim);
    else
        pipboy_text_draw("A CONTINUE", DLG_MARGIN,
                         DLG_H - DLG_FOOTER_H + 4.0f, 1, th->text_dim);
    if (!s_dialogue.degraded)
        pipboy_text_draw_right("B LEAVE", DLG_W - DLG_MARGIN,
                               DLG_H - DLG_FOOTER_H + 4.0f, 1, th->text_dim);

    pipboy_draw_end();
}
