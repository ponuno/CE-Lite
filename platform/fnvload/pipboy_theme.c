/* Pip-Boy palette. */

#include "pipboy_theme.h"

static const PipBoyTheme s_themes[PIPBOY_THEME_COUNT] =
{
    /* Phosphor green (default). */
    {
        0x04120AFF, /* background */
        0x4DFF7AFF, /* primary */
        0xB6FFC8FF, /* primary_bright */
        0x1E7A3CFF, /* secondary */
        0xFFB020FF, /* warning */
        0xFF3B30FF, /* critical */
        0x2A4A33FF, /* disabled */
        0x081C0EFF, /* panel */
        0x00000050, /* scanline_alpha */
        0x2E8C4AFF, /* text_dim */
        0x123A1EFF, /* selection_bg */
        0x1E7A3CFF, /* border */
        0x00000080  /* shadow */
    },
    /* Amber terminal. */
    {
        0x120C04FF,
        0xFFB43CFF,
        0xFFE3A0FF,
        0x8C5A10FF,
        0xFF7A20FF,
        0xFF3B30FF,
        0x4A3A20FF,
        0x1C1206FF,
        0x00000050,
        0x8C6A20FF,
        0x3A2408FF,
        0x8C5A10FF,
        0x00000080
    },
    /* Cool blue. */
    {
        0x030C14FF,
        0x4CC9FFFF,
        0xB8ECFFFF,
        0x1A6A8CFF,
        0xFFB020FF,
        0xFF3B30FF,
        0x24404AFF,
        0x06141EFF,
        0x00000050,
        0x2A7A9CFF,
        0x0A2A3AFF,
        0x1A6A8CFF,
        0x00000080
    }
};

static int s_theme = PIPBOY_THEME_GREEN;

const PipBoyTheme* pipboy_theme(int id)
{
    if (id < 0 || id >= PIPBOY_THEME_COUNT)
        id = PIPBOY_THEME_GREEN;
    return &s_themes[id];
}

const PipBoyTheme* pipboy_theme_current(void)
{
    return &s_themes[s_theme];
}

void pipboy_theme_set(int id)
{
    if (id < 0 || id >= PIPBOY_THEME_COUNT)
        id = PIPBOY_THEME_GREEN;
    s_theme = id;
}

int pipboy_theme_id(void)
{
    return s_theme;
}

const char* pipboy_theme_name(int id)
{
    switch (id)
    {
    case PIPBOY_THEME_AMBER: return "AMBER";
    case PIPBOY_THEME_BLUE:  return "BLUE";
    default:                 return "GREEN";
    }
}
