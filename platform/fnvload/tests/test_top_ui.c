/* Host unit tests for the platform-neutral top-screen HUD logic.
 *
 *   make -C platform/fnvload/tests run
 */
#include <math.h>
#include <stdio.h>
#include <string.h>

#include "game_pause.h"
#include "pipboy_types.h"
#include "top_ui.h"
#include "top_ui_crosshair.h"
#include "top_ui_dialogue.h"
#include "top_ui_feedback.h"
#include "top_ui_fps.h"
#include "top_ui_markers.h"
#include "top_ui_prompt.h"
#include "top_ui_status.h"
#include "top_ui_text.h"
#include "top_ui_theme.h"

static int s_failures;
static int s_checks;

#define CHECK(cond) do { \
    ++s_checks; \
    if (!(cond)) { \
        ++s_failures; \
        printf("FAIL %s:%d: %s\n", __FILE__, __LINE__, #cond); \
    } \
} while (0)

static void interaction(TopInteraction* in, TopInteractionKind kind,
                        bool available, bool locked)
{
    memset(in, 0, sizeof *in);
    in->kind = kind;
    in->available = available;
    in->locked = locked;
}

static void test_crosshair_states(void)
{
    TopInteraction in;
    CHECK(top_crosshair_desired(NULL) == TOP_CROSS_NEUTRAL);
    interaction(&in, TOP_INTERACT_NONE, false, false);
    CHECK(top_crosshair_desired(&in) == TOP_CROSS_NEUTRAL);
    interaction(&in, TOP_INTERACT_DOOR, true, false);
    CHECK(top_crosshair_desired(&in) == TOP_CROSS_DOOR);
    interaction(&in, TOP_INTERACT_DOOR, true, true);
    CHECK(top_crosshair_desired(&in) == TOP_CROSS_LOCKED);
    interaction(&in, TOP_INTERACT_ACTOR, true, false);
    CHECK(top_crosshair_desired(&in) == TOP_CROSS_ACTOR);
    in.hostile = true;
    CHECK(top_crosshair_desired(&in) == TOP_CROSS_HOSTILE);
    interaction(&in, TOP_INTERACT_ITEM, true, false);
    CHECK(top_crosshair_desired(&in) == TOP_CROSS_ITEM);
    interaction(&in, TOP_INTERACT_CONTAINER, true, false);
    CHECK(top_crosshair_desired(&in) == TOP_CROSS_ITEM);
    interaction(&in, TOP_INTERACT_TERMINAL, true, false);
    CHECK(top_crosshair_desired(&in) == TOP_CROSS_TERMINAL);
    interaction(&in, TOP_INTERACT_UNKNOWN, true, false);
    CHECK(top_crosshair_desired(&in) == TOP_CROSS_INTERACTABLE);
    interaction(&in, TOP_INTERACT_DOOR, false, false);
    CHECK(top_crosshair_desired(&in) == TOP_CROSS_NEUTRAL);
}

static void test_crosshair_debounce(void)
{
    TopCrosshair c;
    TopInteraction door, none;
    int i;
    top_crosshair_reset(&c);
    interaction(&door, TOP_INTERACT_DOOR, true, false);
    interaction(&none, TOP_INTERACT_NONE, false, false);
    CHECK(top_crosshair_state(&c) == TOP_CROSS_NEUTRAL);
    for (i = 0; i < TOP_UI_CROSSHAIR_DEBOUNCE - 1; ++i)
        top_crosshair_update(&c, &door);
    CHECK(top_crosshair_state(&c) == TOP_CROSS_NEUTRAL);
    top_crosshair_update(&c, &door);
    CHECK(top_crosshair_state(&c) == TOP_CROSS_DOOR);
    /* A ray that alternates between two nearby objects must not flicker. */
    for (i = 0; i < 20; ++i)
        top_crosshair_update(&c, (i & 1) ? &none : &door);
    CHECK(top_crosshair_state(&c) == TOP_CROSS_DOOR);
    for (i = 0; i < TOP_UI_CROSSHAIR_DEBOUNCE; ++i)
        top_crosshair_update(&c, &none);
    CHECK(top_crosshair_state(&c) == TOP_CROSS_NEUTRAL);
}

