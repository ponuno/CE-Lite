/* Placed actors: spawn, idle behaviour, interaction ray, damage and the save
 * bridge.  See npc.h for the contract. */

#include <math.h>
#include <stdio.h>
#include <string.h>

#include "npc.h"

#define NPC_PI 3.14159265358979f
#define NPC_TWO_PI 6.28318530717959f
#define NPC_MAX_DT 0.1f

static float clampf(float v, float lo, float hi)
{
    if (v < lo) return lo;
    if (v > hi) return hi;
    return v;
}

static u32 next_random(u32* state)
{
    /* Numerical Recipes LCG: deterministic, no libc rand() state. */
    *state = (*state * 1664525u) + 1013904223u;
    return *state;
}

static void copy_name(char* dst, const char* src)
{
    size_t i = 0;
    if (!src)
    {
        dst[0] = '\0';
        return;
    }
    for (; i + 1 < NPC_NAME_MAX && src[i]; ++i)
        dst[i] = src[i];
    dst[i] = '\0';
}

void npc_world_init(NpcWorld* world)
{
    if (!world)
        return;
    memset(world, 0, sizeof *world);
}

void npc_world_clear(NpcWorld* world)
{
    if (!world)
        return;
    world->count = 0;
}

static Npc* find_npc(NpcWorld* world, u32 form_id)
{
    int i;
    for (i = 0; i < world->count; ++i)
        if (world->npcs[i].form_id == form_id)
            return &world->npcs[i];
    return NULL;
}

/* Rebuild the body-part capsules from the actor's current position, facing and
 * dimensions.  Cheap enough to run for every actor every frame: seven capsules
 * of two points each. */
static void refresh_hitbox(Npc* npc)
{
    if (!npc)
        return;
    if (npc->flags & NPC_FLAG_HUMANOID)
        hitbox_humanoid(&npc->hitbox, npc->pos, npc->yaw, npc->height,
                        npc->radius);
    else
        hitbox_creature(&npc->hitbox, npc->pos, npc->yaw, npc->height,
                        npc->radius);
}

static void init_npc(Npc* npc, const NpcSpawnDesc* desc)
{
    memset(npc, 0, sizeof *npc);
    npc->form_id = desc->form_id;
    npc->base_form_id = desc->base_form_id;
    npc->cell_id = desc->cell_id;
    npc->flags = desc->flags;
    npc->pos[0] = desc->pos[0];
    npc->pos[1] = desc->pos[1];
    npc->pos[2] = desc->pos[2];
    npc->home[0] = desc->pos[0];
    npc->home[1] = desc->pos[1];
    npc->home[2] = desc->pos[2];
    npc->yaw = desc->yaw;
    npc->health = desc->health > 0.0f ? desc->health : NPC_DEFAULT_HEALTH;
    npc->max_health = npc->health;
    npc->radius = desc->radius > 0.0f ? desc->radius : NPC_DEFAULT_RADIUS;
    npc->height = desc->height > 0.0f ? desc->height : NPC_DEFAULT_HEIGHT;
    npc->dead = (desc->flags & NPC_FLAG_DEAD) != 0;
    if (npc->dead)
        npc->health = 0.0f;
    npc->wander_angle = desc->yaw;
    /* Seed from the form ID so two runs of the same cell wander identically. */
    npc->rng = (desc->form_id * 2654435761u) | 1u;
    npc->wander_timer = 1.0f + (float)(next_random(&npc->rng) % 300u) / 100.0f;
    copy_name(npc->name, desc->name);
    refresh_hitbox(npc);
}

int npc_world_spawn(NpcWorld* world, const NpcSpawnDesc* descs, int count)
{
    int i, added = 0;
    if (!world || !descs || count <= 0)
        return 0;
    for (i = 0; i < count; ++i)
    {
        const NpcSpawnDesc* desc = &descs[i];
        Npc* existing;
        if (desc->form_id == 0)
            continue;
        existing = find_npc(world, desc->form_id);
        if (existing)
        {
            init_npc(existing, desc);
            continue;
        }
        if (world->count >= NPC_MAX)
            break;
        init_npc(&world->npcs[world->count], desc);
        ++world->count;
        ++added;
    }
    return added;
}

