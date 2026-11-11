/* Weapon state and shot generation.  See combat.h. */

#include <math.h>
#include <string.h>

#include "combat.h"

#define COMBAT_PI 3.14159265358979323846f
#define COMBAT_TWO_PI 6.28318530717958647692f
#define COMBAT_MAX_RESERVE 9999
#define COMBAT_CONDITION_LOSS 0.03f
#define COMBAT_HEAT_PER_SHOT 0.40f
#define COMBAT_HEAT_DECAY 1.8f

static u32 next_random(u32* state)
{
    *state = (*state * 1664525u) + 1013904223u;
    return *state;
}

static float random_unit(u32* state)
{
    return (float)(next_random(state) >> 8) * (1.0f / 16777216.0f);
}

static float clampf(float v, float lo, float hi)
{
    if (v < lo) return lo;
    if (v > hi) return hi;
    return v;
}

static int clampi(int v, int lo, int hi)
{
    if (v < lo) return lo;
    if (v > hi) return hi;
    return v;
}

void combat_init(CombatState* st)
{
    if (!st)
        return;
    memset(st, 0, sizeof *st);
    st->rng = 0x6D2B79F5u;
    st->condition = 100.0f;
    st->drawn = true;
}

float combat_condition_multiplier(float condition)
{
    float health = condition / 100.0f;
    if (health > 0.75f)
        return 1.0f;
    if (health < 0.0f)
        health = 0.0f;
    return 1.0f - (0.75f - health) * 0.67f;
}

const ItemDef* combat_weapon(const CombatState* st)
{
    return st && st->weapon_id ? item_registry_find(st->weapon_id) : NULL;
}

static void reload_duration(const ItemDef* def, float* out)
{
    float t;
    if (!def || def->magazine <= 0)
    {
        *out = 0.0f;
        return;
    }
    t = 0.65f + (float)def->magazine * 0.035f;
    *out = clampf(t, 0.65f, 2.5f);
}

bool combat_equip(CombatState* st, u32 base_form_id, int clip, int reserve,
                  float condition)
{
    const ItemDef* def;
    if (!st)
        return false;
    def = item_registry_find(base_form_id);
    if (!def || def->category != ITEM_WEAPON)
        return false;
    st->weapon_id = base_form_id;
    st->drawn = true;
    st->condition = clampf(condition >= 0.0f ? condition : 100.0f, 0.0f, 100.0f);
    st->cooldown = 0.0f;
    st->reloading = false;
    st->reload_timer = 0.0f;
    st->reload_total = 0.0f;
    st->spread_heat = 0.0f;
    if (def->flags & ITEM_FLAG_MELEE)
    {
        st->clip = 0;
        st->reserve = 0;
    }
    else
    {
        st->clip = clampi(clip, 0, def->magazine > 0 ? def->magazine : 0);
        st->reserve = clampi(reserve, 0, COMBAT_MAX_RESERVE);
    }
    return true;
}

void combat_holster(CombatState* st)
{
    if (!st)
        return;
    st->weapon_id = 0;
    st->clip = 0;
    st->reserve = 0;
    st->cooldown = 0.0f;
    st->melee_cooldown = 0.0f;
    st->reloading = false;
    st->reload_timer = 0.0f;
    st->reload_total = 0.0f;
    st->spread_heat = 0.0f;
    st->condition = 100.0f;
    st->drawn = false;
}

bool combat_is_drawn(const CombatState* st)
{
    return st && st->drawn;
}

void combat_set_drawn(CombatState* st, bool drawn)
{
    if (st)
        st->drawn = drawn;
}

void combat_toggle_drawn(CombatState* st)
{
    if (st)
        st->drawn = !st->drawn;
}

bool combat_is_reloading(const CombatState* st)
{
    return st && st->reloading;
}

float combat_reload_fraction(const CombatState* st)
{
    if (!st || !st->reloading || st->reload_total <= 0.0f)
        return 0.0f;
    return clampf((st->reload_total - st->reload_timer) / st->reload_total,
                  0.0f, 1.0f);
}

float combat_spread(const CombatState* st)
{
    const ItemDef* def;
    float spread;
    float wear;
    if (!st || st->weapon_id == 0)
        return 0.0f;
    def = combat_weapon(st);
    if (!def)
        return 0.0f;
    spread = def->spread;
    if (spread <= 0.0f)
        return 0.0f;
    if (st->aiming)
        spread *= 0.35f;
    wear = combat_condition_multiplier(st->condition);
    if (wear < 0.05f)
        wear = 0.05f;
    spread /= wear;
    spread += st->spread_heat * 0.006f;
    return spread;
}

