/* Per-body-part hitboxes for placed actors.  See hitbox.h for the rationale. */
#include "hitbox.h"

#include <math.h>
#include <string.h>

/* Proportions of a humanoid, as fractions of the actor's total height.  They
 * were measured from the shipped human C3M (``republican_02_5525``, 129 units
 * from the soles to the top of the hair) by resolving its bind-pose bone
 * positions:
 *
 *   pelvis 0.529   spine 0.578   chest 0.707   neck 0.834   head 0.882
 *   shoulder 0.802   elbow 0.669   hand 0.532
 *   hip 0.529   knee 0.280   ankle 0.055
 *
 * The arm figures are the A-pose the poser produces, not the T-pose the mesh
 * is authored in: the poser drops the arms to -102 degrees, which puts the
 * hand at 0.53 of the height and 0.16 out from the spine. */
#define HB_HEAD_BOTTOM   0.845f
#define HB_HEAD_TOP      0.975f
#define HB_TORSO_BOTTOM  0.560f
/* The shoulders, not the neck.  A capsule's top end is a sphere, so the torso
 * reaches HB_TORSO_TOP + HB_TORSO_RADIUS = 0.845 -- exactly the head's bottom.
 * Stopping higher would let the wider torso sphere bulge into the head and
 * steal headshots from the side, which is the bug this module exists to fix. */
#define HB_TORSO_TOP     0.745f
#define HB_PELVIS_BOTTOM 0.470f
#define HB_PELVIS_TOP    0.575f
#define HB_SHOULDER_Z    0.800f
#define HB_SHOULDER_X    0.110f
#define HB_HAND_Z        0.530f
#define HB_HAND_X        0.160f
#define HB_HIP_Z         0.530f
#define HB_HIP_X         0.055f
#define HB_FOOT_Z        0.050f
#define HB_FOOT_X        0.052f

/* Radii as fractions of the actor's *height*, not of its interaction radius.
 * Scaling from the radius looked right for a full-size adult and broke for
 * everyone else: a half-height actor kept a 12.8-unit torso, whose top sphere
 * then reached above the head's centre and, being wider, was hit first from the
 * side -- every shot became a body shot.  Height scaling makes the whole layout
 * a true scaled copy, so the head stays reachable at the same relative height
 * whatever the actor's size.
 *
 * The numbers are the human's measured half-widths over its 129-unit height:
 * torso 12.9, pelvis 12.5, head 7.1, arm 4.1, leg 4.8. */
#define HB_HEAD_RADIUS   0.055f
#define HB_TORSO_RADIUS  0.100f
#define HB_PELVIS_RADIUS 0.097f
#define HB_ARM_RADIUS    0.032f
#define HB_LEG_RADIUS    0.037f

/* A broad actor gets its limbs spread wider, but only the limbs: widening the
 * torso or the head would put them back in each other's way.  These are
 * fractions of the interaction radius, and they are floors, so a normal
 * 129-tall, 16-radius person keeps the measured layout. */
#define HB_ARM_SPREAD    0.70f
#define HB_LEG_SPREAD    0.35f

/* A quadruped's body runs along its facing rather than standing up, and its
 * head is forward of the body.  Measured from ``nvbighorner`` (121 tall, 145
 * long): the spine runs from the tail at -0.33 to the neck at +0.31 of the
 * height along the facing, at 0.50 up; the head sits at 0.42..0.58 forward and
 * 0.70 up, with the eyes at 0.60 forward and 0.72 up.
 *
 * The body radius is deliberately small enough that the body's top stays below
 * the head's centre.  A fatter body swallows the head and every shot becomes a
 * body shot, which is exactly the bug this module exists to fix. */
#define HC_BODY_BACK    (-0.33f)
#define HC_BODY_FRONT    0.31f
#define HC_BODY_Z        0.500f
#define HC_BODY_RADIUS   0.160f
/* The girth may be widened for a broad animal, but never past the point where
 * the body's top sphere reaches the head's centre. */
