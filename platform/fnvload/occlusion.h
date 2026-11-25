/* Coarse software occlusion culling.
 *
 * The frame is GPU-bound and the cost is linear in submitted primitives, so
 * the only lever that moves it is submitting fewer triangles for the same
 * picture.  Frustum and sub-pixel culling already run; what is left is
 * geometry that is on screen but hidden behind something nearer.
 *
 * This module builds a tiny depth buffer from *occluders only* (terrain and
 * large opaque meshes), then tests each candidate mesh's world-space bounding
 * box against it.  A box whose screen rectangle is entirely behind the buffer
 * is skipped.
 *
 * Why a CPU rasteriser and not the GPU: reading a PICA200 depth buffer back
 * costs a full pipeline sync, which is more than the culling saves.  The
 * buffer here is 64x36 = 2304 cells, one cell per 6x6 screen pixels.
 *
 * The cost is per *triangle walked*, not per pixel filled: measured on Azahar
 * at the Goodsprings spawn, the pass walks 104,003 triangles and spends
 * 209 ms in occ_add_triangle, which is 2.0 us each on the ARM11.  The pyramid
 * build is 0.15 ms.  A 64x36 buffer needs at most ~2,300 triangles to cover
 * every cell, so an occluder set of full-resolution geometry is the wrong
 * shape by two orders of magnitude; see docs/OPTIMIZATION-REPORT.md §6.15.
 *
 * The pass is **blocked, not merely off**.  A pixel is only marked when the
 * triangle covers all of it, because the candidate rectangle is expanded
 * outward and a partly covered pixel would cull a box that is visible in the
 * uncovered part.  With that rule a pixel straddling the shared edge of two
 * triangles is covered by neither, so a real mesh leaves the buffer full of
 * holes: coverage drops from 23% to 1% and the pass culls nothing at all, for
 * the same 213 ms.  See §6.16 before enabling it.
 *
 * Two deliberate conservatisms keep the test from removing visible geometry:
 *
 *   - A triangle is rasterised at the *farthest* of its three vertex depths,
 *     never the interpolated surface depth.  The buffer therefore reads
 *     farther than reality, which can only make the test cull less.
 *   - A box that straddles the near plane is never culled, because its
 *     projection is not a rectangle.
 *
 * The module is platform-neutral so the rasteriser, the pyramid and the box
 * test are unit tested on the host.
 */
#ifndef FNVLOAD_OCCLUSION_H
#define FNVLOAD_OCCLUSION_H

#include "pipboy_types.h"

#ifdef __cplusplus
extern "C" {
#endif

/* 64x36 is 1/6 of the 400x240 top screen in each axis.  Smaller loses the
 * ability to resolve a doorway; larger costs fill for no extra culling. */
#define OCC_W 64
#define OCC_H 36

/* 64x36 -> 32x18 -> 16x9 -> 8x5 -> 4x3 -> 2x2 -> 1x1 */
#define OCC_LEVELS 7
#define OCC_PYR_SIZE 3081

typedef struct
{
    float eye[3];
    float fwd[3];
    float right[3];
    float up[3];
    float tan_h;
    float tan_v;
    float near_z;
    float far_z;
} OccCamera;

typedef struct
{
    OccCamera cam;
    u16 depth[OCC_W * OCC_H];   /* level 0: nearest depth per cell */
    u16 pyr[OCC_PYR_SIZE];      /* max pyramid, level 0 aliases depth */
    int level_off[OCC_LEVELS];
    int level_w[OCC_LEVELS];
    int level_h[OCC_LEVELS];
    int occluder_tris;          /* triangles rasterised this frame */
    int tested;                 /* boxes tested */
    int culled;                 /* boxes rejected as hidden */
    bool ready;                 /* pyramid built, tests are valid */
} OccBuffer;

/* Fill in the camera basis.  ``fwd``/``right``/``up`` must be orthonormal and
 * ``tan_h``/``tan_v`` the half-angle tangents of the frustum. */
void occ_camera(OccCamera* cam, const float eye[3], const float fwd[3],
                const float right[3], const float up[3], float tan_h,
                float tan_v, float near_z, float far_z);

/* Clear the buffer to "nothing here".  Call once per frame before adding
 * occluders. */
void occ_begin(OccBuffer* b, const OccCamera* cam);

/* Rasterise one world-space triangle.  ``two_sided`` disables the backface
 * test for meshes the renderer also draws two-sided. */
void occ_add_triangle(OccBuffer* b, const float a[3], const float c[3],
                      const float d[3], bool two_sided);

/* Build the max pyramid.  Until this runs, occ_box_hidden() returns false. */
void occ_build(OccBuffer* b);

/* True when the axis-aligned box is entirely behind already-rasterised
 * occluders.  Always false before occ_build(). */
bool occ_box_hidden(OccBuffer* b, const float mn[3], const float mx[3]);

/* Depth quantisation, exposed for the tests. */
u16 occ_quantise(const OccCamera* cam, float z);
float occ_dequantise(const OccCamera* cam, u16 q);

#ifdef __cplusplus
}
#endif

#endif /* FNVLOAD_OCCLUSION_H */