static void move_along(Npc* npc, float angle, float speed, float dt)
{
    float step = speed * dt;
    npc->pos[0] += cosf(angle) * step;
    npc->pos[1] += sinf(angle) * step;
    /* One bob per NPC_BOB_STRIDE units travelled, so the cycle follows the
     * actual speed instead of the frame rate. */
    npc->bob_phase += step * (NPC_TWO_PI / NPC_BOB_STRIDE);
    if (npc->bob_phase > NPC_TWO_PI)
        npc->bob_phase -= NPC_TWO_PI;
    npc->gait = clampf(speed / NPC_HOSTILE_SPEED, 0.0f, 1.0f);
}

static void wander(Npc* npc, float dt)
{
    float dx, dy, dist;
    npc->wander_timer -= dt;
    if (npc->wander_timer <= 0.0f)
    {
        u32 r = next_random(&npc->rng);
        npc->wander_angle = (float)(r >> 8) * (NPC_TWO_PI / 16777216.0f);
        npc->wander_timer = 2.0f + (float)(r % 400u) / 100.0f;
    }
    dx = npc->pos[0] - npc->home[0];
    dy = npc->pos[1] - npc->home[1];
    dist = sqrtf(dx * dx + dy * dy);
    if (dist > NPC_WANDER_RADIUS)
    {
        /* Steer back instead of teleporting: the actor walks home. */
        npc->wander_angle = atan2f(-dy, -dx);
        npc->wander_timer = 1.0f;
    }
    move_along(npc, npc->wander_angle, NPC_WALK_SPEED, dt);
    npc->yaw = npc->wander_angle;
}

/* Damage one strike of this actor deals. */
static float attack_damage(const Npc* npc)
{
    float scale = npc->max_health > 0.0f
                ? npc->max_health / NPC_DEFAULT_HEALTH : 1.0f;
    return clampf(NPC_ATTACK_DAMAGE * scale, NPC_ATTACK_DAMAGE_MIN,
                  NPC_ATTACK_DAMAGE_MAX);
}

/* Melee state machine for one hostile actor.  Returns true when a strike
 * lands this step. */
static bool update_attack(Npc* npc, float dist, float dt)
{
    if (dist > NPC_ATTACK_RANGE)
    {
        /* Out of reach: cancel a wind-up that has not landed yet and keep the
         * next strike close, so closing in is followed by a hit rather than a
         * full interval of standing still. */
        npc->attacking = false;
        npc->windup = 0.0f;
        if (npc->attack_timer > 0.3f)
            npc->attack_timer = 0.3f;
        return false;
    }
    if (npc->attacking)
    {
        npc->windup -= dt;
        if (npc->windup > 0.0f)
            return false;
        npc->attacking = false;
        npc->windup = 0.0f;
        npc->attack_timer = NPC_ATTACK_INTERVAL;
        return true;
    }
    npc->attack_timer -= dt;
    if (npc->attack_timer <= 0.0f)
    {
        npc->attacking = true;
        npc->windup = NPC_ATTACK_WINDUP;
    }
    return false;
}

int npc_world_update(NpcWorld* world, float dt, const float player_pos[3],
                     float player_yaw, bool paused,
                     NpcAttackEvent* events, int capacity)
{
    int i, written = 0;
    (void)player_yaw;
    if (!world || paused || dt <= 0.0f)
        return 0;
    dt = clampf(dt, 0.0f, NPC_MAX_DT);
    for (i = 0; i < world->count; ++i)
    {
        Npc* npc = &world->npcs[i];
        float dx, dy, dist;
        /* Cleared here and set again by move_along(), so an actor that stopped
         * this frame falls back to the idle pose. */
        npc->gait = 0.0f;
        if (!npc->dead)
        {
            dx = player_pos[0] - npc->pos[0];
            dy = player_pos[1] - npc->pos[1];
            dist = sqrtf(dx * dx + dy * dy);
            if (dist < NPC_NOTICE_RADIUS)
            {
                npc->yaw = atan2f(dy, dx);
                if (npc->flags & NPC_FLAG_HOSTILE)
                {
                    bool landed = update_attack(npc, dist, dt);
                    /* NPC_APPROACH_DISTANCE is inside NPC_ATTACK_RANGE, so an
                     * actor that walked up is always close enough to strike. */
                    if (dist > NPC_APPROACH_DISTANCE)
                        move_along(npc, npc->yaw, NPC_HOSTILE_SPEED, dt);
                    if (landed && events && written < capacity)
                    {
                        NpcAttackEvent* ev = &events[written++];
                        memset(ev, 0, sizeof *ev);
                        ev->form_id = npc->form_id;
                        ev->base_form_id = npc->base_form_id;
                        ev->damage = attack_damage(npc);
                        ev->from[0] = npc->pos[0];
                        ev->from[1] = npc->pos[1];
                        ev->from[2] = npc->pos[2];
                        copy_name(ev->name, npc->name);
                    }
                }
            }
            else
            {
                /* Out of notice range: drop any pending strike so an actor that
                 * the player left behind does not hit on return. */
                npc->attacking = false;
                npc->windup = 0.0f;
                npc->attack_timer = 0.0f;
                wander(npc, dt);
            }
        }
        /* After the move, so the capsules sit where the actor now stands. */
        refresh_hitbox(npc);
    }
    return written;
}

