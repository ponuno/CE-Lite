#include "occlusion.h"

#include <math.h>
#include <string.h>

/* Level 0 aliases the depth array, so the pyramid is built in place from
 * level 1 up.  The offsets depend only on OCC_W/OCC_H, but they are written
 * into the buffer rather than a static so two buffers cannot disagree. */
static void init_levels(OccBuffer* b)
{
    int off = 0;
    int w = OCC_W, h = OCC_H;
    for (int i = 0; i < OCC_LEVELS; ++i)
    {
        b->level_off[i] = off;
        b->level_w[i] = w;
        b->level_h[i] = h;
        off += w * h;
        w = (w + 1) / 2;
        h = (h + 1) / 2;
    }
}

void occ_camera(OccCamera* cam, const float eye[3], const float fwd[3],
                const float right[3], const float up[3], float tan_h,
                float tan_v, float near_z, float far_z)
{
    for (int i = 0; i < 3; ++i)
    {
        cam->eye[i] = eye[i];
        cam->fwd[i] = fwd[i];
        cam->right[i] = right[i];
        cam->up[i] = up[i];
    }
    cam->tan_h = tan_h > 1e-6f ? tan_h : 1e-6f;
    cam->tan_v = tan_v > 1e-6f ? tan_v : 1e-6f;
    cam->near_z = near_z > 0.0f ? near_z : 1.0f;
    cam->far_z = far_z > cam->near_z ? far_z : cam->near_z + 1.0f;
}

u16 occ_quantise(const OccCamera* cam, float z)
{
    if (!(z > 0.0f))
        return 0;
    float t = z / cam->far_z;
    if (t >= 1.0f)
        return 0xFFFFu;
    return (u16)(t * 65535.0f + 0.5f);
}

float occ_dequantise(const OccCamera* cam, u16 q)
{
    return (float)q * cam->far_z / 65535.0f;
}

void occ_begin(OccBuffer* b, const OccCamera* cam)
{
    init_levels(b);
    b->cam = *cam;
    for (int i = 0; i < OCC_W * OCC_H; ++i)
        b->depth[i] = 0xFFFFu;
    b->occluder_tris = 0;
    b->tested = 0;
    b->culled = 0;
    b->ready = false;
}

/* Project one world point.  Returns false when it is behind the near plane. */
static bool project(const OccCamera* cam, const float p[3], float* px,
                    float* py, float* pz)
{
    float dx = p[0] - cam->eye[0];
    float dy = p[1] - cam->eye[1];
    float dz = p[2] - cam->eye[2];
    float z = dx * cam->fwd[0] + dy * cam->fwd[1] + dz * cam->fwd[2];
    if (z < cam->near_z)
        return false;
    float sx = dx * cam->right[0] + dy * cam->right[1] + dz * cam->right[2];
    float sy = dx * cam->up[0] + dy * cam->up[1] + dz * cam->up[2];
    float nx = sx / (z * cam->tan_h);
    float ny = sy / (z * cam->tan_v);
    *px = (nx * 0.5f + 0.5f) * (float)OCC_W;
    *py = (0.5f - ny * 0.5f) * (float)OCC_H;
    *pz = z;
    return true;
}

/* True when the whole pixel square [x,x+1] x [y,y+1] lies inside the triangle.
 * The triangle and the square are both convex, so testing the four corners is
 * sufficient.
 *
 * This is the direction the conservatism has to go for an *occluder*: a pixel
 * may only claim this depth when the occluder covers every part of it.  Marking
 * on mere overlap would attribute the depth to a pixel the occluder only partly
 * covers, and occ_box_hidden() -- which deliberately expands the candidate
 * rectangle outward -- would then cull a box that is visible in the uncovered
 * part of that pixel.  A triangle smaller than one coarse pixel therefore marks
 * nothing, which is correct: it cannot be trusted to hide a whole cell. */
static bool pixel_covered(float ax, float ay, float bx, float by,
                          float cx, float cy, float inv, int x, int y)
{
    for (int k = 0; k < 4; ++k)
    {
        float px = (float)(x + (k & 1));
        float py = (float)(y + (k >> 1));
        float w0 = ((cx - bx) * (py - by) - (cy - by) * (px - bx)) * inv;
        if (w0 < 0.0f) return false;
        float w1 = ((ax - cx) * (py - cy) - (ay - cy) * (px - cx)) * inv;
        if (w1 < 0.0f) return false;
        if (1.0f - w0 - w1 < 0.0f) return false;
    }
    return true;
}

static void raster(OccBuffer* b, const float s[3][2], u16 q)
{
    float minx = s[0][0], maxx = s[0][0];
    float miny = s[0][1], maxy = s[0][1];
    for (int i = 1; i < 3; ++i)
    {
        if (s[i][0] < minx) minx = s[i][0];
        if (s[i][0] > maxx) maxx = s[i][0];
        if (s[i][1] < miny) miny = s[i][1];
        if (s[i][1] > maxy) maxy = s[i][1];
    }
    /* A pixel is only marked when the triangle covers all of it, so the
     * candidate rectangle has to be the set of pixels the triangle's bounding
     * box fully contains.  The corner test below rejects the rest. */
    int x0 = (int)floorf(minx);
    int x1 = (int)ceilf(maxx) - 1;
    int y0 = (int)floorf(miny);
    int y1 = (int)ceilf(maxy) - 1;
    if (x0 < 0) x0 = 0;
    if (y0 < 0) y0 = 0;
    if (x1 > OCC_W - 1) x1 = OCC_W - 1;
    if (y1 > OCC_H - 1) y1 = OCC_H - 1;
    if (x0 > x1 || y0 > y1)
        return;

    float ax = s[0][0], ay = s[0][1];
    float bx = s[1][0], by = s[1][1];
    float cx = s[2][0], cy = s[2][1];
    float area = (bx - ax) * (cy - ay) - (by - ay) * (cx - ax);
    if (area == 0.0f)
        return;
    float inv = 1.0f / area;
    for (int y = y0; y <= y1; ++y)
    {
        for (int x = x0; x <= x1; ++x)
        {
            if (!pixel_covered(ax, ay, bx, by, cx, cy, inv, x, y))
                continue;
            u16* cell = &b->depth[y * OCC_W + x];
            if (q < *cell)
                *cell = q;
        }
    }
}

