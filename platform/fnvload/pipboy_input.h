/* Pip-Boy input routing and layout hit targets.
 *
 * The game loop reads the hardware once and passes the raw key/touch state in;
 * no UI module calls hidScanInput() itself.  This keeps the physical mapping
 * configurable (see pipboy_settings.h) and makes hit testing testable. */
#ifndef PIPBOY_INPUT_H
#define PIPBOY_INPUT_H

#include "pipboy_types.h"

#ifdef __cplusplus
extern "C" {
#endif

#define PIPBOY_SCREEN_W 320
#define PIPBOY_SCREEN_H 240

#define PIPBOY_STATUS_H 20
#define PIPBOY_TAB_H 22
#define PIPBOY_HINT_H 14
#define PIPBOY_TAB_Y (PIPBOY_SCREEN_H - PIPBOY_HINT_H - PIPBOY_TAB_H)
#define PIPBOY_HINT_Y (PIPBOY_SCREEN_H - PIPBOY_HINT_H)
#define PIPBOY_CONTENT_Y PIPBOY_STATUS_H
#define PIPBOY_CONTENT_H (PIPBOY_TAB_Y - PIPBOY_STATUS_H)
#define PIPBOY_MODAL_TITLE_H 18
#define PIPBOY_MODAL_CONTENT_Y (PIPBOY_STATUS_H + PIPBOY_MODAL_TITLE_H)
#define PIPBOY_MODAL_CONTENT_H (PIPBOY_HINT_Y - PIPBOY_MODAL_CONTENT_Y)

typedef struct PipBoyRect
{
    int x, y, w, h;
} PipBoyRect;

typedef enum PipBoyAction
{
    PIPBOY_ACTION_SELECT = 0,
    PIPBOY_ACTION_BACK,
    PIPBOY_ACTION_FILTER,
    PIPBOY_ACTION_FAVORITE,
    PIPBOY_ACTION_UP,
    PIPBOY_ACTION_DOWN,
    PIPBOY_ACTION_LEFT,
    PIPBOY_ACTION_RIGHT,
    PIPBOY_ACTION_PREV_TAB,
    PIPBOY_ACTION_NEXT_TAB,
    PIPBOY_ACTION_SETTINGS,
    PIPBOY_ACTION_COUNT
} PipBoyAction;

typedef struct PipBoyInputRaw
{
    u32 keys_down;
    u32 keys_held;
    int touch_x, touch_y;
    bool touch_down;
    bool touch_pressed;     /* a new touch began this frame */
    int drag_dx, drag_dy;   /* movement since the previous frame */
} PipBoyInputRaw;

typedef struct PipBoyInput
{
    bool down[PIPBOY_ACTION_COUNT];
    bool held[PIPBOY_ACTION_COUNT];
    u32 raw_down;
    u32 raw_held;
    int touch_x, touch_y;
    bool touch_down;
    bool touch_pressed;
    int drag_dx, drag_dy;
} PipBoyInput;

void pipboy_input_begin(PipBoyInput* in, const PipBoyInputRaw* raw,
                        const u32 bindings[PIPBOY_ACTION_COUNT]);
bool pipboy_input_down(const PipBoyInput* in, PipBoyAction action);
bool pipboy_input_held(const PipBoyInput* in, PipBoyAction action);

bool pipboy_hit_test(int px, int py, PipBoyRect r);
PipBoyRect pipboy_tab_rect(int tab);
PipBoyRect pipboy_gear_rect(void);
PipBoyRect pipboy_modal_close_rect(void);
PipBoyRect pipboy_modal_action_rect(int index, int count);

/* Move a list/grid focus.  cols <= 1 is a vertical list (dx is ignored);
 * cols > 1 moves inside a row.  The result is always clamped to [0,count). */
int pipboy_focus_move(int focus, int count, int dx, int dy, int cols);
int pipboy_focus_clamp(int focus, int count);
/* Scroll the smallest amount needed to keep focus visible. */
void pipboy_scroll_into_view(int focus, int* scroll, int visible, int count);

#ifdef __cplusplus
}
#endif

#endif