#define HC_BODY_RADIUS_MAX 0.190f
#define HC_HEAD_BACK     0.42f
#define HC_HEAD_FRONT    0.58f
#define HC_HEAD_Z        0.700f
#define HC_HEAD_RADIUS   0.110f

static float dot3(const float a[3], const float b[3])
{
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
}

static bool ray_sphere(const float o[3], const float d[3], const float c[3],
                       float radius, float max_dist, float* out_t)
{
    float ox = o[0] - c[0], oy = o[1] - c[1], oz = o[2] - c[2];
    float b = ox * d[0] + oy * d[1] + oz * d[2];
    float cc = ox * ox + oy * oy + oz * oz - radius * radius;
    float disc = b * b - cc;
    float sq, t;
    if (disc < 0.0f)
        return false;
    sq = sqrtf(disc);
    t = -b - sq;
    if (t < 0.0f)
        t = -b + sq;
    if (t < 0.0f || t > max_dist)
        return false;
    *out_t = t;
    return true;
}

/* Ray against a capsule: the infinite cylinder around the segment, clipped to
 * the segment's extent, plus the two end spheres.  ``d`` must be unit length. */
static bool ray_capsule(const float o[3], const float d[3], const float a[3],
                        const float b[3], float radius, float max_dist,
                        float* out_t)
{
    float ba[3], oa[3], n[3];
    float len, inv;
    float best = max_dist;
    float t;
    bool hit = false;

    ba[0] = b[0] - a[0];
    ba[1] = b[1] - a[1];
    ba[2] = b[2] - a[2];
    len = sqrtf(dot3(ba, ba));
    if (len < 1e-4f)
        return ray_sphere(o, d, a, radius, max_dist, out_t);
    inv = 1.0f / len;
    n[0] = ba[0] * inv;
    n[1] = ba[1] * inv;
    n[2] = ba[2] * inv;

    oa[0] = o[0] - a[0];
    oa[1] = o[1] - a[1];
    oa[2] = o[2] - a[2];

    /* The eye inside the capsule means the actor is hit at zero range, which
     * the quadratic below would report as the exit point instead. */
    {
        float s = dot3(oa, n);
        float c[3], dx, dy, dz;
        if (s < 0.0f)
            s = 0.0f;
        else if (s > len)
            s = len;
        c[0] = a[0] + n[0] * s;
        c[1] = a[1] + n[1] * s;
        c[2] = a[2] + n[2] * s;
        dx = o[0] - c[0];
        dy = o[1] - c[1];
        dz = o[2] - c[2];
        if (dx * dx + dy * dy + dz * dz <= radius * radius)
        {
            *out_t = 0.0f;
            return true;
        }
    }

    {
        float dn = dot3(d, n);
        float on = dot3(oa, n);
        float dp[3], op[3];
        float qa, qb, qc, disc, sq, tc, s;

        dp[0] = d[0] - n[0] * dn;
        dp[1] = d[1] - n[1] * dn;
        dp[2] = d[2] - n[2] * dn;
        op[0] = oa[0] - n[0] * on;
        op[1] = oa[1] - n[1] * on;
        op[2] = oa[2] - n[2] * on;

        qa = dot3(dp, dp);
        qb = 2.0f * dot3(op, dp);
        qc = dot3(op, op) - radius * radius;
        if (qa > 1e-8f)
        {
            disc = qb * qb - 4.0f * qa * qc;
            if (disc >= 0.0f)
            {
                sq = sqrtf(disc);
                tc = (-qb - sq) / (2.0f * qa);
                if (tc < 0.0f)
                    tc = (-qb + sq) / (2.0f * qa);
                if (tc >= 0.0f && tc <= best)
                {
                    s = on + tc * dn;
                    if (s >= 0.0f && s <= len)
                    {
                        best = tc;
                        hit = true;
                    }
                }
            }
        }
    }

    if (ray_sphere(o, d, a, radius, best, &t))
    {
        best = t;
        hit = true;
    }
    if (ray_sphere(o, d, b, radius, best, &t))
    {
        best = t;
        hit = true;
    }
    if (hit)
        *out_t = best;
    return hit;
}

