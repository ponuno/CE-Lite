/* Top-screen gameplay HUD orchestration. */

#include <stdio.h>
#include <string.h>

#include "top_ui.h"
#include "top_ui_assets.h"
#include "top_ui_crosshair.h"
#include "top_ui_dialogue.h"
#include "top_ui_draw.h"
#include "top_ui_feedback.h"
#include "top_ui_fps.h"
#include "top_ui_markers.h"
#include "top_ui_prompt.h"
#include "top_ui_status.h"
#include "top_ui_text.h"
#include "game_pause.h"
#include "pipboy_theme.h"

#ifdef __3DS__
#include <3ds.h>
#include "plat.h"
#endif

static bool s_initialized;
static TopUiSnapshot s_snap;
static TopInteraction s_interaction;
static TopCrosshair s_crosshair;
static TopUiMetrics s_metrics;
static u32 s_frame;
static u32 s_hit_frame;
static bool s_hit_critical;
static u32 s_last_warning_frame;
static float s_fade;
static bool s_debug;
static bool s_crosshair_enabled;

static char s_location[48];
static char s_weapon[32];
static char s_ammo[16];
static char s_effect[32];

static int s_demo_node;
static bool s_demo_active;

static void copy_string(char* dst, size_t size, const char* src)
{
    if (!dst || size == 0)
        return;
    if (!src)
        src = "";
    snprintf(dst, size, "%s", src);
}

static void copy_interaction(TopInteraction* dst, const TopInteraction* src)
{
    if (!dst)
        return;
    memset(dst, 0, sizeof *dst);
    if (!src)
        return;
    *dst = *src;
    dst->label[sizeof dst->label - 1] = 0;
    dst->action[sizeof dst->action - 1] = 0;
}

bool top_ui_init(void)
{
    top_dialogue_close();
    memset(&s_snap, 0, sizeof s_snap);
    memset(&s_interaction, 0, sizeof s_interaction);
    memset(&s_metrics, 0, sizeof s_metrics);
    s_location[0] = 0;
    s_weapon[0] = 0;
    s_ammo[0] = 0;
    s_effect[0] = 0;
    s_snap.location = s_location;
    s_snap.weapon_name = s_weapon;
    s_snap.ammo_type = s_ammo;
    s_snap.effect_name = s_effect;
    s_snap.interaction = &s_interaction;
    s_snap.max_hp = 1;
    s_snap.max_ap = 1;
    s_frame = 0;
    s_hit_frame = 0;
    s_hit_critical = false;
    s_last_warning_frame = 0;
    s_fade = 0.0f;
    s_debug = false;
    s_crosshair_enabled = true;
    s_demo_node = 0;
    s_demo_active = false;
    top_crosshair_reset(&s_crosshair);
    top_feedback_reset();
    top_markers_reset();
    top_dialogue_reset();
    top_ui_fps_reset();
    top_ui_theme_apply_pipboy(pipboy_theme_id());
    s_initialized = true;
    return true;
}

void top_ui_shutdown(void)
{
    top_dialogue_close();
    top_feedback_reset();
    top_markers_reset();
    top_crosshair_reset(&s_crosshair);
    s_initialized = false;
}

void top_ui_set_interaction(const TopInteraction* interaction)
{
    copy_interaction(&s_interaction, interaction);
    s_snap.interaction = &s_interaction;
}

