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
    bool running;
} Player;

void player_init(Player* p, const float spawn[3], float yaw);
/* Pip-Boy settings: look sensitivity multiplier and inverted pitch. */
void player_set_look(float sensitivity, bool invert_y);
void player_update(Player* p, float dt, u32 held, u32 down,
                   float pad_x, float pad_y);
void player_eye(const Player* p, float eye[3]);
float player_eye_height(const Player* p);
float player_height(const Player* p);

#ifdef __cplusplus
}
#endif

#endif
