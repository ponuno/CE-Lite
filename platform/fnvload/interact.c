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
        /* The stored AABB is a coarse box around the door reference origin,
         * which is usually the hinge, not the middle of the leaf.  Inflate it
         * before the ray test so aiming anywhere on the door works, as in the
         * original game. */
        float bounds[6] = {
            door->aabb[0] - 24.0f, door->aabb[1] - 24.0f,
            door->aabb[2] - 12.0f,
            door->aabb[3] + 24.0f, door->aabb[4] + 24.0f,
            door->aabb[5] + 24.0f,
        };
        float t;
        if (ray_aabb(eye, dir, bounds, best_t, &t) && t < best_t)
        {
            best_t = t;
            best = door;
        }
    }
    /* Proximity fallback: stand next to a door and look roughly at it.  This
     * is the "press A anywhere on the door" behaviour; without it the player
     * has to put the crosshair on the hinge-sized AABB. */
    if (!best)
    {
        float best_d2 = 0.0f;
        for (int di = 0; di < cell->door_count; ++di)
        {
            const G5mDoor* door = &cell->doors[di];
            float cx = (door->aabb[0] + door->aabb[3]) * 0.5f;
            float cy = (door->aabb[1] + door->aabb[4]) * 0.5f;
            float cz = (door->aabb[2] + door->aabb[5]) * 0.5f;
            float dx = cx - eye[0];
            float dy = cy - eye[1];
            float dz = cz - eye[2];
            float d2 = dx * dx + dy * dy + dz * dz;
            if (d2 > max_dist * max_dist) continue;
            float len = sqrtf(d2);
            if (len > 1e-4f)
            {
                float dot = (dx * dir[0] + dy * dir[1] + dz * dir[2]) / len;
                if (dot < 0.35f) continue;
            }
            if (!best || d2 < best_d2)
            {
                best = door;
                best_d2 = d2;
                best_t = sqrtf(d2);
            }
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