void top_ui_set_snapshot(const TopUiSnapshot* snap)
{
    if (!snap)
        return;
    s_snap.hp = snap->hp;
    s_snap.max_hp = snap->max_hp > 0 ? snap->max_hp : 1;
    s_snap.ap = snap->ap;
    s_snap.max_ap = snap->max_ap > 0 ? snap->max_ap : 1;
    s_snap.ammo_current = snap->ammo_current;
    s_snap.ammo_reserve = snap->ammo_reserve;
    s_snap.radiation = snap->radiation;
    s_snap.weapon_condition = snap->weapon_condition;
    s_snap.game_hours = snap->game_hours;
    s_snap.crouched = snap->crouched;
    s_snap.running = snap->running;
    s_snap.has_effect = snap->has_effect;
    s_snap.eye[0] = snap->eye[0];
    s_snap.eye[1] = snap->eye[1];
    s_snap.eye[2] = snap->eye[2];
    s_snap.camera_yaw = snap->camera_yaw;
    s_snap.camera_pitch = snap->camera_pitch;
    copy_string(s_location, sizeof s_location, snap->location);
    copy_string(s_weapon, sizeof s_weapon, snap->weapon_name);
    copy_string(s_ammo, sizeof s_ammo, snap->ammo_type);
    copy_string(s_effect, sizeof s_effect, snap->effect_name);
    s_snap.location = s_location;
    s_snap.weapon_name = s_weapon;
    s_snap.ammo_type = s_ammo;
    s_snap.effect_name = s_effect;
    if (snap->interaction)
        copy_interaction(&s_interaction, snap->interaction);
    s_snap.interaction = &s_interaction;
}

const TopUiSnapshot* top_ui_snapshot(void)
{
    return &s_snap;
}

void top_ui_notify(const char* text, u32 color, u32 frames)
{
    top_feedback_push(text, color, frames, s_frame);
}

void top_ui_damage(int amount, float world_angle, bool critical,
                   bool radiation)
{
    top_feedback_damage(s_frame, amount, world_angle, critical, radiation);
}

void top_ui_hitmarker(bool critical)
{
    s_hit_frame = s_frame;
    s_hit_critical = critical;
}

static void draw_hitmarker(const TopUiTheme* th)
{
    u32 color;
    float cx = (float)TOP_UI_SCREEN_W * 0.5f;
    float cy = (float)TOP_UI_SCREEN_H * 0.5f;
    u32 age;
    if (s_hit_frame == 0)
        return;
    age = s_frame - s_hit_frame;
    if (age >= 12u)
        return;
    color = s_hit_critical ? th->critical : th->primary_bright;
    /* Four short diagonal ticks, like the vanilla hit marker.  The marker
     * fades by shrinking instead of alpha blending. */
    top_ui_draw_rect(cx - 9.0f, cy - 9.0f, 4.0f, 2.0f, color);
    top_ui_draw_rect(cx + 5.0f, cy - 9.0f, 4.0f, 2.0f, color);
    top_ui_draw_rect(cx - 9.0f, cy + 7.0f, 4.0f, 2.0f, color);
    top_ui_draw_rect(cx + 5.0f, cy + 7.0f, 4.0f, 2.0f, color);
}

void top_ui_check_warnings(const TopUiSnapshot* snap, u32 frame)
{
    const TopUiTheme* th = top_ui_theme_current();
    if (!snap || game_is_paused())
        return;
    if (s_last_warning_frame != 0 &&
        (u32)(frame - s_last_warning_frame) < 600u)
        return;
    if (snap->max_hp > 0 && snap->hp * 4 <= snap->max_hp)
    {
        top_ui_notify("LOW HEALTH", th->critical, 150);
        s_last_warning_frame = frame;
    }
    else if (snap->ammo_current == 0 && snap->ammo_reserve == 0)
    {
        top_ui_notify("OUT OF AMMO", th->warning, 150);
        s_last_warning_frame = frame;
    }
    else if (snap->radiation > 500)
    {
        top_ui_notify("RADIATION WARNING", th->warning, 150);
        s_last_warning_frame = frame;
    }
    else if (snap->weapon_condition >= 0 && snap->weapon_condition < 25)
    {
        top_ui_notify("WEAPON CONDITION LOW", th->warning, 150);
        s_last_warning_frame = frame;
    }
}

static void demo_show(int node)
{
    static const char* lines0[] =
    {
        "YOU LOOK LIKE YOU'VE BEEN OUT IN THE WASTELAND."
    };
    static const char* choices0[] =
    {
        "WHO ARE YOU?",
        "GOODBYE"
    };
    static const char* lines1[] =
    {
        "JUST A TRAVELING MERCHANT. NEED SOMETHING?"
    };
    static const char* choices1[] =
    {
        "BACK",
        "GOODBYE"
    };
    s_demo_node = node;
    if (node == 0)
        top_dialogue_open("SUNSET SARSPARILLA", lines0, 1, choices0, 2, true);
    else
        top_dialogue_open("SUNSET SARSPARILLA", lines1, 1, choices1, 2, true);
}

