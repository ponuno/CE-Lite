/* Host unit tests for material-key sorting.
 *
 *   make -C platform/fnvload/tests run
 */
#include <stdio.h>
#include <string.h>

#include "render_sort.h"

static int s_failures;
static int s_checks;

#define CHECK(cond) do { \
    ++s_checks; \
    if (!(cond)) { \
        ++s_failures; \
        printf("FAIL %s:%d: %s\n", __FILE__, __LINE__, #cond); \
    } \
} while (0)

static F3mSortDesc desc(u32 variant, u32 texture, u32 normal, u32 tev0)
{
    F3mSortDesc d;
    memset(&d, 0, sizeof d);
    d.shader_variant = variant;
    d.texture = texture;
    d.normal_texture = normal;
    d.tev0 = tev0;
    d.tev1 = 0;
    d.wrap_filter = 0;
    d.alpha_test = 0;
    d.alpha_threshold = 0;
    d.blend_src = 0;
    d.blend_dst = 0;
    d.cull = 1;
    d.transparent = 0;
    d.water = 0;
    d.textured = 1;
    d.depth = 0.0f;
    return d;
}

static void test_identity_order(void)
{
    F3mSortDesc d[3];
    d[0] = desc(F3M_VARIANT_PLAIN, 10, 0, 1);
    d[1] = desc(F3M_VARIANT_PLAIN, 20, 0, 1);
    d[2] = desc(F3M_VARIANT_PLAIN, 30, 0, 1);
    int order[3];
    f3m_sort_build_order(d, 3, order);
    CHECK(order[0] == 0);
    CHECK(order[1] == 1);
    CHECK(order[2] == 2);
}

static void test_groups_by_texture(void)
{
    /* Interleaved textures: the sorted order must visit each texture once. */
    F3mSortDesc d[6];
    d[0] = desc(F3M_VARIANT_PLAIN, 10, 0, 1);
    d[1] = desc(F3M_VARIANT_PLAIN, 20, 0, 1);
    d[2] = desc(F3M_VARIANT_PLAIN, 10, 0, 1);
    d[3] = desc(F3M_VARIANT_PLAIN, 20, 0, 1);
    d[4] = desc(F3M_VARIANT_PLAIN, 10, 0, 1);
    d[5] = desc(F3M_VARIANT_PLAIN, 20, 0, 1);
    int order[6];
    f3m_sort_build_order(d, 6, order);
    for (int i = 1; i < 6; ++i)
        CHECK(d[order[i - 1]].texture <= d[order[i]].texture);

    F3mSortTransitions before, after;
    int identity[6] = { 0, 1, 2, 3, 4, 5 };
    f3m_sort_count_transitions(d, identity, 6, &before);
    f3m_sort_count_transitions(d, order, 6, &after);
    CHECK(before.texture == 6);
    CHECK(after.texture == 2);
    CHECK(after.total < before.total);
}

static void test_stability(void)
{
    /* Equal keys must keep their input order so a cell draws deterministically. */
    F3mSortDesc d[5];
    for (int i = 0; i < 5; ++i)
        d[i] = desc(F3M_VARIANT_PLAIN, 7, 0, 1);
    int order[5];
    f3m_sort_build_order(d, 5, order);
    for (int i = 0; i < 5; ++i)
        CHECK(order[i] == i);
}

static void test_shader_variant_first(void)
{
    F3mSortDesc d[4];
    d[0] = desc(F3M_VARIANT_UNLIT, 1, 0, 3);
    d[1] = desc(F3M_VARIANT_BUMP, 1, 5, 1);
    d[2] = desc(F3M_VARIANT_PLAIN, 1, 0, 1);
    d[3] = desc(F3M_VARIANT_UNLIT, 1, 0, 3);
    int order[4];
    f3m_sort_build_order(d, 4, order);
    CHECK(d[order[0]].shader_variant == F3M_VARIANT_PLAIN);
    CHECK(d[order[1]].shader_variant == F3M_VARIANT_BUMP);
    CHECK(d[order[2]].shader_variant == F3M_VARIANT_UNLIT);
    CHECK(d[order[3]].shader_variant == F3M_VARIANT_UNLIT);

    F3mSortTransitions t;
    f3m_sort_count_transitions(d, order, 4, &t);
    CHECK(t.shader == 3);
}