static void test_prompt_generation(void)
{
    TopInteraction in;
    char buf[128];
    interaction(&in, TOP_INTERACT_DOOR, true, false);
    snprintf(in.label, sizeof in.label, "DOOR");
    snprintf(in.action, sizeof in.action, "OPEN");
    CHECK(top_prompt_build(&in, buf, sizeof buf));
    CHECK(strcmp(buf, "A  OPEN DOOR") == 0);
    in.locked = true;
    CHECK(top_prompt_build_body(&in, buf, sizeof buf));
    CHECK(strcmp(buf, "LOCKED") == 0);
    CHECK(top_prompt_build(&in, buf, sizeof buf));
    CHECK(strcmp(buf, "LOCKED") == 0);
    interaction(&in, TOP_INTERACT_ITEM, true, false);
    snprintf(in.label, sizeof in.label, "10MM PISTOL");
    snprintf(in.action, sizeof in.action, "TAKE");
    CHECK(top_prompt_build(&in, buf, sizeof buf));
    CHECK(strcmp(buf, "A  TAKE 10MM PISTOL") == 0);
    interaction(&in, TOP_INTERACT_TERMINAL, true, false);
    CHECK(top_prompt_build(&in, buf, sizeof buf));
    CHECK(strcmp(buf, "A  ACTIVATE TERMINAL") == 0);
    interaction(&in, TOP_INTERACT_ACTOR, true, false);
    CHECK(top_prompt_build(&in, buf, sizeof buf));
    CHECK(strcmp(buf, "A  TALK NPC") == 0);
    interaction(&in, TOP_INTERACT_DOOR, false, false);
    CHECK(!top_prompt_build(&in, buf, sizeof buf));
}

static void test_damage_direction(void)
{
    const float pi = 3.14159265359f;
    CHECK(fabsf(top_feedback_relative_angle(0.0f, 0.0f)) < 0.001f);
    CHECK(fabsf(top_feedback_relative_angle(pi * 0.5f, 0.0f) - pi * 0.5f) < 0.001f);
    CHECK(fabsf(top_feedback_relative_angle(0.0f, pi * 0.5f) + pi * 0.5f) < 0.001f);
    CHECK(fabsf(top_feedback_relative_angle(pi * 3.0f, 0.0f) - pi) < 0.001f);
    CHECK(fabsf(top_feedback_relative_angle(-pi * 3.0f, 0.0f) + pi) < 0.001f);
}

static void test_notifications(void)
{
    int i;
    top_feedback_reset();
    CHECK(top_feedback_count() == 0);
    top_feedback_push("FIRST", 0xFFFFFFFF, 5, 10);
    top_feedback_push("SECOND", 0xFFFFFFFF, 20, 10);
    CHECK(top_feedback_count() == 2);
    CHECK(strcmp(top_feedback_at(0)->text, "SECOND") == 0);
    CHECK(strcmp(top_feedback_at(1)->text, "FIRST") == 0);
    top_feedback_update(12);
    CHECK(top_feedback_count() == 2);
    top_feedback_update(16);
    CHECK(top_feedback_count() == 1);
    CHECK(strcmp(top_feedback_at(0)->text, "SECOND") == 0);
    top_feedback_update(31);
    CHECK(top_feedback_count() == 0);
    CHECK(top_feedback_at(0) == NULL);
    for (i = 0; i < TOP_UI_NOTIFY_MAX + 4; ++i)
        top_feedback_push("X", 0xFFFFFFFF, 100, 0);
    CHECK(top_feedback_count() == TOP_UI_NOTIFY_MAX);
}

static void test_damage_expiry(void)
{
    top_feedback_reset();
    top_feedback_damage(100, 10, 0.0f, false, false);
    CHECK(top_feedback_damage_count() == 1);
    top_feedback_damage_update(100 + TOP_UI_DAMAGE_LIFETIME - 1);
    CHECK(top_feedback_damage_count() == 1);
    top_feedback_damage_update(100 + TOP_UI_DAMAGE_LIFETIME);
    CHECK(top_feedback_damage_count() == 0);
    top_feedback_damage(0, 1, 0.0f, false, false);
    top_feedback_damage(0, 2, 0.0f, true, false);
    CHECK(top_feedback_damage_count() == 2);
    CHECK(top_feedback_damage_at(0)->amount == 2);
    CHECK(top_feedback_damage_at(1)->amount == 1);
}

