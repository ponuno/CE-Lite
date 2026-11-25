/* Capsule controller against G5M terrain + static collision shapes.
 *
 * Static shapes come from NIF bhk blocks:
 *   - boxes: OBB vs the player's vertical AABB (15-axis SAT);
 *   - triangle meshes: sphere samples along the capsule axis vs triangle.
 * The converter already bakes REFR transforms into world space.
 */

#include <3ds.h>
#include <math.h>
#include <string.h>

#include "collision.h"
#include "game_data.h"
#include "physics.h"

#define COLLISION_EPS 0.01f
#define COLLISION_PASSES 3
#define COLLISION_CELL_SIZE 4096.0f
/* Upper bound on the grid cells one raycast visits.  A weapon ray is a few
 * thousand units long and crosses one or two cells; the cap only matters for
 * diagnostics that cast across the whole world. */
#define COLLISION_RAY_CELLS 64

/* Upper bound on the triangles handed to the solver for one query.  A cell
 * mesh can hold thousands of triangles; the solver only needs the ones under
 * the body, and a fixed window keeps the cost per body constant. */
#define COLLISION_QUERY_TRIANGLES 64

/* Stage 5 area mode keeps one G5M scene in the game_data singleton.  M5 world
 * mode supplies a lookup over its resident cells instead. */
static const G5mCell* (*s_cell_source)(int gx, int gy);
static bool (*s_move_gate)(float x, float y);

void collision_set_cell_source(const G5mCell* (*source)(int gx, int gy))
{
    s_cell_source = source;
}

void collision_set_move_gate(bool (*gate)(float x, float y))
{
    s_move_gate = gate;
}

static const G5mCell* find_cell(int gx, int gy)
{
    return s_cell_source ? s_cell_source(gx, gy)
                         : game_data_find_cell(gx, gy);
}

static const G5mCell* cell_at(float x, float y)
{
    int gx = (int)floorf(x / 4096.0f);
    int gy = (int)floorf(y / 4096.0f);
    const G5mCell* cell = find_cell(gx, gy);
    if (cell) return cell;
    float tmp;
    for (int dx = -1; dx <= 1; ++dx)
        for (int dy = -1; dy <= 1; ++dy)
        {
            cell = find_cell(gx + dx, gy + dy);
            if (cell && game_data_terrain_height(cell, x, y, &tmp))
                return cell;
        }
    return NULL;
}

static void cross3(const float a[3], const float b[3], float out[3])
{
    out[0] = a[1] * b[2] - a[2] * b[1];
    out[1] = a[2] * b[0] - a[0] * b[2];
    out[2] = a[0] * b[1] - a[1] * b[0];
}

static float dot3(const float a[3], const float b[3])
{
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
}

static bool normalize3(float v[3])
{
    float len = sqrtf(dot3(v, v));
    if (len < 1e-6f) return false;
    v[0] /= len; v[1] /= len; v[2] /= len;
    return true;
}

/* Ray vs axis-aligned box.  Returns the entry distance. */
static bool ray_aabb(const float o[3], const float d[3], const float bounds[6],
                     float max_t, float* out_t)
{
    float tmin = 0.0f, tmax = max_t;
    for (int i = 0; i < 3; ++i)
    {
        float lo = bounds[i], hi = bounds[i + 3];
        if (fabsf(d[i]) < 1e-8f)
        {
            if (o[i] < lo || o[i] > hi) return false;
        }
        else
        {
            float inv = 1.0f / d[i];
            float t1 = (lo - o[i]) * inv;
            float t2 = (hi - o[i]) * inv;
            if (t1 > t2) { float tmp = t1; t1 = t2; t2 = tmp; }
            if (t1 > tmin) tmin = t1;
            if (t2 < tmax) tmax = t2;
            if (tmin > tmax) return false;
        }
    }
    *out_t = tmin;
    return true;
}

/* Ray vs the oriented box a G5M box shape describes.  The transform is a
 * row-major 3x4: rows are the axes and the fourth column is the centre. */
