/* Host unit tests for screen-space LOD selection.
 *
 *   make -C platform/fnvload/tests run
 */
#include <math.h>
#include <stdio.h>
#include <string.h>

#include "lod_select.h"

static int s_failures;
static int s_checks;

#define CHECK(cond) do { \
    ++s_checks; \
    if (!(cond)) { \
        ++s_failures; \
        printf("FAIL %s:%d: %s\n", __FILE__, __LINE__, #cond); \
    } \
} while (0)

static bool near(float a, float b, float eps)
{
    return fabsf(a - b) <= eps;
}

static void test_default_policy(void)
{
    LodPolicy p;
    lod_policy_default(&p);
    CHECK(p.levels == LOD_MAX_LEVELS);
    CHECK(near(p.enter_px[0], 100.0f, 0.01f));
    CHECK(near(p.enter_px[1], 50.0f, 0.01f));
    CHECK(near(p.enter_px[2], 20.0f, 0.01f));
    CHECK(near(p.enter_px[3], 8.0f, 0.01f));
    CHECK(near(p.enter_px[4], 0.0f, 0.01f));
    /* 10% dead band. */
    CHECK(near(p.exit_px[0], 90.0f, 0.01f));
    CHECK(near(p.exit_px[1], 45.0f, 0.01f));
    CHECK(near(p.exit_px[2], 18.0f, 0.01f));
    CHECK(near(p.exit_px[3], 7.2f, 0.01f));
    CHECK(near(p.cull_px, 2.0f, 0.01f));
}

static void test_projection(void)
{
    /* 55 deg vertical FOV, 240 px tall: a 100-unit radius at 1000 units is
     * 2*100*120/(1000*tan(27.5)) = 24000/520.6 = 46.1 px. */
    float px = lod_projected_size_px(100.0f, 1000.0f, 55.0f, 240);
    CHECK(px > 45.0f && px < 47.0f);
    /* Doubling the distance halves the size. */
    float far_px = lod_projected_size_px(100.0f, 2000.0f, 55.0f, 240);
    CHECK(near(far_px, px * 0.5f, 0.01f));
    /* Doubling the radius doubles the size. */
    float big_px = lod_projected_size_px(200.0f, 1000.0f, 55.0f, 240);
    CHECK(near(big_px, px * 2.0f, 0.01f));
    /* Degenerate inputs are zero, not NaN. */
    CHECK(lod_projected_size_px(0.0f, 1000.0f, 55.0f, 240) == 0.0f);
    CHECK(lod_projected_size_px(100.0f, 0.0f, 55.0f, 240) == 0.0f);
    CHECK(lod_projected_size_px(100.0f, 1000.0f, 55.0f, 0) == 0.0f);
    CHECK(lod_projected_size_px(-5.0f, 1000.0f, 55.0f, 240) == 0.0f);
}

static void test_levels_without_hysteresis(void)
{
    LodPolicy p;
    lod_policy_default(&p);
    lod_policy_set_hysteresis(&p, 0.0f);
    LodState s;
    memset(&s, 0, sizeof s);
    CHECK(lod_select(&p, &s, 200.0f) == 0);
    CHECK(lod_select(&p, &s, 100.0f) == 0);
    CHECK(lod_select(&p, &s, 99.0f) == 1);
    CHECK(lod_select(&p, &s, 50.0f) == 1);
    CHECK(lod_select(&p, &s, 49.0f) == 2);
    CHECK(lod_select(&p, &s, 20.0f) == 2);
    CHECK(lod_select(&p, &s, 19.0f) == 3);
    CHECK(lod_select(&p, &s, 8.0f) == 3);
    CHECK(lod_select(&p, &s, 7.0f) == 4);
    CHECK(lod_select(&p, &s, 0.5f) == 4);
    /* And back up. */
    CHECK(lod_select(&p, &s, 9.0f) == 3);
    CHECK(lod_select(&p, &s, 21.0f) == 2);
    CHECK(lod_select(&p, &s, 51.0f) == 1);
    CHECK(lod_select(&p, &s, 101.0f) == 0);
}

static void test_hysteresis_dead_band(void)
{
    LodPolicy p;
    lod_policy_default(&p);
    LodState s;
    memset(&s, 0, sizeof s);
    CHECK(lod_select(&p, &s, 200.0f) == 0);
    /* 95 px is inside the 90..100 dead band: stay at LOD0. */
    CHECK(lod_select(&p, &s, 95.0f) == 0);
    CHECK(lod_select(&p, &s, 91.0f) == 0);
    /* Below 90 the mesh coarsens. */
    CHECK(lod_select(&p, &s, 89.0f) == 1);
    /* 95 px now keeps LOD1 (it would need >100 to refine). */
    CHECK(lod_select(&p, &s, 95.0f) == 1);
    CHECK(lod_select(&p, &s, 101.0f) == 0);
}