static void test_text_wrap(void)
{
    char out[256];
    char* line;
    char copy[256];
    int n, lines = 0;
    const char* text = "THE QUICK BROWN FOX JUMPS OVER THE LAZY DOG";
    n = top_ui_text_wrap(text, 80.0f, 2, out, sizeof out, 4);
    CHECK(n > 0 && n <= 4);
    snprintf(copy, sizeof copy, "%s", out);
    line = copy;
    while (line && *line)
    {
        char* nl = strchr(line, '\n');
        size_t len = nl ? (size_t)(nl - line) : strlen(line);
        CHECK(len <= 10);
        ++lines;
        if (!nl)
            break;
        line = nl + 1;
    }
    CHECK(lines == n);
    n = top_ui_text_wrap("AAAAAAAAAAAAAAAAAAAA", 40.0f, 2, out, sizeof out, 2);
    CHECK(n == 2);
    CHECK(strcmp(out, "AA\nAA") == 0);
    CHECK(top_ui_text_width("A", 2) == 18);
    CHECK(top_ui_text_width("ABC", 2) == 50);
    CHECK(top_ui_text_line_height(2) == 32);
}

static void test_marker_projection(void)
{
    float eye[3] = { 0.0f, 0.0f, 0.0f };
    WorldMarker m;
    TopMarkerProjection p;
    float cx, cy;
    memset(&m, 0, sizeof m);
    m.world_position[0] = 100.0f;
    CHECK(top_markers_project(&m, eye, 0.0f, 0.0f, 1000.0f, &p));
    CHECK(p.visible);
    CHECK(p.on_screen);
    CHECK(fabsf(p.x - 200.0f) < 0.5f);
    CHECK(fabsf(p.y - 120.0f) < 0.5f);
    CHECK(fabsf(p.distance - 100.0f) < 0.01f);

    m.world_position[0] = -100.0f;
    CHECK(!top_markers_project(&m, eye, 0.0f, 0.0f, 1000.0f, &p));

    m.world_position[0] = 100.0f;
    m.world_position[1] = -100.0f;   /* player right for yaw 0 is -Y */
    CHECK(top_markers_project(&m, eye, 0.0f, 0.0f, 1000.0f, &p));
    CHECK(p.x > 200.0f);
    m.world_position[1] = 100.0f;    /* left */
    CHECK(top_markers_project(&m, eye, 0.0f, 0.0f, 1000.0f, &p));
    CHECK(p.x < 200.0f);

    m.world_position[0] = 100.0f;
    m.world_position[1] = 1000.0f;
    CHECK(top_markers_project(&m, eye, 0.0f, 0.0f, 5000.0f, &p));
    CHECK(!p.on_screen);
    top_markers_clamp(p.x, p.y, &cx, &cy);
    CHECK(cx >= 0.0f && cx <= (float)TOP_UI_SCREEN_W);
    CHECK(cy >= 0.0f && cy <= (float)TOP_UI_SCREEN_H);

    m.world_position[1] = 0.0f;
    m.world_position[0] = 10000.0f;
    CHECK(!top_markers_project(&m, eye, 0.0f, 0.0f, 6000.0f, &p));
}

static void test_marker_limit(void)
{
    WorldMarker m;
    int i;
    top_markers_reset();
    memset(&m, 0, sizeof m);
    for (i = 0; i < TOP_UI_MARKER_MAX + 5; ++i)
    {
        m.id = (u32)i;
        top_markers_add(&m);
    }
    CHECK(top_markers_count() == TOP_UI_MARKER_MAX);
    CHECK(top_markers_at(TOP_UI_MARKER_MAX) == NULL);
    top_markers_clear();
    CHECK(top_markers_count() == 0);
}

static void test_pause_and_dialogue(void)
{
    static const char* lines[] = { "HELLO" };
    static const char* choices[] = { "YES", "NO" };
    game_pause_reset();
    top_dialogue_reset();
    CHECK(!top_dialogue_active());
    top_dialogue_open("TEST", lines, 1, choices, 2, true);
    CHECK(top_dialogue_active());
    CHECK(game_is_paused());
    CHECK(game_pause_reason() == PIPBOY_PAUSE_DIALOGUE);
    CHECK(game_pause_depth(PIPBOY_PAUSE_DIALOGUE) == 1);
    CHECK(top_dialogue_input(KEY_DDOWN) == TOP_DIALOGUE_NONE);
    CHECK(top_dialogue_selected() == 1);
    CHECK(top_dialogue_input(KEY_DUP) == TOP_DIALOGUE_NONE);
    CHECK(top_dialogue_selected() == 0);
    CHECK(top_dialogue_input(KEY_A) == TOP_DIALOGUE_CONFIRM);
    CHECK(top_dialogue_active());
    CHECK(top_dialogue_input(KEY_B) == TOP_DIALOGUE_CLOSED);
    CHECK(!top_dialogue_active());
    CHECK(!game_is_paused());
    CHECK(game_pause_depth(PIPBOY_PAUSE_DIALOGUE) == 0);

    top_dialogue_open("TEST", lines, 1, choices, 2, false);
    CHECK(top_dialogue_active());
    CHECK(!game_is_paused());
    top_dialogue_close();
    CHECK(!top_dialogue_active());
}

