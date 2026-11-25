/* Pip-Boy lower-screen interface.
 *
 * Live mode renders a wrist-computer device while the world keeps running.
 * The inventory and settings screens are modal and push an explicit pause
 * reason (see game_pause.h).  The game state layer rebuilds the snapshot every
 * frame; the UI copies it and never owns gameplay pointers. */
#ifndef PIPBOY_H_INCLUDED
#define PIPBOY_H_INCLUDED

#include "pipboy_types.h"
#include "pipboy_state.h"
#include "pipboy_notify.h"

#ifdef __cplusplus
extern "C" {
#endif

#define PIPBOY_EFFECT_MAX 8
#define PIPBOY_MARKER_MAX 16

typedef struct PipBoyEffect
{
    u32 id;
    const char* name;
    int magnitude;
    bool active;
} PipBoyEffect;

typedef struct PipBoyMapMarker
{
    u32 id;
    float x, y;
    int type;           /* 0 = player, 1 = door, 2 = location */
    const char* label;
} PipBoyMapMarker;

typedef struct PipBoySnapshot
{
    int level;
    int hp;
    int max_hp;
    int ap;
    int max_ap;
    int xp;
    int xp_next;
    int radiation;
    int ammo_current;
    int ammo_reserve;
    int weapon_condition;
    float game_hours;
    const char* location;
    const PipBoyEffect* effects;
    int effect_count;
    /* Extended fields used by the richer screens. */
    const char* weapon_name;
    const char* ammo_type;
    int caps;
    int special[7];
    int condition;
    bool placeholder;
    float pos[3];
    float yaw;
    int cell_gx, cell_gy;
    const PipBoyMapMarker* markers;
    int marker_count;
} PipBoySnapshot;

typedef struct PipBoyMetrics
{
    u32 update_us;
    u32 draw_us;
    /* Rasterisation only; draw_us also covers the cache flush and the
     * bottom-screen buffer swap. */
    u32 raster_us;
    /* The bottom screen is redrawn at most once a second, so draw_us is zero
     * on most frames and the average hides the cost of the frames that do
     * redraw.  These two carry the last redraw's cost and how many there have
     * been, which is what a stutter investigation needs. */
    u32 last_redraw_us;
    u32 last_raster_us;
    u32 redraws;
    /* Why the redraws happened.  ``forced`` is the flicker/notification path
     * that bypasses the throttle entirely; ``key`` is a snapshot change;
     * ``due`` is the one-second floor.  A redraw count far above the frame
     * rate divided by the floor means one of the first two is running hot. */
    u32 redraw_forced;
    u32 redraw_key;
    u32 redraw_due;
    u32 text_glyphs;
    u32 draw_rects;
    u32 allocations;
    u32 notifications;
    int tab;
    int mode;
    u32 frames;
} PipBoyMetrics;

/* Forward declaration so this header stays usable from host tests. */
struct C3D_RenderTarget_tag;
typedef struct C3D_RenderTarget_tag C3D_RenderTarget;

/* Requires citro3d to be initialised (call after f3m_gpu_init).  top_target
 * is dimmed while a modal screen is open; it may be NULL. */
bool pipboy_init(C3D_RenderTarget* top_target);
void pipboy_shutdown(void);

/* Copy a snapshot into UI-owned storage.  Safe across world transitions. */
void pipboy_set_snapshot(const PipBoySnapshot* snap);
const PipBoySnapshot* pipboy_snapshot(void);

/* Input/state update.  pipboy_update() reads HID itself; the game loop uses
 * pipboy_update_input() with the keys it already scanned. */
void pipboy_update(void);
void pipboy_update_input(u32 keys_down, u32 keys_held);
/* Draw inside an active C3D frame (after the 3D pass). */
void pipboy_draw(void);
/* Force the next pipboy_draw() to repaint even when the content key is
 * unchanged.  Used when something else (the dialogue screen) has taken over
 * the bottom framebuffer. */
void pipboy_invalidate(void);
/* Frame assembly into a 240x320 BGR8 buffer.  Also used by the host preview;
 * the buffer is stored rotated, see pipboy_draw.c. */
void pipboy_render_frame(u8* framebuffer);

void pipboy_open_inventory(void);
void pipboy_open_settings(void);
void pipboy_close_modal(void);
PipBoyMode pipboy_mode(void);
PipBoyTab pipboy_tab(void);
void pipboy_set_tab(PipBoyTab tab);

void pipboy_notify(const char* text, u32 color, u32 frames);
const PipBoyMetrics* pipboy_metrics(void);

void pipboy_set_debug_hud(bool on);
bool pipboy_debug_hud(void);
void pipboy_set_debug_info(const char* line1, const char* line2,
                           const char* line3);

#ifdef __cplusplus
}
#endif

#endif
