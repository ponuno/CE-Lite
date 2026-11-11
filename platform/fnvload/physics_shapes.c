/* Shape validation, quaternion helpers and the narrowphase primitives.
 *
 * Everything here is pure math: no allocation, no globals, no platform
 * dependency.  The solver and the world module build on these functions.
 */

#include <math.h>
#include <string.h>

#include "physics_shapes.h"

#define PHYSICS_EPS 1e-5f
#define PHYSICS_MIN_EXTENT 1e-3f

/* ---- small vector helpers ----------------------------------------------- */

static float dot3(const float a[3], const float b[3])
{
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
}

static void cross3(const float a[3], const float b[3], float out[3])
{
    out[0] = a[1] * b[2] - a[2] * b[1];
    out[1] = a[2] * b[0] - a[0] * b[2];
    out[2] = a[0] * b[1] - a[1] * b[0];
}

static float length3(const float v[3])
{
    return sqrtf(dot3(v, v));
}

static bool normalize3(float v[3])
{
    float len = length3(v);
    if (len < PHYSICS_EPS) return false;
    v[0] /= len;
    v[1] /= len;
    v[2] /= len;
    return true;
}

static void sub3(const float a[3], const float b[3], float out[3])
{
    out[0] = a[0] - b[0];
    out[1] = a[1] - b[1];
    out[2] = a[2] - b[2];
}

static void add3(const float a[3], const float b[3], float out[3])
{
    out[0] = a[0] + b[0];
    out[1] = a[1] + b[1];
    out[2] = a[2] + b[2];
}

static void scale3(const float a[3], float s, float out[3])
{
    out[0] = a[0] * s;
    out[1] = a[1] * s;
    out[2] = a[2] * s;
}

static void copy3(const float a[3], float out[3])
{
    out[0] = a[0];
    out[1] = a[1];
    out[2] = a[2];
}

/* ---- quaternions -------------------------------------------------------- */

void physics_quat_identity(float q[4])
{
    q[0] = 0.0f;
    q[1] = 0.0f;
    q[2] = 0.0f;
    q[3] = 1.0f;
}

void physics_quat_from_yaw(float yaw, float q[4])
{
    float half = yaw * 0.5f;
    q[0] = 0.0f;
    q[1] = 0.0f;
    q[2] = sinf(half);
    q[3] = cosf(half);
}

void physics_quat_normalize(float q[4])
{
    float len = sqrtf(q[0] * q[0] + q[1] * q[1] + q[2] * q[2] + q[3] * q[3]);
    if (len < PHYSICS_EPS)
    {
        physics_quat_identity(q);
        return;
    }
    q[0] /= len;
    q[1] /= len;
    q[2] /= len;
    q[3] /= len;
}

void physics_quat_rotate(const float q[4], const float v[3], float out[3])
{
    /* v' = v + 2 * cross(q.xyz, cross(q.xyz, v) + q.w * v) */
    float u[3] = { q[0], q[1], q[2] };
    float t[3];
    cross3(u, v, t);
    t[0] += q[3] * v[0];
    t[1] += q[3] * v[1];
    t[2] += q[3] * v[2];
    float c[3];
    cross3(u, t, c);
    out[0] = v[0] + 2.0f * c[0];
    out[1] = v[1] + 2.0f * c[1];
    out[2] = v[2] + 2.0f * c[2];
}

void physics_quat_rotate_inv(const float q[4], const float v[3], float out[3])
{
    float inv[4] = { -q[0], -q[1], -q[2], q[3] };
    physics_quat_rotate(inv, v, out);
}