void hitbox_clear(HitboxSet* set)
{
    if (!set)
        return;
    memset(set, 0, sizeof *set);
}

/* Place a point given in the actor's local frame: ``lx`` along its right,
 * ``ly`` along its facing, ``lz`` up from the feet. */
static void place(float out[3], const float feet[3], const float right[3],
                  const float fwd[3], float lx, float ly, float lz)
{
    out[0] = feet[0] + right[0] * lx + fwd[0] * ly;
    out[1] = feet[1] + right[1] * lx + fwd[1] * ly;
    out[2] = feet[2] + lz;
}

static void add_capsule(HitboxSet* set, const float feet[3],
                        const float right[3], const float fwd[3],
                        float ax, float ay, float az, float bx, float by,
                        float bz, float radius, u8 part)
{
    HitboxCapsule* c;
    if (set->count >= HITBOX_MAX_CAPSULES)
        return;
    c = &set->capsules[set->count++];
    place(c->a, feet, right, fwd, ax, ay, az);
    place(c->b, feet, right, fwd, bx, by, bz);
    c->radius = radius;
    c->part = part;
}

/* The actor's local axes.  NIF +X is its right and NIF +Y its facing; the
 * poser turns the mesh by yaw - 90 degrees, so those two land here. */
static void actor_axes(float yaw, float right[3], float fwd[3])
{
    right[0] = sinf(yaw);
    right[1] = -cosf(yaw);
    right[2] = 0.0f;
    fwd[0] = cosf(yaw);
    fwd[1] = sinf(yaw);
    fwd[2] = 0.0f;
}

void hitbox_humanoid(HitboxSet* set, const float feet[3], float yaw,
                     float height, float radius)
{
    float right[3], fwd[3];
    float h, arm_x, leg_x;

    if (!set)
        return;
    hitbox_clear(set);
    if (!feet)
        return;
    if (height < 1.0f)
        height = 1.0f;
    if (radius < 0.5f)
        radius = 0.5f;
    h = height;
    actor_axes(yaw, right, fwd);

    /* Only the limb spread follows the interaction radius; see HB_ARM_SPREAD. */
    arm_x = HB_SHOULDER_X * h;
    if (HB_ARM_SPREAD * radius > arm_x)
        arm_x = HB_ARM_SPREAD * radius;
    leg_x = HB_HIP_X * h;
    if (HB_LEG_SPREAD * radius > leg_x)
        leg_x = HB_LEG_SPREAD * radius;

    add_capsule(set, feet, right, fwd, 0.0f, 0.0f, HB_HEAD_BOTTOM * h,
                0.0f, 0.0f, HB_HEAD_TOP * h, HB_HEAD_RADIUS * h,
                HITBOX_PART_HEAD);
    add_capsule(set, feet, right, fwd, 0.0f, 0.0f, HB_TORSO_BOTTOM * h,
                0.0f, 0.0f, HB_TORSO_TOP * h, HB_TORSO_RADIUS * h,
                HITBOX_PART_TORSO);
    add_capsule(set, feet, right, fwd, 0.0f, 0.0f, HB_PELVIS_BOTTOM * h,
                0.0f, 0.0f, HB_PELVIS_TOP * h, HB_PELVIS_RADIUS * h,
                HITBOX_PART_PELVIS);

    /* The actor's left is -X in NIF space, so it is -right here. */
    add_capsule(set, feet, right, fwd, -arm_x, 0.0f, HB_SHOULDER_Z * h,
                -HB_HAND_X * h, 0.0f, HB_HAND_Z * h, HB_ARM_RADIUS * h,
                HITBOX_PART_ARM_L);
    add_capsule(set, feet, right, fwd, arm_x, 0.0f, HB_SHOULDER_Z * h,
                HB_HAND_X * h, 0.0f, HB_HAND_Z * h, HB_ARM_RADIUS * h,
                HITBOX_PART_ARM_R);
    add_capsule(set, feet, right, fwd, -leg_x, 0.0f, HB_HIP_Z * h,
                -HB_FOOT_X * h, 0.0f, HB_FOOT_Z * h, HB_LEG_RADIUS * h,
                HITBOX_PART_LEG_L);
    add_capsule(set, feet, right, fwd, leg_x, 0.0f, HB_HIP_Z * h,
                HB_FOOT_X * h, 0.0f, HB_FOOT_Z * h, HB_LEG_RADIUS * h,
                HITBOX_PART_LEG_R);
}

