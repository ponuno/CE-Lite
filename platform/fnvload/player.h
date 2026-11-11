#ifndef FNVLOAD_PLAYER_H
#define FNVLOAD_PLAYER_H

#include <3ds.h>
#include <stdbool.h>

#ifdef __cplusplus
extern "C" {
#endif

typedef struct
{
    float pos[3];          /* feet, Z up */
    float vel[3];
    float yaw;             /* radians, 0 = +X */
    float pitch;           /* radians */
    bool grounded;
    bool crouched;
    bool running;          /* sprinting, kept for the HUD/save */
    bool sprinting;
    bool aiming;
} Player;

/* One frame of gameplay input after the context-sensitive mapping. */
typedef struct
{
    u32 held;
    u32 down;
    float pad_x, pad_y;
    bool sprint;           /* hold to sprint (Y on 3DS) */
    bool aiming;           /* hold to aim (L on 3DS) */
    bool dpad_look;        /* false when the D-pad is used for quick actions */
} PlayerInput;

void player_init(Player* p, const float spawn[3], float yaw);
/* Pip-Boy settings: look sensitivity multiplier and inverted pitch. */
void player_set_look(float sensitivity, bool invert_y);
void player_update(Player* p, float dt, u32 held, u32 down,
                   float pad_x, float pad_y);
/* Full controller path: analog magnitude, sprint/aim and an optional D-pad
 * quick-action mode (C-stick still looks). */
void player_update_input(Player* p, float dt, const PlayerInput* in);
void player_eye(const Player* p, float eye[3]);
float player_eye_height(const Player* p);
float player_height(const Player* p);

#ifdef __cplusplus
}
#endif

#endif
