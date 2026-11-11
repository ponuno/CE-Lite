/* First-person player capsule: input, movement, gravity and camera.
 *
 * Z is up (Gamebryo), yaw 0 points along +X, pitch is positive upwards.  The
 * capsule is a vertical cylinder for terrain collision; the static-shape
 * narrowphase will use the same radius/height in M3.
 */

#include <3ds.h>
#include <math.h>

#include "player.h"
#include "collision.h"

#define PLAYER_RADIUS 28.0f
#define STAND_HEIGHT 128.0f
#define CROUCH_HEIGHT 72.0f
#define STAND_EYE 108.0f
#define CROUCH_EYE 64.0f
#define WALK_SPEED 200.0f
#define RUN_SPEED 400.0f
#define AIM_SPEED 110.0f
#define CROUCH_SPEED 100.0f
#define JUMP_SPEED 300.0f
#define GRAVITY 3000.0f
#define TERMINAL_VELOCITY 4000.0f
#define LOOK_SPEED 1.7f          /* radians per second */
#define AIM_LOOK_SCALE 0.55f
#define ACCEL_GROUND 12.0f
#define ACCEL_AIR 3.0f

static float s_look_scale = 1.0f;
static bool s_invert_y;

void player_set_look(float sensitivity, bool invert_y)
{
    if (sensitivity < 0.25f) sensitivity = 0.25f;
    if (sensitivity > 3.0f) sensitivity = 3.0f;
    s_look_scale = sensitivity;
    s_invert_y = invert_y;
}

float player_height(const Player* p)
{
    return p->crouched ? CROUCH_HEIGHT : STAND_HEIGHT;
}

float player_eye_height(const Player* p)
{
    return p->crouched ? CROUCH_EYE : STAND_EYE;
}

void player_init(Player* p, const float spawn[3], float yaw)
{
    p->pos[0] = spawn[0];
    p->pos[1] = spawn[1];
    p->pos[2] = spawn[2];
    p->vel[0] = p->vel[1] = p->vel[2] = 0.0f;
    p->yaw = yaw;
    p->pitch = 0.0f;
    p->grounded = false;
    p->crouched = false;
    p->running = false;
    p->sprinting = false;
    p->aiming = false;
}

void player_eye(const Player* p, float eye[3])
{
    eye[0] = p->pos[0];
    eye[1] = p->pos[1];
    eye[2] = p->pos[2] + player_eye_height(p);
}

void player_update_input(Player* p, float dt, const PlayerInput* in)
{
    float look_scale;
    float mx, my, len, move_scale;
    if (!p || !in || dt <= 0.0f) return;

    p->aiming = in->aiming;
    p->sprinting = in->sprint && !p->crouched;
    p->running = p->sprinting;

    /* Aiming tightens the camera as well as the weapon spread. */
    look_scale = s_look_scale * (p->aiming ? AIM_LOOK_SCALE : 1.0f);
    float look = LOOK_SPEED * look_scale * dt;
    float pitch_dir = s_invert_y ? -1.0f : 1.0f;
    /* Yaw 0 points along +X and increasing yaw turns towards +Y, which is
     * counter-clockwise seen from above.  Pressing right must therefore
     * decrease yaw, not increase it. */
    if (in->dpad_look)
    {
        if (in->held & KEY_DLEFT)        p->yaw += look;
        if (in->held & KEY_DRIGHT)       p->yaw -= look;
        if (in->held & KEY_DUP)          p->pitch += look * pitch_dir;
        if (in->held & KEY_DDOWN)        p->pitch -= look * pitch_dir;
    }
    if (in->held & KEY_CSTICK_LEFT)  p->yaw += look * 1.5f;
    if (in->held & KEY_CSTICK_RIGHT) p->yaw -= look * 1.5f;
    if (in->held & KEY_CSTICK_UP)    p->pitch += look * 1.2f * pitch_dir;
    if (in->held & KEY_CSTICK_DOWN)  p->pitch -= look * 1.2f * pitch_dir;
    if (p->pitch > 1.4835f) p->pitch = 1.4835f;      /* +85 deg */
    if (p->pitch < -1.4835f) p->pitch = -1.4835f;

    /* Movement: analog circle pad, with the digital keys as a fallback.
     * A partial stick is a walk; a full stick is the normal speed. */
    mx = in->pad_x;
    my = in->pad_y;
    len = sqrtf(mx * mx + my * my);
    if (len > 1.0f)
    {
        mx /= len;
        my /= len;
        len = 1.0f;
    }
    if (len < 0.15f)
    {
        mx = my = 0.0f;
        len = 0.0f;
    }
    if (in->held & KEY_CPAD_UP)    { my = 1.0f; len = 1.0f; }
    if (in->held & KEY_CPAD_DOWN)  { my = -1.0f; len = 1.0f; }
    if (in->held & KEY_CPAD_LEFT)  { mx = -1.0f; len = 1.0f; }
    if (in->held & KEY_CPAD_RIGHT) { mx = 1.0f; len = 1.0f; }

    if (in->down & KEY_X) p->crouched = !p->crouched;
    p->sprinting = in->sprint && !p->crouched;
    p->running = p->sprinting;

    float speed = p->crouched ? CROUCH_SPEED
                : p->aiming ? AIM_SPEED
                : (p->sprinting ? RUN_SPEED : WALK_SPEED);
    move_scale = len;
    if (move_scale > 1.0f) move_scale = 1.0f;
    float cy = cosf(p->yaw), sy = sinf(p->yaw);
    float wish_x = cy * my + sy * mx;
    float wish_y = sy * my - cy * mx;
    float accel = p->grounded ? ACCEL_GROUND : ACCEL_AIR;
    float blend = accel * dt;
    if (blend > 1.0f) blend = 1.0f;
    p->vel[0] += (wish_x * speed * move_scale - p->vel[0]) * blend;
    p->vel[1] += (wish_y * speed * move_scale - p->vel[1]) * blend;

    if ((in->down & KEY_B) && p->grounded)
    {
        p->vel[2] = JUMP_SPEED;
        p->grounded = false;
    }

    p->vel[2] -= GRAVITY * dt;
    if (p->vel[2] < -TERMINAL_VELOCITY) p->vel[2] = -TERMINAL_VELOCITY;

    collision_move_capsule(p->pos, p->vel, PLAYER_RADIUS,
                           player_height(p), dt, &p->grounded);
}

void player_update(Player* p, float dt, u32 held, u32 down,
                   float pad_x, float pad_y)
{
    PlayerInput in;
    in.held = held;
    in.down = down;
    in.pad_x = pad_x;
    in.pad_y = pad_y;
    /* The legacy entry point keeps hold-to-sprint and D-pad look. */
    in.sprint = (held & KEY_Y) != 0;
    in.aiming = false;
    in.dpad_look = true;
    player_update_input(p, dt, &in);
}
