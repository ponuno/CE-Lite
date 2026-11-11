/* Interaction prompt text. */

#include <stdio.h>
#include <string.h>

#include "top_ui_prompt.h"

const char* top_prompt_default_verb(TopInteractionKind kind)
{
    switch (kind)
    {
    case TOP_INTERACT_DOOR:      return "OPEN";
    case TOP_INTERACT_ACTOR:     return "TALK";
    case TOP_INTERACT_CONTAINER: return "SEARCH";
    case TOP_INTERACT_ITEM:      return "TAKE";
    case TOP_INTERACT_TERMINAL:  return "ACTIVATE";
    case TOP_INTERACT_UNKNOWN:   return "ACTIVATE";
    default:                     return "";
    }
}

const char* top_prompt_default_noun(TopInteractionKind kind)
{
    switch (kind)
    {
    case TOP_INTERACT_DOOR:      return "DOOR";
    case TOP_INTERACT_ACTOR:     return "NPC";
    case TOP_INTERACT_CONTAINER: return "CONTAINER";
    case TOP_INTERACT_ITEM:      return "ITEM";
    case TOP_INTERACT_TERMINAL:  return "TERMINAL";
    case TOP_INTERACT_UNKNOWN:   return "OBJECT";
    default:                     return "";
    }
}

bool top_prompt_build_body(const TopInteraction* interaction, char* out,
                           size_t out_size)
{
    const char* verb;
    const char* noun;
    if (!out || out_size == 0)
        return false;
    out[0] = 0;
    if (!interaction || interaction->kind == TOP_INTERACT_NONE ||
        !interaction->available)
        return false;
    if (interaction->locked)
    {
        snprintf(out, out_size, "LOCKED");
        return true;
    }
    verb = interaction->action[0] ? interaction->action
                                  : top_prompt_default_verb(interaction->kind);
    noun = interaction->label[0] ? interaction->label
                                 : top_prompt_default_noun(interaction->kind);
    if (noun[0])
        snprintf(out, out_size, "%s %s", verb, noun);
    else
        snprintf(out, out_size, "%s", verb);
    return true;
}

bool top_prompt_build(const TopInteraction* interaction, char* out,
                      size_t out_size)
{
    char body[96];
    if (!out || out_size == 0)
        return false;
    out[0] = 0;
    if (!top_prompt_build_body(interaction, body, sizeof body))
        return false;
    if (interaction->locked)
        snprintf(out, out_size, "%s", body);
    else
        snprintf(out, out_size, "A  %s", body);
    return true;
}