void top_ui_open_demo_dialogue(void)
{
    s_demo_active = true;
    demo_show(0);
}

bool top_ui_dialogue_active(void)
{
    return top_dialogue_active();
}

void top_ui_update_input(u32 down, u32 held)
{
    (void)held;
    if (!s_initialized)
        return;
    if (!top_dialogue_active())
        return;
    {
        TopDialogueResult r = top_dialogue_input(down);
        if (r == TOP_DIALOGUE_CLOSED)
        {
            s_demo_active = false;
            return;
        }
        if (r == TOP_DIALOGUE_CONFIRM && s_demo_active)
        {
            int selected = top_dialogue_selected();
            if (s_demo_node == 0 && selected == 0)
                demo_show(1);
            else if (s_demo_node == 1 && selected == 0)
                demo_show(0);
            else
            {
                top_dialogue_close();
                s_demo_active = false;
            }
        }
    }
}

void top_ui_update(float dt, u32 frame)
{
    unsigned long long t0 = 0;
    unsigned long long freq = 0;
    if (!s_initialized)
        return;
#ifdef __3DS__
    t0 = os_ticks();
    freq = os_tick_freq();
#endif
    s_frame = frame;
    top_ui_fps_sample(dt);
    top_feedback_update(frame);
    top_crosshair_update(&s_crosshair, &s_interaction);
    s_metrics.frames = frame;
    s_metrics.notifications = (u32)top_feedback_count();
    s_metrics.markers = (u32)top_markers_count();
    s_metrics.allocations = 0;
#ifdef __3DS__
    s_metrics.update_us = freq ? (u32)((os_ticks() - t0) * 1000000ULL / freq) : 0;
#else
    (void)t0;
    (void)freq;
    s_metrics.update_us = 0;
#endif
}

void top_ui_set_fade(float alpha)
{
    if (alpha < 0.0f) alpha = 0.0f;
    if (alpha > 1.0f) alpha = 1.0f;
    s_fade = alpha;
}

float top_ui_fade(void)
{
    return s_fade;
}

void top_ui_set_debug(bool on)
{
    s_debug = on;
}

bool top_ui_debug(void)
{
    return s_debug;
}

void top_ui_set_crosshair_enabled(bool on)
{
    s_crosshair_enabled = on;
}

void top_ui_set_markers(const WorldMarker* markers, int count)
{
    int i;
    top_markers_clear();
    if (!markers || count <= 0)
        return;
    if (count > TOP_UI_MARKER_MAX)
        count = TOP_UI_MARKER_MAX;
    for (i = 0; i < count; ++i)
        top_markers_add(&markers[i]);
}

void top_ui_clear_markers(void)
{
    top_markers_clear();
}

const TopUiMetrics* top_ui_metrics(void)
{
    return &s_metrics;
}

static void draw_prompt(const TopUiTheme* th)
{
    char body[96];
    char line[128];
    float w, x;
    bool locked;
    if (!top_prompt_build_body(&s_interaction, body, sizeof body))
        return;
    locked = s_interaction.locked;
    if (locked)
        snprintf(line, sizeof line, "LOCKED");
    else
        snprintf(line, sizeof line, "[A] %s", body);
    w = (float)top_ui_text_width(line, 1);
    if (w > 360.0f)
        w = 360.0f;
    x = ((float)TOP_UI_SCREEN_W - w) * 0.5f;
    /* Drop shadow only: the vanilla prompt has no panel. */
    top_ui_text_draw(line, x + 1.0f, 189.0f, 1, 0x000000C0);
    top_ui_text_draw(line, x, 188.0f, 1,
                     locked ? th->warning : th->primary_bright);
}

