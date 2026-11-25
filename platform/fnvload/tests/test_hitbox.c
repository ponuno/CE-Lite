/* Host unit tests for the body-part hitbox module.
 *
 *   make -C platform/fnvload/tests run
 *
 * The layout numbers are the ones measured from the shipped C3Ms -- the human
 * ``republican_02_5525`` (129 units tall) and the ``nvbighorner`` (121 tall) --
 * so the assertions below are the geometry the game actually draws, not a
 * synthetic stand-in.
 */
#include <math.h>
#include <stdio.h>
#include <string.h>

#include "hitbox.h"
#include "pipboy_types.h"

static int s_failures;
static int s_checks;

#define CHECK(cond) do { \
    ++s_checks; \
    if (!(cond)) { \
        ++s_failures; \
        printf("FAIL %s:%d: %s\n", __FILE__, __LINE__, #cond); \
    } \
} while (0)

#define HUMAN_HEIGHT 129.0f
#define HUMAN_RADIUS 16.0f

static void test_layout(void)
{
    HitboxSet set;
    float feet[3] = { 0.0f, 0.0f, 0.0f };
    int i, heads = 0, torsos = 0, arms = 0, legs = 0;

    hitbox_humanoid(&set, feet, 0.0f, HUMAN_HEIGHT, HUMAN_RADIUS);
    CHECK(set.count == 7);
    for (i = 0; i < set.count; ++i)
    {
        const HitboxCapsule* c = &set.capsules[i];
        CHECK(c->radius > 0.0f);
        CHECK(c->part != HITBOX_PART_NONE);
        switch (c->part)
        {
        case HITBOX_PART_HEAD:   ++heads; break;
        case HITBOX_PART_TORSO:  ++torsos; break;
        case HITBOX_PART_ARM_L:
        case HITBOX_PART_ARM_R:  ++arms; break;
        case HITBOX_PART_LEG_L:
        case HITBOX_PART_LEG_R:  ++legs; break;
        default: break;
        }
    }
    CHECK(heads == 1);
    CHECK(torsos == 1);
    CHECK(arms == 2);
    CHECK(legs == 2);

    /* The head capsule has to sit on the head, not on the chest: the mesh's
     * head spans z 105..128 of a 129-unit body, and the hair reaches 129. */
    for (i = 0; i < set.count; ++i)
    {
        const HitboxCapsule* c = &set.capsules[i];
        if (c->part != HITBOX_PART_HEAD)
            continue;
        CHECK(c->a[2] > 100.0f);
        CHECK(c->b[2] > c->a[2]);
        CHECK(c->b[2] + c->radius > 128.0f);
    }

    /* Nothing may reach below the soles or above the hair. */
    for (i = 0; i < set.count; ++i)
    {
        const HitboxCapsule* c = &set.capsules[i];
        float lo = c->a[2] < c->b[2] ? c->a[2] : c->b[2];
        float hi = c->a[2] < c->b[2] ? c->b[2] : c->a[2];
        CHECK(lo - c->radius > -1.0f);
        CHECK(hi + c->radius < HUMAN_HEIGHT + 8.0f);
    }
}

