/* Interaction prompt text.
 *
 * The prompt is built from the TopInteraction descriptor, not from hard-coded
 * door logic.  Callers fill kind/label/action from the current interaction
 * ray; this module only decides how it reads on screen. */
#ifndef TOP_UI_PROMPT_H
#define TOP_UI_PROMPT_H

#include <stddef.h>

#include "top_ui_types.h"

#ifdef __cplusplus
extern "C" {
#endif

/* "A  OPEN DOOR", "LOCKED", "A  TAKE 10MM PISTOL", ... */
bool top_prompt_build(const TopInteraction* interaction, char* out,
                      size_t out_size);
/* The text after the button glyph: "OPEN DOOR", "LOCKED", ... */
bool top_prompt_build_body(const TopInteraction* interaction, char* out,
                           size_t out_size);
const char* top_prompt_default_verb(TopInteractionKind kind);
const char* top_prompt_default_noun(TopInteractionKind kind);

#ifdef __cplusplus
}
#endif

#endif