bool combat_can_fire(const CombatState* st)
{
    const ItemDef* def;
    if (!st || st->weapon_id == 0 || !st->drawn)
        return false;
    def = combat_weapon(st);
    if (!def || (def->flags & ITEM_FLAG_MELEE))
        return false;
    if (st->reloading || st->cooldown > 0.0f)
        return false;
    return st->clip > 0;
}

bool combat_begin_reload(CombatState* st)
{
    const ItemDef* def;
    if (!st || st->weapon_id == 0)
        return false;
    def = combat_weapon(st);
    if (!def || (def->flags & ITEM_FLAG_MELEE))
        return false;
    if (st->reloading || def->magazine <= 0)
        return false;
    if (st->clip >= def->magazine || st->reserve <= 0)
        return false;
    st->reloading = true;
    reload_duration(def, &st->reload_total);
    st->reload_timer = st->reload_total;
    return true;
}

void combat_update(CombatState* st, float dt, const CombatInput* in)
{
    const ItemDef* def;
    if (!st || dt <= 0.0f)
        return;
    if (in)
    {
        st->aiming = in->aim_held;
        if (st->weapon_id != 0 &&
            (in->aim_held || in->trigger_pressed || in->trigger_held))
            st->drawn = true;
    }

    if (st->cooldown > 0.0f)
        st->cooldown -= dt;
    if (st->cooldown < 0.0f)
        st->cooldown = 0.0f;
    if (st->melee_cooldown > 0.0f)
        st->melee_cooldown -= dt;
    if (st->melee_cooldown < 0.0f)
        st->melee_cooldown = 0.0f;

    if (st->spread_heat > 0.0f)
    {
        st->spread_heat -= dt * COMBAT_HEAT_DECAY;
        if (st->spread_heat < 0.0f)
            st->spread_heat = 0.0f;
    }

    if (st->reloading)
    {
        st->reload_timer -= dt;
        if (st->reload_timer <= 0.0f)
        {
            def = combat_weapon(st);
            if (def && def->magazine > 0)
            {
                int need = def->magazine - st->clip;
                int take = need < st->reserve ? need : st->reserve;
                if (take > 0)
                {
                    st->clip += take;
                    st->reserve -= take;
                }
            }
            st->reloading = false;
            st->reload_timer = 0.0f;
            st->reload_total = 0.0f;
        }
    }

    if (in && in->reload_pressed)
        combat_begin_reload(st);
}