static void test_textured_before_untextured(void)
{
    F3mSortDesc d[3];
    d[0] = desc(F3M_VARIANT_PLAIN, 0, 0, 2);
    d[0].textured = 0;
    d[1] = desc(F3M_VARIANT_PLAIN, 9, 0, 1);
    d[2] = desc(F3M_VARIANT_PLAIN, 0, 0, 2);
    d[2].textured = 0;
    int order[3];
    f3m_sort_build_order(d, 3, order);
    CHECK(d[order[0]].textured == 1);
    CHECK(d[order[1]].textured == 0);
    CHECK(d[order[2]].textured == 0);
}

static void test_water_before_blended(void)
{
    F3mSortDesc d[3];
    d[0] = desc(F3M_VARIANT_UNLIT, 4, 0, 3);
    d[0].transparent = 1;
    d[0].water = 0;
    d[0].depth = 100.0f;
    d[1] = desc(F3M_VARIANT_UNLIT, 5, 0, 3);
    d[1].transparent = 1;
    d[1].water = 1;
    d[1].depth = 50.0f;
    d[2] = desc(F3M_VARIANT_UNLIT, 6, 0, 3);
    d[2].transparent = 1;
    d[2].water = 0;
    d[2].depth = 200.0f;
    int order[3];
    f3m_sort_build_order(d, 3, order);
    CHECK(d[order[0]].water == 1);
    CHECK(d[order[1]].water == 0);
    CHECK(d[order[2]].water == 0);
}

static void test_transparent_back_to_front(void)
{
    F3mSortDesc d[4];
    for (int i = 0; i < 4; ++i)
    {
        d[i] = desc(F3M_VARIANT_UNLIT, (u32)(10 + i), 0, 3);
        d[i].transparent = 1;
        d[i].depth = (float)(i * 100);
    }
    int order[4];
    f3m_sort_build_order(d, 4, order);
    CHECK(d[order[0]].depth == 300.0f);
    CHECK(d[order[1]].depth == 200.0f);
    CHECK(d[order[2]].depth == 100.0f);
    CHECK(d[order[3]].depth == 0.0f);
}

static void test_transparent_tie_breaks_on_material(void)
{
    F3mSortDesc d[3];
    for (int i = 0; i < 3; ++i)
    {
        d[i] = desc(F3M_VARIANT_UNLIT, (u32)(30 - i * 10), 0, 3);
        d[i].transparent = 1;
        d[i].depth = 50.0f;
    }
    int order[3];
    f3m_sort_build_order(d, 3, order);
    CHECK(d[order[0]].texture == 10);
    CHECK(d[order[1]].texture == 20);
    CHECK(d[order[2]].texture == 30);
}

static void test_opaque_before_transparent(void)
{
    F3mSortDesc d[2];
    d[0] = desc(F3M_VARIANT_UNLIT, 1, 0, 3);
    d[0].transparent = 1;
    d[0].depth = 10.0f;
    d[1] = desc(F3M_VARIANT_PLAIN, 2, 0, 1);
    int order[2];
    f3m_sort_build_order(d, 2, order);
    CHECK(d[order[0]].transparent == 0);
    CHECK(d[order[1]].transparent == 1);
}