void physics_quat_integrate(float q[4], const float angular_velocity[3],
                            float dt)
{
    /* dq = 0.5 * (w, 0) * q */
    float wx = angular_velocity[0] * 0.5f * dt;
    float wy = angular_velocity[1] * 0.5f * dt;
    float wz = angular_velocity[2] * 0.5f * dt;
    float dx = wx * q[3] + wy * q[2] - wz * q[1];
    float dy = wy * q[3] + wz * q[0] - wx * q[2];
    float dz = wz * q[3] + wx * q[1] - wy * q[0];
    float dw = -(wx * q[0] + wy * q[1] + wz * q[2]);
    q[0] += dx;
    q[1] += dy;
    q[2] += dz;
    q[3] += dw;
    physics_quat_normalize(q);
}

void physics_quat_to_matrix(const float q[4], float out[9])
{
    float x = q[0], y = q[1], z = q[2], w = q[3];
    float xx = x * x, yy = y * y, zz = z * z;
    float xy = x * y, xz = x * z, yz = y * z;
    float wx = w * x, wy = w * y, wz = w * z;
    out[0] = 1.0f - 2.0f * (yy + zz);
    out[1] = 2.0f * (xy - wz);
    out[2] = 2.0f * (xz + wy);
    out[3] = 2.0f * (xy + wz);
    out[4] = 1.0f - 2.0f * (xx + zz);
    out[5] = 2.0f * (yz - wx);
    out[6] = 2.0f * (xz - wy);
    out[7] = 2.0f * (yz + wx);
    out[8] = 1.0f - 2.0f * (xx + yy);
}

static void quat_axes(const float q[4], float ax[3], float ay[3], float az[3])
{
    float m[9];
    physics_quat_to_matrix(q, m);
    ax[0] = m[0]; ax[1] = m[3]; ax[2] = m[6];
    ay[0] = m[1]; ay[1] = m[4]; ay[2] = m[7];
    az[0] = m[2]; az[1] = m[5]; az[2] = m[8];
}

/* ---- shape contract ----------------------------------------------------- */

bool physics_shape_validate(const PhysicsShape* shape, const char** reason)
{
    const char* why = NULL;
    if (!shape)
        why = "null shape";
    else
    {
        switch (shape->type)
        {
            case PHYSICS_SHAPE_BOX:
                if (shape->half_extents[0] < PHYSICS_MIN_EXTENT ||
                    shape->half_extents[1] < PHYSICS_MIN_EXTENT ||
                    shape->half_extents[2] < PHYSICS_MIN_EXTENT)
                    why = "box has a zero or negative half extent";
                break;
            case PHYSICS_SHAPE_SPHERE:
                if (shape->radius < PHYSICS_MIN_EXTENT)
                    why = "sphere radius is zero";
                break;
            case PHYSICS_SHAPE_CAPSULE:
                if (shape->radius < PHYSICS_MIN_EXTENT)
                    why = "capsule radius is zero";
                else if (shape->half_height < 0.0f)
                    why = "capsule half height is negative";
                break;
            case PHYSICS_SHAPE_CONVEX:
                if (shape->vertex_count < 4 ||
                    shape->vertex_count > PHYSICS_MAX_CONVEX_VERTICES)
                    why = "convex hull vertex count out of range";
                else if (shape->half_extents[0] < PHYSICS_MIN_EXTENT ||
                         shape->half_extents[1] < PHYSICS_MIN_EXTENT ||
                         shape->half_extents[2] < PHYSICS_MIN_EXTENT)
                    why = "convex hull has zero volume";
                break;
            default:
                why = "unknown shape type";
                break;
        }
    }
    if (reason) *reason = why;
    return why == NULL;
}

float physics_shape_volume(const PhysicsShape* shape)
{
    if (!shape) return 0.0f;
    switch (shape->type)
    {
        case PHYSICS_SHAPE_BOX:
        case PHYSICS_SHAPE_CONVEX:
            return 8.0f * shape->half_extents[0] * shape->half_extents[1] *
                   shape->half_extents[2];
        case PHYSICS_SHAPE_SPHERE:
            return 4.1887902f * shape->radius * shape->radius * shape->radius;
        case PHYSICS_SHAPE_CAPSULE:
            return 3.14159265f * shape->radius * shape->radius *
                   (2.0f * shape->half_height) +
                   4.1887902f * shape->radius * shape->radius * shape->radius;
        default:
            return 0.0f;
    }
}

