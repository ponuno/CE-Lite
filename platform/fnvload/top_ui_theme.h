/* Top-screen HUD palette.
 *
 * The theme object is the only place that knows HUD colours.  It can be
 * derived from the Pip-Boy palette so both screens stay consistent, or
 * serialised on its own for tests and future per-screen settings. */
#ifndef TOP_UI_THEME_H
#define TOP_UI_THEME_H

#include "pipboy_types.h"

#ifdef __cplusplus
extern "C" {
#endif

typedef struct TopUiTheme
{
    u32 primary;
    u32 primary_bright;
    u32 secondary;
    u32 warning;
    u32 critical;
    u32 hostile;
    u32 friendly;
    u32 panel;
    u8 panel_alpha;
    /* Extension: secondary text on dark panels. */
    u32 text_dim;
} TopUiTheme;

const TopUiTheme* top_ui_theme_default(void);
const TopUiTheme* top_ui_theme_current(void);
void top_ui_theme_set(const TopUiTheme* theme);
/* Derive the HUD palette from a Pip-Boy theme id (see pipboy_theme.h). */
void top_ui_theme_apply_pipboy(int pipboy_theme_id);
/* The panel colour with panel_alpha applied (0xRRGGBBAA). */
u32 top_ui_theme_panel(const TopUiTheme* theme);

/* Versioned text form used by tests and future settings persistence. */
int top_ui_theme_serialize(const TopUiTheme* theme, char* out, int cap);
bool top_ui_theme_parse(TopUiTheme* theme, const char* text);

#ifdef __cplusplus
}
#endif

#endif
