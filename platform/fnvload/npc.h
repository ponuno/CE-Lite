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
 */
#ifndef FNVLOAD_NPC_H
#define FNVLOAD_NPC_H

#include <stddef.h>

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
/* A hostile actor closes in to this distance and then holds. */
#define NPC_APPROACH_DISTANCE 96.0f
#define NPC_WALK_SPEED 32.0f
#define NPC_HOSTILE_SPEED 56.0f

#define NPC_DEFAULT_HEALTH 50.0f
#define NPC_DEFAULT_RADIUS 16.0f
#define NPC_DEFAULT_HEIGHT 72.0f

/* NPC flags.  Must match G5M_NPC_* in game_data.h. */
#define NPC_FLAG_HOSTILE 0x0001u
#define NPC_FLAG_ESSENTIAL 0x0002u
#define NPC_FLAG_DEAD 0x0004u
#define NPC_FLAG_FRIENDLY 0x0008u
#define NPC_FLAG_TRADER 0x0010u
#define NPC_FLAG_GUARD 0x0020u
#define NPC_FLAG_PERSISTENT 0x0040u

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
} NpcInfo;

/* Returns true and writes the ground height for (x, y). */
typedef bool (*NpcGroundFn)(float x, float y, float* out_z, void* user);

void npc_world_init(NpcWorld* world);
void npc_world_clear(NpcWorld* world);
/* Adds up to NPC_MAX actors.  Returns the number actually added; a duplicate
 * form ID replaces the existing actor instead of adding a second one. */
int npc_world_spawn(NpcWorld* world, const NpcSpawnDesc* descs, int count);

/* Idle behaviour.  ``paused`` freezes the simulation but keeps the state. */
void npc_world_update(NpcWorld* world, float dt, const float player_pos[3],
                      float player_yaw, bool paused);

/* Nearest live actor capsule along the view ray, or -1. */
int npc_raycast(const NpcWorld* world, const float eye[3], float yaw,
                float pitch, float max_dist, float* out_distance);
/* Same test with an explicit unit direction, used by weapon spread. */
int npc_raycast_dir(const NpcWorld* world, const float eye[3],
                    const float dir[3], float max_dist, float* out_distance);

bool npc_describe(const NpcWorld* world, int index, NpcInfo* out);
/* Applies damage.  Returns true when this hit killed the actor.  An essential
 * actor is left at 1 HP and never dies. */
bool npc_damage(NpcWorld* world, int index, float amount);
/* Writes a deterministic greeting line for the actor. */
bool npc_talk(const NpcWorld* world, int index, char* out, size_t out_size);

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
