/* Bottom-screen HUD for the stage 5 vertical slice.
 *
 * M6 keeps the playable information on top (health/AP/ammo placeholders, FPS,
 * door prompt) and puts the streaming/collision counters behind the L debug
 * toggle.  START opens a small pause menu instead of quitting immediately. */

#include <3ds.h>
#include <stdio.h>
#include <math.h>

#include "hud.h"

static bool s_debug = true;

void hud_init(void)
{
    consoleInit(GFX_BOTTOM, NULL);
    consoleClear();
}

void hud_set_debug(bool enabled)
{
    s_debug = enabled;
}

bool hud_debug(void)
{
    return s_debug;
}

void hud_update(const float pos[3], float yaw_deg, bool grounded,
                bool crouched, bool running, int resident, int frames,
                float fps, unsigned linear_free, const char* prompt)
{
    consoleClear();
    printf("\x1b[1;1HSTAGE 5   FPS %.1f\n", fps);
    printf("HP 100   AP 0   AMMO --\n");
    if (s_debug)
    {
        printf("\npos  %.0f %.0f %.0f\n", pos[0], pos[1], pos[2]);
        printf("yaw  %.0f  %s  %s  run %s\n", yaw_deg,
               grounded ? "ground" : "air",
               crouched ? "crouch" : "stand",
               running ? "on" : "off");
        printf("cell %d,%d   cells %d   frame %d\n",
               (int)floorf(pos[0] / 4096.0f),
               (int)floorf(pos[1] / 4096.0f), resident, frames);
        printf("linear free %u KiB\n", linear_free >> 10);
    }
    if (prompt && prompt[0])
        printf("\n%s\n", prompt);
    printf("\nSTART pause   L %s\n", s_debug ? "hide debug" : "debug");
}

void hud_pause(bool paused)
{
    consoleClear();
    if (!paused)
        return;
    printf("\x1b[1;1HPAUSED\n\n");
    printf("START  resume\n");
    printf("SELECT quit\n");
}