static bool ray_obb(const G5mShape* shape, const float o[3], const float d[3],
                    float max_t, float* out_t)
{
    const float* m = shape->transform;
    float ax[3] = { m[0], m[1], m[2] };
    float ay[3] = { m[4], m[5], m[6] };
    float az[3] = { m[8], m[9], m[10] };
    float c[3] = { m[3], m[7], m[11] };
    float rel[3] = { o[0] - c[0], o[1] - c[1], o[2] - c[2] };
    float lo[3], ld[3];
    float tmin = 0.0f, tmax = max_t;
    normalize3(ax);
    normalize3(ay);
    normalize3(az);
    lo[0] = dot3(rel, ax); lo[1] = dot3(rel, ay); lo[2] = dot3(rel, az);
    ld[0] = dot3(d, ax);   ld[1] = dot3(d, ay);   ld[2] = dot3(d, az);
    for (int i = 0; i < 3; ++i)
    {
        float half = shape->dims[i];
        if (fabsf(ld[i]) < 1e-8f)
        {
            if (lo[i] < -half || lo[i] > half) return false;
        }
        else
        {
            float inv = 1.0f / ld[i];
            float t1 = (-half - lo[i]) * inv;
            float t2 = ( half - lo[i]) * inv;
            if (t1 > t2) { float tmp = t1; t1 = t2; t2 = tmp; }
            if (t1 > tmin) tmin = t1;
            if (t2 < tmax) tmax = t2;
            if (tmin > tmax) return false;
        }
    }
    *out_t = tmin;
    return true;
}

/* Moller-Trumbore, double sided: a wall blocks from either face. */
static bool ray_triangle(const float o[3], const float d[3], const float a[3],
                         const float b[3], const float c[3], float max_t,
                         float* out_t)
{
    float e1[3], e2[3], p[3], tvec[3], q[3];
    for (int i = 0; i < 3; ++i)
    {
        e1[i] = b[i] - a[i];
        e2[i] = c[i] - a[i];
        tvec[i] = o[i] - a[i];
    }
    cross3(d, e2, p);
    float det = dot3(e1, p);
    if (fabsf(det) < 1e-8f) return false;
    float inv = 1.0f / det;
    float u = dot3(tvec, p) * inv;
    if (u < 0.0f || u > 1.0f) return false;
    cross3(tvec, e1, q);
    float v = dot3(d, q) * inv;
    if (v < 0.0f || u + v > 1.0f) return false;
    float t = dot3(e2, q) * inv;
    if (t < 0.0f || t > max_t) return false;
    *out_t = t;
    return true;
}

/* Nearest static hit inside one cell.  ``best`` is the global nearest so far
 * and is updated in place. */
static bool raycast_cell(const G5mCell* cell, const float o[3],
                         const float d[3], float* best)
{
    bool hit = false;
    if (!cell) return false;
    for (int i = 0; i < cell->shape_count; ++i)
    {
        const G5mShape* shape = &cell->shapes[i];
        float t;
        if (!ray_aabb(o, d, shape->bounds, *best, &t)) continue;
        if (shape->type == G5M_SHAPE_BOX)
        {
            if (ray_obb(shape, o, d, *best, &t) && t < *best)
            {
                *best = t;
                hit = true;
            }
        }
        else if (shape->type == G5M_SHAPE_TRIANGLE_MESH)
        {
            if (!shape->vertices || !shape->indices) continue;
            for (u32 k = 0; k + 2 < shape->index_count; k += 3)
            {
                u32 ia = shape->indices[k];
                u32 ib = shape->indices[k + 1];
                u32 ic = shape->indices[k + 2];
                if (ia >= shape->vertex_count || ib >= shape->vertex_count ||
                    ic >= shape->vertex_count)
                    continue;
                if (ray_triangle(o, d, &shape->vertices[ia * 3],
                                 &shape->vertices[ib * 3],
                                 &shape->vertices[ic * 3], *best, &t) &&
                    t < *best)
                {
                    *best = t;
                    hit = true;
                }
            }
        }
    }
    return hit;
}

