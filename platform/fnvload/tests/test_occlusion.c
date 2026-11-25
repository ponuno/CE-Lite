/* Host unit tests for coarse software occlusion culling.
 *
 *   make -C platform/fnvload/tests run
 *
 * The camera used throughout looks down +X with +Y to the right and +Z up,
 * which matches the runtime's basis (fwd/right/up orthonormal, right-handed
 * with up = +Z).
 */
#include <math.h>
#include <stdio.h>
#include <string.h>

#include "occlusion.h"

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

static void camera(OccCamera* cam)
{
    const float eye[3] = { 0.0f, 0.0f, 0.0f };
    const float fwd[3] = { 1.0f, 0.0f, 0.0f };
    const float right[3] = { 0.0f, 1.0f, 0.0f };
    const float up[3] = { 0.0f, 0.0f, 1.0f };
    /* 55 deg vertical, 5:3 aspect, matching the runtime. */
    float tan_v = tanf(55.0f * 3.14159265f / 360.0f);
    occ_camera(cam, eye, fwd, right, up, tan_v * (400.0f / 240.0f), tan_v,
               1.0f, 60000.0f);
}

/* A wall at x = 1000 covering the whole frustum, as two triangles. */
static void add_wall(OccBuffer* b, float x, float half_y, float half_z)
{
    const float a[3] = { x, -half_y, -half_z };
    const float c[3] = { x, half_y, -half_z };
    const float d[3] = { x, half_y, half_z };
    const float e[3] = { x, -half_y, half_z };
    occ_add_triangle(b, a, c, d, true);
    occ_add_triangle(b, a, d, e, true);
}

/* A box behind the wall, off the diagonal seam that add_wall() leaves between
 * its two triangles.  A pixel is only marked when an occluder covers all of it,
 * so the seam is a real gap in the buffer and a box sitting on it is correctly
 * not culled; see test_seam_between_triangles_is_not_covered. */
static void behind_wall_box(float mn[3], float mx[3])
{
    mn[0] = 2000.0f; mn[1] = 300.0f; mn[2] = -350.0f;
    mx[0] = 2100.0f; mx[1] = 350.0f; mx[2] = -300.0f;
}

static void test_levels(void)
{
    OccBuffer b;
    OccCamera cam;
    camera(&cam);
    occ_begin(&b, &cam);
    CHECK(b.level_w[0] == OCC_W);
    CHECK(b.level_h[0] == OCC_H);
    CHECK(b.level_w[1] == 32);
    CHECK(b.level_h[1] == 18);
    CHECK(b.level_w[2] == 16);
    CHECK(b.level_h[2] == 9);
    CHECK(b.level_w[3] == 8);
    CHECK(b.level_h[3] == 5);
    CHECK(b.level_w[4] == 4);
    CHECK(b.level_h[4] == 3);
    CHECK(b.level_w[5] == 2);
    CHECK(b.level_h[5] == 2);
    CHECK(b.level_w[6] == 1);
    CHECK(b.level_h[6] == 1);
    /* The last level must end exactly at the end of the pyramid array. */
    int end = b.level_off[OCC_LEVELS - 1] +
              b.level_w[OCC_LEVELS - 1] * b.level_h[OCC_LEVELS - 1];
    CHECK(end == OCC_PYR_SIZE);
}

static void test_quantise(void)
{
    OccCamera cam;
    camera(&cam);
    CHECK(occ_quantise(&cam, 0.0f) == 0);
    CHECK(occ_quantise(&cam, -5.0f) == 0);
    CHECK(occ_quantise(&cam, cam.far_z) == 0xFFFFu);
    CHECK(occ_quantise(&cam, cam.far_z * 2.0f) == 0xFFFFu);
    /* Half the far plane is half the range. */
    u16 half = occ_quantise(&cam, cam.far_z * 0.5f);
    CHECK(half > 32000 && half < 33500);
    /* Round trip within one quantisation step. */
    float z = 1234.5f;
    float back = occ_dequantise(&cam, occ_quantise(&cam, z));
    CHECK(near(back, z, cam.far_z / 65535.0f + 0.01f));
}

