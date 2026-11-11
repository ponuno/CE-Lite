/* Host preview for the top-screen HUD.
 *
 *   cc -DTOP_UI_PREVIEW -DPIPBOY_HOST ... -o preview_top
 *   ./preview_top hud.ppm
 *
 * The real HUD is drawn by the GPU; this mirrors the same primitives and the
 * generated font/icon alpha atlases into a 400x240 RGBA buffer. */

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "top_ui.h"
#include "top_ui_draw.h"
#include "top_ui_theme.h"

void plat_log(const char* fmt, ...) { (void)fmt; }
unsigned long long os_ticks(void) { return 0; }
unsigned long long os_tick_freq(void) { return 0; }

int main(int argc, char** argv)
{
    TopUiSnapshot snap;
    TopInteraction inter;
    const u32* px;
    FILE* f;
    const char* out = argc > 1 ? argv[1] : "hud.ppm";

    memset(&snap, 0, sizeof snap);
    memset(&inter, 0, sizeof inter);
    snap.hp = 100; snap.max_hp = 100;
    snap.ap = 50; snap.max_ap = 100;
    snap.ammo_current = 24; snap.ammo_reserve = 120;
    snap.weapon_name = "10MM PISTOL";
    snap.ammo_type = "10MM";
    snap.weapon_condition = 87;
    snap.location = "GOODSPRINGS";
    snap.game_hours = 1.0f + 1.0f / 60.0f;
    snap.camera_yaw = 0.0f;
    snap.camera_pitch = 0.0f;
    snap.crouched = false;

    top_ui_init();
    top_ui_set_snapshot(&snap);
    inter.kind = TOP_INTERACT_DOOR;
    inter.available = true;
    snprintf(inter.label, sizeof inter.label, "DOOR");
    inter.action[0] = 0;
    top_ui_set_interaction(&inter);
    top_ui_update(0.0f, 0);
    top_ui_draw();

    px = top_ui_draw_pixels();
    f = fopen(out, "wb");
    if (!f)
        return 1;
    fprintf(f, "P3\n400 240\n255\n");
    for (int y = 0; y < 240; ++y)
        for (int x = 0; x < 400; ++x)
        {
            u32 c = px[y * 400 + x];
            fprintf(f, "%d %d %d\n", (c >> 16) & 0xFF, (c >> 8) & 0xFF,
                    c & 0xFF);
        }
    fclose(f);
    return 0;
}
