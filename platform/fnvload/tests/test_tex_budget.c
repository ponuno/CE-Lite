/* Host unit tests for the resident texture budget and LRU policy.
 *
 *   make -C platform/fnvload/tests run
 */
#include <stdio.h>
#include <string.h>

#include "tex_budget.h"

static int s_failures;
static int s_checks;

#define CHECK(cond) do { \
    ++s_checks; \
    if (!(cond)) { \
        ++s_failures; \
        printf("FAIL %s:%d: %s\n", __FILE__, __LINE__, #cond); \
    } \
} while (0)

#define KIB (1024u)
#define MIB (1024u * 1024u)

static void test_add_remove_accounting(void)
{
    TexBudget b;
    tex_budget_init(&b, 4u * MIB, 2u * MIB);
    int a = tex_budget_add(&b, 1u * MIB, 0, TEX_PRIORITY_NORMAL);
    int c = tex_budget_add(&b, 0, 512u * KIB, TEX_PRIORITY_NORMAL);
    CHECK(a > 0);
    CHECK(c > 0);
    CHECK(a != c);
    CHECK(b.count == 2);
    CHECK(b.vram_used == 1u * MIB);
    CHECK(b.linear_used == 512u * KIB);
    CHECK(!tex_budget_over(&b));

    tex_budget_remove(&b, a);
    CHECK(b.count == 1);
    CHECK(b.vram_used == 0);
    CHECK(b.linear_used == 512u * KIB);

    /* Removing an unknown id is a no-op, not a crash. */
    tex_budget_remove(&b, 9999);
    tex_budget_remove(&b, 0);
    tex_budget_remove(&b, -1);
    CHECK(b.count == 1);
}

static void test_table_full(void)
{
    TexBudget b;
    tex_budget_init(&b, 0, 0);
    int last = 0;
    for (int i = 0; i < TEX_BUDGET_MAX_ENTRIES; ++i)
    {
        last = tex_budget_add(&b, 1, 0, TEX_PRIORITY_NORMAL);
        CHECK(last > 0);
    }
    CHECK(tex_budget_add(&b, 1, 0, TEX_PRIORITY_NORMAL) == -1);
    CHECK(b.count == TEX_BUDGET_MAX_ENTRIES);
    tex_budget_remove(&b, last);
    CHECK(tex_budget_add(&b, 1, 0, TEX_PRIORITY_NORMAL) > 0);
}

static void test_refcount_blocks_eviction(void)
{
    TexBudget b;
    tex_budget_init(&b, 1u * MIB, 0);
    int a = tex_budget_add(&b, 1u * MIB, 0, TEX_PRIORITY_NORMAL);
    tex_budget_retain(&b, a);
    int c = tex_budget_add(&b, 1u * MIB, 0, TEX_PRIORITY_NORMAL);
    CHECK(tex_budget_over(&b));
    CHECK(!tex_budget_evictable(&b, a));
    CHECK(tex_budget_evictable(&b, c));

    int out[4];
    int n = tex_budget_evict(&b, out, 4);
    CHECK(n == 1);
    CHECK(out[0] == c);
    CHECK(!tex_budget_over(&b));

    tex_budget_release(&b, a);
    CHECK(tex_budget_evictable(&b, a));
}

static void test_pinned_never_evicted(void)
{
    TexBudget b;
    tex_budget_init(&b, 1u * MIB, 0);
    int a = tex_budget_add(&b, 1u * MIB, 0, TEX_PRIORITY_NORMAL);
    tex_budget_pin(&b, a, true);
    int c = tex_budget_add(&b, 1u * MIB, 0, TEX_PRIORITY_NORMAL);
    int out[4];
    int n = tex_budget_evict(&b, out, 4);
    CHECK(n == 1);
    CHECK(out[0] == c);
    CHECK(b.pinned_skips == 0);

    /* Only pinned entries left and still over budget: report the skip. */
    int e = tex_budget_add(&b, 1u * MIB, 0, TEX_PRIORITY_NORMAL);
    tex_budget_pin(&b, e, true);
    CHECK(tex_budget_over(&b));
    n = tex_budget_evict(&b, out, 4);
    CHECK(n == 0);
    CHECK(b.pinned_skips >= 1);
    CHECK(tex_budget_over(&b));
}

static void test_lru_order(void)
{
    TexBudget b;
    tex_budget_init(&b, 2u * MIB, 0);
    int a = tex_budget_add(&b, 1u * MIB, 0, TEX_PRIORITY_NORMAL);
    int c = tex_budget_add(&b, 1u * MIB, 0, TEX_PRIORITY_NORMAL);
    int d = tex_budget_add(&b, 1u * MIB, 0, TEX_PRIORITY_NORMAL);
    /* Touch a and d so c is the oldest. */
    tex_budget_touch(&b, a);
    tex_budget_touch(&b, d);
    int out[4];
    int n = tex_budget_evict(&b, out, 4);
    CHECK(n == 1);
    CHECK(out[0] == c);
    CHECK(!tex_budget_over(&b));
}