static void closest_point_triangle(const float p[3], const float a[3],
                                   const float b[3], const float c[3],
                                   float out[3])
{
    float ab[3], ac[3], ap[3];
    for (int i = 0; i < 3; ++i)
    {
        ab[i] = b[i] - a[i];
        ac[i] = c[i] - a[i];
        ap[i] = p[i] - a[i];
    }
    float d1 = dot3(ab, ap);
    float d2 = dot3(ac, ap);
    if (d1 <= 0.0f && d2 <= 0.0f)
    {
        for (int i = 0; i < 3; ++i) out[i] = a[i];
        return;
    }
    float bp[3];
    for (int i = 0; i < 3; ++i) bp[i] = p[i] - b[i];
    float d3 = dot3(ab, bp);
    float d4 = dot3(ac, bp);
    if (d3 >= 0.0f && d4 <= d3)
    {
        for (int i = 0; i < 3; ++i) out[i] = b[i];
        return;
    }
    float vc = d1 * d4 - d3 * d2;
    if (vc <= 0.0f && d1 >= 0.0f && d3 <= 0.0f)
    {
        float v = d1 / (d1 - d3);
        for (int i = 0; i < 3; ++i) out[i] = a[i] + ab[i] * v;
        return;
    }
    float cp[3];
    for (int i = 0; i < 3; ++i) cp[i] = p[i] - c[i];
    float d5 = dot3(ab, cp);
    float d6 = dot3(ac, cp);
    if (d6 >= 0.0f && d5 <= d6)
    {
        for (int i = 0; i < 3; ++i) out[i] = c[i];
        return;
    }
    float vb = d5 * d2 - d1 * d6;
    if (vb <= 0.0f && d2 >= 0.0f && d6 <= 0.0f)
    {
        float w = d2 / (d2 - d6);
        for (int i = 0; i < 3; ++i) out[i] = a[i] + ac[i] * w;
        return;
    }
    float va = d3 * d6 - d5 * d4;
    if (va <= 0.0f && (d4 - d3) >= 0.0f && (d5 - d6) >= 0.0f)
    {
        float w = (d4 - d3) / ((d4 - d3) + (d5 - d6));
        for (int i = 0; i < 3; ++i) out[i] = b[i] + (c[i] - b[i]) * w;
        return;
    }
    float denom = 1.0f / (va + vb + vc);
    float v = vb * denom;
    float w = vc * denom;
    for (int i = 0; i < 3; ++i)
        out[i] = a[i] + ab[i] * v + ac[i] * w;
}

static bool aabb_overlap(const float center[3], const float half[3],
                         const float bounds[6])
{
    return !(center[0] + half[0] < bounds[0] ||
             center[0] - half[0] > bounds[3] ||
             center[1] + half[1] < bounds[1] ||
             center[1] - half[1] > bounds[4] ||
             center[2] + half[2] < bounds[2] ||
             center[2] - half[2] > bounds[5]);
}

/* Push the player AABB out of an OBB.  Returns true if it moved. */
static bool resolve_box(const G5mShape* shape, float pos[3], float radius,
                        float height)
{
    float center[3] = { pos[0], pos[1], pos[2] + height * 0.5f };
    float half[3] = { radius, radius, height * 0.5f };
    if (!aabb_overlap(center, half, shape->bounds))
        return false;

    const float* m = shape->transform;
    float ax[3] = { m[0], m[1], m[2] };
    float ay[3] = { m[4], m[5], m[6] };
    float az[3] = { m[8], m[9], m[10] };
    float bc[3] = { m[3], m[7], m[11] };
    float d[3] = { center[0] - bc[0], center[1] - bc[1], center[2] - bc[2] };
    float dims[3] = { shape->dims[0], shape->dims[1], shape->dims[2] };
    normalize3(ax);
    normalize3(ay);
    normalize3(az);

    float min_overlap = 1e30f;
    float min_axis[3] = { 0.0f, 0.0f, 0.0f };
    bool separated = false;

    /* World axes. */
    for (int i = 0; i < 3 && !separated; ++i)
    {
        float box_proj = dims[0] * fabsf(ax[i]) +
                         dims[1] * fabsf(ay[i]) +
                         dims[2] * fabsf(az[i]);
        float overlap = half[i] + box_proj - fabsf(d[i]);
        if (overlap <= 0.0f) { separated = true; break; }
        if (overlap < min_overlap)
        {
            min_overlap = overlap;
            min_axis[0] = min_axis[1] = min_axis[2] = 0.0f;
            min_axis[i] = 1.0f;
        }
    }
    if (separated) return false;

    /* Box axes. */
    const float* axes[3] = { ax, ay, az };
    for (int i = 0; i < 3 && !separated; ++i)
    {
        float t = dot3(d, axes[i]);
        float player_proj = half[0] * fabsf(axes[i][0]) +
                            half[1] * fabsf(axes[i][1]) +
                            half[2] * fabsf(axes[i][2]);
        float overlap = dims[i] + player_proj - fabsf(t);
        if (overlap <= 0.0f) { separated = true; break; }
        if (overlap < min_overlap)
        {
            min_overlap = overlap;
            min_axis[0] = axes[i][0];
            min_axis[1] = axes[i][1];
            min_axis[2] = axes[i][2];
        }
    }
    if (separated) return false;

    /* Cross axes: world axis x box axis. */
    const float world[3][3] = { {1,0,0}, {0,1,0}, {0,0,1} };
    for (int i = 0; i < 3 && !separated; ++i)
        for (int j = 0; j < 3 && !separated; ++j)
        {
            float axis[3];
            cross3(world[i], axes[j], axis);
            if (!normalize3(axis)) continue;
            float t = dot3(d, axis);
            float player_proj = half[0] * fabsf(axis[0]) +
                                half[1] * fabsf(axis[1]) +
                                half[2] * fabsf(axis[2]);
            float box_proj = dims[0] * fabsf(dot3(ax, axis)) +
                             dims[1] * fabsf(dot3(ay, axis)) +
                             dims[2] * fabsf(dot3(az, axis));
            float overlap = player_proj + box_proj - fabsf(t);
            if (overlap <= 0.0f) { separated = true; break; }
            if (overlap < min_overlap)
            {
                min_overlap = overlap;
                min_axis[0] = axis[0];
                min_axis[1] = axis[1];
                min_axis[2] = axis[2];
            }
        }
    if (separated || min_overlap <= 0.0f)
        return false;

    if (dot3(d, min_axis) < 0.0f)
    {
        min_axis[0] = -min_axis[0];
        min_axis[1] = -min_axis[1];
        min_axis[2] = -min_axis[2];
    }
    float push = min_overlap + COLLISION_EPS;
    pos[0] += min_axis[0] * push;
    pos[1] += min_axis[1] * push;
    pos[2] += min_axis[2] * push;
    return true;
}

