/* Host unit tests for the effects pool.
 *
 *   make -C platform/fnvload/tests run
 */
#include <stdio.h>
#include <string.h>

#include "effects.h"

static int s_failures;
static int s_checks;

#define CHECK(cond) do { \
    ++s_checks; \
    if (!(cond)) { \
        ++s_failures; \
        printf("FAIL %s:%d: %s\n", __FILE__, __LINE__, #cond); \
    } \
} while (0)

static const float k_eye[3] = { 10.0f, 20.0f, 30.0f };
static const float k_dir[3] = { 1.0f, 0.0f, 0.0f };
static const float k_hit[3] = { 200.0f, 20.0f, 30.0f };

static void test_init(void)
{
    effects_init();
    CHECK(effects_count() == 0);
    CHECK(effects_at(0) == NULL);
    CHECK(effects_at(-1) == NULL);
}

static void test_muzzle(void)
{
    const EffectParticle* p;
    effects_init();
    effects_muzzle(k_eye, k_dir);
    CHECK(effects_count() == 1);
    p = effects_at(0);
    CHECK(p != NULL);
    CHECK(p->kind == EFFECT_KIND_MUZZLE);
    /* Placed in front of the eye along the shot direction. */
    CHECK(p->pos[0] > k_eye[0]);
    CHECK(p->pos[2] < k_eye[2]);
    CHECK(p->life > 0.0f);
    CHECK(p->max_life > 0.0f);
    CHECK(p->size > 0.0f);
    /* A flash does not move. */
    CHECK(p->vel[0] == 0.0f && p->vel[1] == 0.0f && p->vel[2] == 0.0f);
}

static void test_tracer(void)
{
    const EffectParticle* p;
    effects_init();
    effects_tracer(k_eye, k_hit);
    CHECK(effects_count() == 1);
    p = effects_at(0);
    CHECK(p != NULL);
    CHECK(p->kind == EFFECT_KIND_TRACER);
    CHECK(p->pos[0] == k_eye[0]);
    /* Velocity carries it to the impact point over its lifetime. */
    CHECK(p->vel[0] > 0.0f);
    CHECK(p->vel[0] * p->max_life > 100.0f);

    /* A degenerate path is refused. */
    effects_init();
    effects_tracer(k_eye, k_eye);
    CHECK(effects_count() == 0);
}

static void test_blood_and_spark(void)
{
    int i;
    effects_init();
    effects_blood(k_hit, k_dir);
    CHECK(effects_count() == 5);
    for (i = 0; i < effects_count(); ++i)
    {
        const EffectParticle* p = effects_at(i);
        CHECK(p->kind == EFFECT_KIND_BLOOD);
        CHECK(p->pos[0] == k_hit[0]);
        CHECK(p->life > 0.0f);
    }

    effects_init();
    effects_spark(k_hit, k_dir);
    CHECK(effects_count() == 4);
    for (i = 0; i < effects_count(); ++i)
        CHECK(effects_at(i)->kind == EFFECT_KIND_SPARK);
}

static void test_lifetime(void)
{
    effects_init();
    effects_muzzle(k_eye, k_dir);
    CHECK(effects_count() == 1);
    /* A muzzle flash is shorter than a tenth of a second. */
    effects_update(0.05f);
    CHECK(effects_count() == 0);

    effects_init();
    effects_blood(k_hit, k_dir);
    CHECK(effects_count() == 5);
    effects_update(0.05f);
    CHECK(effects_count() == 5);
    effects_update(0.05f);
    CHECK(effects_count() == 5);
    /* Blood outlives a muzzle flash but not a second.  effects_update() clamps
     * its step to 0.1 s, so a long frame is several calls. */
    effects_update(0.1f);
    effects_update(0.1f);
    effects_update(0.1f);
    CHECK(effects_count() == 5);
    effects_update(0.1f);
    CHECK(effects_count() == 0);
}

static void test_gravity(void)
{
    const EffectParticle* p;
    float vz_before;
    effects_init();
    effects_blood(k_hit, k_dir);
    p = effects_at(0);
    vz_before = p->vel[2];
    effects_update(0.05f);
    p = effects_at(0);
    CHECK(p->vel[2] < vz_before);

    /* A tracer is not affected by gravity. */
    effects_init();
    effects_tracer(k_eye, k_hit);
    effects_update(0.02f);
    p = effects_at(0);
    CHECK(p->vel[2] == 0.0f);
}

static void test_pool_cap(void)
{
    int i;
    effects_init();
    /* 96 / 5 = 19 full blood bursts, so the 20th overflows the pool. */
    for (i = 0; i < 40; ++i)
        effects_blood(k_hit, k_dir);
    CHECK(effects_count() == EFFECT_MAX);
    for (i = 0; i < effects_count(); ++i)
        CHECK(effects_at(i)->kind == EFFECT_KIND_BLOOD);
}

static void test_deterministic(void)
{
    EffectParticle first[5];
    int i;
    effects_init();
    effects_blood(k_hit, k_dir);
    for (i = 0; i < 5; ++i)
        first[i] = *effects_at(i);

    effects_init();
    effects_blood(k_hit, k_dir);
    for (i = 0; i < 5; ++i)
    {
        CHECK(effects_at(i)->vel[0] == first[i].vel[0]);
        CHECK(effects_at(i)->vel[1] == first[i].vel[1]);
        CHECK(effects_at(i)->vel[2] == first[i].vel[2]);
    }
}

static void test_bad_args(void)
{
    effects_init();
    effects_muzzle(NULL, k_dir);
    effects_muzzle(k_eye, NULL);
    effects_tracer(NULL, k_hit);
    effects_blood(NULL, k_dir);
    effects_spark(NULL, k_dir);
    CHECK(effects_count() == 0);
    /* A non-positive step must not retire anything. */
    effects_muzzle(k_eye, k_dir);
    effects_update(0.0f);
    effects_update(-1.0f);
    CHECK(effects_count() == 1);
}

int main(void)
{
    test_init();
    test_muzzle();
    test_tracer();
    test_blood_and_spark();
    test_lifetime();
    test_gravity();
    test_pool_cap();
    test_deterministic();
    test_bad_args();
    printf("%d checks, %d failed\n", s_checks, s_failures);
    return s_failures == 0 ? 0 : 1;
}