static void test_clear_is_far(void)
{
    OccBuffer b;
    OccCamera cam;
    camera(&cam);
    occ_begin(&b, &cam);
    for (int i = 0; i < OCC_W * OCC_H; ++i)
        CHECK(b.depth[i] == 0xFFFFu);
    CHECK(!b.ready);
    /* Nothing rasterised: no box can be hidden. */
    const float mn[3] = { 500.0f, -10.0f, -10.0f };
    const float mx[3] = { 510.0f, 10.0f, 10.0f };
    CHECK(!occ_box_hidden(&b, mn, mx));
}

static void test_wall_hides_box_behind(void)
{
    OccBuffer b;
    OccCamera cam;
    camera(&cam);
    occ_begin(&b, &cam);
    add_wall(&b, 1000.0f, 2000.0f, 2000.0f);
    occ_build(&b);
    CHECK(b.ready);
    CHECK(b.occluder_tris == 2);

    /* Directly behind the wall, well inside its screen extent. */
    float mn[3], mx[3];
    behind_wall_box(mn, mx);
    CHECK(occ_box_hidden(&b, mn, mx));
    CHECK(b.culled == 1);
    CHECK(b.tested == 1);
}

static void test_box_in_front_is_visible(void)
{
    OccBuffer b;
    OccCamera cam;
    camera(&cam);
    occ_begin(&b, &cam);
    add_wall(&b, 1000.0f, 2000.0f, 2000.0f);
    occ_build(&b);

    /* Between the eye and the wall. */
    const float mn[3] = { 400.0f, -50.0f, -50.0f };
    const float mx[3] = { 500.0f, 50.0f, 50.0f };
    CHECK(!occ_box_hidden(&b, mn, mx));
    CHECK(b.culled == 0);
}

static void test_box_straddling_wall_is_visible(void)
{
    OccBuffer b;
    OccCamera cam;
    camera(&cam);
    occ_begin(&b, &cam);
    add_wall(&b, 1000.0f, 2000.0f, 2000.0f);
    occ_build(&b);

    /* Near face in front of the wall, far face behind it. */
    const float mn[3] = { 900.0f, -50.0f, -50.0f };
    const float mx[3] = { 1100.0f, 50.0f, 50.0f };
    CHECK(!occ_box_hidden(&b, mn, mx));
}

static void test_box_outside_wall_extent_is_visible(void)
{
    OccBuffer b;
    OccCamera cam;
    camera(&cam);
    occ_begin(&b, &cam);
    /* A small wall that covers only the centre of the screen. */
    add_wall(&b, 1000.0f, 100.0f, 100.0f);
    occ_build(&b);

    /* Behind the wall's depth but far off to the side. */
    const float mn[3] = { 2000.0f, 900.0f, 0.0f };
    const float mx[3] = { 2100.0f, 1000.0f, 50.0f };
    CHECK(!occ_box_hidden(&b, mn, mx));
}

static void test_box_behind_camera_is_visible(void)
{
    OccBuffer b;
    OccCamera cam;
    camera(&cam);
    occ_begin(&b, &cam);
    add_wall(&b, 1000.0f, 2000.0f, 2000.0f);
    occ_build(&b);

    /* Straddles the near plane: no rectangle, so never culled. */
    const float mn[3] = { -50.0f, -10.0f, -10.0f };
    const float mx[3] = { 50.0f, 10.0f, 10.0f };
    CHECK(!occ_box_hidden(&b, mn, mx));
}

static void test_backface_is_skipped(void)
{
    OccBuffer b;
    OccCamera cam;
    camera(&cam);
    occ_begin(&b, &cam);
    /* Same wall, wound the other way. */
    const float a[3] = { 1000.0f, -2000.0f, -2000.0f };
    const float c[3] = { 1000.0f, 2000.0f, 2000.0f };
    const float d[3] = { 1000.0f, 2000.0f, -2000.0f };
    occ_add_triangle(&b, a, c, d, false);
    CHECK(b.occluder_tris == 0);
    /* Two-sided accepts it. */
    occ_add_triangle(&b, a, c, d, true);
    CHECK(b.occluder_tris == 1);
}

