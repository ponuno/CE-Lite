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
    int gx, gy;
    u32 flags;
    float terrain[G5M_TERRAIN_POINTS];
    int door_count;
    G5mDoor* doors;
    int shape_count;
    G5mShape* shapes;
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