float physics_shape_bound_radius(const PhysicsShape* shape)
{
    if (!shape) return 0.0f;
    switch (shape->type)
    {
        case PHYSICS_SHAPE_BOX:
        case PHYSICS_SHAPE_CONVEX:
            return length3(shape->half_extents);
        case PHYSICS_SHAPE_SPHERE:
            return shape->radius;
        case PHYSICS_SHAPE_CAPSULE:
            return shape->half_height + shape->radius;
        default:
            return 0.0f;
    }
}

float physics_shape_mass(const PhysicsShape* shape, float density)
{
    float volume = physics_shape_volume(shape);
    float mass = volume * density;
    if (mass < 0.5f) mass = 0.5f;
    if (mass > 400.0f) mass = 400.0f;
    return mass;
}

void physics_shape_aabb(const PhysicsShape* shape, const float position[3],
                        const float rotation[4], float out_min[3],
                        float out_max[3])
{
    if (!shape)
    {
        copy3(position, out_min);
        copy3(position, out_max);
        return;
    }
    switch (shape->type)
    {
        case PHYSICS_SHAPE_BOX:
        case PHYSICS_SHAPE_CONVEX:
        {
            float ax[3], ay[3], az[3];
            quat_axes(rotation, ax, ay, az);
            for (int i = 0; i < 3; ++i)
            {
                float extent = fabsf(ax[i]) * shape->half_extents[0] +
                               fabsf(ay[i]) * shape->half_extents[1] +
                               fabsf(az[i]) * shape->half_extents[2];
                out_min[i] = position[i] - extent;
                out_max[i] = position[i] + extent;
            }
            break;
        }
        case PHYSICS_SHAPE_SPHERE:
            for (int i = 0; i < 3; ++i)
            {
                out_min[i] = position[i] - shape->radius;
                out_max[i] = position[i] + shape->radius;
            }
            break;
        case PHYSICS_SHAPE_CAPSULE:
        {
            float axis[3] = { 0.0f, 0.0f, shape->half_height };
            float world_axis[3];
            physics_quat_rotate(rotation, axis, world_axis);
            for (int i = 0; i < 3; ++i)
            {
                float c = position[i];
                float e = fabsf(world_axis[i]) + shape->radius;
                out_min[i] = c - e;
                out_max[i] = c + e;
            }
            break;
        }
        default:
            copy3(position, out_min);
            copy3(position, out_max);
            break;
    }
}

/* ---- narrowphase -------------------------------------------------------- */

void physics_closest_point_triangle(const float p[3], const float a[3],
                                    const float b[3], const float c[3],
                                    float out[3])
{
    float ab[3], ac[3], ap[3];
    sub3(b, a, ab);
    sub3(c, a, ac);
    sub3(p, a, ap);
    float d1 = dot3(ab, ap);
    float d2 = dot3(ac, ap);
    if (d1 <= 0.0f && d2 <= 0.0f)
    {
        copy3(a, out);
        return;
    }
    float bp[3];
    sub3(p, b, bp);
    float d3 = dot3(ab, bp);
    float d4 = dot3(ac, bp);
    if (d3 >= 0.0f && d4 <= d3)
    {
        copy3(b, out);
        return;
    }
    float vc = d1 * d4 - d3 * d2;
    if (vc <= 0.0f && d1 >= 0.0f && d3 <= 0.0f)
    {
        float v = d1 / (d1 - d3);
        out[0] = a[0] + ab[0] * v;
        out[1] = a[1] + ab[1] * v;
        out[2] = a[2] + ab[2] * v;
        return;
    }
    float cp[3];
    sub3(p, c, cp);
    float d5 = dot3(ab, cp);
    float d6 = dot3(ac, cp);
    if (d6 >= 0.0f && d5 <= d6)
    {
        copy3(c, out);
        return;
    }
    float vb = d5 * d2 - d1 * d6;
    if (vb <= 0.0f && d2 >= 0.0f && d6 <= 0.0f)
    {
        float w = d2 / (d2 - d6);
        out[0] = a[0] + ac[0] * w;
        out[1] = a[1] + ac[1] * w;
        out[2] = a[2] + ac[2] * w;
        return;
    }
    float va = d3 * d6 - d5 * d4;
    if (va <= 0.0f && (d4 - d3) >= 0.0f && (d5 - d6) >= 0.0f)
    {
        float w = (d4 - d3) / ((d4 - d3) + (d5 - d6));
        out[0] = b[0] + (c[0] - b[0]) * w;
        out[1] = b[1] + (c[1] - b[1]) * w;
        out[2] = b[2] + (c[2] - b[2]) * w;
        return;
    }
    float denom = 1.0f / (va + vb + vc);
    float v = vb * denom;
    float w = vc * denom;
    out[0] = a[0] + ab[0] * v + ac[0] * w;
    out[1] = a[1] + ab[1] * v + ac[1] * w;
    out[2] = a[2] + ab[2] * v + ac[2] * w;
}