/* ---- interaction ray ----------------------------------------------------- */

static bool ray_sphere(const float o[3], const float d[3], const float c[3],
                       float radius, float max_dist, float* out_t)
{
    float ox = o[0] - c[0], oy = o[1] - c[1], oz = o[2] - c[2];
    float b = ox * d[0] + oy * d[1] + oz * d[2];
    float cc = ox * ox + oy * oy + oz * oz - radius * radius;
    float disc = b * b - cc;
    float sq, t;
    if (disc < 0.0f)
        return false;
    sq = sqrtf(disc);
    t = -b - sq;
    if (t < 0.0f)
        t = -b + sq;
    if (t < 0.0f || t > max_dist)
        return false;
    *out_t = t;
    return true;
}

static bool ray_cylinder_z(const float o[3], const float d[3], float cx,
                           float cy, float z0, float z1, float radius,
                           float max_dist, float* out_t)
{
    float ox = o[0] - cx, oy = o[1] - cy;
    float a = d[0] * d[0] + d[1] * d[1];
    float c = ox * ox + oy * oy - radius * radius;
    float b, disc, sq, t, z;
    if (c <= 0.0f)
    {
        /* The eye is inside the cylinder: the actor is hit at zero range. */
        if (o[2] >= z0 && o[2] <= z1)
        {
            *out_t = 0.0f;
            return true;
        }
        return false;
    }
    if (a < 1e-8f)
        return false;
    b = 2.0f * (ox * d[0] + oy * d[1]);
    disc = b * b - 4.0f * a * c;
    if (disc < 0.0f)
        return false;
    sq = sqrtf(disc);
    t = (-b - sq) / (2.0f * a);
    if (t < 0.0f || t > max_dist)
        return false;
    z = o[2] + t * d[2];
    if (z < z0 || z > z1)
        return false;
    *out_t = t;
    return true;
}

static bool ray_capsule(const float o[3], const float d[3], const float pos[3],
                        float radius, float height, float max_dist,
                        float* out_t)
{
    float z0 = pos[2] + radius;
    float z1 = pos[2] + height - radius;
    float best = max_dist;
    float t;
    bool hit = false;
    if (z1 < z0)
        z1 = z0;
    if (ray_cylinder_z(o, d, pos[0], pos[1], z0, z1, radius, best, &t))
    {
        best = t;
        hit = true;
    }
    {
        float c[3];
        c[0] = pos[0];
        c[1] = pos[1];
        c[2] = z0;
        if (ray_sphere(o, d, c, radius, best, &t))
        {
            best = t;
            hit = true;
        }
        c[2] = z1;
        if (ray_sphere(o, d, c, radius, best, &t))
        {
            best = t;
            hit = true;
        }
    }
    if (hit)
        *out_t = best;
    return hit;
}

/* Shared capsule scan.  ``want_dead`` selects corpses instead of live actors,
 * so the interaction ray can offer a loot prompt on a body.  ``out_part`` is
 * optional and receives the body part of the nearest hit. */