void occ_add_triangle(OccBuffer* b, const float a[3], const float c[3],
                      const float d[3], bool two_sided)
{
    float s[3][2];
    float z[3];
    if (!project(&b->cam, a, &s[0][0], &s[0][1], &z[0])) return;
    if (!project(&b->cam, c, &s[1][0], &s[1][1], &z[1])) return;
    if (!project(&b->cam, d, &s[2][0], &s[2][1], &z[2])) return;

    /* Screen y is flipped relative to the camera's up axis, so a front-facing
     * triangle has a negative signed area here.  Back faces are the far side
     * of a closed mesh and the underside of the terrain heightfield: skipping
     * them halves the fill and cannot remove an occluder that matters. */
    float area = (s[1][0] - s[0][0]) * (s[2][1] - s[0][1]) -
                 (s[1][1] - s[0][1]) * (s[2][0] - s[0][0]);
    if (!two_sided && area >= 0.0f)
        return;

    /* Farthest vertex depth, not the interpolated surface: the buffer must
     * never read nearer than the real occluder. */
    float zmax = z[0];
    if (z[1] > zmax) zmax = z[1];
    if (z[2] > zmax) zmax = z[2];
    raster(b, s, occ_quantise(&b->cam, zmax));
    ++b->occluder_tris;
}

void occ_build(OccBuffer* b)
{
    init_levels(b);
    memcpy(b->pyr, b->depth, sizeof b->depth);
    for (int L = 1; L < OCC_LEVELS; ++L)
    {
        int pw = b->level_w[L - 1], ph = b->level_h[L - 1];
        int w = b->level_w[L], h = b->level_h[L];
        const u16* src = b->pyr + b->level_off[L - 1];
        u16* dst = b->pyr + b->level_off[L];
        for (int y = 0; y < h; ++y)
        {
            for (int x = 0; x < w; ++x)
            {
                u16 m = 0;
                for (int dy = 0; dy < 2; ++dy)
                {
                    int sy = y * 2 + dy;
                    if (sy >= ph) continue;
                    for (int dx = 0; dx < 2; ++dx)
                    {
                        int sx = x * 2 + dx;
                        if (sx >= pw) continue;
                        u16 v = src[sy * pw + sx];
                        if (v > m) m = v;
                    }
                }
                dst[y * w + x] = m;
            }
        }
    }
    b->ready = true;
}

/* Farthest depth over a level-0 rectangle, read from the finest pyramid level
 * that still covers the whole rectangle in at most 2x2 cells. */
static u16 pyr_max(const OccBuffer* b, int x0, int y0, int x1, int y1)
{
    int L = 0;
    for (; L < OCC_LEVELS - 1; ++L)
    {
        if (((x1 >> L) - (x0 >> L)) <= 1 && ((y1 >> L) - (y0 >> L)) <= 1)
            break;
    }
    int lx0 = x0 >> L, lx1 = x1 >> L;
    int ly0 = y0 >> L, ly1 = y1 >> L;
    int w = b->level_w[L];
    const u16* src = b->pyr + b->level_off[L];
    u16 m = 0;
    for (int y = ly0; y <= ly1; ++y)
        for (int x = lx0; x <= lx1; ++x)
        {
            u16 v = src[y * w + x];
            if (v > m) m = v;
        }
    return m;
}

bool occ_box_hidden(OccBuffer* b, const float mn[3], const float mx[3])
{
    if (!b->ready)
        return false;
    ++b->tested;

    float x0 = 1e30f, x1 = -1e30f, y0 = 1e30f, y1 = -1e30f;
    float zmin = 1e30f;
    for (int i = 0; i < 8; ++i)
    {
        float p[3];
        p[0] = (i & 1) ? mx[0] : mn[0];
        p[1] = (i & 2) ? mx[1] : mn[1];
        p[2] = (i & 4) ? mx[2] : mn[2];
        float px, py, pz;
        if (!project(&b->cam, p, &px, &py, &pz))
            return false;   /* straddles the near plane: no rectangle */
        if (px < x0) x0 = px;
        if (px > x1) x1 = px;
        if (py < y0) y0 = py;
        if (py > y1) y1 = py;
        if (pz < zmin) zmin = pz;
    }

    int ix0 = (int)floorf(x0);
    int ix1 = (int)ceilf(x1) - 1;
    int iy0 = (int)floorf(y0);
    int iy1 = (int)ceilf(y1) - 1;
    if (ix1 < 0 || ix0 > OCC_W - 1 || iy1 < 0 || iy0 > OCC_H - 1)
        return false;   /* off screen: the frustum test owns this case */
    if (ix0 < 0) ix0 = 0;
    if (iy0 < 0) iy0 = 0;
    if (ix1 > OCC_W - 1) ix1 = OCC_W - 1;
    if (iy1 > OCC_H - 1) iy1 = OCC_H - 1;

    u16 q = occ_quantise(&b->cam, zmin);
    if (pyr_max(b, ix0, iy0, ix1, iy1) < q)
    {
        ++b->culled;
        return true;
    }
    return false;
}