/* Sphere samples along the player's vertical capsule vs triangle soup. */
static bool resolve_mesh(const G5mShape* shape, float pos[3], float radius,
                         float height)
{
    if (shape->vertex_count < 3 || shape->index_count < 3)
        return false;
    float center[3] = { pos[0], pos[1], pos[2] + height * 0.5f };
    float half[3] = { radius, radius, height * 0.5f };
    if (!aabb_overlap(center, half, shape->bounds))
        return false;

    float samples[3][3];
    float z0 = pos[2] + radius;
    float z1 = pos[2] + height * 0.5f;
    float z2 = pos[2] + height - radius;
    for (int i = 0; i < 3; ++i)
    {
        samples[i][0] = pos[0];
        samples[i][1] = pos[1];
        samples[i][2] = i == 0 ? z0 : (i == 1 ? z1 : z2);
    }

    bool moved = false;
    for (u32 t = 0; t + 2 < shape->index_count; t += 3)
    {
        u32 i0 = shape->indices[t];
        u32 i1 = shape->indices[t + 1];
        u32 i2 = shape->indices[t + 2];
        if (i0 >= shape->vertex_count || i1 >= shape->vertex_count ||
            i2 >= shape->vertex_count)
            continue;
        const float* a = &shape->vertices[i0 * 3];
        const float* b = &shape->vertices[i1 * 3];
        const float* c = &shape->vertices[i2 * 3];
        float e1[3], e2[3], normal[3];
        for (int i = 0; i < 3; ++i)
        {
            e1[i] = b[i] - a[i];
            e2[i] = c[i] - a[i];
        }
        cross3(e1, e2, normal);
        if (!normalize3(normal))
            continue;
        /* Horizontal surfaces: support building floors that are clearly
         * above the terrain, but ignore roads/ground (terrain handles them)
         * and floors above the player (do not push down). */
        if (fabsf(normal[2]) > 0.7f)
        {
            float ground;
            bool has_ground = collision_terrain_height(pos[0], pos[1],
                                                       &ground);
            float p[3] = { pos[0], pos[1], pos[2] + 1.0f };
            float closest[3];
            closest_point_triangle(p, a, b, c, closest);
            if (has_ground && closest[2] < ground + 32.0f)
                continue;
            if (closest[2] > pos[2] + 8.0f)
                continue;
            if (closest[2] < pos[2] - 128.0f)
                continue;
            float dx = p[0] - closest[0];
            float dy = p[1] - closest[1];
            if (dx * dx + dy * dy > radius * radius)
                continue;
            pos[2] = closest[2] + COLLISION_EPS;
            moved = true;
            continue;
        }
        for (int s = 0; s < 3; ++s)
        {
            float p[3] = { pos[0], pos[1], samples[s][2] };
            float closest[3];
            closest_point_triangle(p, a, b, c, closest);
            float delta[3] = { p[0] - closest[0], p[1] - closest[1],
                               p[2] - closest[2] };
            float dist2 = dot3(delta, delta);
            if (dist2 >= radius * radius)
                continue;
            float dist = sqrtf(dist2);
            float dir[3];
            if (dist > 1e-4f)
            {
                dir[0] = delta[0] / dist;
                dir[1] = delta[1] / dist;
                dir[2] = delta[2] / dist;
            }
            else
            {
                dir[0] = normal[0];
                dir[1] = normal[1];
                dir[2] = normal[2];
            }
            float push = radius - dist + COLLISION_EPS;
            pos[0] += dir[0] * push;
            pos[1] += dir[1] * push;
            pos[2] += dir[2] * push;
            samples[s][0] = pos[0];
            samples[s][1] = pos[1];
            samples[s][2] = (s == 0 ? pos[2] + radius
                                    : (s == 1 ? pos[2] + height * 0.5f
                                              : pos[2] + height - radius));
            moved = true;
        }
    }
    return moved;
}

