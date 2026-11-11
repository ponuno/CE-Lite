/* Screen-space LOD selection with hysteresis.
 *
 * Distance alone is a poor LOD selector: a long wall and a small crate at the
 * same distance occupy very different screen areas.  This module converts a
 * world-space radius and a view distance into a projected pixel size and maps
 * that to a LOD level, with a dead band so a mesh sitting on a threshold does
 * not flip every frame.
 *
 * Default policy (the starting point from the optimization contract):
 *
 *   LOD0      projected size > 100 px
 *   LOD1      50..100 px
 *   LOD2      20..50 px
 *   LOD3      8..20 px
 *   impostor  below 8 px
 *
 * The exit thresholds are the enter thresholds scaled by (1 - hysteresis), so
 * a mesh enters LOD1 below 45 px but only returns to LOD0 above 100 px.
 *
 * The module is platform-neutral so the projection, the hysteresis and the
 * cull threshold are unit tested on the host.
 */
#ifndef FNVLOAD_LOD_SELECT_H
#define FNVLOAD_LOD_SELECT_H

#include "pipboy_types.h"

#ifdef __cplusplus
extern "C" {
#endif

#define LOD_MAX_LEVELS 5
#define LOD_IMPOSTOR_LEVEL (LOD_MAX_LEVELS - 1)

typedef struct LodPolicy
{
    int levels;
    /* Minimum projected size to be at this level.  enter_px[0] is the LOD0
     * threshold; the last level uses 0 so it always matches. */
    float enter_px[LOD_MAX_LEVELS];
    /* Size below which the mesh leaves this level for a coarser one. */
    float exit_px[LOD_MAX_LEVELS];
    /* Below this projected size the mesh is not submitted at all. */
    float cull_px;
} LodPolicy;

typedef struct LodState
{
    int level;
    bool valid;
} LodState;

/* Fill the default policy.  ``hysteresis`` is clamped to 0..0.5. */
void lod_policy_default(LodPolicy* policy);
void lod_policy_set_hysteresis(LodPolicy* policy, float hysteresis);
/* Replace the enter thresholds; exit thresholds are recomputed from the
 * current hysteresis.  ``count`` must be LOD_MAX_LEVELS. */
void lod_policy_set_thresholds(LodPolicy* policy, const float* enter_px,
                               int count);

/* Projected diameter in pixels of a sphere of ``radius`` at ``distance``.
 * ``fov_y_deg`` is the vertical field of view and ``screen_height`` the
 * render-target height.  Returns 0 for a degenerate input. */
float lod_projected_size_px(float radius, float distance, float fov_y_deg,
                            int screen_height);

/* Pick a level for the current projected size, honouring the dead band.
 * ``state`` carries the previous level; pass a zeroed state on first use. */
int lod_select(const LodPolicy* policy, LodState* state, float projected_px);

/* True when the mesh is below the cull threshold and must not be drawn. */
bool lod_should_cull(const LodPolicy* policy, float projected_px);

#ifdef __cplusplus
}
#endif

#endif
