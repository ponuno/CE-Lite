/* Bottom-screen debug HUD for the stage 5 vertical slice. */

#include <3ds.h>
#include <stdio.h>
#include <math.h>

#include "hud.h"

void hud_init(void)
{
    consoleInit(GFX_BOTTOM, NULL);
    consoleClear();
}

void hud_update(const float pos[3], float yaw_deg, bool grounded,
                bool crouched, bool running, int resident, int frames,
                float fps, unsigned linear_free, const char* prompt)
{
    consoleClear();
    printf("\x1b[1;1HSTAGE 5  FPS %.1f  frame %d\n", fps, frames);
    printf("pos  %.0f %.0f %.0f\n", pos[0], pos[1], pos[2]);
    printf("yaw  %.0f  %s  %s\n", yaw_deg,
           grounded ? "ground" : "air", crouched ? "crouch" : "stand");
    printf("run  %s   cells %d\n", running ? "on" : "off", resident);
    printf("cell %d,%d\n", (int)floorf(pos[0] / 4096.0f),
           (int)floorf(pos[1] / 4096.0f));
    printf("linear free %u KiB\n", linear_free >> 10);
    if (prompt && prompt[0])
        printf("\n%s\n", prompt);
    printf("\nSTART: exit\n");
}