/* Interior scenes have one cell that answers every grid query; without this
 * the 3x3 neighbour walk would test its whole triangle soup nine times. */
static bool seen_cell(const G5mCell* seen[9], int count, const G5mCell* cell)
{
    for (int i = 0; i < count; ++i)
        if (seen[i] == cell) return true;
    return false;
}

static bool resolve_floors(float pos[3], float radius, float height)
{
    int gx = (int)floorf(pos[0] / 4096.0f);
    int gy = (int)floorf(pos[1] / 4096.0f);
    float best_z = -1e30f;
    const G5mCell* seen[9];
    int seen_count = 0;
    for (int dx = -1; dx <= 1; ++dx)
        for (int dy = -1; dy <= 1; ++dy)
        {
            const G5mCell* cell = find_cell(gx + dx, gy + dy);
            if (!cell || seen_cell(seen, seen_count, cell)) continue;
            seen[seen_count++] = cell;
            for (int si = 0; si < cell->shape_count; ++si)
            {
                const G5mShape* shape = &cell->shapes[si];
                if (shape->type != G5M_SHAPE_TRIANGLE_MESH)
                    continue;
                float center[3] = { pos[0], pos[1], pos[2] + height * 0.5f };
                float half[3] = { radius, radius, height * 0.5f };
                if (!aabb_overlap(center, half, shape->bounds))
                    continue;
                for (u32 t = 0; t + 2 < shape->index_count; t += 3)
                {
                    u32 i0 = shape->indices[t];
                    u32 i1 = shape->indices[t + 1];
                    u32 i2 = shape->indices[t + 2];
                    if (i0 >= shape->vertex_count || i1 >= shape->vertex_count ||
                        i2 >= shape->vertex_count)
                        continue;
                    const float* a = &shape->vertices[i0 * 3];
                    const float* b = &shape->vertices[i1 * 3];
                    const float* c = &shape->vertices[i2 * 3];
                    float e1[3], e2[3], normal[3];
                    for (int i = 0; i < 3; ++i)
                    {
                        e1[i] = b[i] - a[i];
                        e2[i] = c[i] - a[i];
                    }
                    cross3(e1, e2, normal);
                    if (!normalize3(normal))
                        continue;
                    if (fabsf(normal[2]) <= 0.7f)
                        continue;
                    float p[3] = { pos[0], pos[1], pos[2] + 1.0f };
                    float closest[3];
                    closest_point_triangle(p, a, b, c, closest);
                    if (closest[2] > pos[2] + 32.0f)
                        continue;           /* floor above the player */
                    if (closest[2] < pos[2] - 64.0f)
                        continue;           /* floor far below */
                    float ddx = pos[0] - closest[0];
                    float ddy = pos[1] - closest[1];
                    if (ddx * ddx + ddy * ddy > radius * radius)
                        continue;
                    if (closest[2] > best_z)
                        best_z = closest[2];
                }
            }
        }
    if (best_z > -1e29f)
    {
        pos[2] = best_z + COLLISION_EPS;
        return true;
    }
    return false;
}

static bool resolve_static(float pos[3], float radius, float height)
{
    int gx = (int)floorf(pos[0] / 4096.0f);
    int gy = (int)floorf(pos[1] / 4096.0f);
    bool any = false;
    for (int pass = 0; pass < COLLISION_PASSES; ++pass)
    {
        bool moved = false;
        const G5mCell* seen[9];
        int seen_count = 0;
        for (int dx = -1; dx <= 1; ++dx)
            for (int dy = -1; dy <= 1; ++dy)
            {
                const G5mCell* cell = find_cell(gx + dx, gy + dy);
                if (!cell || seen_cell(seen, seen_count, cell)) continue;
                seen[seen_count++] = cell;
                for (int i = 0; i < cell->shape_count; ++i)
                {
                    const G5mShape* shape = &cell->shapes[i];
                    if (shape->type == G5M_SHAPE_BOX)
                    {
                        if (resolve_box(shape, pos, radius, height))
                            moved = true;
                    }
                    else if (shape->type == G5M_SHAPE_TRIANGLE_MESH)
                    {
                        if (resolve_mesh(shape, pos, radius, height))
                            moved = true;
                    }
                }
            }
        if (moved) any = true;
        else break;
    }
    return any;
}