static void test_transition_counts(void)
{
    F3mSortDesc d[4];
    d[0] = desc(F3M_VARIANT_PLAIN, 1, 0, 1);
    d[1] = desc(F3M_VARIANT_PLAIN, 1, 0, 1);
    d[2] = desc(F3M_VARIANT_PLAIN, 2, 0, 1);
    d[3] = desc(F3M_VARIANT_PLAIN, 2, 0, 1);
    int identity[4] = { 0, 1, 2, 3 };
    F3mSortTransitions t;
    f3m_sort_count_transitions(d, identity, 4, &t);
    CHECK(t.texture == 2);
    CHECK(t.shader == 1);
    CHECK(t.tev == 1);
    CHECK(t.blend == 1);
    CHECK(t.cull == 1);
    CHECK(t.alpha == 1);
    CHECK(t.normal == 1);
    CHECK(t.wrap == 1);
    CHECK(t.total == 9);

    /* Empty input is not a crash and reports zero. */
    f3m_sort_count_transitions(d, identity, 0, &t);
    CHECK(t.total == 0);
    f3m_sort_count_transitions(NULL, NULL, 0, &t);
    CHECK(t.total == 0);
}

static void test_alpha_and_blend_keys(void)
{
    F3mSortDesc d[3];
    d[0] = desc(F3M_VARIANT_PLAIN, 1, 0, 1);
    d[0].alpha_test = 1;
    d[0].alpha_threshold = 128;
    d[1] = desc(F3M_VARIANT_PLAIN, 1, 0, 1);
    d[2] = desc(F3M_VARIANT_PLAIN, 1, 0, 1);
    d[2].alpha_test = 1;
    d[2].alpha_threshold = 64;
    int order[3];
    f3m_sort_build_order(d, 3, order);
    CHECK(d[order[0]].alpha_test == 0);
    CHECK(d[order[1]].alpha_threshold == 64);
    CHECK(d[order[2]].alpha_threshold == 128);

    F3mSortTransitions t;
    f3m_sort_count_transitions(d, order, 3, &t);
    CHECK(t.alpha == 3);
}

static void test_before_relation(void)
{
    F3mSortDesc a = desc(F3M_VARIANT_PLAIN, 1, 0, 1);
    F3mSortDesc b = desc(F3M_VARIANT_PLAIN, 2, 0, 1);
    CHECK(f3m_sort_before(&a, &b));
    CHECK(!f3m_sort_before(&b, &a));
    CHECK(!f3m_sort_before(&a, &a));
    CHECK(!f3m_sort_before(NULL, &a));
    CHECK(!f3m_sort_before(&a, NULL));
}

static void test_null_and_empty(void)
{
    int order[2] = { 7, 7 };
    f3m_sort_build_order(NULL, 2, order);
    CHECK(order[0] == 7);
    f3m_sort_build_order(NULL, 0, order);
    F3mSortDesc d[1];
    d[0] = desc(F3M_VARIANT_PLAIN, 1, 0, 1);
    f3m_sort_build_order(d, 0, order);
    f3m_sort_build_order(d, 1, NULL);
    CHECK(order[0] == 7);
}

static void test_deterministic_repeat(void)
{
    F3mSortDesc d[8];
    for (int i = 0; i < 8; ++i)
    {
        d[i] = desc((u32)(i % 3), (u32)(i % 4), (u32)(i % 2), (u32)(i % 2));
        d[i].cull = (u8)(i % 2);
    }
    int a[8], b[8];
    f3m_sort_build_order(d, 8, a);
    f3m_sort_build_order(d, 8, b);
    for (int i = 0; i < 8; ++i)
        CHECK(a[i] == b[i]);
}

int main(void)
{
    test_identity_order();
    test_groups_by_texture();
    test_stability();
    test_shader_variant_first();
    test_textured_before_untextured();
    test_water_before_blended();
    test_transparent_back_to_front();
    test_transparent_tie_breaks_on_material();
    test_opaque_before_transparent();
    test_transition_counts();
    test_alpha_and_blend_keys();
    test_before_relation();
    test_null_and_empty();
    test_deterministic_repeat();
    printf("%d checks, %d failed\n", s_checks, s_failures);
    return s_failures ? 1 : 0;
}