static void draw_tip(const TopUiTheme* th)
{
    static const char* tip =
        "HOLD AND RELEASE [A] TO THROW GRENADES AND MINES.";
    /* The vanilla HUD shows short tutorial cards in the upper-left corner. */
    if (s_frame > 360u || top_dialogue_active())
        return;
    top_ui_draw_rect(8.0f, 8.0f, 212.0f, 66.0f, top_ui_theme_panel(th));
    top_ui_draw_frame(8.0f, 8.0f, 212.0f, 66.0f, th->secondary);
    top_ui_assets_draw_icon(UI_ICON_VAULTBOY, 12.0f, 14.0f, 44.0f, 44.0f,
                            th->primary);
    top_ui_text_draw_wrapped(tip, 58.0f, 14.0f, 154.0f, 4, 1, th->primary);
}

static void draw_debug(const TopUiTheme* th)
{
    top_ui_draw_rect(6, 70, 320, 54, top_ui_theme_panel(th));
    top_ui_draw_frame(6, 70, 320, 54, th->secondary);
    top_ui_text_drawf(10, 73, 1, th->primary,
                      "TOP UI UPD %u US  DRAW %u US  Q %u  GLYPH %u",
                      s_metrics.update_us, s_metrics.draw_us,
                      s_metrics.quads, s_metrics.text_glyphs);
    top_ui_text_drawf(10, 86, 1, th->text_dim,
                      "MARKERS %u/%u  NOTIFY %u  OVERLAY %d  ALLOC 0",
                      s_metrics.markers, s_metrics.markers_skipped,
                      s_metrics.notifications, s_metrics.overlay);
    top_ui_text_drawf(10, 102, 1, th->text_dim,
                      "STATE %d  PAUSE %d  FADE %d%%",
                      (int)top_crosshair_state(&s_crosshair),
                      (int)game_pause_reason(), (int)(s_fade * 100.0f));
}

void top_ui_draw(void)
{
    const TopUiTheme* th;
    unsigned long long t0 = 0;
    unsigned long long freq = 0;
    bool dialogue;
    bool paused;
    int overlay;
    if (!s_initialized)
        return;
#ifdef __3DS__
    t0 = os_ticks();
    freq = os_tick_freq();
#endif
    th = top_ui_theme_current();
    dialogue = top_dialogue_active();
    paused = game_is_paused();
    overlay = dialogue ? 1 : (paused ? 2 : 0);
    s_metrics.overlay = overlay;

    top_ui_draw_begin();

    if (overlay == 2)
    {
        s_metrics.markers = 0;
        s_metrics.markers_skipped = 0;
        top_ui_draw_rect(0, 0, (float)TOP_UI_SCREEN_W, (float)TOP_UI_SCREEN_H,
                         0x00000090);
        top_ui_text_draw_center("PAUSED", (float)TOP_UI_SCREEN_W * 0.5f,
                                112.0f, 2, th->primary_bright);
        top_ui_text_draw_center("PIP-BOY ACTIVE ON LOWER SCREEN",
                                (float)TOP_UI_SCREEN_W * 0.5f, 130.0f, 1,
                                th->text_dim);
    }
    else
    {
        int skipped = top_markers_draw(th, s_snap.eye, s_snap.camera_yaw,
                                       s_snap.camera_pitch);
        s_metrics.markers = (u32)top_markers_count();
        s_metrics.markers_skipped = (u32)skipped;

        if (!dialogue)
        {
            if (s_crosshair_enabled)
                top_ui_assets_draw_crosshair(top_crosshair_state(&s_crosshair),
                                             (float)TOP_UI_SCREEN_W * 0.5f,
                                             (float)TOP_UI_SCREEN_H * 0.5f,
                                             th);
            draw_hitmarker(th);
            draw_prompt(th);
        }
        top_status_draw(&s_snap, th, s_frame);
        draw_tip(th);
        top_feedback_draw(th, s_snap.camera_yaw, s_frame);
        if (dialogue)
            top_dialogue_draw(top_dialogue(), th, s_frame);
    }

    if (s_fade > 0.0f)
        top_ui_draw_rect(0, 0, (float)TOP_UI_SCREEN_W, (float)TOP_UI_SCREEN_H,
                         0x00000000u | (u32)(s_fade * 255.0f));

    top_ui_fps_draw(th);

    if (s_debug)
        draw_debug(th);

    top_ui_draw_end();

    s_metrics.quads = top_ui_draw_quads();
    s_metrics.text_glyphs = top_ui_draw_glyphs();
#ifdef __3DS__
    s_metrics.draw_us = freq ? (u32)((os_ticks() - t0) * 1000000ULL / freq) : 0;
#else
    (void)t0;
    (void)freq;
    s_metrics.draw_us = 0;
#endif
}