static void test_frontface_is_kept(void)
{
    OccBuffer b;
    OccCamera cam;
    camera(&cam);
    occ_begin(&b, &cam);
    /* add_wall's winding is the front-facing one. */
    add_wall(&b, 1000.0f, 2000.0f, 2000.0f);
    CHECK(b.occluder_tris == 2);
}

static void test_pyramid_is_max(void)
{
    OccBuffer b;
    OccCamera cam;
    camera(&cam);
    occ_begin(&b, &cam);
    /* One small triangle in the top-left corner. */
    const float a[3] = { 100.0f, -100.0f, 100.0f };
    const float c[3] = { 100.0f, -90.0f, 100.0f };
    const float d[3] = { 100.0f, -100.0f, 90.0f };
    occ_add_triangle(&b, a, c, d, true);
    occ_build(&b);
    /* The root of the pyramid is the farthest depth anywhere in the buffer,
     * which is the untouched clear value. */
    CHECK(b.pyr[b.level_off[OCC_LEVELS - 1]] == 0xFFFFu);
    /* Every level is >= the level below it, cell for cell. */
    for (int L = 1; L < OCC_LEVELS; ++L)
    {
        int pw = b.level_w[L - 1];
        int w = b.level_w[L], h = b.level_h[L];
        const u16* src = b.pyr + b.level_off[L - 1];
        const u16* dst = b.pyr + b.level_off[L];
        for (int y = 0; y < h; ++y)
            for (int x = 0; x < w; ++x)
            {
                u16 m = 0;
                for (int dy = 0; dy < 2; ++dy)
                    for (int dx = 0; dx < 2; ++dx)
                    {
                        int sx = x * 2 + dx, sy = y * 2 + dy;
                        if (sx < pw && sy < b.level_h[L - 1] &&
                            src[sy * pw + sx] > m)
                            m = src[sy * pw + sx];
                    }
                CHECK(dst[y * w + x] == m);
            }
    }
}

static void test_nearer_occluder_wins(void)
{
    OccBuffer b;
    OccCamera cam;
    camera(&cam);
    occ_begin(&b, &cam);
    add_wall(&b, 2000.0f, 2000.0f, 2000.0f);
    add_wall(&b, 1000.0f, 2000.0f, 2000.0f);
    occ_build(&b);
    /* The centre cell must hold the nearer wall's depth. */
    u16 centre = b.depth[(OCC_H / 2) * OCC_W + OCC_W / 2];
    CHECK(centre < occ_quantise(&cam, 1500.0f));
    CHECK(centre > occ_quantise(&cam, 500.0f));
}

static void test_off_screen_box_is_visible(void)
{
    OccBuffer b;
    OccCamera cam;
    camera(&cam);
    occ_begin(&b, &cam);
    add_wall(&b, 1000.0f, 2000.0f, 2000.0f);
    occ_build(&b);
    /* Far to the right of the frustum: the frustum test owns this case. */
    const float mn[3] = { 2000.0f, 50000.0f, 0.0f };
    const float mx[3] = { 2100.0f, 50100.0f, 50.0f };
    CHECK(!occ_box_hidden(&b, mn, mx));
}

static void test_stats_reset(void)
{
    OccBuffer b;
    OccCamera cam;
    camera(&cam);
    occ_begin(&b, &cam);
    add_wall(&b, 1000.0f, 2000.0f, 2000.0f);
    occ_build(&b);
    float mn[3], mx[3];
    behind_wall_box(mn, mx);
    occ_box_hidden(&b, mn, mx);
    CHECK(b.tested == 1);
    CHECK(b.culled == 1);
    occ_begin(&b, &cam);
    CHECK(b.tested == 0);
    CHECK(b.culled == 0);
    CHECK(b.occluder_tris == 0);
    CHECK(!b.ready);
}