int combat_fire(CombatState* st, const float eye[3], float yaw, float pitch,
                const CombatInput* in, CombatShot* out, int max)
{
    const ItemDef* def;
    float spread;
    float cp, sy, cy, sp;
    float forward[3], right[3], up[3];
    float damage;
    int pellets, i, made = 0;
    if (!st || !eye || !out || max <= 0)
        return 0;
    def = combat_weapon(st);
    if (!def || (def->flags & ITEM_FLAG_MELEE))
        return 0;
    if (!st->drawn)
        st->drawn = true;
    if (st->reloading || st->cooldown > 0.0f)
        return 0;
    if (!(def->flags & ITEM_FLAG_AUTOMATIC))
    {
        if (!in || !in->trigger_pressed)
            return 0;
    }
    else if (in && !in->trigger_pressed && !in->trigger_held)
    {
        return 0;
    }
    if (st->clip <= 0)
    {
        combat_begin_reload(st);
        return 0;
    }

    cp = cosf(pitch);
    sy = sinf(yaw);
    cy = cosf(yaw);
    sp = sinf(pitch);
    forward[0] = cp * cy;
    forward[1] = cp * sy;
    forward[2] = sp;
    right[0] = -sy;
    right[1] = cy;
    right[2] = 0.0f;
    up[0] = -sp * cy;
    up[1] = -sp * sy;
    up[2] = cp;

    spread = combat_spread(st);
    damage = def->damage * combat_condition_multiplier(st->condition);
    pellets = def->pellets > 0 ? def->pellets : 1;
    if (pellets > COMBAT_PELLET_MAX)
        pellets = COMBAT_PELLET_MAX;
    if (pellets > max)
        pellets = max;

    for (i = 0; i < pellets; ++i)
    {
        CombatShot* shot = &out[made];
        float angle = spread * sqrtf(random_unit(&st->rng));
        float theta = COMBAT_TWO_PI * random_unit(&st->rng);
        float tx = tanf(angle) * cosf(theta);
        float ty = tanf(angle) * sinf(theta);
        float dx = forward[0] + right[0] * tx + up[0] * ty;
        float dy = forward[1] + right[1] * tx + up[1] * ty;
        float dz = forward[2] + right[2] * tx + up[2] * ty;
        float len = sqrtf(dx * dx + dy * dy + dz * dz);
        if (len < 1e-6f)
        {
            dx = forward[0];
            dy = forward[1];
            dz = forward[2];
            len = 1.0f;
        }
        memset(shot, 0, sizeof *shot);
        shot->weapon_id = st->weapon_id;
        shot->origin[0] = eye[0];
        shot->origin[1] = eye[1];
        shot->origin[2] = eye[2];
        shot->direction[0] = dx / len;
        shot->direction[1] = dy / len;
        shot->direction[2] = dz / len;
        shot->damage = damage;
        shot->range = def->range > 0.0f ? def->range : 12000.0f;
        shot->speed = 12000.0f;
        shot->recoil = clampf(def->damage * 0.0012f, 0.003f, 0.035f) *
                       (st->aiming ? 0.45f : 1.0f);
        shot->melee = false;
        ++made;
    }

    --st->clip;
    st->cooldown = def->fire_delay > 0.0f ? def->fire_delay : 0.2f;
    st->spread_heat += COMBAT_HEAT_PER_SHOT;
    if (st->spread_heat > 2.5f)
        st->spread_heat = 2.5f;
    st->condition -= COMBAT_CONDITION_LOSS;
    if (st->condition < 0.0f)
        st->condition = 0.0f;
    ++st->shots;
    return made;
}

bool combat_melee(CombatState* st, const float eye[3], float yaw, float pitch,
                  CombatShot* out)
{
    const ItemDef* def;
    float damage = 7.0f;
    float range = 104.0f;
    float delay = 0.45f;
    float cp;
    if (!st || !eye || !out)
        return false;
    if (st->melee_cooldown > 0.0f || st->reloading)
        return false;
    def = combat_weapon(st);
    if (def && (def->flags & ITEM_FLAG_MELEE))
    {
        damage = def->damage * combat_condition_multiplier(st->condition);
        range = def->range > 0.0f ? def->range : 104.0f;
        delay = def->fire_delay > 0.0f ? def->fire_delay : 0.45f;
    }
    else
    {
        /* A rifle butt or a bare fist: always available. */
    }
    cp = cosf(pitch);
    memset(out, 0, sizeof *out);
    out->weapon_id = def ? def->base_form_id : 0;
    out->origin[0] = eye[0];
    out->origin[1] = eye[1];
    out->origin[2] = eye[2];
    out->direction[0] = cp * cosf(yaw);
    out->direction[1] = cp * sinf(yaw);
    out->direction[2] = sinf(pitch);
    out->damage = damage;
    out->range = range;
    out->speed = 0.0f;
    out->recoil = 0.0f;
    out->melee = true;
    st->melee_cooldown = delay;
    ++st->shots;
    return true;
}

void combat_register_hit(CombatState* st, bool killed)
{
    if (!st)
        return;
    ++st->hits;
    if (killed)
        ++st->kills;
}

void combat_add_reserve(CombatState* st, int rounds)
{
    if (!st || rounds <= 0)
        return;
    st->reserve += rounds;
    if (st->reserve > COMBAT_MAX_RESERVE)
        st->reserve = COMBAT_MAX_RESERVE;
}

int combat_take_reserve(CombatState* st, int rounds)
{
    int taken;
    if (!st || rounds <= 0)
        return 0;
    taken = rounds < st->reserve ? rounds : st->reserve;
    st->reserve -= taken;
    return taken;
}

void combat_return_clip(CombatState* st)
{
    if (!st)
        return;
    if (st->clip > 0)
    {
        st->reserve += st->clip;
        st->clip = 0;
    }
    if (st->reserve > COMBAT_MAX_RESERVE)
        st->reserve = COMBAT_MAX_RESERVE;
}