static void test_ray_parts(void)
{
    HitboxSet set;
    float feet[3] = { 0.0f, 0.0f, 0.0f };
    float eye[3], dir[3] = { 1.0f, 0.0f, 0.0f };
    float t;
    u8 part;

    hitbox_humanoid(&set, feet, 0.0f, HUMAN_HEIGHT, HUMAN_RADIUS);

    /* Straight at the face, from the actor's right. */
    eye[0] = -200.0f; eye[1] = 0.0f; eye[2] = HUMAN_HEIGHT * 0.91f;
    part = hitbox_raycast(&set, eye, dir, 1000.0f, &t);
    CHECK(part == HITBOX_PART_HEAD);
    CHECK(t > 190.0f && t < 200.0f);

    /* The chest. */
    eye[2] = HUMAN_HEIGHT * 0.72f;
    part = hitbox_raycast(&set, eye, dir, 1000.0f, &t);
    CHECK(part == HITBOX_PART_TORSO);

    /* The chin, from the side.  The torso's top sphere stops at the head's
     * bottom, so the whole head is a headshot rather than only its upper half. */
    eye[2] = HUMAN_HEIGHT * 0.86f;
    part = hitbox_raycast(&set, eye, dir, 1000.0f, &t);
    CHECK(part == HITBOX_PART_HEAD);

    /* Just below the jaw is still the torso. */
    eye[2] = HUMAN_HEIGHT * 0.81f;
    part = hitbox_raycast(&set, eye, dir, 1000.0f, &t);
    CHECK(part == HITBOX_PART_TORSO);

    /* The pelvis. */
    eye[2] = HUMAN_HEIGHT * 0.52f;
    part = hitbox_raycast(&set, eye, dir, 1000.0f, &t);
    CHECK(part == HITBOX_PART_PELVIS);

    /* Above the head and below the feet must miss. */
    eye[2] = HUMAN_HEIGHT * 1.10f;
    part = hitbox_raycast(&set, eye, dir, 1000.0f, &t);
    CHECK(part == HITBOX_PART_NONE);
    eye[2] = -5.0f;
    part = hitbox_raycast(&set, eye, dir, 1000.0f, &t);
    CHECK(part == HITBOX_PART_NONE);

    /* At knee height from the actor's right the ray passes between the legs:
     * they are separate capsules, which is the point of the change. */
    eye[2] = HUMAN_HEIGHT * 0.28f;
    part = hitbox_raycast(&set, eye, dir, 1000.0f, &t);
    CHECK(part == HITBOX_PART_NONE);

    /* From straight in front, the same height meets the near leg. */
    eye[0] = 0.0f; eye[1] = -200.0f;
    dir[0] = 0.0f; dir[1] = 1.0f;
    part = hitbox_raycast(&set, eye, dir, 1000.0f, &t);
    CHECK(part == HITBOX_PART_LEG_R);

    /* At shoulder height from the front it hits the near arm. */
    eye[2] = HUMAN_HEIGHT * 0.80f;
    part = hitbox_raycast(&set, eye, dir, 1000.0f, &t);
    CHECK(part == HITBOX_PART_ARM_R);
}

static void test_yaw(void)
{
    HitboxSet set;
    float feet[3] = { 0.0f, 0.0f, 0.0f };
    float eye[3], dir[3];
    float t;
    u8 part;

    /* Facing +X (yaw 0): the arms hang along +/-Y, so a ray from -X at
     * shoulder height reaches the torso. */
    hitbox_humanoid(&set, feet, 0.0f, HUMAN_HEIGHT, HUMAN_RADIUS);
    eye[0] = -200.0f; eye[1] = 0.0f; eye[2] = HUMAN_HEIGHT * 0.80f;
    dir[0] = 1.0f; dir[1] = 0.0f;
    part = hitbox_raycast(&set, eye, dir, 1000.0f, &t);
    CHECK(part == HITBOX_PART_TORSO);

    /* Facing +Y (yaw 90): the arms now hang along +/-X, so the same ray meets
     * the actor's left arm first. */
    hitbox_humanoid(&set, feet, 1.5707963f, HUMAN_HEIGHT, HUMAN_RADIUS);
    part = hitbox_raycast(&set, eye, dir, 1000.0f, &t);
    CHECK(part == HITBOX_PART_ARM_L);

    /* The head is on the axis, so it is hit from any side. */
    eye[2] = HUMAN_HEIGHT * 0.91f;
    part = hitbox_raycast(&set, eye, dir, 1000.0f, &t);
    CHECK(part == HITBOX_PART_HEAD);
}