int physics_contact_sphere_sphere(const float ca[3], float ra,
                                  const float cb[3], float rb,
                                  PhysicsContact* out, int max)
{
    if (!out || max <= 0) return 0;
    float d[3];
    sub3(cb, ca, d);
    float dist = length3(d);
    float sum = ra + rb;
    if (dist >= sum) return 0;
    float normal[3];
    if (dist > PHYSICS_EPS)
        scale3(d, 1.0f / dist, normal);
    else
    {
        normal[0] = 0.0f;
        normal[1] = 0.0f;
        normal[2] = 1.0f;
    }
    float depth = sum - dist;
    out[0].depth = depth;
    copy3(normal, out[0].normal);
    out[0].point[0] = ca[0] + normal[0] * (ra - depth * 0.5f);
    out[0].point[1] = ca[1] + normal[1] * (ra - depth * 0.5f);
    out[0].point[2] = ca[2] + normal[2] * (ra - depth * 0.5f);
    return 1;
}

int physics_contact_sphere_box(const float centre[3], float radius,
                               const float box_centre[3],
                               const float box_half[3],
                               const float box_rotation[4],
                               PhysicsContact* out, int max)
{
    if (!out || max <= 0) return 0;
    float q[4];
    if (box_rotation)
    {
        q[0] = box_rotation[0];
        q[1] = box_rotation[1];
        q[2] = box_rotation[2];
        q[3] = box_rotation[3];
    }
    else
        physics_quat_identity(q);

    float delta[3];
    sub3(centre, box_centre, delta);
    float local[3];
    physics_quat_rotate_inv(q, delta, local);

    float closest[3];
    for (int i = 0; i < 3; ++i)
    {
        float h = box_half[i];
        closest[i] = local[i] < -h ? -h : (local[i] > h ? h : local[i]);
    }
    float diff[3];
    sub3(local, closest, diff);
    float dist2 = dot3(diff, diff);
    float normal_local[3];
    float depth;
    if (dist2 > PHYSICS_EPS * PHYSICS_EPS)
    {
        if (dist2 >= radius * radius) return 0;
        float dist = sqrtf(dist2);
        /* ``diff`` points from the box surface to the sphere centre; the
         * contact normal must point from A (sphere) to B (box). */
        scale3(diff, -1.0f / dist, normal_local);
        depth = radius - dist;
    }
    else
    {
        /* Centre inside the box: push out along the nearest face. */
        int axis = 0;
        float best = box_half[0] - fabsf(local[0]);
        for (int i = 1; i < 3; ++i)
        {
            float gap = box_half[i] - fabsf(local[i]);
            if (gap < best)
            {
                best = gap;
                axis = i;
            }
        }
        normal_local[0] = normal_local[1] = normal_local[2] = 0.0f;
        normal_local[axis] = local[axis] < 0.0f ? 1.0f : -1.0f;
        depth = radius + best;
    }

    float normal_world[3];
    physics_quat_rotate(q, normal_local, normal_world);
    out[0].depth = depth;
    copy3(normal_world, out[0].normal);
    /* Contact point on the box surface, in world space. */
    float point_local[3];
    copy3(closest, point_local);
    float point_world[3];
    physics_quat_rotate(q, point_local, point_world);
    add3(point_world, box_centre, out[0].point);
    return 1;
}

