/* Pip-Boy palette.  Every renderer colour comes from this object; the theme
 * can be changed at runtime from the settings screen. */
#ifndef PIPBOY_THEME_H
#define PIPBOY_THEME_H

#include "pipboy_types.h"

#ifdef __cplusplus
extern "C" {
#endif

typedef struct PipBoyTheme
{
    u32 background;
    u32 primary;
    u32 primary_bright;
    u32 secondary;
    u32 warning;
    u32 critical;
    u32 disabled;
    u32 panel;
    u32 scanline_alpha;
    /* Extended palette used by the frame/selection drawing. */
    u32 text_dim;
    u32 selection_bg;
    u32 border;
    u32 shadow;
} PipBoyTheme;

enum
{
    PIPBOY_THEME_GREEN = 0,
    PIPBOY_THEME_AMBER,
    PIPBOY_THEME_BLUE,
    PIPBOY_THEME_COUNT
};

const PipBoyTheme* pipboy_theme(int id);
const PipBoyTheme* pipboy_theme_current(void);
void pipboy_theme_set(int id);
int pipboy_theme_id(void);
const char* pipboy_theme_name(int id);

#ifdef __cplusplus
}
#endif

#endif
