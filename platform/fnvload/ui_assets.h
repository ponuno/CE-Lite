/* Original Fallout: New Vegas UI fonts and sprite atlases.
 *
 * The data lives in ui_font_data.c / ui_icon_data.c, generated from the
 * retail game by tools/ui/build_ui_assets.py.  The atlases are 8-bit alpha:
 * the renderers tint them with the active UI palette, which is exactly how
 * the original white HUD art and the green/amber Pip-Boy screens are used.
 */
#ifndef UI_ASSETS_H
#define UI_ASSETS_H

#include "pipboy_types.h"

#ifdef __cplusplus
extern "C" {
#endif

#define UI_FONT_FIRST  32
#define UI_FONT_LAST   126
#define UI_FONT_GLYPH_COUNT (UI_FONT_LAST - UI_FONT_FIRST + 1)

typedef struct UiGlyph
{
    u16 x, y, w, h;   /* atlas rectangle, already at the runtime size */
    u8 advance;       /* pen advance in pixels */
    s8 bearing;       /* offset from the baseline to the glyph top */
} UiGlyph;

typedef struct UiFont
{
    const u8* pixels; /* width * height alpha bytes, top-down */
    u16 width;
    u16 height;
    u8 line_height;
    u8 baseline;
    const UiGlyph* glyphs;
} UiFont;

/* HUD face (Monofonto Large): ~12 px caps, for the top screen. */
extern const UiFont ui_font_monofonto;
/* Pip-Boy face (Fixedsys): ~10 px caps, for the lower screen. */
extern const UiFont ui_font_fixedsys;

extern const u8 ui_font_monofonto_pixels[];
extern const u8 ui_font_fixedsys_pixels[];

#define UI_ICON_ATLAS_W 256
#define UI_ICON_ATLAS_H 256
#define UI_COMPASS_ATLAS_W 1024
#define UI_COMPASS_ATLAS_H 32

extern const u8 ui_compass_pixels[UI_COMPASS_ATLAS_W * UI_COMPASS_ATLAS_H];

typedef struct UiIconRect
{
    u16 x, y, w, h;
} UiIconRect;

typedef enum UiIconId
{
    UI_ICON_CROSSHAIR = 0,
    UI_ICON_CROSSHAIR_FILLED,
    UI_ICON_COMPASS_MARK,
    UI_ICON_COMPASS_ICON,
    UI_ICON_TICK_MARK,
    UI_ICON_TARGET_TOP,
    UI_ICON_TARGET_BOTTOM,
    UI_ICON_TARGET_LEFT,
    UI_ICON_TARGET_RIGHT,
    UI_ICON_STEALTH_EYE,
    UI_ICON_LOCATION_DISCOVERED,
    UI_ICON_XP_POINTER,
    UI_ICON_PC_MARKER,
    UI_ICON_OBJECTIVE_MARKER,
    UI_ICON_VAULTBOY,
    UI_ICON_VAULTBOY_SAD,
    UI_ICON_KEY,
    UI_ICON_LOCK,
    UI_ICON_PIP_HP,
    UI_ICON_PIP_AP,
    UI_ICON_PIP_RAD,
    UI_ICON_PIP_COND,
    UI_ICON_PIP_CARRY,
    UI_ICON_PIP_WEAPON,
    UI_ICON_PIP_AID,
    UI_ICON_PIP_AMMO,
    UI_ICON_PIP_APPAREL,
    UI_ICON_PIP_MISC,
    UI_ICON_PIP_STRENGTH,
    UI_ICON_PIP_PERCEPTION,
    UI_ICON_PIP_ENDURANCE,
    UI_ICON_PIP_CHARISMA,
    UI_ICON_PIP_INTELLIGENCE,
    UI_ICON_PIP_AGILITY,
    UI_ICON_PIP_LUCK,
    UI_ICON_COUNT
} UiIconId;

extern const u8 ui_icon_pixels[UI_ICON_ATLAS_W * UI_ICON_ATLAS_H];
extern const UiIconRect ui_icon_rects[UI_ICON_COUNT];

/* Map an ASCII character to a glyph.  Lowercase is folded to uppercase and
 * unknown characters become '?'. */
static inline const UiGlyph* ui_font_glyph(const UiFont* font, char c)
{
    const UiGlyph* glyph;
    int index;
    if (!font || !font->glyphs)
        return NULL;
    if (c >= 'a' && c <= 'z')
        c = (char)(c - 'a' + 'A');
    if (c < UI_FONT_FIRST || c > UI_FONT_LAST)
        c = '?';
    index = (int)c - UI_FONT_FIRST;
    glyph = &font->glyphs[index];
    return glyph;
}

static inline int ui_font_advance(const UiFont* font, char c)
{
    const UiGlyph* glyph = ui_font_glyph(font, c);
    return glyph ? glyph->advance : 0;
}

static inline int ui_font_text_width(const UiFont* font, const char* text)
{
    int w = 0;
    if (!font || !text)
        return 0;
    while (*text)
        w += ui_font_advance(font, *text++);
    return w;
}

#ifdef __cplusplus
}
#endif

#endif