static void test_no_flip_flop(void)
{
    LodPolicy p;
    lod_policy_default(&p);
    LodState s;
    memset(&s, 0, sizeof s);
    CHECK(lod_select(&p, &s, 19.0f) == 2);
    /* Oscillating inside the LOD2/LOD3 dead band (18..20 px) must not change
     * the level. */
    for (int i = 0; i < 20; ++i)
    {
        float px = (i & 1) ? 18.5f : 19.5f;
        CHECK(lod_select(&p, &s, px) == 2);
    }
    CHECK(lod_select(&p, &s, 17.0f) == 3);
    /* And the same band keeps LOD3 once it is there. */
    for (int i = 0; i < 10; ++i)
    {
        float px = (i & 1) ? 18.5f : 19.5f;
        CHECK(lod_select(&p, &s, px) == 3);
    }
}

static void test_cull_threshold(void)
{
    LodPolicy p;
    lod_policy_default(&p);
    CHECK(!lod_should_cull(&p, 2.0f));
    CHECK(lod_should_cull(&p, 1.9f));
    CHECK(lod_should_cull(&p, 0.0f));
    CHECK(!lod_should_cull(&p, 100.0f));
    p.cull_px = 0.0f;
    CHECK(!lod_should_cull(&p, 0.0f));
    CHECK(!lod_should_cull(NULL, 0.0f));
}

static void test_custom_thresholds(void)
{
    LodPolicy p;
    lod_policy_default(&p);
    const float enter[LOD_MAX_LEVELS] = { 200.0f, 100.0f, 40.0f, 16.0f, 0.0f };
    lod_policy_set_thresholds(&p, enter, LOD_MAX_LEVELS);
    CHECK(near(p.enter_px[0], 200.0f, 0.01f));
    CHECK(near(p.exit_px[0], 180.0f, 0.01f));
    LodState s;
    memset(&s, 0, sizeof s);
    CHECK(lod_select(&p, &s, 150.0f) == 1);
    CHECK(lod_select(&p, &s, 250.0f) == 0);
    /* A wrong count is rejected and leaves the policy untouched. */
    lod_policy_set_thresholds(&p, enter, 3);
    CHECK(near(p.enter_px[0], 200.0f, 0.01f));
    lod_policy_set_thresholds(NULL, enter, LOD_MAX_LEVELS);
    lod_policy_set_thresholds(&p, NULL, LOD_MAX_LEVELS);
}

static void test_hysteresis_clamped(void)
{
    LodPolicy p;
    lod_policy_default(&p);
    lod_policy_set_hysteresis(&p, 2.0f);
    CHECK(near(p.exit_px[0], 50.0f, 0.01f));   /* clamped to 0.5 */
    lod_policy_set_hysteresis(&p, -1.0f);
    CHECK(near(p.exit_px[0], 100.0f, 0.01f));  /* clamped to 0 */
}

static void test_null_safety(void)
{
    LodState s;
    memset(&s, 0, sizeof s);
    CHECK(lod_select(NULL, &s, 50.0f) == 0);
    LodPolicy p;
    lod_policy_default(&p);
    CHECK(lod_select(&p, NULL, 50.0f) == 0);
    lod_policy_default(NULL);
    lod_policy_set_hysteresis(NULL, 0.1f);
    CHECK(!lod_should_cull(NULL, 0.0f));
}

static void test_state_clamped(void)
{
    LodPolicy p;
    lod_policy_default(&p);
    LodState s;
    s.level = 99;
    s.valid = true;
    CHECK(lod_select(&p, &s, 500.0f) == 0);
    s.level = -5;
    CHECK(lod_select(&p, &s, 500.0f) == 0);
}

int main(void)
{
    test_default_policy();
    test_projection();
    test_levels_without_hysteresis();
    test_hysteresis_dead_band();
    test_no_flip_flop();
    test_cull_threshold();
    test_custom_thresholds();
    test_hysteresis_clamped();
    test_null_safety();
    test_state_clamped();
    printf("%d checks, %d failed\n", s_checks, s_failures);
    return s_failures ? 1 : 0;
}