void collision_reset(void)
{
}

bool collision_terrain_height(float x, float y, float* out_height)
{
    const G5mCell* cell = cell_at(x, y);
    if (!cell) return false;
    return game_data_terrain_height(cell, x, y, out_height);
}

/* March the heightfield.  The terrain grid is 33x33 over 4096 units, so a
 * 32-unit step samples every quad four times; the crossing is refined by a
 * short bisection.  Returns the first point where the ray is at or below the
 * ground. */
static bool terrain_raycast(const float o[3], const float d[3], float max_t,
                            float* out_t)
{
    const float step = 32.0f;
    float t = 0.0f;
    float prev_t = 0.0f;
    bool have_prev = false;
    while (t <= max_t)
    {
        float x = o[0] + d[0] * t;
        float y = o[1] + d[1] * t;
        float z = o[2] + d[2] * t;
        float h;
        if (collision_terrain_height(x, y, &h))
        {
            if (z <= h)
            {
                if (have_prev)
                {
                    float lo = prev_t, hi = t;
                    int i;
                    for (i = 0; i < 8; ++i)
                    {
                        float mid = (lo + hi) * 0.5f;
                        float mx = o[0] + d[0] * mid;
                        float my = o[1] + d[1] * mid;
                        float mz = o[2] + d[2] * mid;
                        float mh;
                        if (collision_terrain_height(mx, my, &mh) && mz <= mh)
                            hi = mid;
                        else
                            lo = mid;
                    }
                    *out_t = hi;
                }
                else
                    *out_t = t;
                return true;
            }
            have_prev = true;
            prev_t = t;
        }
        else
        {
            have_prev = false;
        }
        t += step;
    }
    return false;
}

bool collision_raycast_kind(const float origin[3], const float dir[3],
                            float max_dist, float* out_t, int* out_kind)
{
    float d[3];
    float best = max_dist;
    float t = 0.0f;
    float t_delta_x, t_delta_y, t_max_x, t_max_y;
    int gx, gy, step_x, step_y, guard = 0;
    int best_kind = 0;              /* 0 = shape, 1 = terrain */
    const G5mCell* seen[32];
    int seen_count = 0;
    bool hit = false;

    if (!origin || !dir || max_dist <= 0.0f)
        return false;
    d[0] = dir[0]; d[1] = dir[1]; d[2] = dir[2];
    if (!normalize3(d))
        return false;

    /* Walk the 4096-unit grid along the ray's XY projection, so a shot that
     * crosses a cell boundary still sees the wall on the other side. */
    gx = (int)floorf(origin[0] / COLLISION_CELL_SIZE);
    gy = (int)floorf(origin[1] / COLLISION_CELL_SIZE);
    step_x = d[0] > 0.0f ? 1 : (d[0] < 0.0f ? -1 : 0);
    step_y = d[1] > 0.0f ? 1 : (d[1] < 0.0f ? -1 : 0);
    t_delta_x = step_x ? COLLISION_CELL_SIZE / fabsf(d[0]) : 1e30f;
    t_delta_y = step_y ? COLLISION_CELL_SIZE / fabsf(d[1]) : 1e30f;
    if (step_x > 0)
        t_max_x = ((gx + 1) * COLLISION_CELL_SIZE - origin[0]) / d[0];
    else if (step_x < 0)
        t_max_x = (gx * COLLISION_CELL_SIZE - origin[0]) / d[0];
    else
        t_max_x = 1e30f;
    if (step_y > 0)
        t_max_y = ((gy + 1) * COLLISION_CELL_SIZE - origin[1]) / d[1];
    else if (step_y < 0)
        t_max_y = (gy * COLLISION_CELL_SIZE - origin[1]) / d[1];
    else
        t_max_y = 1e30f;

    while (t <= max_dist && guard++ < COLLISION_RAY_CELLS)
    {
        const G5mCell* cell = find_cell(gx, gy);
        if (cell)
        {
            bool already = false;
            int i;
            for (i = 0; i < seen_count; ++i)
                if (seen[i] == cell) { already = true; break; }
            if (!already)
            {
                if (seen_count < (int)(sizeof seen / sizeof seen[0]))
                    seen[seen_count++] = cell;
                if (raycast_cell(cell, origin, d, &best))
                {
                    hit = true;
                    best_kind = 0;
                }
            }
        }
        if (best <= 0.0f)
            break;
        if (t_max_x < t_max_y)
        {
            t = t_max_x;
            gx += step_x;
            t_max_x += t_delta_x;
        }
        else
        {
            t = t_max_y;
            gy += step_y;
            t_max_y += t_delta_y;
        }
    }
    /* The heightfield is checked last, only up to the nearest shape, so a wall
     * in front of a hill still wins and the march stays short. */
    {
        float terrain_t;
        if (terrain_raycast(origin, d, best, &terrain_t) && terrain_t < best)
        {
            best = terrain_t;
            hit = true;
            best_kind = 1;
        }
    }
    if (hit && out_t)
        *out_t = best;
    if (hit && out_kind)
        *out_kind = best_kind;
    return hit;
}