static void test_priority_beats_lru(void)
{
    TexBudget b;
    tex_budget_init(&b, 1u * MIB, 0);
    int low = tex_budget_add(&b, 1u * MIB, 0, TEX_PRIORITY_LOW);
    int high = tex_budget_add(&b, 1u * MIB, 0, TEX_PRIORITY_HIGH);
    /* The high-priority entry is older, but must survive. */
    tex_budget_touch(&b, low);
    int out[4];
    int n = tex_budget_evict(&b, out, 4);
    CHECK(n == 1);
    CHECK(out[0] == low);
    CHECK(!tex_budget_over(&b));
    CHECK(tex_budget_evictable(&b, high));
}

static void test_evict_stops_when_satisfied(void)
{
    TexBudget b;
    tex_budget_init(&b, 2u * MIB, 0);
    for (int i = 0; i < 4; ++i)
        tex_budget_add(&b, 1u * MIB, 0, TEX_PRIORITY_NORMAL);
    CHECK(b.vram_used == 4u * MIB);
    int out[8];
    int n = tex_budget_evict(&b, out, 8);
    CHECK(n == 2);
    CHECK(b.vram_used == 2u * MIB);
    CHECK(!tex_budget_over(&b));
    CHECK(b.evictions == 2);
    /* Nothing to do when already inside the budget. */
    CHECK(tex_budget_evict(&b, out, 8) == 0);
}

static void test_unlimited_budget(void)
{
    TexBudget b;
    tex_budget_init(&b, 0, 0);
    for (int i = 0; i < 8; ++i)
        tex_budget_add(&b, 4u * MIB, 4u * MIB, TEX_PRIORITY_NORMAL);
    CHECK(!tex_budget_over(&b));
    int out[8];
    CHECK(tex_budget_evict(&b, out, 8) == 0);
}

static void test_stats(void)
{
    TexBudget b;
    tex_budget_init(&b, 8u * MIB, 4u * MIB);
    int a = tex_budget_add(&b, 1u * MIB, 0, TEX_PRIORITY_NORMAL);
    int c = tex_budget_add(&b, 2u * MIB, 0, TEX_PRIORITY_NORMAL);
    tex_budget_retain(&b, a);
    tex_budget_pin(&b, c, true);
    TexBudgetStats s;
    tex_budget_stats(&b, &s);
    CHECK(s.entries == 2);
    CHECK(s.referenced == 1);
    CHECK(s.pinned == 1);
    CHECK(s.vram_used == 3u * MIB);
    CHECK(s.vram_budget == 8u * MIB);
    CHECK(s.linear_budget == 4u * MIB);
    CHECK(s.evictions == 0);
    tex_budget_stats(NULL, &s);
    CHECK(s.entries == 0);
    tex_budget_stats(&b, NULL);
}

static void test_budget_change(void)
{
    TexBudget b;
    tex_budget_init(&b, 8u * MIB, 0);
    tex_budget_add(&b, 4u * MIB, 0, TEX_PRIORITY_NORMAL);
    CHECK(!tex_budget_over(&b));
    tex_budget_set_budget(&b, 2u * MIB, 0);
    CHECK(tex_budget_over(&b));
    int out[2];
    CHECK(tex_budget_evict(&b, out, 2) == 1);
    CHECK(!tex_budget_over(&b));
}

static void test_null_safety(void)
{
    int out[2];
    CHECK(tex_budget_add(NULL, 1, 1, 0) == -1);
    tex_budget_remove(NULL, 1);
    tex_budget_retain(NULL, 1);
    tex_budget_release(NULL, 1);
    tex_budget_touch(NULL, 1);
    tex_budget_pin(NULL, 1, true);
    tex_budget_set_priority(NULL, 1, 0);
    CHECK(!tex_budget_over(NULL));
    CHECK(!tex_budget_evictable(NULL, 1));
    CHECK(tex_budget_evict(NULL, out, 2) == 0);
    TexBudget b;
    tex_budget_init(&b, 1, 1);
    CHECK(tex_budget_evict(&b, NULL, 2) == 0);
    CHECK(tex_budget_evict(&b, out, 0) == 0);
}

static void test_release_floor(void)
{
    TexBudget b;
    tex_budget_init(&b, 1u * MIB, 0);
    int a = tex_budget_add(&b, 1u * MIB, 0, TEX_PRIORITY_NORMAL);
    tex_budget_release(&b, a);   /* never retained */
    CHECK(tex_budget_evictable(&b, a));
    tex_budget_retain(&b, a);
    tex_budget_retain(&b, a);
    tex_budget_release(&b, a);
    CHECK(!tex_budget_evictable(&b, a));
    tex_budget_release(&b, a);
    CHECK(tex_budget_evictable(&b, a));
}

int main(void)
{
    test_add_remove_accounting();
    test_table_full();
    test_refcount_blocks_eviction();
    test_pinned_never_evicted();
    test_lru_order();
    test_priority_beats_lru();
    test_evict_stops_when_satisfied();
    test_unlimited_budget();
    test_stats();
    test_budget_change();
    test_null_safety();
    test_release_floor();
    printf("%d checks, %d failed\n", s_checks, s_failures);
    return s_failures ? 1 : 0;
}