static int raycast_impl(const NpcWorld* world, const float eye[3],
                        const float dir[3], float max_dist, bool want_dead,
                        float* out_distance, u8* out_part)
{
    float best = max_dist;
    int best_index = -1;
    u8 best_part = HITBOX_PART_NONE;
    int i;
    if (!world || !eye || !dir || max_dist <= 0.0f)
        return -1;
    for (i = 0; i < world->count; ++i)
    {
        const Npc* npc = &world->npcs[i];
        float t;
        u8 part;
        if (npc->dead != want_dead)
            continue;
        if (npc->hitbox.count > 0)
        {
            part = hitbox_raycast(&npc->hitbox, eye, dir, best, &t);
            if (part == HITBOX_PART_NONE)
                continue;
        }
        else
        {
            /* No hitbox set: the actor is still a capsule.  Report the torso
             * so the caller's damage scale is the neutral one. */
            if (!ray_capsule(eye, dir, npc->pos, npc->radius, npc->height,
                             best, &t))
                continue;
            part = HITBOX_PART_TORSO;
        }
        best = t;
        best_index = i;
        best_part = part;
    }
    if (best_index >= 0)
    {
        if (out_distance)
            *out_distance = best;
        if (out_part)
            *out_part = best_part;
    }
    return best_index;
}

int npc_raycast_dir(const NpcWorld* world, const float eye[3],
                    const float dir[3], float max_dist, float* out_distance)
{
    return raycast_impl(world, eye, dir, max_dist, false, out_distance, NULL);
}

int npc_raycast_hit(const NpcWorld* world, const float eye[3],
                    const float dir[3], float max_dist, float* out_distance,
                    u8* out_part)
{
    return raycast_impl(world, eye, dir, max_dist, false, out_distance,
                        out_part);
}

int npc_raycast_corpse(const NpcWorld* world, const float eye[3], float yaw,
                       float pitch, float max_dist, float* out_distance)
{
    float d[3];
    if (!world || !eye || max_dist <= 0.0f)
        return -1;
    d[0] = cosf(pitch) * cosf(yaw);
    d[1] = cosf(pitch) * sinf(yaw);
    d[2] = sinf(pitch);
    return raycast_impl(world, eye, d, max_dist, true, out_distance, NULL);
}

int npc_raycast(const NpcWorld* world, const float eye[3], float yaw,
                float pitch, float max_dist, float* out_distance)
{
    float d[3];
    if (!world || !eye || max_dist <= 0.0f)
        return -1;
    d[0] = cosf(pitch) * cosf(yaw);
    d[1] = cosf(pitch) * sinf(yaw);
    d[2] = sinf(pitch);
    return npc_raycast_dir(world, eye, d, max_dist, out_distance);
}

/* ---- state --------------------------------------------------------------- */

bool npc_describe(const NpcWorld* world, int index, NpcInfo* out)
{
    const Npc* npc;
    if (!world || !out || index < 0 || index >= world->count)
        return false;
    npc = &world->npcs[index];
    out->form_id = npc->form_id;
    out->name = npc->name;
    out->health = npc->health;
    out->max_health = npc->max_health;
    out->hostile = (npc->flags & NPC_FLAG_HOSTILE) != 0;
    out->dead = npc->dead;
    out->essential = (npc->flags & NPC_FLAG_ESSENTIAL) != 0;
    out->trader = (npc->flags & NPC_FLAG_TRADER) != 0;
    out->guard = (npc->flags & NPC_FLAG_GUARD) != 0;
    out->friendly = (npc->flags & NPC_FLAG_FRIENDLY) != 0;
    return true;
}

bool npc_set_hostile(NpcWorld* world, int index, bool hostile)
{
    Npc* npc;
    if (!world || index < 0 || index >= world->count)
        return false;
    npc = &world->npcs[index];
    if (hostile)
        npc->flags |= NPC_FLAG_HOSTILE;
    else
        npc->flags &= ~NPC_FLAG_HOSTILE;
    return true;
}

float npc_heal(NpcWorld* world, int index, float amount)
{
    Npc* npc;
    float before;
    if (!world || index < 0 || index >= world->count || amount <= 0.0f)
        return 0.0f;
    npc = &world->npcs[index];
    if (npc->dead)
        return 0.0f;
    before = npc->health;
    npc->health += amount;
    if (npc->health > npc->max_health)
        npc->health = npc->max_health;
    return npc->health - before;
}

bool npc_damage(NpcWorld* world, int index, float amount)
{
    Npc* npc;
    if (!world || index < 0 || index >= world->count || amount <= 0.0f)
        return false;
    npc = &world->npcs[index];
    if (npc->dead)
        return false;
    npc->health -= amount;
    if (npc->health > 0.0f)
        return false;
    if (npc->flags & NPC_FLAG_ESSENTIAL)
    {
        npc->health = 1.0f;
        return false;
    }
    npc->health = 0.0f;
    npc->dead = true;
    npc->flags |= NPC_FLAG_DEAD;
    return true;
}