void hitbox_creature(HitboxSet* set, const float feet[3], float yaw,
                     float height, float radius)
{
    float right[3], fwd[3];
    float h, body_r;

    if (!set)
        return;
    hitbox_clear(set);
    if (!feet)
        return;
    if (height < 1.0f)
        height = 1.0f;
    if (radius < 0.5f)
        radius = 0.5f;
    h = height;
    actor_axes(yaw, right, fwd);

    body_r = HC_BODY_RADIUS * h;
    if (0.55f * radius > body_r)
        body_r = 0.55f * radius;
    if (body_r > HC_BODY_RADIUS_MAX * h)
        body_r = HC_BODY_RADIUS_MAX * h;

    add_capsule(set, feet, right, fwd, 0.0f, HC_BODY_BACK * h, HC_BODY_Z * h,
                0.0f, HC_BODY_FRONT * h, HC_BODY_Z * h, body_r,
                HITBOX_PART_TORSO);
    add_capsule(set, feet, right, fwd, 0.0f, HC_HEAD_BACK * h, HC_HEAD_Z * h,
                0.0f, HC_HEAD_FRONT * h, HC_HEAD_Z * h, HC_HEAD_RADIUS * h,
                HITBOX_PART_HEAD);
}

u8 hitbox_raycast(const HitboxSet* set, const float origin[3],
                  const float dir[3], float max_dist, float* out_t)
{
    float d[3];
    float len, best = max_dist;
    u8 best_part = HITBOX_PART_NONE;
    int i;

    if (!set || !origin || !dir || set->count <= 0 || max_dist <= 0.0f)
        return HITBOX_PART_NONE;
    len = sqrtf(dot3(dir, dir));
    if (len < 1e-6f)
        return HITBOX_PART_NONE;
    d[0] = dir[0] / len;
    d[1] = dir[1] / len;
    d[2] = dir[2] / len;

    for (i = 0; i < set->count; ++i)
    {
        const HitboxCapsule* c = &set->capsules[i];
        float t;
        if (!ray_capsule(origin, d, c->a, c->b, c->radius, best, &t))
            continue;
        best = t;
        best_part = c->part;
    }
    if (best_part != HITBOX_PART_NONE && out_t)
        *out_t = best;
    return best_part;
}

float hitbox_damage_multiplier(u8 part)
{
    switch (part)
    {
    case HITBOX_PART_HEAD:
        return 2.0f;
    case HITBOX_PART_ARM_L:
    case HITBOX_PART_ARM_R:
    case HITBOX_PART_LEG_L:
    case HITBOX_PART_LEG_R:
        /* Fallout halves limb damage.  Three quarters is used here because a
         * half-damage leg hit reads as a miss at 400x240, where the player
         * cannot see which limb the crosshair was over. */
        return 0.75f;
    default:
        return 1.0f;
    }
}

const char* hitbox_part_name(u8 part)
{
    switch (part)
    {
    case HITBOX_PART_HEAD:   return "HEAD";
    case HITBOX_PART_TORSO:  return "TORSO";
    case HITBOX_PART_PELVIS: return "PELVIS";
    case HITBOX_PART_ARM_L:  return "ARM";
    case HITBOX_PART_ARM_R:  return "ARM";
    case HITBOX_PART_LEG_L:  return "LEG";
    case HITBOX_PART_LEG_R:  return "LEG";
    default:                 return "BODY";
    }
}
