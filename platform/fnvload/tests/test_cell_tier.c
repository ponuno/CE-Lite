/* Host unit tests for exterior cell streaming tiers.
 *
 *   make -C platform/fnvload/tests run
 */
#include <stdio.h>

#include "cell_tier.h"

static int s_failures;
static int s_checks;

#define CHECK(cond) do { \
    ++s_checks; \
    if (!(cond)) { \
        ++s_failures; \
        printf("FAIL %s:%d: %s\n", __FILE__, __LINE__, #cond); \
    } \
} while (0)

static void test_default_policy(void)
{
    CellTierPolicy p;
    cell_tier_policy_default(&p);
    CHECK(p.full_radius == 1);
    CHECK(p.mid_radius == 2);
}

static void test_full_bubble_is_a_plus(void)
{
    CellTierPolicy p;
    cell_tier_policy_default(&p);
    /* The camera cell and its four edge neighbours are full geometry. */
    CHECK(cell_tier_for(&p, 0, 0, 0, 0, 0) == CELL_TIER_FULL);
    CHECK(cell_tier_for(&p, 1, 0, 0, 0, 0) == CELL_TIER_FULL);
    CHECK(cell_tier_for(&p, -1, 0, 0, 0, 0) == CELL_TIER_FULL);
    CHECK(cell_tier_for(&p, 0, 1, 0, 0, 0) == CELL_TIER_FULL);
    CHECK(cell_tier_for(&p, 0, -1, 0, 0, 0) == CELL_TIER_FULL);
    /* The diagonal is one cell away but not full: that is the hole the mid
     * ring exists to fill. */
    CHECK(cell_tier_for(&p, 1, 1, 0, 0, 0) == CELL_TIER_MID);
    CHECK(cell_tier_for(&p, -1, -1, 0, 0, 0) == CELL_TIER_MID);
}

static void test_mid_ring_is_a_square(void)
{
    CellTierPolicy p;
    cell_tier_policy_default(&p);
    /* Chebyshev 2: the whole 5x5 square is covered. */
    CHECK(cell_tier_for(&p, 2, 2, 0, 0, 0) == CELL_TIER_MID);
    CHECK(cell_tier_for(&p, -2, 2, 0, 0, 0) == CELL_TIER_MID);
    CHECK(cell_tier_for(&p, 2, 0, 0, 0, 0) == CELL_TIER_MID);
    CHECK(cell_tier_for(&p, 0, -2, 0, 0, 0) == CELL_TIER_MID);
    /* Outside the square there is nothing but the terrain carpet. */
    CHECK(cell_tier_for(&p, 3, 0, 0, 0, 0) == CELL_TIER_NONE);
    CHECK(cell_tier_for(&p, 2, 3, 0, 0, 0) == CELL_TIER_NONE);
    CHECK(cell_tier_for(&p, -3, -3, 0, 0, 0) == CELL_TIER_NONE);
}

static void test_mid_never_overlaps_full(void)
{
    CellTierPolicy p;
    cell_tier_policy_default(&p);
    /* Every cell of the 5x5 square is exactly one tier, never both. */
    int full = 0, mid = 0, none = 0;
    for (int gy = -3; gy <= 3; ++gy)
        for (int gx = -3; gx <= 3; ++gx)
        {
            CellTier t = cell_tier_for(&p, gx, gy, 0, 0, 0);
            if (t == CELL_TIER_FULL) ++full;
            else if (t == CELL_TIER_MID) ++mid;
            else ++none;
        }
    CHECK(full == 5);
    CHECK(mid == 20);
    CHECK(none == 49 - 25);
}

static void test_slack_keeps_cells(void)
{
    CellTierPolicy p;
    cell_tier_policy_default(&p);
    /* A cell one step outside the full bubble is kept as full while the
     * player is still near it, so a diagonal step does not reload it. */
    CHECK(cell_tier_for(&p, 2, 0, 0, 0, 0) == CELL_TIER_MID);
    CHECK(cell_tier_for(&p, 2, 0, 0, 0, 1) == CELL_TIER_FULL);
    CHECK(cell_tier_for(&p, 3, 0, 0, 0, 0) == CELL_TIER_NONE);
    CHECK(cell_tier_for(&p, 3, 0, 0, 0, 1) == CELL_TIER_MID);
    /* Negative slack is clamped, not treated as a shrink. */
    CHECK(cell_tier_for(&p, 0, 0, 0, 0, -5) == CELL_TIER_FULL);
}

static void test_camera_offset(void)
{
    CellTierPolicy p;
    cell_tier_policy_default(&p);
    /* Goodsprings camera cell from the shipped area. */
    CHECK(cell_tier_for(&p, -18, 0, -18, 0, 0) == CELL_TIER_FULL);
    CHECK(cell_tier_for(&p, -17, 0, -18, 0, 0) == CELL_TIER_FULL);
    CHECK(cell_tier_for(&p, -17, 1, -18, 0, 0) == CELL_TIER_MID);
    CHECK(cell_tier_for(&p, -19, -1, -18, 0, 0) == CELL_TIER_MID);
    /* Two cells east is still inside the mid square; three is not. */
    CHECK(cell_tier_for(&p, -16, 0, -18, 0, 0) == CELL_TIER_MID);
    CHECK(cell_tier_for(&p, -15, 0, -18, 0, 0) == CELL_TIER_NONE);
}

static void test_null_safety(void)
{
    CHECK(cell_tier_for(NULL, 0, 0, 0, 0, 0) == CELL_TIER_NONE);
    cell_tier_policy_default(NULL);
}

int main(void)
{
    test_default_policy();
    test_full_bubble_is_a_plus();
    test_mid_ring_is_a_square();
    test_mid_never_overlaps_full();
    test_slack_keeps_cells();
    test_camera_offset();
    test_null_safety();
    printf("%d checks, %d failed\n", s_checks, s_failures);
    return s_failures ? 1 : 0;
}
