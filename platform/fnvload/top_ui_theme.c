/* Top-screen HUD palette. */

#include <stdio.h>
#include <string.h>

#include "top_ui_theme.h"
#include "pipboy_theme.h"

static const TopUiTheme s_default =
{
    0x4DFF7AFF, /* primary        */
    0xB6FFC8FF, /* primary_bright */
    0x1E7A3CFF, /* secondary      */
    0xFFB020FF, /* warning   */
    0xFF3B30FF, /* critical  */
    0xFF5A3CFF, /* hostile   */
    0x6CFF9AFF, /* friendly  */
    0x081C0EFF, /* panel     */
    176,        /* panel_alpha */
    0x2E8C4AFF  /* text_dim  */
};

static TopUiTheme s_theme;
static bool s_theme_ready;

static void copy_theme(TopUiTheme* dst, const TopUiTheme* src)
{
    if (!dst || !src)
        return;
    *dst = *src;
}

const TopUiTheme* top_ui_theme_default(void)
{
    return &s_default;
}

const TopUiTheme* top_ui_theme_current(void)
{
    if (!s_theme_ready)
    {
        s_theme = s_default;
        s_theme_ready = true;
    }
    return &s_theme;
}

void top_ui_theme_set(const TopUiTheme* theme)
{
    if (!theme)
    {
        s_theme = s_default;
        s_theme_ready = true;
        return;
    }
    copy_theme(&s_theme, theme);
    s_theme_ready = true;
}

void top_ui_theme_apply_pipboy(int pipboy_theme_id)
{
    const PipBoyTheme* pb = pipboy_theme(pipboy_theme_id);
    s_theme_ready = true;
    if (!pb)
    {
        s_theme = s_default;
        return;
    }
    s_theme.primary = pb->primary;
    s_theme.primary_bright = pb->primary_bright;
    s_theme.secondary = pb->secondary;
    s_theme.warning = pb->warning;
    s_theme.critical = pb->critical;
    s_theme.hostile = pb->critical;
    s_theme.friendly = pb->primary_bright;
    s_theme.panel = pb->panel;
    s_theme.panel_alpha = 176;
    s_theme.text_dim = pb->text_dim;
}

u32 top_ui_theme_panel(const TopUiTheme* theme)
{
    u32 panel;
    if (!theme)
        theme = top_ui_theme_current();
    panel = theme->panel & 0xFFFFFF00u;
    return panel | (u32)theme->panel_alpha;
}

int top_ui_theme_serialize(const TopUiTheme* theme, char* out, int cap)
{
    int n;
    if (!theme)
        theme = top_ui_theme_current();
    if (!out || cap <= 0)
        return 0;
    n = snprintf(out, (size_t)cap,
                 "TOPUI 1\n"
                 "primary=%08lX\n"
                 "primary_bright=%08lX\n"
                 "secondary=%08lX\n"
                 "warning=%08lX\n"
                 "critical=%08lX\n"
                 "hostile=%08lX\n"
                 "friendly=%08lX\n"
                 "panel=%08lX\n"
                 "panel_alpha=%u\n"
                 "text_dim=%08lX\n",
                 (unsigned long)theme->primary,
                 (unsigned long)theme->primary_bright,
                 (unsigned long)theme->secondary,
                 (unsigned long)theme->warning,
                 (unsigned long)theme->critical,
                 (unsigned long)theme->hostile,
                 (unsigned long)theme->friendly,
                 (unsigned long)theme->panel,
                 (unsigned)theme->panel_alpha,
                 (unsigned long)theme->text_dim);
    if (n < 0)
        return 0;
    if (n >= cap)
        return cap - 1;
    return n;
}

static bool parse_hex(const char* value, u32* out)
{
    unsigned long v;
    char tail;
    if (!value || !out)
        return false;
    if (sscanf(value, "%8lX%c", &v, &tail) != 1)
        return false;
    *out = (u32)v;
    return true;
}

bool top_ui_theme_parse(TopUiTheme* theme, const char* text)
{
    TopUiTheme t;
    const char* line;
    int version = 0;
    int seen = 0;
    if (!theme || !text)
        return false;
    t = s_default;
    if (sscanf(text, "TOPUI %d", &version) != 1 || version != 1)
        return false;
    line = strchr(text, '\n');
    while (line)
    {
        char key[32];
        char value[64];
        ++line;
        if (sscanf(line, "%31[^=]=%63s", key, value) == 2)
        {
            if (strcmp(key, "primary") == 0)
            { if (!parse_hex(value, &t.primary)) return false; ++seen; }
            else if (strcmp(key, "primary_bright") == 0)
            { if (!parse_hex(value, &t.primary_bright)) return false; ++seen; }
            else if (strcmp(key, "secondary") == 0)
            { if (!parse_hex(value, &t.secondary)) return false; ++seen; }
            else if (strcmp(key, "warning") == 0)
            { if (!parse_hex(value, &t.warning)) return false; ++seen; }
            else if (strcmp(key, "critical") == 0)
            { if (!parse_hex(value, &t.critical)) return false; ++seen; }
            else if (strcmp(key, "hostile") == 0)
            { if (!parse_hex(value, &t.hostile)) return false; ++seen; }
            else if (strcmp(key, "friendly") == 0)
            { if (!parse_hex(value, &t.friendly)) return false; ++seen; }
            else if (strcmp(key, "panel") == 0)
            { if (!parse_hex(value, &t.panel)) return false; ++seen; }
            else if (strcmp(key, "panel_alpha") == 0)
            {
                int a = 0;
                if (sscanf(value, "%d", &a) != 1 || a < 0 || a > 255)
                    return false;
                t.panel_alpha = (u8)a;
                ++seen;
            }
            else if (strcmp(key, "text_dim") == 0)
            { if (!parse_hex(value, &t.text_dim)) return false; ++seen; }
        }
        line = strchr(line, '\n');
    }
    if (seen < 9)
        return false;
    *theme = t;
    return true;
}