static void test_inside_and_degenerate(void)
{
    HitboxSet set;
    float feet[3] = { 0.0f, 0.0f, 0.0f };
    float eye[3], dir[3] = { 1.0f, 0.0f, 0.0f };
    float t = -1.0f;
    u8 part;

    hitbox_humanoid(&set, feet, 0.0f, HUMAN_HEIGHT, HUMAN_RADIUS);

    /* Standing inside the actor: hit at zero range, not at the exit point. */
    eye[0] = 0.0f; eye[1] = 0.0f; eye[2] = HUMAN_HEIGHT * 0.72f;
    part = hitbox_raycast(&set, eye, dir, 1000.0f, &t);
    CHECK(part != HITBOX_PART_NONE);
    CHECK(t == 0.0f);

    /* A zero-length capsule is a sphere. */
    hitbox_clear(&set);
    CHECK(set.count == 0);
    set.capsules[0].a[0] = 10.0f;
    set.capsules[0].a[1] = 0.0f;
    set.capsules[0].a[2] = 0.0f;
    set.capsules[0].b[0] = 10.0f;
    set.capsules[0].b[1] = 0.0f;
    set.capsules[0].b[2] = 0.0f;
    set.capsules[0].radius = 5.0f;
    set.capsules[0].part = HITBOX_PART_HEAD;
    set.count = 1;
    eye[0] = -100.0f; eye[1] = 0.0f; eye[2] = 0.0f;
    part = hitbox_raycast(&set, eye, dir, 1000.0f, &t);
    CHECK(part == HITBOX_PART_HEAD);
    CHECK(t > 104.0f && t < 106.0f);

    /* A zero direction must not divide by zero. */
    dir[0] = 0.0f;
    part = hitbox_raycast(&set, eye, dir, 1000.0f, &t);
    CHECK(part == HITBOX_PART_NONE);

    /* An empty set and a null set are both misses. */
    hitbox_clear(&set);
    dir[0] = 1.0f;
    part = hitbox_raycast(&set, eye, dir, 1000.0f, &t);
    CHECK(part == HITBOX_PART_NONE);
    part = hitbox_raycast(NULL, eye, dir, 1000.0f, &t);
    CHECK(part == HITBOX_PART_NONE);
}

static void test_nearest_wins(void)
{
    HitboxSet set;
    float eye[3] = { -200.0f, 0.0f, 0.0f };
    float dir[3] = { 1.0f, 0.0f, 0.0f };
    float t;
    u8 part;

    /* Two capsules on the same axis: the nearer one must win even though the
     * farther one is listed first. */
    hitbox_clear(&set);
    set.capsules[0].a[0] = 50.0f; set.capsules[0].a[2] = 0.0f;
    set.capsules[0].b[0] = 50.0f; set.capsules[0].b[2] = 10.0f;
    set.capsules[0].radius = 5.0f;
    set.capsules[0].part = HITBOX_PART_HEAD;
    set.capsules[1].a[0] = 20.0f; set.capsules[1].a[2] = 0.0f;
    set.capsules[1].b[0] = 20.0f; set.capsules[1].b[2] = 10.0f;
    set.capsules[1].radius = 5.0f;
    set.capsules[1].part = HITBOX_PART_TORSO;
    set.count = 2;
    part = hitbox_raycast(&set, eye, dir, 1000.0f, &t);
    CHECK(part == HITBOX_PART_TORSO);
    CHECK(t > 214.0f && t < 216.0f);

    /* max_dist shorter than the hit means no hit. */
    part = hitbox_raycast(&set, eye, dir, 10.0f, &t);
    CHECK(part == HITBOX_PART_NONE);
}

static void test_creature(void)
{
    HitboxSet set;
    float feet[3] = { 0.0f, 0.0f, 0.0f };
    float eye[3], dir[3] = { 1.0f, 0.0f, 0.0f };
    float t;
    u8 part;

    /* The bighorner: 121 tall, body along the facing at z 0.50, head forward
     * and up at z 0.70.  A quadruped's body runs along its facing, so at yaw 0
     * the front is -X, not -Y. */
    hitbox_creature(&set, feet, 0.0f, 121.0f, 24.0f);
    CHECK(set.count == 2);

    /* From the front at head height the head is the only thing there. */
    eye[0] = -200.0f; eye[1] = 0.0f; eye[2] = 121.0f * 0.70f;
    part = hitbox_raycast(&set, eye, dir, 1000.0f, &t);
    CHECK(part == HITBOX_PART_HEAD);

    /* At body height the body is what the ray meets. */
    eye[2] = 121.0f * 0.55f;
    part = hitbox_raycast(&set, eye, dir, 1000.0f, &t);
    CHECK(part == HITBOX_PART_TORSO);

    /* The head sticks out past the body, so it is reachable from the front
     * rather than buried inside the torso capsule. */
    {
        float head_front = 0.0f, body_front = 0.0f;
        int i;
        for (i = 0; i < set.count; ++i)
        {
            const HitboxCapsule* c = &set.capsules[i];
            float front = (c->a[0] > c->b[0] ? c->a[0] : c->b[0]) + c->radius;
            if (c->part == HITBOX_PART_HEAD)
                head_front = front;
            else
                body_front = front;
        }
        CHECK(head_front > body_front);
    }

    /* A raven is 15 tall; the layout must still be sane. */
    hitbox_creature(&set, feet, 0.0f, 15.0f, 6.0f);
    CHECK(set.count == 2);
    eye[0] = -200.0f; eye[1] = 0.0f; eye[2] = 15.0f * 0.70f;
    part = hitbox_raycast(&set, eye, dir, 1000.0f, &t);
    CHECK(part == HITBOX_PART_HEAD);

    /* A very broad animal must not have its body swell over its own head. */
    hitbox_creature(&set, feet, 0.0f, 121.0f, 200.0f);
    eye[0] = -200.0f; eye[1] = 0.0f; eye[2] = 121.0f * 0.70f;
    part = hitbox_raycast(&set, eye, dir, 1000.0f, &t);
    CHECK(part == HITBOX_PART_HEAD);
}

