/* Host preview for the lower-screen Pip-Boy renderer.
 *
 *   cc -DPIPBOY_HOST -Iplatform/fnvload ... -o preview_pipboy
 *   ./preview_pipboy stat.ppm
 *
 * Writes a 320x240 PPM (the framebuffer is rotated internally).  This is a
 * development aid, not part of the 3DS build. */

#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdarg.h>

#include "pipboy.h"
#include "pipboy_state.h"
#include "pipboy_theme.h"
#include "pipboy_settings.h"
#include "pipboy_inventory.h"
#include "pipboy_stat.h"
#include "pipboy_items.h"
#include "pipboy_data.h"
#include "pipboy_map.h"
#include "pipboy_notify.h"
#include "pipboy_draw.h"

static const char* g_out = "preview.ppm";
static int g_tab = 0;

/* Platform stubs so the render body links without libctru. */
void plat_log(const char* fmt, ...) { (void)fmt; }
unsigned long long os_ticks(void) { return 0; }
unsigned long long os_tick_freq(void) { return 0; }

static void put_pixel(FILE* f, int x, int y, const u8* fb)
{
    const u8* p = fb + ((size_t)x * 240 + (size_t)(239 - y)) * 3;
    fprintf(f, "%d %d %d\n", p[2], p[1], p[0]);
}

int main(int argc, char** argv)
{
    u8* fb;
    FILE* f;
    int x, y;
    static PipBoyEffect effects[2] = {
        { 1, "WELL RESTED", 10, true },
        { 2, "MINOR RADIATION", 5, true },
    };
    PipBoySnapshot snap;

    if (argc > 1) g_out = argv[1];
    if (argc > 2) g_tab = atoi(argv[2]);

    fb = calloc(240 * 320, 3);
    if (!fb) return 1;

    pipboy_state_reset();
    pipboy_notify_reset();
    pipboy_settings_load();
    pipboy_theme_set(PIPBOY_THEME_GREEN);
    pipboy_settings_mutable()->scanlines = 0;
    pipboy_settings_mutable()->flicker = 0;
    pipboy_inventory_set_ops(pipboy_inventory_placeholder());
    pipboy_stat_reset();
    pipboy_items_reset();
    pipboy_data_reset();
    pipboy_map_reset(NULL);

    memset(&snap, 0, sizeof snap);
    snap.level = 1;
    snap.hp = 100; snap.max_hp = 100;
    snap.ap = 50; snap.max_ap = 100;
    snap.xp = 0; snap.xp_next = 100;
    snap.radiation = 12;
    snap.condition = 87;
    snap.caps = 250;
    snap.ammo_current = 24;
    snap.ammo_reserve = 120;
    snap.weapon_name = "10MM PISTOL";
    snap.ammo_type = "10MM ROUND";
    snap.location = "GOODSPRINGS";
    snap.game_hours = 1.0f + 1.0f / 60.0f;
    snap.effects = effects;
    snap.effect_count = 2;
    snap.placeholder = false;
    for (int i = 0; i < 7; ++i) snap.special[i] = 5;
    snap.cell_gx = 0; snap.cell_gy = 0;

    pipboy_set_snapshot(&snap);
    pipboy_state_set_tab((PipBoyTab)g_tab);
    pipboy_render_frame(fb);

    f = fopen(g_out, "wb");
    if (!f) { free(fb); return 1; }
    fprintf(f, "P3\n320 240\n255\n");
    for (y = 0; y < 240; ++y)
        for (x = 0; x < 320; ++x)
            put_pixel(f, x, y, fb);
    fclose(f);
    free(fb);
    return 0;
}
