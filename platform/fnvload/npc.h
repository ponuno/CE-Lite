/* Placed actors (NPCs and creatures) for the stage-5 slice.
 *
 * The module is platform-neutral: it owns a bounded pool of actors, their
 * idle behaviour, the interaction ray and the damage/death state.  It never
 * touches the renderer, libctru, the physics world or the UI, so the host
 * tests can drive it with a synthetic scene.
 *
 * Data flow:
 *
 *   G5M v4 cell (G5mNpc)  ->  NpcSpawnDesc[]  ->  npc_world_spawn()
 *   npc_world_update()    ->  idle wander / face the player / approach
 *   npc_raycast()         ->  crosshair target for the interaction prompt
 *   npc_damage()          ->  health, death, essential protection
 *   npc_world_collect_save() / npc_world_apply_save()  <->  CES1 NPCS section
 *
 * The actor capsule is vertical: feet at pos[2], radius around the Z axis and
 * height up.  Ground snapping is a callback so the module does not depend on
 * the collision subsystem.
 *
 * The capsule is only the fallback.  Each actor also carries a HitboxSet -- a
 * head, torso, pelvis, two arms and two legs -- rebuilt from its position and
 * facing every update, so a ray reports which part it struck and the caller
 * can scale the damage.  See hitbox.h.
 */
#ifndef FNVLOAD_NPC_H
#define FNVLOAD_NPC_H

#include <stddef.h>

#include "hitbox.h"
#include "pipboy_types.h"
#include "save_format.h"

