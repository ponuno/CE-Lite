/* Per-body-part hitboxes for placed actors.
 *
 * An actor used to be one vertical capsule: a cylinder of ``radius`` around the
 * Z axis, ``height`` tall.  That is wrong in two ways.  The converter sized it
 * 72 units tall while the shipped human mesh is 128, so the head and the upper
 * chest sat outside the hitbox and could not be shot at all; and a single
 * capsule cannot tell a headshot from a hit on the boot.
 *
 * This module replaces the capsule with a small set of capsules laid out on a
 * humanoid skeleton -- head, torso, pelvis, two arms, two legs -- so a ray
 * reports *which* part it struck and the caller can scale the damage the way
 * Fallout does.
 *
 * The layout is analytic rather than driven by the posed skeleton.  The
 * proportions below were measured from the shipped human C3M
 * (``republican_02_5525``, 129 units tall) so the capsules sit where the mesh
 * actually is, but they are scaled from the actor's own height, so one table
 * serves every actor.  Deriving them from the posed bones instead
 * would follow the arm swing, at the cost of a per-frame dependency on the
 * renderer and a hitbox that lags the actor by a frame; at 400x240 the swing
 * is a couple of pixels and not worth either.
 *
 * The module is platform-neutral: no libctru, no renderer, no physics.  The
 * host tests drive it directly.
 */
#ifndef FNVLOAD_HITBOX_H
#define FNVLOAD_HITBOX_H

#include <stdbool.h>

#include "pipboy_types.h"

#ifdef __cplusplus
extern "C" {
#endif

/* Head, torso, pelvis, two arms, two legs.  A creature gets body + head. */
#define HITBOX_MAX_CAPSULES 8

typedef enum HitboxPart
{
    HITBOX_PART_NONE = 0,
    HITBOX_PART_HEAD,
    HITBOX_PART_TORSO,
    HITBOX_PART_PELVIS,
    HITBOX_PART_ARM_L,
    HITBOX_PART_ARM_R,
    HITBOX_PART_LEG_L,
    HITBOX_PART_LEG_R,
    HITBOX_PART_COUNT
} HitboxPart;

/* A capsule is a segment plus a radius, so it covers a limb that is not
 * vertical.  ``part`` is a HitboxPart. */
typedef struct HitboxCapsule
{
    float a[3];
    float b[3];
    float radius;
    u8 part;
} HitboxCapsule;

typedef struct HitboxSet
{
    HitboxCapsule capsules[HITBOX_MAX_CAPSULES];
    int count;
} HitboxSet;

void hitbox_clear(HitboxSet* set);

/* Lay out a humanoid.  ``feet`` is the actor's ground position, ``yaw`` its
 * facing in radians (0 = +X, matching the runtime), ``height`` the distance
 * from the feet to the top of the head and ``radius`` the torso half-width.
 * Both are in world units; the shipped human is 129 tall with a 16 radius.
 *
 * The layout is scaled from ``height``, so a short actor gets a proportionally
 * short hitbox and its head stays reachable at the same relative height.
 * ``radius`` only widens the limb spread, for an actor broader than a scaled
 * human. */
void hitbox_humanoid(HitboxSet* set, const float feet[3], float yaw,
                     float height, float radius);

/* Lay out a quadruped: one capsule along the body and one for the head, which
 * sits forward of the body rather than on top of it.  ``radius`` may widen the
 * body's girth, but never far enough for the body to swallow the head. */
void hitbox_creature(HitboxSet* set, const float feet[3], float yaw,
                     float height, float radius);

/* Nearest capsule along the ray.  Returns the HitboxPart struck, or
 * HITBOX_PART_NONE, and writes the distance into ``out_t``.  ``dir`` need not
 * be normalised; ``max_dist`` is measured in units of ``dir``'s length. */
u8 hitbox_raycast(const HitboxSet* set, const float origin[3],
                  const float dir[3], float max_dist, float* out_t);

/* Fallout's per-part damage scale: a headshot does double, a limb three
 * quarters.  Anything unknown is a plain body hit. */
float hitbox_damage_multiplier(u8 part);

/* "HEAD", "TORSO", "ARM", "LEG" -- for the hit notification and the log. */
const char* hitbox_part_name(u8 part);

#ifdef __cplusplus
}
#endif

#endif
