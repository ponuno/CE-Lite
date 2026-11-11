/* Door interaction: view ray vs G5M door AABBs. */

#include <3ds.h>
#include <math.h>

#include "interact.h"
#include "game_data.h"

static bool ray_aabb(const float origin[3], const float dir[3],
                     const float bounds[6], float max_dist, float* out_t)
{
    float tmin = 0.0f;
    float tmax = max_dist;
    for (int i = 0; i < 3; ++i)
    {
        float lo = bounds[i];
        float hi = bounds[i + 3];
        if (fabsf(dir[i]) < 1e-6f)
        {
            if (origin[i] < lo || origin[i] > hi)
                return false;
        }
        else
        {
            float t1 = (lo - origin[i]) / dir[i];
            float t2 = (hi - origin[i]) / dir[i];
            if (t1 > t2) { float tmp = t1; t1 = t2; t2 = tmp; }
            if (t1 > tmin) tmin = t1;
            if (t2 < tmax) tmax = t2;
            if (tmin > tmax)
                return false;
        }
    }
    *out_t = tmin;
    return true;
}

const G5mDoor* interact_find_door_cell(const G5mCell* cell, const float eye[3],
                                       float yaw, float pitch, float max_dist,
                                       float* out_distance)
{
    if (!cell) return NULL;
    float cp = cosf(pitch);
    float dir[3] = { cp * cosf(yaw), cp * sinf(yaw), sinf(pitch) };
    const G5mDoor* best = NULL;
    float best_t = max_dist;
    for (int di = 0; di < cell->door_count; ++di)
    {
        const G5mDoor* door = &cell->doors[di];
        float t;
        if (ray_aabb(eye, dir, door->aabb, best_t, &t) && t < best_t)
        {
            best_t = t;
            best = door;
        }
    }
    if (out_distance) *out_distance = best_t;
    return best;
}

const G5mDoor* interact_find_door(const G5mScene* scene, const float eye[3],
                                  float yaw, float pitch, float max_dist,
                                  float* out_distance)
{
    if (!scene) return NULL;
    const G5mDoor* best = NULL;
    float best_t = max_dist;
    for (int ci = 0; ci < scene->cell_count; ++ci)
    {
        float t;
        const G5mDoor* door = interact_find_door_cell(
            &scene->cells[ci], eye, yaw, pitch, best_t, &t);
        if (door)
        {
            best_t = t;
            best = door;
        }
    }
    if (out_distance) *out_distance = best_t;
    return best;
}