static void test_theme_serialization(void)
{
    TopUiTheme t = *top_ui_theme_default();
    TopUiTheme out;
    char buf[512];
    int n;
    t.primary = 0x12345678u;
    t.primary_bright = 0x87654321u;
    t.secondary = 0x10203040u;
    t.warning = 0x50607080u;
    t.critical = 0x90A0B0C0u;
    t.hostile = 0xD0E0F000u;
    t.friendly = 0x0A0B0C0Du;
    t.panel = 0x11223344u;
    t.panel_alpha = 99;
    t.text_dim = 0x55667788u;
    n = top_ui_theme_serialize(&t, buf, sizeof buf);
    CHECK(n > 0);
    CHECK(top_ui_theme_parse(&out, buf));
    CHECK(out.primary == t.primary);
    CHECK(out.primary_bright == t.primary_bright);
    CHECK(out.secondary == t.secondary);
    CHECK(out.warning == t.warning);
    CHECK(out.critical == t.critical);
    CHECK(out.hostile == t.hostile);
    CHECK(out.friendly == t.friendly);
    CHECK(out.panel == t.panel);
    CHECK(out.panel_alpha == t.panel_alpha);
    CHECK(out.text_dim == t.text_dim);
    CHECK(!top_ui_theme_parse(&out, "NOT A THEME"));
    CHECK(!top_ui_theme_parse(&out, "TOPUI 2\nprimary=1\n"));
}

static void test_snapshot_copy(void)
{
    TopUiSnapshot s;
    TopInteraction in;
    const TopUiSnapshot* out;
    top_ui_init();
    memset(&s, 0, sizeof s);
    s.hp = 75;
    s.max_hp = 100;
    s.ap = 25;
    s.max_ap = 50;
    s.ammo_current = 12;
    s.ammo_reserve = 48;
    s.radiation = 200;
    s.weapon_condition = 87;
    s.game_hours = 9.5f;
    s.location = "TEST CELL";
    s.weapon_name = "10MM PISTOL";
    s.ammo_type = "10MM";
    s.crouched = true;
    s.has_effect = true;
    s.effect_name = "WELL RESTED";
    s.eye[0] = 1.0f;
    s.eye[1] = 2.0f;
    s.eye[2] = 3.0f;
    s.camera_yaw = 0.5f;
    s.camera_pitch = -0.1f;
    memset(&in, 0, sizeof in);
    in.kind = TOP_INTERACT_DOOR;
    in.available = true;
    snprintf(in.label, sizeof in.label, "DOOR");
    snprintf(in.action, sizeof in.action, "OPEN");
    s.interaction = &in;
    top_ui_set_snapshot(&s);
    out = top_ui_snapshot();
    CHECK(out->hp == 75);
    CHECK(out->max_hp == 100);
    CHECK(out->ammo_current == 12);
    CHECK(out->crouched);
    CHECK(strcmp(out->location, "TEST CELL") == 0);
    CHECK(strcmp(out->weapon_name, "10MM PISTOL") == 0);
    CHECK(strcmp(out->effect_name, "WELL RESTED") == 0);
    CHECK(out->location != s.location);
    CHECK(out->weapon_name != s.weapon_name);
    CHECK(out->interaction != NULL);
    CHECK(out->interaction->kind == TOP_INTERACT_DOOR);
    CHECK(strcmp(out->interaction->label, "DOOR") == 0);
    CHECK(out->camera_yaw > 0.49f && out->camera_yaw < 0.51f);
    top_ui_shutdown();
}

static void test_status_helpers(void)
{
    TopUiTheme th = *top_ui_theme_default();
    CHECK(top_status_hp_color(100, 100, &th) == th.primary);
    CHECK(top_status_hp_color(40, 100, &th) == th.warning);
    CHECK(top_status_hp_color(20, 100, &th) == th.critical);
    CHECK(top_status_ammo_low(0, 0));
    CHECK(top_status_ammo_low(2, 0));
    CHECK(!top_status_ammo_low(10, 0));
    CHECK(top_status_critical(25, 100));
    CHECK(!top_status_critical(26, 100));
}

