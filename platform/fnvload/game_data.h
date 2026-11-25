#ifndef FNVLOAD_GAME_DATA_H
#define FNVLOAD_GAME_DATA_H

#include <3ds.h>
#include <stdbool.h>

#ifdef __cplusplus
extern "C" {
#endif

#define G5M_TERRAIN_GRID 33
#define G5M_TERRAIN_POINTS (G5M_TERRAIN_GRID * G5M_TERRAIN_GRID)
#define G5M_MAX_SCENES 8
#define G5M_MAX_CELLS 128

#define G5M_SCENE_EXTERIOR 0x1
#define G5M_SCENE_HAS_WATER 0x2
#define G5M_SCENE_INTERIOR 0x4

#define G5M_CELL_HAS_TERRAIN 0x1
#define G5M_CELL_INTERIOR 0x2

#define G5M_SHAPE_BOX 1
#define G5M_SHAPE_SPHERE 2
#define G5M_SHAPE_CAPSULE 3
#define G5M_SHAPE_CONVEX 4
#define G5M_SHAPE_TRIANGLE_MESH 5

/* Door destination kinds (G5mDoor.dest_scene). */
#define G5M_DOOR_UNKNOWN -1
#define G5M_DOOR_SAME_CELL 0
#define G5M_DOOR_EXTERIOR 1
#define G5M_DOOR_INTERIOR 2

/* Version 3 added the per-cell dynamic-object section.  Version 4 added the
 * per-cell NPC section.  Version 5 added loose items, container contents and
 * per-NPC inventories.  Readers accept 2 through 5. */
#define G5M_VERSION_MIN 2
#define G5M_VERSION_MAX 5

/* On-disk body types.  Must match PhysicsBodyType in physics_objects.h. */
#define G5M_BODY_STATIC 0
#define G5M_BODY_DYNAMIC 1
#define G5M_BODY_KINEMATIC 2
#define G5M_BODY_TRIGGER 3
#define G5M_BODY_PROJECTILE 4

/* On-disk body flags.  Must match PHYSICS_FLAG_* in physics_objects.h. */
#define G5M_FLAG_PICKUP 0x0001u
#define G5M_FLAG_PUSH 0x0002u
#define G5M_FLAG_THROW 0x0004u
#define G5M_FLAG_ACTIVATE 0x0008u
#define G5M_FLAG_BREAKABLE 0x0010u
#define G5M_FLAG_PERSISTENT 0x0020u
#define G5M_FLAG_NO_PLAYER_COLLIDE 0x0040u
#define G5M_FLAG_APPROXIMATED 0x0080u
#define G5M_FLAG_LOCKED 0x0100u
#define G5M_FLAG_DOOR 0x0200u
#define G5M_FLAG_TRIGGER 0x0400u

/* On-disk interaction bits.  Must match PHYSICS_ACTION_* in
 * physics_interaction.h. */
#define G5M_ACTION_PUSH 0x01u
#define G5M_ACTION_PICKUP 0x02u
#define G5M_ACTION_DROP 0x04u
#define G5M_ACTION_THROW 0x08u
#define G5M_ACTION_ACTIVATE 0x10u
#define G5M_ACTION_OPEN 0x20u
#define G5M_ACTION_TRIGGER 0x40u
#define G5M_ACTION_DAMAGE 0x80u

#define G5M_DYNAMIC_RECORD_SIZE 108

/* On-disk NPC flags.  Must match NPC_FLAG_* in npc.h. */
#define G5M_NPC_HOSTILE 0x0001u
#define G5M_NPC_ESSENTIAL 0x0002u
#define G5M_NPC_DEAD 0x0004u
#define G5M_NPC_FRIENDLY 0x0008u
#define G5M_NPC_TRADER 0x0010u
#define G5M_NPC_GUARD 0x0020u
#define G5M_NPC_PERSISTENT 0x0040u
/* A biped: the runtime lays out the humanoid hitbox rather than the quadruped
 * one.  Set for every NPC_ record. */
#define G5M_NPC_HUMANOID 0x0080u

#define G5M_NPC_NAME_MAX 32
#define G5M_NPC_RECORD_SIZE 72

/* G5M v5 item sections.  The converter caps a container at 8 stacks, which is
 * also LOOT_MAX_ITEMS in loot.h, so a record always fits the runtime pool. */
#define G5M_ITEM_RECORD_SIZE 44
#define G5M_CONTAINER_HEADER_SIZE 12
#define G5M_NPC_ITEMS_HEADER_SIZE 8
#define G5M_ITEM_ENTRY_SIZE 8
#define G5M_MAX_STACKS 8

typedef struct
{
    u32 form_id;
    float pos[3];
    float yaw;
    float aabb[6];
    int dest_scene;
    int dest_cell;
    float dest_pos[3];
    float dest_yaw;
    bool locked;
} G5mDoor;

typedef struct
{
    u32 type;
    float transform[16];
    float dims[3];
    float bounds[6];
    u32 vertex_count;
    float* vertices;       /* vertex_count * 3 */
    u32 index_count;
    u16* indices;
} G5mShape;

typedef struct
{
    u32 form_id;
    u32 base_form_id;
    u32 flags;
    u32 body_type;
    u32 shape_type;
    float position[3];
    float rotation[4];     /* quaternion x, y, z, w */
    float shape_data[8];
    float mass;
    float friction;
    float restitution;
    u32 material;
    u32 interaction_flags;
    u32 breakable_id;
    u32 linked_reference;
} G5mDynamic;

typedef struct
{
    u32 base_form_id;
    int count;
} G5mItemStack;

typedef struct
{
    u32 form_id;
    u32 base_form_id;
    u32 flags;
    float pos[3];
    float yaw;
    float health;
    float radius;
    float height;
    char name[G5M_NPC_NAME_MAX];
    /* CNTO of the base object: what the corpse drops. */
    int item_count;
    G5mItemStack items[G5M_MAX_STACKS];
} G5mNpc;

/* One loose placed item the player can pick up off the ground. */
typedef struct
{
    u32 form_id;
    u32 base_form_id;
    u32 flags;
    float pos[3];
    float rot[3];
    int count;
    int value;
    float weight;
} G5mItem;

/* Contents of one CONT reference, straight from its CNTO subrecords. */
typedef struct
{
    u32 form_id;
    u32 base_form_id;
    int item_count;
    G5mItemStack items[G5M_MAX_STACKS];
} G5mContainer;

typedef struct
{
    u32 form_id;
    int gx, gy;
    u32 flags;
    float terrain[G5M_TERRAIN_POINTS];
    int door_count;
    G5mDoor* doors;
    int shape_count;
    G5mShape* shapes;
    int dynamic_count;
    G5mDynamic* dynamics;
    int npc_count;
    G5mNpc* npcs;
    int item_count;
    G5mItem* items;
    int container_count;
    G5mContainer* containers;
} G5mCell;

typedef struct
{
    u32 form_id;
    int grid_x, grid_y;
    u32 flags;
    float water_height;
    float spawn[3];
    float spawn_yaw;
    int cell_count;
    G5mCell* cells;
    float lod_aabb[6];
} G5mScene;

/* Reads the whole sidecar (it is small: ~4.3 KiB of terrain per cell). */
bool game_data_load(const char* path);
void game_data_free(void);
/* M5: load one cell sidecar without disturbing the singleton used by the
 * stage-4/area path.  Returns an owned scene (free with game_data_scene_free). */
G5mScene* game_data_read_scene(const char* path);
void game_data_scene_free(G5mScene* scene);
int game_data_scene_count(void);
const G5mScene* game_data_scene(int index);
const G5mCell* game_data_find_cell(int gx, int gy);
const G5mCell* game_data_cell_by_formid(u32 form_id);
/* Same triangle split as the rendered terrain mesh. */
bool game_data_terrain_height(const G5mCell* cell, float x, float y,
                              float* out_height);

#ifdef __cplusplus
}
#endif

#endif