static void test_multipliers(void)
{
    CHECK(hitbox_damage_multiplier(HITBOX_PART_HEAD) == 2.0f);
    CHECK(hitbox_damage_multiplier(HITBOX_PART_TORSO) == 1.0f);
    CHECK(hitbox_damage_multiplier(HITBOX_PART_PELVIS) == 1.0f);
    CHECK(hitbox_damage_multiplier(HITBOX_PART_ARM_L) == 0.75f);
    CHECK(hitbox_damage_multiplier(HITBOX_PART_ARM_R) == 0.75f);
    CHECK(hitbox_damage_multiplier(HITBOX_PART_LEG_L) == 0.75f);
    CHECK(hitbox_damage_multiplier(HITBOX_PART_LEG_R) == 0.75f);
    CHECK(hitbox_damage_multiplier(HITBOX_PART_NONE) == 1.0f);
    CHECK(hitbox_damage_multiplier(200) == 1.0f);

    CHECK(strcmp(hitbox_part_name(HITBOX_PART_HEAD), "HEAD") == 0);
    CHECK(strcmp(hitbox_part_name(HITBOX_PART_TORSO), "TORSO") == 0);
    CHECK(strcmp(hitbox_part_name(HITBOX_PART_ARM_L), "ARM") == 0);
    CHECK(strcmp(hitbox_part_name(HITBOX_PART_LEG_R), "LEG") == 0);
    CHECK(strcmp(hitbox_part_name(HITBOX_PART_NONE), "BODY") == 0);
}

static void test_scaling(void)
{
    HitboxSet small, big;
    float feet[3] = { 0.0f, 0.0f, 0.0f };
    float eye[3], dir[3] = { 1.0f, 0.0f, 0.0f };
    float t;
    u8 part;

    /* A half-height actor puts its head at half the height. */
    hitbox_humanoid(&small, feet, 0.0f, HUMAN_HEIGHT * 0.5f, HUMAN_RADIUS);
    eye[0] = -200.0f; eye[1] = 0.0f; eye[2] = HUMAN_HEIGHT * 0.5f * 0.91f;
    part = hitbox_raycast(&small, eye, dir, 1000.0f, &t);
    CHECK(part == HITBOX_PART_HEAD);

    /* The same ray is nowhere near the full-size actor's head. */
    hitbox_humanoid(&big, feet, 0.0f, HUMAN_HEIGHT, HUMAN_RADIUS);
    part = hitbox_raycast(&big, eye, dir, 1000.0f, &t);
    CHECK(part != HITBOX_PART_HEAD);

    /* A zero height must not produce a degenerate set. */
    hitbox_humanoid(&small, feet, 0.0f, 0.0f, 0.0f);
    CHECK(small.count == 7);
    eye[2] = 0.5f;
    part = hitbox_raycast(&small, eye, dir, 1000.0f, &t);
    CHECK(part != HITBOX_PART_NONE);
}

int main(void)
{
    test_layout();
    test_ray_parts();
    test_yaw();
    test_inside_and_degenerate();
    test_nearest_wins();
    test_creature();
    test_multipliers();
    test_scaling();
    printf("%d checks, %d failed\n", s_checks, s_failures);
    return s_failures == 0 ? 0 : 1;
}
