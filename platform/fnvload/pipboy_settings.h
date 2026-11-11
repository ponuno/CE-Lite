/* Pip-Boy settings: defaults, versioned persistence and the settings screen.
 *
 * The configuration file is separate from save-game state:
 *   sdmc:/3ds/fnv/pipboy.cfg
 * It is a strict, versioned key=value file.  A malformed file is rejected and
 * the defaults are used, so a bad edit cannot leave the UI unusable. */
#ifndef PIPBOY_SETTINGS_H
#define PIPBOY_SETTINGS_H

#include "pipboy_types.h"
#include "pipboy_input.h"

#ifdef __cplusplus
extern "C" {
#endif

#define PIPBOY_SETTINGS_VERSION 1
#define PIPBOY_SETTINGS_PATH "sdmc:/3ds/fnv/pipboy.cfg"

typedef struct PipBoySettings
{
    int version;
    int theme;
    bool scanlines;
    bool flicker;
    bool debug_hud;
    int master_volume;
    int music_volume;
    int effects_volume;
    float sensitivity;
    bool invert_y;
    int default_tab;
    int map_zoom;
    u32 bindings[PIPBOY_ACTION_COUNT];
    bool dirty;
} PipBoySettings;

void pipboy_settings_defaults(PipBoySettings* s);
const PipBoySettings* pipboy_settings(void);
PipBoySettings* pipboy_settings_mutable(void);
u32* pipboy_settings_bindings(void);
/* Apply theme/default-tab side effects after a load or reset. */
void pipboy_settings_apply(const PipBoySettings* s);

bool pipboy_settings_load(void);
bool pipboy_settings_save(void);
/* Testable file-level API (the wrappers above use PIPBOY_SETTINGS_PATH). */
bool pipboy_settings_load_file(PipBoySettings* s, const char* path);
bool pipboy_settings_save_file(const PipBoySettings* s, const char* path);
void pipboy_settings_reset(void);

const char* pipboy_settings_bind_name(u32 mask);
const char* pipboy_settings_tab_name(int tab);

#ifndef PIPBOY_HOST
/* Settings modal UI (target build only). */
void pipboy_settings_ui_reset(void);
void pipboy_settings_ui_update(const PipBoyInput* in);
void pipboy_settings_ui_draw(void);
#endif

#ifdef __cplusplus
}
#endif

#endif