#ifdef __cplusplus
extern "C" {
#endif

#define NPC_MAX 64
#define NPC_NAME_MAX 32

/* Interaction reach, in world units (1 unit ~ 1.43 cm). */
#define NPC_REACH 128.0f
/* An idle actor stays inside this radius around its spawn point. */
#define NPC_WANDER_RADIUS 96.0f
/* Inside this radius the actor stops and faces the player. */
#define NPC_NOTICE_RADIUS 320.0f
/* A hostile actor closes in to this distance and then holds.  It must stay
 * inside NPC_ATTACK_RANGE, otherwise an actor that walked up would stop just
 * out of reach and never strike. */
#define NPC_APPROACH_DISTANCE 64.0f
#define NPC_WALK_SPEED 32.0f
#define NPC_HOSTILE_SPEED 56.0f

#define NPC_DEFAULT_HEALTH 50.0f
#define NPC_DEFAULT_RADIUS 16.0f
/* The shipped human C3M is 128 units from the soles to the top of the hair.
 * The old 72 was the height of a capsule that stopped at the chest, which is
 * why the head could not be shot. */
#define NPC_DEFAULT_HEIGHT 128.0f

/* Melee combat.  A hostile actor closes to NPC_ATTACK_RANGE, winds up for
 * NPC_ATTACK_WINDUP and then strikes; the strike is reported to the caller as
 * an NpcAttackEvent so this module never touches the player's health. */
#define NPC_ATTACK_RANGE 72.0f
#define NPC_ATTACK_INTERVAL 1.6f
#define NPC_ATTACK_WINDUP 0.45f
#define NPC_ATTACK_DAMAGE 8.0f
/* Damage scales with the actor's health, so a tougher creature hits harder.
 * Clamped so a 1 HP actor still hurts and a boss does not one-shot. */
#define NPC_ATTACK_DAMAGE_MIN 4.0f
#define NPC_ATTACK_DAMAGE_MAX 24.0f
/* Walk cycle: one bob per this many world units travelled. */
#define NPC_BOB_STRIDE 40.0f

/* NPC flags.  Must match G5M_NPC_* in game_data.h. */
#define NPC_FLAG_HOSTILE 0x0001u
#define NPC_FLAG_ESSENTIAL 0x0002u
#define NPC_FLAG_DEAD 0x0004u
#define NPC_FLAG_FRIENDLY 0x0008u
#define NPC_FLAG_TRADER 0x0010u
#define NPC_FLAG_GUARD 0x0020u
#define NPC_FLAG_PERSISTENT 0x0040u
/* A biped: the hitbox layout is the humanoid one rather than the quadruped
 * one.  The converter sets it for every ``NPC_`` record. */
#define NPC_FLAG_HUMANOID 0x0080u

/* One actor as the converter wrote it.  game.c builds these from G5mNpc so
 * this header stays free of the 3DS-only game_data.h. */
typedef struct NpcSpawnDesc
{
    u32 form_id;
    u32 base_form_id;
    u32 cell_id;
    u32 flags;
    float pos[3];
    float yaw;
    float health;
    float radius;
    float height;
    char name[NPC_NAME_MAX];
} NpcSpawnDesc;

typedef struct Npc
{
    u32 form_id;
    u32 base_form_id;
    u32 cell_id;
    u32 flags;
    float pos[3];          /* feet, Z up */
    float home[3];         /* wander anchor, set at spawn */
    float yaw;             /* radians, 0 = +X */
    float health;
    float max_health;
    float radius;
    float height;
    float wander_angle;
    float wander_timer;
    u32 rng;               /* deterministic per-actor sequence */
    bool dead;
    /* Melee combat state.  attack_timer counts down to the next strike;
     * windup is the telegraph before it lands. */
    float attack_timer;
    float windup;
    bool attacking;
    /* Walk cycle phase in radians, advanced by distance travelled.  The
     * renderer uses it for the bob; it is not saved. */
    float bob_phase;
    /* Current gait, 0 = standing still, 1 = the fastest walk.  Set by
     * move_along() and cleared every update, so the renderer can tell an idle
     * actor from a walking one.  Not saved. */
    float gait;
    /* Body-part capsules for the current position and facing.  Rebuilt by
     * npc_world_update() and by npc_set_hitbox(); empty means "fall back to
     * the capsule". */
    HitboxSet hitbox;
    char name[NPC_NAME_MAX];
} Npc;

typedef struct NpcWorld
{
    Npc npcs[NPC_MAX];
    int count;
} NpcWorld;

typedef struct NpcInfo
{
    u32 form_id;
    const char* name;
    float health;
    float max_health;
    bool hostile;
    bool dead;
    bool essential;
    /* Archetype flags the dialogue tree branches on. */
    bool trader;
    bool guard;
    bool friendly;
} NpcInfo;

/* Returns true and writes the ground height for (x, y). */
typedef bool (*NpcGroundFn)(float x, float y, float* out_z, void* user);

/* One landed melee strike.  npc_world_update() fills these; the caller decides
 * what to do with the player's health. */
typedef struct NpcAttackEvent
{
    u32 form_id;
    u32 base_form_id;
    float damage;
    float from[3];         /* attacker feet, for the damage direction indicator */
    char name[NPC_NAME_MAX];
} NpcAttackEvent;

void npc_world_init(NpcWorld* world);
void npc_world_clear(NpcWorld* world);
/* Adds up to NPC_MAX actors.  Returns the number actually added; a duplicate
 * form ID replaces the existing actor instead of adding a second one. */
int npc_world_spawn(NpcWorld* world, const NpcSpawnDesc* descs, int count);

/* Idle behaviour and melee combat.  ``paused`` freezes the simulation but
 * keeps the state.  Landed strikes are written to ``events`` (up to
 * ``capacity``) and the number written is returned; pass NULL/0 to ignore
 * them.  A hostile actor inside NPC_ATTACK_RANGE stops closing and strikes on
 * the NPC_ATTACK_INTERVAL cadence. */
int npc_world_update(NpcWorld* world, float dt, const float player_pos[3],
                     float player_yaw, bool paused,
                     NpcAttackEvent* events, int capacity);

/* Nearest live actor capsule along the view ray, or -1. */
int npc_raycast(const NpcWorld* world, const float eye[3], float yaw,
                float pitch, float max_dist, float* out_distance);
/* Same test with an explicit unit direction, used by weapon spread. */
int npc_raycast_dir(const NpcWorld* world, const float eye[3],
                    const float dir[3], float max_dist, float* out_distance);
/* Nearest dead actor capsule along the view ray, or -1.  The interaction ray
 * uses this to offer a loot prompt on a corpse. */
int npc_raycast_corpse(const NpcWorld* world, const float eye[3], float yaw,
                       float pitch, float max_dist, float* out_distance);

/* Nearest live actor along the ray, reporting which body part was struck.
 * ``out_part`` may be NULL.  An actor with no hitbox set falls back to its
 * capsule and reports HITBOX_PART_TORSO. */
int npc_raycast_hit(const NpcWorld* world, const float eye[3],
                    const float dir[3], float max_dist, float* out_distance,
                    u8* out_part);

/* Replaces an actor's hitbox set.  game.c uses this to size the capsules from
 * the loaded C3M rather than from the converter's defaults.  Returns false for
 * an unknown index. */
bool npc_set_hitbox(NpcWorld* world, int index, const HitboxSet* set);

/* Sets the actor's height and rebuilds its hitboxes.  The converter can only
 * guess: a person is 128 units tall but a raven is 15, so game.c corrects the
 * capsule from the loaded mesh's bounds once the asset is resident.  Returns
 * false for an unknown index or a non-positive height. */
bool npc_set_height(NpcWorld* world, int index, float height);

/* Applies damage scaled by the body part struck.  Returns true when this hit
 * killed the actor. */
bool npc_damage_part(NpcWorld* world, int index, float amount, u8 part);

bool npc_describe(const NpcWorld* world, int index, NpcInfo* out);
/* Applies damage.  Returns true when this hit killed the actor.  An essential
 * actor is left at 1 HP and never dies. */
bool npc_damage(NpcWorld* world, int index, float amount);
/* Writes a deterministic greeting line for the actor. */
bool npc_talk(const NpcWorld* world, int index, char* out, size_t out_size);
/* Flip the hostile flag (a dialogue reply can start a fight). */
bool npc_set_hostile(NpcWorld* world, int index, bool hostile);
/* Restore health, clamped to max_health.  Returns the amount actually
 * restored. */
float npc_heal(NpcWorld* world, int index, float amount);

void npc_world_snap_ground(NpcWorld* world, NpcGroundFn fn, void* user);

/* CES1 NPCS section bridge.  collect returns the number of records written;
 * apply returns the number of actors matched by form ID. */
int npc_world_collect_save(const NpcWorld* world, SaveNpcState* out,
                           int capacity);
int npc_world_apply_save(NpcWorld* world, const SaveNpcState* in, int count);

int npc_world_count(const NpcWorld* world);
const Npc* npc_world_at(const NpcWorld* world, int index);

#ifdef __cplusplus
}
#endif

#endif