static void test_two_buffers_independent(void)
{
    OccBuffer a, c;
    OccCamera cam;
    camera(&cam);
    occ_begin(&a, &cam);
    occ_begin(&c, &cam);
    add_wall(&a, 1000.0f, 2000.0f, 2000.0f);
    occ_build(&a);
    occ_build(&c);
    float mn[3], mx[3];
    behind_wall_box(mn, mx);
    CHECK(occ_box_hidden(&a, mn, mx));
    CHECK(!occ_box_hidden(&c, mn, mx));
}

/* World point that projects to coarse pixel (px, py) at depth z. */
static void unproject(const OccCamera* cam, float px, float py, float z,
                      float out[3])
{
    float nx = (px / (float)OCC_W - 0.5f) * 2.0f;
    float ny = (0.5f - py / (float)OCC_H) * 2.0f;
    float sx = nx * z * cam->tan_h;
    float sy = ny * z * cam->tan_v;
    for (int i = 0; i < 3; ++i)
        out[i] = cam->eye[i] + cam->right[i] * sx + cam->up[i] * sy +
                 cam->fwd[i] * z;
}

/* The seam between two adjacent triangles is a real gap: neither triangle
 * covers a pixel that straddles it, so a box sitting on the seam must not be
 * culled.  This is the price of requiring full coverage, and it is why the
 * pass has almost no coverage on a real mesh. */
static void test_seam_between_triangles_is_not_covered(void)
{
    OccBuffer b;
    OccCamera cam;
    camera(&cam);
    occ_begin(&b, &cam);
    add_wall(&b, 1000.0f, 2000.0f, 2000.0f);
    occ_build(&b);
    /* add_wall's diagonal runs z = y, which crosses the screen centre. */
    const float mn[3] = { 2000.0f, -50.0f, -50.0f };
    const float mx[3] = { 2100.0f, 50.0f, 50.0f };
    CHECK(!occ_box_hidden(&b, mn, mx));
    CHECK(b.culled == 0);
}

/* A triangle that covers only part of a coarse pixel must not mark it: the
 * box below is in a different part of the same pixel and is visible.  Marking
 * on mere overlap would cull it. */
static void test_partial_pixel_coverage_is_not_culled(void)
{
    OccBuffer b;
    OccCamera cam;
    camera(&cam);
    occ_begin(&b, &cam);
    float a[3], c[3], d[3];
    unproject(&cam, 32.4f, 18.4f, 1000.0f, a);
    unproject(&cam, 32.6f, 18.4f, 1000.0f, c);
    unproject(&cam, 32.5f, 18.7f, 1000.0f, d);
    occ_add_triangle(&b, a, c, d, true);
    occ_build(&b);
    /* Pixel (32,18) is not fully covered, so it must still read "nothing". */
    CHECK(b.depth[18 * OCC_W + 32] == 0xFFFFu);

    float p0[3], p1[3];
    unproject(&cam, 32.05f, 18.05f, 2000.0f, p0);
    unproject(&cam, 32.15f, 18.15f, 2001.0f, p1);
    float mn[3], mx[3];
    for (int i = 0; i < 3; ++i)
    {
        mn[i] = p0[i] < p1[i] ? p0[i] : p1[i];
        mx[i] = p0[i] < p1[i] ? p1[i] : p0[i];
    }
    CHECK(!occ_box_hidden(&b, mn, mx));
}

int main(void)
{
    test_levels();
    test_quantise();
    test_clear_is_far();
    test_wall_hides_box_behind();
    test_box_in_front_is_visible();
    test_box_straddling_wall_is_visible();
    test_box_outside_wall_extent_is_visible();
    test_box_behind_camera_is_visible();
    test_backface_is_skipped();
    test_frontface_is_kept();
    test_pyramid_is_max();
    test_nearer_occluder_wins();
    test_off_screen_box_is_visible();
    test_stats_reset();
    test_two_buffers_independent();
    test_seam_between_triangles_is_not_covered();
    test_partial_pixel_coverage_is_not_culled();
    printf("%d checks, %d failed\n", s_checks, s_failures);
    return s_failures ? 1 : 0;
}
