/* Compact dialogue overlay on the top screen.
 *
 * Dialogue uses the shared pause stack (PIPBOY_PAUSE_DIALOGUE / the
 * GAME_PAUSE_DIALOGUE alias).  The first implementation pauses the world by
 * default; pause_world=false keeps it running for future ambient dialogue. */
#ifndef TOP_UI_DIALOGUE_H
#define TOP_UI_DIALOGUE_H

#include "top_ui_types.h"
#include "top_ui_theme.h"

#ifdef __cplusplus
extern "C" {
#endif

typedef enum TopDialogueResult
{
    TOP_DIALOGUE_NONE = 0,
    TOP_DIALOGUE_CONFIRM,
    TOP_DIALOGUE_CLOSED
} TopDialogueResult;

typedef struct TopDialogue
{
    bool active;
    bool pause_world;
    char speaker[32];
    char lines[TOP_UI_DIALOGUE_LINES][96];
    int line_count;
    char choices[TOP_UI_DIALOGUE_CHOICES][64];
    int choice_count;
    int selected;
} TopDialogue;

void top_dialogue_reset(void);
void top_dialogue_open(const char* speaker, const char* const* lines,
                       int line_count, const char* const* choices,
                       int choice_count, bool pause_world);
void top_dialogue_set(const char* speaker, const char* const* lines,
                      int line_count, const char* const* choices,
                      int choice_count);
void top_dialogue_close(void);
bool top_dialogue_active(void);
const TopDialogue* top_dialogue(void);
int top_dialogue_selected(void);
/* D-pad up/down moves the focus, A confirms, B closes.  Returns CONFIRM
 * without closing so the caller can advance the conversation. */
TopDialogueResult top_dialogue_input(u32 down);
void top_dialogue_draw(const TopDialogue* dialogue, const TopUiTheme* theme,
                       u32 frame);

#ifdef __cplusplus
}
#endif

#endif
