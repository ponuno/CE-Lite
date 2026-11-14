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

void dialogue_reset(void)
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
    copy_text(node->choices[i], sizeof node->choices[i], text);
    node->next[i] = next;
    node->action[i] = action;
}

/* Rebuilds the single node the renderer shows from the imported conversation.
 * The node text is the NPC's current line; the choices are the player's topic
 * links.  When a line is playing there are no choices, so A advances it. */
static void sync_live_node(void)
{
    DialogueNode* node = &s_dialogue.nodes[0];
    memset(s_dialogue.nodes, 0, sizeof s_dialogue.nodes);
    s_dialogue.node_count = 1;
    s_dialogue.current = 0;
    s_dialogue.selected = 0;
    copy_text(node->text, sizeof node->text, gameplay_dialogue_line());
    int choices = gameplay_dialogue_choice_count();
    if (choices > DIALOGUE_MAX_CHOICES) choices = DIALOGUE_MAX_CHOICES;
    for (int i = 0; i < choices; ++i)
        add_choice(node, gameplay_dialogue_choice(i), -1, DIALOGUE_ACTION_NONE);
}

/* ---- tree construction --------------------------------------------------- */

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

    dialogue_reset();
    if (!actor || actor->dead || !actor->name || !actor->name[0])
        return false;

    copy_text(s_dialogue.speaker, sizeof s_dialogue.speaker, actor->name);

    /* With a gameplay pack loaded, the conversation is the shipped one and
     * there is no fallback: if the pack has no reply for this speaker, the
     * actor has nothing to say.  The hand-written tree below is a diagnostic
     * for a build without the pack. */
    if (gameplay_loaded())
    {
        if (!actor->form_id)
            return false;
        if (!gameplay_dialogue_begin(actor->form_id, actor->base_form_id,
                                     0x00000014u))
            return false;
        s_dialogue.live = true;
        sync_live_node();
        s_dialogue.active = true;
        s_dialogue.pending = DIALOGUE_ACTION_NONE;
        return true;
    }

    if (actor->hostile)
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
    return true;
}

void dialogue_close(void)
{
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
}

void dialogue_append(const char* text)
{
    DialogueNode* node;
    size_t used;
    if (!s_dialogue.active || !text || !text[0])
        return;
    if (s_dialogue.current < 0 || s_dialogue.current >= s_dialogue.node_count)
        return;
    node = &s_dialogue.nodes[s_dialogue.current];
    used = strlen(node->text);
    if (used + 2 >= sizeof node->text)
        return;
    snprintf(node->text + used, sizeof node->text - used, " %s", text);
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
    {
        if (down & KEY_B)
        {
            gameplay_dialogue_end();
            dialogue_close();
            return DIALOGUE_ACTION_END;
        }
        int choices = gameplay_dialogue_choice_count();
        if (down & KEY_DUP)
        {
            if (choices > 0)
                s_dialogue.selected = (s_dialogue.selected + choices - 1) %
                                      choices;
            return DIALOGUE_ACTION_NONE;
        }
        if (down & KEY_DDOWN)
        {
            if (choices > 0)
                s_dialogue.selected = (s_dialogue.selected + 1) % choices;
            return DIALOGUE_ACTION_NONE;
        }
        if (!(down & KEY_A))
            return DIALOGUE_ACTION_NONE;
        if (choices > 0)
        {
            if (!gameplay_dialogue_choose(s_dialogue.selected))
                return DIALOGUE_ACTION_NONE;
        }
        else if (!gameplay_dialogue_advance())
        {
            dialogue_close();
            return DIALOGUE_ACTION_END;
        }
        sync_live_node();
        return DIALOGUE_ACTION_NONE;
    }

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
        return DIALOGUE_ACTION_NONE;
    }
    if (down & KEY_DDOWN)
    {
        if (node->choice_count > 0)
            s_dialogue.selected = (s_dialogue.selected + 1) %
                                  node->choice_count;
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

#define DLG_W ((float)PIPBOY_SCREEN_W)
#define DLG_H ((float)PIPBOY_SCREEN_H)
#define DLG_MARGIN 8.0f
#define DLG_HEADER_H 22.0f
#define DLG_FOOTER_H 16.0f
#define DLG_CHOICE_H 18.0f

void dialogue_draw(u8* framebuffer)
{
    const PipBoyTheme* th = pipboy_theme_current();
    const DialogueNode* node;
    float body_top, body_bottom, y;
    int i;

    if (!framebuffer)
        return;
    if (!s_dialogue.active || s_dialogue.current < 0 ||
        s_dialogue.current >= s_dialogue.node_count)
        return;
    node = &s_dialogue.nodes[s_dialogue.current];

    pipboy_draw_begin(framebuffer);
    pipboy_draw_clear(th->background);

    /* Header: speaker name in a bracketed bar, as in the original. */
    pipboy_draw_rect(0.0f, 0.0f, DLG_W, DLG_HEADER_H, th->panel);
    pipboy_draw_hline(0.0f, DLG_HEADER_H - 1.0f, DLG_W, th->secondary);
    pipboy_text_draw_clip(s_dialogue.speaker, DLG_MARGIN, 7.0f, 1,
                          th->primary_bright, DLG_W - 2.0f * DLG_MARGIN);
    pipboy_text_draw_right("TALK", DLG_W - DLG_MARGIN, 7.0f, 1, th->text_dim);

    /* Body: the speaker's line, wrapped. */
    body_top = DLG_HEADER_H + 8.0f;
    body_bottom = DLG_H - DLG_FOOTER_H - (float)node->choice_count * DLG_CHOICE_H;
    pipboy_text_draw_wrapped(node->text, DLG_MARGIN, body_top,
                             DLG_W - 2.0f * DLG_MARGIN, 5, 1, th->primary);

    /* Replies, bottom-aligned so the list grows upward as it gets longer. */
    y = body_bottom;
    for (i = 0; i < node->choice_count; ++i)
    {
        bool selected = i == s_dialogue.selected;
        if (selected)
        {
            pipboy_draw_rect(DLG_MARGIN - 2.0f, y - 2.0f,
                             DLG_W - 2.0f * DLG_MARGIN + 4.0f,
                             DLG_CHOICE_H - 2.0f, th->selection_bg);
            pipboy_text_draw(">", DLG_MARGIN, y, 1, th->primary_bright);
        }
        pipboy_text_draw_clip(node->choices[i], DLG_MARGIN + 10.0f, y, 1,
                              selected ? th->primary_bright : th->primary,
                              DLG_W - 2.0f * DLG_MARGIN - 12.0f);
        y += DLG_CHOICE_H;
    }

    /* Footer hint. */
    pipboy_draw_hline(0.0f, DLG_H - DLG_FOOTER_H, DLG_W, th->secondary);
    pipboy_text_draw("A SELECT", DLG_MARGIN, DLG_H - DLG_FOOTER_H + 4.0f, 1,
                     th->text_dim);
    pipboy_text_draw_right("B LEAVE", DLG_W - DLG_MARGIN,
                           DLG_H - DLG_FOOTER_H + 4.0f, 1, th->text_dim);

    pipboy_draw_end();
}