void top_ui_draw_transition(u32 frame)
{
    const TopUiTheme* th = top_ui_theme_current();
    float f;
    top_ui_draw_begin();
    top_ui_draw_rect(0, 0, (float)TOP_UI_SCREEN_W, (float)TOP_UI_SCREEN_H,
                     0x000000FF);
    top_ui_text_draw_center("LOADING", (float)TOP_UI_SCREEN_W * 0.5f,
                            108.0f, 2, th->primary_bright);
    f = (float)(frame % 60u) / 60.0f;
    top_ui_draw_bar(150.0f, 130.0f, 100.0f, 3.0f, f, th->primary,
                    th->secondary);
    top_ui_draw_end();
    s_metrics.overlay = 3;
    s_metrics.quads = top_ui_draw_quads();
    s_metrics.text_glyphs = top_ui_draw_glyphs();
}

/* Tips shown under the bar, as in the original loading screens.  Kept short
 * so they fit one line at scale 1 in the 400 px top screen. */
static const char* const s_loading_tips[] =
{
    "THE PIP-BOY MAP MARKS EVERY PLACE YOU DISCOVER",
    "CROUCHING MAKES YOU HARDER TO SEE AND HEAR",
    "AIM FOR THE HEAD TO STAGGER A CLOSE TARGET",
    "REPAIR YOUR GEAR BEFORE ITS CONDITION FALLS",
    "DRINKING WATER CLEANS RADIATION SLOWLY",
    "VATS SPENDS ACTION POINTS, NOT AMMUNITION",
    "SLEEPING IN A BED GIVES YOU THE WELL RESTED BONUS",
    "HOLD THE RUN BUTTON TO SPRINT AND DRAIN AP",
};
#define TOP_UI_LOADING_TIP_COUNT \
    ((int)(sizeof s_loading_tips / sizeof s_loading_tips[0]))

void top_ui_draw_loading(const char* title, const char* status, float progress,
                         u32 frame)
{
    const TopUiTheme* th = top_ui_theme_current();
    float cx = (float)TOP_UI_SCREEN_W * 0.5f;
    float bar_x = 100.0f, bar_y = 128.0f, bar_w = 200.0f;
    int tip;
    if (progress < 0.0f) progress = 0.0f;
    if (progress > 1.0f) progress = 1.0f;

    top_ui_draw_begin();
    top_ui_draw_rect(0, 0, (float)TOP_UI_SCREEN_W, (float)TOP_UI_SCREEN_H,
                     0x000000FF);

    /* Title block: a hairline above and below, like the vanilla headers. */
    top_ui_text_draw_center(title && title[0] ? title : "LOADING", cx, 92.0f,
                            2, th->primary_bright);
    top_ui_draw_hline(bar_x, 112.0f, bar_w, th->secondary);

    top_ui_draw_bar(bar_x, bar_y, bar_w, 4.0f, progress, th->primary,
                    th->secondary);
    /* A travelling highlight proves the loader is alive even when a single
     * cell takes several seconds to come off the SD card. */
    {
        float sweep = (float)(frame % 90u) / 90.0f;
        float sx = bar_x + (bar_w - 24.0f) * sweep;
        top_ui_draw_rect(sx, bar_y, 24.0f, 4.0f, th->primary_bright);
    }

    if (status && status[0])
        top_ui_text_draw_center(status, cx, 140.0f, 1, th->text_dim);

    tip = (int)((frame / 240u) % (u32)TOP_UI_LOADING_TIP_COUNT);
    top_ui_text_draw_center(s_loading_tips[tip], cx, 196.0f, 1,
                            th->text_dim);
    top_ui_draw_hline(bar_x, 186.0f, bar_w, th->secondary);

    top_ui_draw_end();
    s_metrics.overlay = 5;
    s_metrics.quads = top_ui_draw_quads();
    s_metrics.text_glyphs = top_ui_draw_glyphs();
}