bool collision_raycast(const float origin[3], const float dir[3],
                       float max_dist, float* out_t)
{
    return collision_raycast_kind(origin, dir, max_dist, out_t, NULL);
}

void collision_move_capsule(float pos[3], float vel[3], float radius,
                            float height, float dt, bool* grounded)
{
    if (dt <= 0.0f) return;

    float before_z = pos[2];
    float dx = vel[0] * dt;
    float dy = vel[1] * dt;
    /* Refuse a horizontal step into a cell with no resident collision source
     * (or past the dataset edge).  Without this the capsule walks off the
     * loaded ground and free-falls through an unloaded cell. */
    if (s_move_gate && (dx != 0.0f || dy != 0.0f) &&
        !s_move_gate(pos[0] + dx, pos[1] + dy))
    {
        vel[0] = 0.0f;
        vel[1] = 0.0f;
        dx = dy = 0.0f;
    }
    pos[0] += dx;
    pos[1] += dy;
    pos[2] += vel[2] * dt;

    resolve_static(pos, radius, height);
    bool on_floor = resolve_floors(pos, radius, height);
    if (on_floor && vel[2] < 0.0f)
        vel[2] = 0.0f;

    float ground;
    if (collision_terrain_height(pos[0], pos[1], &ground))
    {
        if (pos[2] <= ground)
        {
            pos[2] = ground;
            if (vel[2] < 0.0f) vel[2] = 0.0f;
            *grounded = true;
            return;
        }
        *grounded = on_floor;
        return;
    }
    if (!on_floor)
    {
        /* No heightfield and no static floor under the capsule.  Holding the
         * previous height is a safe stop; letting gravity run drops the player
         * into the void below an unloaded or missing cell. */
        pos[2] = before_z;
        if (vel[2] < 0.0f) vel[2] = 0.0f;
        *grounded = true;
        return;
    }
    *grounded = on_floor;
}

/* ---- physics static-world query ------------------------------------------ */

/* Scratch triangle window.  ``collision_physics_query`` hands these pointers
 * to the solver, which consumes them before the next query, so one buffer is
 * enough and no allocation happens during a step. */
static float s_query_vertices[COLLISION_QUERY_TRIANGLES * 9];
static u16 s_query_indices[COLLISION_QUERY_TRIANGLES * 3];

static bool sphere_overlaps_aabb(const float lo[3], const float hi[3],
                                 float x, float y, float z, float radius)
{
    float dx = 0.0f, dy = 0.0f, dz = 0.0f;
    if (x < lo[0]) dx = lo[0] - x;
    else if (x > hi[0]) dx = x - hi[0];
    if (y < lo[1]) dy = lo[1] - y;
    else if (y > hi[1]) dy = y - hi[1];
    if (z < lo[2]) dz = lo[2] - z;
    else if (z > hi[2]) dz = z - hi[2];
    return dx * dx + dy * dy + dz * dz <= radius * radius;
}

static bool sphere_overlaps_bounds(const float bounds[6], float x, float y,
                                   float z, float radius)
{
    return sphere_overlaps_aabb(&bounds[0], &bounds[3], x, y, z, radius);
}

/* Copies the triangles of ``shape`` that overlap the sphere into the scratch
 * window and returns how many were kept.  ``bounds`` receives their AABB. */