static void test_draw_and_fade(void)
{
    top_ui_init();
    top_ui_set_fade(-1.0f);
    CHECK(top_ui_fade() == 0.0f);
    top_ui_set_fade(2.0f);
    CHECK(top_ui_fade() == 1.0f);
    top_ui_set_fade(0.5f);
    CHECK(fabsf(top_ui_fade() - 0.5f) < 0.001f);

    top_ui_open_demo_dialogue();
    CHECK(top_ui_dialogue_active());
    top_ui_draw();
    CHECK(top_ui_metrics()->quads > 0);
    CHECK(top_ui_metrics()->overlay == 1);
    top_ui_update_input(KEY_DDOWN, 0);
    top_ui_update_input(KEY_A, 0);
    CHECK(!top_ui_dialogue_active());
    CHECK(!game_is_paused());

    top_ui_draw_transition(10);
    CHECK(top_ui_metrics()->quads > 0);
    CHECK(top_ui_metrics()->overlay == 3);
    top_ui_shutdown();
}

static void test_fps_readout(void)
{
    int i;
    top_ui_fps_reset();
    CHECK(top_ui_fps_value() == 0);         /* nothing drawn before a sample */

    top_ui_fps_sample(1.0f / 30.0f);
    CHECK(top_ui_fps_value() == 30);

    /* A steady 60 Hz stream converges on 60 and stays there. */
    for (i = 0; i < 200; ++i)
        top_ui_fps_sample(1.0f / 60.0f);
    CHECK(top_ui_fps_value() == 60);

    /* Paused frames and load hitches must not move the average. */
    top_ui_fps_sample(0.0f);
    top_ui_fps_sample(-1.0f);
    top_ui_fps_sample(2.0f);
    CHECK(top_ui_fps_value() == 60);

    /* A real drop is visible within a few frames and settles on the new rate. */
    for (i = 0; i < 20; ++i)
        top_ui_fps_sample(1.0f / 20.0f);
    CHECK(top_ui_fps_value() < 30);         /* already well below 60 */
    for (i = 0; i < 40; ++i)
        top_ui_fps_sample(1.0f / 20.0f);
    CHECK(top_ui_fps_value() == 20);

    /* top_ui_update feeds the sampler, so the HUD needs no extra plumbing. */
    top_ui_init();
    top_ui_update(1.0f / 25.0f, 1);
    CHECK(top_ui_fps_value() == 25);
    top_ui_shutdown();
}

static void test_fps_draws_digits(void)
{
    u32 base, with_fps;
    top_ui_init();
    top_ui_draw();
    base = top_ui_metrics()->text_glyphs;
    top_ui_update(1.0f / 25.0f, 1);
    top_ui_draw();
    with_fps = top_ui_metrics()->text_glyphs;
    /* "25" is two glyphs, drawn twice for the drop shadow.  Nothing else
     * changed between the two frames. */
    CHECK(with_fps == base + 4);
    top_ui_shutdown();
}

static void test_warning_queue(void)
{
    TopUiSnapshot s;
    top_ui_init();
    game_pause_reset();
    memset(&s, 0, sizeof s);
    s.hp = 20;
    s.max_hp = 100;
    s.weapon_condition = 100;
    top_ui_set_snapshot(&s);
    top_ui_update(0.016f, 1);
    top_ui_check_warnings(&s, 1);
    CHECK(top_feedback_count() == 1);
    CHECK(strcmp(top_feedback_at(0)->text, "LOW HEALTH") == 0);
    top_ui_update(0.016f, 2);
    top_ui_check_warnings(&s, 2);       /* throttled */
    CHECK(top_feedback_count() == 1);
    top_ui_update(0.016f, 700);
    top_ui_check_warnings(&s, 700);     /* throttle expires */
    CHECK(top_feedback_count() >= 1);
    top_ui_shutdown();
}

int main(void)
{
    test_crosshair_states();
    test_crosshair_debounce();
    test_prompt_generation();
    test_damage_direction();
    test_notifications();
    test_damage_expiry();
    test_text_wrap();
    test_marker_projection();
    test_marker_limit();
    test_pause_and_dialogue();
    test_theme_serialization();
    test_snapshot_copy();
    test_status_helpers();
    test_draw_and_fade();
    test_fps_readout();
    test_fps_draws_digits();
    test_warning_queue();
    printf("%d checks, %d failed\n", s_checks, s_failures);
    return s_failures ? 1 : 0;
}