bool npc_damage_part(NpcWorld* world, int index, float amount, u8 part)
{
    if (amount <= 0.0f)
        return false;
    return npc_damage(world, index, amount * hitbox_damage_multiplier(part));
}

bool npc_set_hitbox(NpcWorld* world, int index, const HitboxSet* set)
{
    if (!world || index < 0 || index >= world->count)
        return false;
    if (!set)
    {
        hitbox_clear(&world->npcs[index].hitbox);
        return true;
    }
    world->npcs[index].hitbox = *set;
    return true;
}

bool npc_set_height(NpcWorld* world, int index, float height)
{
    Npc* npc;
    if (!world || index < 0 || index >= world->count || height <= 0.0f)
        return false;
    npc = &world->npcs[index];
    if (fabsf(npc->height - height) < 0.5f)
        return true;
    npc->height = height;
    refresh_hitbox(npc);
    return true;
}

bool npc_talk(const NpcWorld* world, int index, char* out, size_t out_size)
{
    const Npc* npc;
    const char* line;
    if (!world || !out || out_size == 0 || index < 0 || index >= world->count)
        return false;
    npc = &world->npcs[index];
    if (npc->dead)
        line = "...";
    else if (npc->flags & NPC_FLAG_HOSTILE)
        line = "Get away from me.";
    else if (npc->flags & NPC_FLAG_TRADER)
        line = "What are you buying?";
    else if (npc->flags & NPC_FLAG_GUARD)
        line = "Move along, citizen.";
    else if (npc->flags & NPC_FLAG_FRIENDLY)
        line = "Hey there, wanderer.";
    else
        line = "Need something?";
    snprintf(out, out_size, "%s", line);
    return true;
}

void npc_world_snap_ground(NpcWorld* world, NpcGroundFn fn, void* user)
{
    int i;
    if (!world || !fn)
        return;
    for (i = 0; i < world->count; ++i)
    {
        Npc* npc = &world->npcs[i];
        float z;
        if (!fn(npc->pos[0], npc->pos[1], &z, user))
            continue;
        npc->pos[2] = z;
        npc->home[2] = z;
        refresh_hitbox(npc);
    }
}

/* ---- save bridge --------------------------------------------------------- */

int npc_world_collect_save(const NpcWorld* world, SaveNpcState* out,
                           int capacity)
{
    int i, count = 0;
    if (!world || !out || capacity <= 0)
        return 0;
    for (i = 0; i < world->count && count < capacity; ++i)
    {
        const Npc* npc = &world->npcs[i];
        SaveNpcState* state = &out[count++];
        memset(state, 0, sizeof *state);
        state->form_id = npc->form_id;
        state->cell_id = npc->cell_id;
        state->flags = npc->flags;
        state->health = npc->health;
        state->position[0] = npc->pos[0];
        state->position[1] = npc->pos[1];
        state->position[2] = npc->pos[2];
        state->yaw = npc->yaw;
    }
    return count;
}

int npc_world_apply_save(NpcWorld* world, const SaveNpcState* in, int count)
{
    int i, applied = 0;
    if (!world || !in || count <= 0)
        return 0;
    for (i = 0; i < count; ++i)
    {
        const SaveNpcState* state = &in[i];
        Npc* npc = find_npc(world, state->form_id);
        if (!npc)
            continue;
        /* The humanoid bit is a property of the base record, not of the save,
         * so it survives a load even when the save predates the flag. */
        npc->flags = state->flags | (npc->flags & NPC_FLAG_HUMANOID);
        npc->dead = (state->flags & NPC_FLAG_DEAD) != 0;
        npc->health = npc->dead ? 0.0f
                                : clampf(state->health, 0.0f, npc->max_health);
        npc->pos[0] = state->position[0];
        npc->pos[1] = state->position[1];
        npc->pos[2] = state->position[2];
        npc->yaw = state->yaw;
        refresh_hitbox(npc);
        ++applied;
    }
    return applied;
}

int npc_world_count(const NpcWorld* world)
{
    return world ? world->count : 0;
}

const Npc* npc_world_at(const NpcWorld* world, int index)
{
    if (!world || index < 0 || index >= world->count)
        return NULL;
    return &world->npcs[index];
}