static int collect_triangles(const G5mShape* shape, float x, float y, float z,
                             float radius, float bounds[6])
{
    if (!shape->vertices || !shape->indices) return 0;
    int tris = 0;
    float lo[3] = { 1e30f, 1e30f, 1e30f };
    float hi[3] = { -1e30f, -1e30f, -1e30f };
    for (u32 i = 0; i + 2 < shape->index_count; i += 3)
    {
        if (tris >= COLLISION_QUERY_TRIANGLES) break;
        u32 ia = shape->indices[i];
        u32 ib = shape->indices[i + 1];
        u32 ic = shape->indices[i + 2];
        if (ia >= shape->vertex_count || ib >= shape->vertex_count ||
            ic >= shape->vertex_count)
            continue;
        const float* a = &shape->vertices[ia * 3];
        const float* b = &shape->vertices[ib * 3];
        const float* c = &shape->vertices[ic * 3];
        float tlo[3], thi[3];
        for (int k = 0; k < 3; ++k)
        {
            tlo[k] = fminf(a[k], fminf(b[k], c[k]));
            thi[k] = fmaxf(a[k], fmaxf(b[k], c[k]));
        }
        if (!sphere_overlaps_aabb(tlo, thi, x, y, z, radius)) continue;
        float* dst = &s_query_vertices[tris * 9];
        for (int k = 0; k < 3; ++k)
        {
            dst[k] = a[k];
            dst[3 + k] = b[k];
            dst[6 + k] = c[k];
        }
        u16 base = (u16)(tris * 3);
        s_query_indices[tris * 3] = base;
        s_query_indices[tris * 3 + 1] = (u16)(base + 1);
        s_query_indices[tris * 3 + 2] = (u16)(base + 2);
        for (int k = 0; k < 3; ++k)
        {
            if (tlo[k] < lo[k]) lo[k] = tlo[k];
            if (thi[k] > hi[k]) hi[k] = thi[k];
        }
        ++tris;
    }
    if (tris > 0)
    {
        bounds[0] = lo[0]; bounds[1] = lo[1]; bounds[2] = lo[2];
        bounds[3] = hi[0]; bounds[4] = hi[1]; bounds[5] = hi[2];
    }
    return tris;
}

static void copy_box_shape(PhysicsStaticShape* dst, const G5mShape* shape)
{
    dst->type = G5M_SHAPE_BOX;
    memcpy(dst->transform, shape->transform, sizeof(dst->transform));
    memcpy(dst->dims, shape->dims, sizeof(dst->dims));
    memcpy(dst->bounds, shape->bounds, sizeof(dst->bounds));
    dst->vertices = NULL;
    dst->vertex_count = 0;
    dst->indices = NULL;
    dst->index_count = 0;
}

static int query_static_shapes(void* user, float x, float y, float z,
                               float radius, PhysicsStaticShape* out, int max)
{
    (void)user;
    if (!out || max <= 0) return 0;
    int gx = (int)floorf(x / 4096.0f);
    int gy = (int)floorf(y / 4096.0f);
    int count = 0;
    int tri_count = 0;
    float mesh_bounds[6] = { 0.0f, 0.0f, 0.0f, 0.0f, 0.0f, 0.0f };
    bool have_mesh = false;
    const G5mCell* seen[9];
    int seen_count = 0;

    for (int dx = -1; dx <= 1; ++dx)
        for (int dy = -1; dy <= 1; ++dy)
        {
            const G5mCell* cell = find_cell(gx + dx, gy + dy);
            if (!cell || seen_cell(seen, seen_count, cell)) continue;
            seen[seen_count++] = cell;
            for (int i = 0; i < cell->shape_count; ++i)
            {
                const G5mShape* shape = &cell->shapes[i];
                if (!sphere_overlaps_bounds(shape->bounds, x, y, z, radius))
                    continue;
                if (shape->type == G5M_SHAPE_BOX)
                {
                    if (count >= max) continue;
                    copy_box_shape(&out[count++], shape);
                }
                else if (shape->type == G5M_SHAPE_TRIANGLE_MESH && !have_mesh)
                {
                    /* One mesh per query: the solver merges its contacts, and
                     * a second window would need a second scratch buffer. */
                    have_mesh = true;
                    tri_count = collect_triangles(shape, x, y, z, radius,
                                                  mesh_bounds);
                }
            }
        }

    if (have_mesh && tri_count > 0 && count < max)
    {
        PhysicsStaticShape* dst = &out[count++];
        dst->type = G5M_SHAPE_TRIANGLE_MESH;
        for (int i = 0; i < 16; ++i)
            dst->transform[i] = (i % 5 == 0) ? 1.0f : 0.0f;
        dst->dims[0] = dst->dims[1] = dst->dims[2] = 0.0f;
        memcpy(dst->bounds, mesh_bounds, sizeof(dst->bounds));
        dst->vertices = s_query_vertices;
        dst->vertex_count = (u32)(tri_count * 3);
        dst->indices = s_query_indices;
        dst->index_count = (u32)(tri_count * 3);
    }
    return count;
}

static bool query_terrain_height(void* user, float x, float y, float* out_z)
{
    (void)user;
    return collision_terrain_height(x, y, out_z);
}

PhysicsWorldQuery collision_physics_query(void)
{
    PhysicsWorldQuery query;
    query.user = NULL;
    query.terrain_height = query_terrain_height;
    query.static_shapes = query_static_shapes;
    return query;
}
