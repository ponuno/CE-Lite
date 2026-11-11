/* Weapon state and shot generation.
 *
 * The module owns the magazine, reserve, fire rate, spread and condition of
 * the equipped weapon.  It never touches the world: `combat_fire()` returns
 * one direction per pellet and the game loop resolves each ray against actors
 * and dynamic bodies.  That keeps the host tests free of the renderer, the
 * physics world and libctru.
 */
#ifndef FNVLOAD_COMBAT_H
#define FNVLOAD_COMBAT_H

#include "pipboy_types.h"
#include "item.h"

#ifdef __cplusplus
extern "C" {
#endif

#define COMBAT_PELLET_MAX 8

typedef struct CombatState
{
    u32 weapon_id;          /* base form ID, 0 = unarmed */
    int clip;
    int reserve;
    float cooldown;         /* seconds until the next shot */
    float melee_cooldown;
    float reload_timer;
    float reload_total;
    float spread_heat;
    float condition;        /* 0..100 for the current weapon */
    bool reloading;
    bool aiming;
    bool drawn;             /* FNV draw/holster state */
    u32 rng;
    u32 shots;
    u32 hits;
    u32 kills;
} CombatState;

typedef struct CombatInput
{
    bool trigger_pressed;
    bool trigger_held;
    bool aim_held;
    bool reload_pressed;
} CombatInput;

typedef struct CombatShot
{
    u32 weapon_id;
    float origin[3];
    float direction[3];
    float damage;
    float range;
    float speed;            /* retained for a future projectile path */
    float recoil;
    bool melee;
} CombatShot;

void combat_init(CombatState* st);
/* Equips a weapon from the item catalog.  The caller supplies the already
 * loaded clip/reserve/condition so inventory and save state stay the source
 * of truth. */
bool combat_equip(CombatState* st, u32 base_form_id, int clip, int reserve,
                  float condition);
/* No weapon / fists. */
void combat_holster(CombatState* st);

const ItemDef* combat_weapon(const CombatState* st);
bool combat_can_fire(const CombatState* st);
bool combat_is_reloading(const CombatState* st);
bool combat_is_drawn(const CombatState* st);
void combat_set_drawn(CombatState* st, bool drawn);
void combat_toggle_drawn(CombatState* st);
float combat_reload_fraction(const CombatState* st);
float combat_spread(const CombatState* st);
/* FNV's GetWeaponHealthConditionMultiplier: 1.0 above 75% condition, then
 * 1 - (0.75 - health) * 0.67. */
float combat_condition_multiplier(float condition);

/* Advances cooldowns, reload and heat.  Call once per fixed simulation step. */
void combat_update(CombatState* st, float dt, const CombatInput* in);
/* Starts a reload; returns false when it makes no sense (melee, full clip,
 * no reserve). */
bool combat_begin_reload(CombatState* st);

/* Fills up to COMBAT_PELLET_MAX shots and returns the pellet count.  Ammo is
 * consumed only when at least one shot is produced. */
int combat_fire(CombatState* st, const float eye[3], float yaw, float pitch,
                const CombatInput* in, CombatShot* out, int max);
/* A weapon bash or an unarmed strike.  Always uses the melee path, even when
 * a ranged weapon is equipped. */
bool combat_melee(CombatState* st, const float eye[3], float yaw, float pitch,
                  CombatShot* out);

void combat_register_hit(CombatState* st, bool killed);
void combat_add_reserve(CombatState* st, int rounds);
/* Returns the rounds taken back out of the reserve for a reload/switch. */
int combat_take_reserve(CombatState* st, int rounds);

/* Adds the current clip back to the reserve.  Used when switching weapons so
 * a half-full magazine is not lost. */
void combat_return_clip(CombatState* st);

#ifdef __cplusplus
}
#endif

#endif
