/* Shared types for the top-screen gameplay HUD.
 *
 * The top screen is 400x240 logical pixels.  It stays focused on the world:
 * crosshair, interaction prompt, compact status, damage feedback,
 * notifications, dialogue and optional world markers.  Detailed inventory,
 * stats, quests and map content stay on the lower-screen Pip-Boy.
 *
 * Everything here is platform-neutral so the logic modules can be built and
 * tested on a host with -DPIPBOY_HOST.
 */
#ifndef TOP_UI_TYPES_H
#define TOP_UI_TYPES_H

#include "pipboy_types.h"

#ifdef __cplusplus
extern "C" {
#endif

#define TOP_UI_SCREEN_W 400
#define TOP_UI_SCREEN_H 240
#define TOP_UI_SAFE_MARGIN 8

#define TOP_UI_NOTIFY_MAX 8
#define TOP_UI_NOTIFY_TEXT 64
#define TOP_UI_DAMAGE_MAX 8
#define TOP_UI_MARKER_MAX 24
#define TOP_UI_DIALOGUE_CHOICES 4
#define TOP_UI_DIALOGUE_LINES 3
#define TOP_UI_LABEL_MAX 48
#define TOP_UI_ACTION_MAX 32

/* Crosshair states.  The state is derived from the existing interaction ray,
 * never from a second world query. */
typedef enum TopInteractionKind
{
    TOP_INTERACT_NONE = 0,
    TOP_INTERACT_DOOR,
    TOP_INTERACT_ACTOR,
    TOP_INTERACT_CONTAINER,
    TOP_INTERACT_ITEM,
    TOP_INTERACT_TERMINAL,
    TOP_INTERACT_UNKNOWN
} TopInteractionKind;

typedef struct TopInteraction
{
    TopInteractionKind kind;
    u32 reference_id;
    bool available;
    bool locked;
    /* Extension: an actor may be hostile; the renderer only needs the state. */
    bool hostile;
    char label[TOP_UI_LABEL_MAX];
    char action[TOP_UI_ACTION_MAX];
} TopInteraction;

typedef struct TopDamageEvent
{
    u32 frame;
    int amount;
    float direction_angle;   /* world-space angle of the damage source */
    bool critical;
    bool radiation;
} TopDamageEvent;

/* Marker kinds.  The numeric values are stable (save files / callers). */
enum
{
    TOP_MARKER_QUEST = 0,
    TOP_MARKER_DOOR = 1,
    TOP_MARKER_LOCATION = 2,
    TOP_MARKER_NPC = 3,
    TOP_MARKER_LOOT = 4,
    TOP_MARKER_TRANSITION = 5
};

typedef struct WorldMarker
{
    u32 id;
    float world_position[3];
    u32 kind;
    u32 color;               /* 0 = use the theme colour for the kind */
    bool occlusion_test;     /* reserved: no depth read in stage 5 */
    bool show_distance;
    char label[32];
} WorldMarker;

typedef struct TopUiSnapshot
{
    int hp;
    int max_hp;
    int ap;
    int max_ap;
    int ammo_current;
    int ammo_reserve;
    int radiation;
    int weapon_condition;
    float game_hours;
    const char* location;
    const TopInteraction* interaction;
    /* Extended fields used by the compact status and world markers. */
    const char* weapon_name;
    const char* ammo_type;
    bool crouched;
    bool running;
    bool has_effect;
    const char* effect_name;
    float eye[3];
    float camera_yaw;        /* radians, same convention as player.yaw */
    float camera_pitch;      /* radians */
} TopUiSnapshot;

typedef struct TopUiMetrics
{
    u32 update_us;
    u32 draw_us;
    u32 text_glyphs;
    u32 quads;
    u32 markers;
    u32 markers_skipped;
    u32 notifications;
    u32 allocations;
    int overlay;             /* 0 live, 1 dialogue, 2 paused, 3 transition */
    u32 frames;
} TopUiMetrics;

#ifdef __cplusplus
}
#endif

#endif