/* Projects a box onto an axis and returns the signed interval centre and
 * half width. */
static void project_box(const float centre[3], const float half[3],
                        const float ax[3], const float ay[3], const float az[3],
                        const float axis[3], float* out_centre, float* out_half)
{
    *out_centre = dot3(centre, axis);
    *out_half = fabsf(dot3(ax, axis)) * half[0] +
                fabsf(dot3(ay, axis)) * half[1] +
                fabsf(dot3(az, axis)) * half[2];
}

int physics_contact_box_box(const float ca[3], const float ha[3],
                            const float ra[4],
                            const float cb[3], const float hb[3],
                            const float rb[4],
                            PhysicsContact* out, int max)
{
    if (!out || max <= 0) return 0;
    float ax[3], ay[3], az[3], bx[3], by[3], bz[3];
    quat_axes(ra, ax, ay, az);
    quat_axes(rb, bx, by, bz);

    const float* axes_a[3] = { ax, ay, az };
    const float* axes_b[3] = { bx, by, bz };

    float best_depth = 1e30f;
    float best_axis[3] = { 0.0f, 0.0f, 1.0f };

    /* Face axes of A. */
    for (int i = 0; i < 3; ++i)
    {
        float axis[3];
        copy3(axes_a[i], axis);
        float pa, ha_p, pb, hb_p;
        project_box(ca, ha, ax, ay, az, axis, &pa, &ha_p);
        project_box(cb, hb, bx, by, bz, axis, &pb, &hb_p);
        float overlap = ha_p + hb_p - fabsf(pb - pa);
        if (overlap <= 0.0f) return 0;
        if (overlap < best_depth)
        {
            best_depth = overlap;
            copy3(axis, best_axis);
        }
    }
    /* Face axes of B. */
    for (int i = 0; i < 3; ++i)
    {
        float axis[3];
        copy3(axes_b[i], axis);
        float pa, ha_p, pb, hb_p;
        project_box(ca, ha, ax, ay, az, axis, &pa, &ha_p);
        project_box(cb, hb, bx, by, bz, axis, &pb, &hb_p);
        float overlap = ha_p + hb_p - fabsf(pb - pa);
        if (overlap <= 0.0f) return 0;
        if (overlap < best_depth)
        {
            best_depth = overlap;
            copy3(axis, best_axis);
        }
    }
    /* Edge-edge axes. */
    for (int i = 0; i < 3; ++i)
        for (int j = 0; j < 3; ++j)
        {
            float axis[3];
            cross3(axes_a[i], axes_b[j], axis);
            if (!normalize3(axis)) continue;
            float pa, ha_p, pb, hb_p;
            project_box(ca, ha, ax, ay, az, axis, &pa, &ha_p);
            project_box(cb, hb, bx, by, bz, axis, &pb, &hb_p);
            float overlap = ha_p + hb_p - fabsf(pb - pa);
            if (overlap <= 0.0f) return 0;
            if (overlap < best_depth)
            {
                best_depth = overlap;
                copy3(axis, best_axis);
            }
        }

    float d[3];
    sub3(cb, ca, d);
    if (dot3(d, best_axis) < 0.0f)
        scale3(best_axis, -1.0f, best_axis);

    /* Contact point: the point on B closest to A's centre.  Using the support
     * points instead would put the contact on a corner and inject torque into
     * a body that is resting flat, which stops the velocity solve from
     * converging. */
    float local[3];
    sub3(ca, cb, local);
    physics_quat_rotate_inv(rb, local, local);
    for (int i = 0; i < 3; ++i)
    {
        float h = hb[i];
        if (local[i] < -h) local[i] = -h;
        if (local[i] > h) local[i] = h;
    }
    float world[3];
    physics_quat_rotate(rb, local, world);
    out[0].depth = best_depth;
    copy3(best_axis, out[0].normal);
    out[0].point[0] = cb[0] + world[0];
    out[0].point[1] = cb[1] + world[1];
    out[0].point[2] = cb[2] + world[2];
    return 1;
}

