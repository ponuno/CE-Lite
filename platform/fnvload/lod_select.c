/* Screen-space LOD selection with hysteresis.
 *
 * See lod_select.h for the policy and the thresholds.
 */
#include "lod_select.h"

#include <math.h>
#include <string.h>

#define LOD_DEFAULT_HYSTERESIS 0.10f

static const float s_default_enter[LOD_MAX_LEVELS] =
{
    100.0f, 50.0f, 20.0f, 8.0f, 0.0f
};

static void recompute_exit(LodPolicy* policy, float hysteresis)
{
    if (!policy) return;
    if (hysteresis < 0.0f) hysteresis = 0.0f;
    if (hysteresis > 0.5f) hysteresis = 0.5f;
    for (int i = 0; i < LOD_MAX_LEVELS; ++i)
        policy->exit_px[i] = policy->enter_px[i] * (1.0f - hysteresis);
}

void lod_policy_default(LodPolicy* policy)
{
    if (!policy) return;
    memset(policy, 0, sizeof *policy);
    policy->levels = LOD_MAX_LEVELS;
    for (int i = 0; i < LOD_MAX_LEVELS; ++i)
        policy->enter_px[i] = s_default_enter[i];
    policy->cull_px = 2.0f;
    recompute_exit(policy, LOD_DEFAULT_HYSTERESIS);
}

void lod_policy_set_hysteresis(LodPolicy* policy, float hysteresis)
{
    recompute_exit(policy, hysteresis);
}

void lod_policy_set_thresholds(LodPolicy* policy, const float* enter_px,
                               int count)
{
    if (!policy || !enter_px || count != LOD_MAX_LEVELS)
        return;
    /* Keep the hysteresis implied by the current exit thresholds. */
    float hysteresis = LOD_DEFAULT_HYSTERESIS;
    if (policy->enter_px[0] > 0.0f)
    {
        float ratio = policy->exit_px[0] / policy->enter_px[0];
        if (ratio >= 0.5f && ratio <= 1.0f)
            hysteresis = 1.0f - ratio;
    }
    for (int i = 0; i < LOD_MAX_LEVELS; ++i)
        policy->enter_px[i] = enter_px[i];
    recompute_exit(policy, hysteresis);
}

float lod_projected_size_px(float radius, float distance, float fov_y_deg,
                            int screen_height)
{
    if (radius <= 0.0f || distance <= 0.0f || screen_height <= 0)
        return 0.0f;
    float half_fov = fov_y_deg * 0.5f * (3.14159265f / 180.0f);
    float tan_half = tanf(half_fov);
    if (tan_half <= 0.0001f)
        return 0.0f;
    /* Diameter of the sphere projected onto the near plane, scaled to the
     * render target height. */
    float px = (2.0f * radius) * ((float)screen_height * 0.5f) /
               (distance * tan_half);
    return px > 0.0f ? px : 0.0f;
}

int lod_select(const LodPolicy* policy, LodState* state, float projected_px)
{
    if (!policy || !state)
        return 0;
    int levels = policy->levels;
    if (levels < 1) levels = 1;
    if (levels > LOD_MAX_LEVELS) levels = LOD_MAX_LEVELS;

    int level = state->valid ? state->level : 0;
    if (level < 0) level = 0;
    if (level >= levels) level = levels - 1;

    /* Coarsen while the mesh is below the exit threshold of its level. */
    while (level + 1 < levels && projected_px < policy->exit_px[level])
        ++level;
    /* Refine while the mesh is above the enter threshold of the finer level. */
    while (level > 0 && projected_px > policy->enter_px[level - 1])
        --level;

    state->level = level;
    state->valid = true;
    return level;
}

bool lod_should_cull(const LodPolicy* policy, float projected_px)
{
    if (!policy) return false;
    if (policy->cull_px <= 0.0f) return false;
    return projected_px < policy->cull_px;
}
