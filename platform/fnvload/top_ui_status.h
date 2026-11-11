/* Compact top-screen status: HP, AP, weapon/ammo, radiation, effects and
 * movement state.  Detailed values stay on the lower Pip-Boy. */
#ifndef TOP_UI_STATUS_H
#define TOP_UI_STATUS_H

#include "top_ui_types.h"
#include "top_ui_theme.h"

#ifdef __cplusplus
extern "C" {
#endif

u32 top_status_hp_color(int hp, int max_hp, const TopUiTheme* theme);
bool top_status_ammo_low(int current, int reserve);
bool top_status_critical(int hp, int max_hp);
void top_status_draw(const TopUiSnapshot* snap, const TopUiTheme* theme,
                     u32 frame);

#ifdef __cplusplus
}
#endif

#endif