int physics_contact_capsule_sphere(const float a[3], const float b[3],
                                   float radius, const float centre[3],
                                   float sphere_radius,
                                   PhysicsContact* out, int max)
{
    float ab[3], ac[3];
    sub3(b, a, ab);
    sub3(centre, a, ac);
    float ab_len2 = dot3(ab, ab);
    float t = 0.0f;
    if (ab_len2 > PHYSICS_EPS)
    {
        t = dot3(ac, ab) / ab_len2;
        if (t < 0.0f) t = 0.0f;
        if (t > 1.0f) t = 1.0f;
    }
    float closest[3];
    closest[0] = a[0] + ab[0] * t;
    closest[1] = a[1] + ab[1] * t;
    closest[2] = a[2] + ab[2] * t;
    return physics_contact_sphere_sphere(closest, radius, centre, sphere_radius,
                                         out, max);
}

int physics_contact_capsule_box(const float a[3], const float b[3],
                                float radius, const float box_centre[3],
                                const float box_half[3],
                                const float box_rotation[4],
                                PhysicsContact* out, int max)
{
    if (!out || max <= 0) return 0;
    int count = physics_contact_sphere_box(a, radius, box_centre, box_half,
                                           box_rotation, out, max);
    if (count < max)
        count += physics_contact_sphere_box(b, radius, box_centre, box_half,
                                            box_rotation, out + count,
                                            max - count);
    return count;
}

int physics_contact_sphere_mesh(const float centre[3], float radius,
                                const float* vertices, u32 vertex_count,
                                const u16* indices, u32 index_count,
                                PhysicsContact* out, int max)
{
    if (!out || max <= 0 || !vertices || !indices) return 0;
    int count = 0;
    for (u32 t = 0; t + 2 < index_count && count < max; t += 3)
    {
        u32 i0 = indices[t];
        u32 i1 = indices[t + 1];
        u32 i2 = indices[t + 2];
        if (i0 >= vertex_count || i1 >= vertex_count || i2 >= vertex_count)
            continue;
        const float* a = &vertices[i0 * 3];
        const float* b = &vertices[i1 * 3];
        const float* c = &vertices[i2 * 3];
        float closest[3];
        physics_closest_point_triangle(centre, a, b, c, closest);
        float delta[3];
        sub3(centre, closest, delta);
        float dist2 = dot3(delta, delta);
        if (dist2 >= radius * radius) continue;
        float dist = sqrtf(dist2);
        float normal[3];
        if (dist > PHYSICS_EPS)
            scale3(delta, 1.0f / dist, normal);
        else
        {
            float e1[3], e2[3];
            sub3(b, a, e1);
            sub3(c, a, e2);
            cross3(e1, e2, normal);
            if (!normalize3(normal))
            {
                normal[0] = 0.0f;
                normal[1] = 0.0f;
                normal[2] = 1.0f;
            }
        }
        out[count].depth = radius - dist;
        copy3(normal, out[count].normal);
        copy3(closest, out[count].point);
        ++count;
    }
    return count;
}

int physics_contact_point_mesh(const float point[3], float skin,
                               const float* vertices, u32 vertex_count,
                               const u16* indices, u32 index_count,
                               PhysicsContact* out, int max)
{
    return physics_contact_sphere_mesh(point, skin, vertices, vertex_count,
                                       indices, index_count, out, max);
}
