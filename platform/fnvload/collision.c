/* Capsule controller against the G5M terrain heightfield.
 *
 * Stage 5 M2 only needs the ground: the player must not fall through and must
 * be able to walk up the Goodsprings slopes.  Static bhk primitives will be
 * resolved here in M3, before the terrain clamp.
 */

#include <3ds.h>
#include <math.h>

#include "collision.h"
#include "game_data.h"

static const G5mCell* cell_at(float x, float y)
{
    int gx = (int)floorf(x / 4096.0f);
    int gy = (int)floorf(y / 4096.0f);
    const G5mCell* cell = game_data_find_cell(gx, gy);
    if (cell) return cell;
    /* Cell borders: the shared terrain vertex makes either cell valid. */
    float tmp;
    for (int dx = -1; dx <= 1; ++dx)
        for (int dy = -1; dy <= 1; ++dy)
        {
            cell = game_data_find_cell(gx + dx, gy + dy);
            if (cell && game_data_terrain_height(cell, x, y, &tmp))
                return cell;
        }
    return NULL;
}

void collision_reset(void)
{
}

bool collision_terrain_height(float x, float y, float* out_height)
{
    const G5mCell* cell = cell_at(x, y);
    if (!cell) return false;
    return game_data_terrain_height(cell, x, y, out_height);
}

void collision_move_capsule(float pos[3], float vel[3], float radius,
                            float height, float dt, bool* grounded)
{
    (void)radius;
    (void)height;
    if (dt <= 0.0f) return;

    pos[0] += vel[0] * dt;
    pos[1] += vel[1] * dt;
    pos[2] += vel[2] * dt;

    float ground;
    if (collision_terrain_height(pos[0], pos[1], &ground))
    {
        if (pos[2] <= ground)
        {
            pos[2] = ground;
            if (vel[2] < 0.0f) vel[2] = 0.0f;
            *grounded = true;
            return;
        }
    }
    *grounded = false;
}
