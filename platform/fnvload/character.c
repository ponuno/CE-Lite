/* Skinned character meshes for placed actors. */

#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "character.h"

/* C3M on-disk records.  Keep in sync with tools/assets/c3m.py. */
#define C3M_HEADER_SIZE 44
#define C3M_BONE_SIZE 76
#define C3M_MESH_SIZE 32
#define C3M_VERTEX_SIZE 28
#define C3M_TEXTURE_SIZE 64

/* The bind pose of a Fallout character is a T-pose: the arms stick straight
 * out.  The drop that turns it into a relaxed A-pose is measured from the bind
 * pose at load time (see measure_arm_drop), because the exact T-pose angle
 * differs between outfits.  These are the target angles in the XZ plane, in
 * radians: the arms hang down and slightly out. */
#define CHARACTER_ARM_TARGET_L (-1.7802f)   /* -102 degrees */
#define CHARACTER_ARM_TARGET_R (-1.3614f)   /*  -78 degrees */
#define CHARACTER_ARM_DROP_LIMIT 1.6f

/* Walk cycle amplitudes, in radians. */
#define CHARACTER_THIGH_SWING 0.40f
#define CHARACTER_CALF_BEND 0.70f
#define CHARACTER_ARM_SWING 0.45f
#define CHARACTER_FOREARM_BEND 0.35f
#define CHARACTER_SPINE_LEAN 0.06f
#define CHARACTER_BOB 1.6f              /* world units of vertical bob */
/* Idle breathing. */
#define CHARACTER_BREATH 0.022f

static u32 read_u32(const u8* p)
{
    return (u32)p[0] | ((u32)p[1] << 8) | ((u32)p[2] << 16) |
           ((u32)p[3] << 24);
}

static u16 read_u16(const u8* p)
{
    return (u16)((u16)p[0] | ((u16)p[1] << 8));
}

static s16 read_s16(const u8* p)
{
    return (s16)read_u16(p);
}

static float read_f32(const u8* p)
{
    u32 bits = read_u32(p);
    float value;
    memcpy(&value, &bits, sizeof value);
    return value;
}

/* ---- roles ---------------------------------------------------------------- */

static bool has(const char* haystack, const char* needle)
{
    return strstr(haystack, needle) != NULL;
}

u16 character_role_for(const char* name)
{
    char lower[CHARACTER_NAME_MAX];
    bool left, right;
    int i;

    if (!name || !name[0])
        return CHARACTER_ROLE_NONE;
    for (i = 0; i < CHARACTER_NAME_MAX - 1 && name[i]; ++i)
    {
        char c = name[i];
        lower[i] = (c >= 'A' && c <= 'Z') ? (char)(c - 'A' + 'a') : c;
    }
    lower[i] = 0;

    /* Left and right are spelled " l " in the Bip01 names, but a creature may
     * use "l_" or "_l".  Check the whole token, not a prefix. */
    left = has(lower, " l ") || has(lower, "l_") || has(lower, "_l");
    right = has(lower, " r ") || has(lower, "r_") || has(lower, "_r");

    if (has(lower, "pelvis"))
        return CHARACTER_ROLE_PELVIS;
    if (has(lower, "spine2") || has(lower, "spine1") || has(lower, "chest"))
        return CHARACTER_ROLE_CHEST;
    if (has(lower, "spine"))
        return CHARACTER_ROLE_SPINE;
    if (has(lower, "neck"))
        return CHARACTER_ROLE_NECK;
    if (has(lower, "head"))
        return CHARACTER_ROLE_HEAD;
    if (has(lower, "clavicle"))
        return left ? CHARACTER_ROLE_CLAVICLE_L
                    : (right ? CHARACTER_ROLE_CLAVICLE_R
                             : CHARACTER_ROLE_NONE);
    if (has(lower, "upperarm"))
        return left ? CHARACTER_ROLE_UPPERARM_L
                    : (right ? CHARACTER_ROLE_UPPERARM_R
                             : CHARACTER_ROLE_NONE);
    if (has(lower, "forearm"))
        return left ? CHARACTER_ROLE_FOREARM_L
                    : (right ? CHARACTER_ROLE_FOREARM_R
                             : CHARACTER_ROLE_NONE);
    if (has(lower, "thigh"))
        return left ? CHARACTER_ROLE_THIGH_L
                    : (right ? CHARACTER_ROLE_THIGH_R
                             : CHARACTER_ROLE_NONE);
    if (has(lower, "calf") || has(lower, "shin"))
        return left ? CHARACTER_ROLE_CALF_L
                    : (right ? CHARACTER_ROLE_CALF_R
                             : CHARACTER_ROLE_NONE);
    if (has(lower, "foot"))
        return left ? CHARACTER_ROLE_FOOT_L
                    : (right ? CHARACTER_ROLE_FOOT_R
                             : CHARACTER_ROLE_NONE);
    if (has(lower, "tail"))
        return CHARACTER_ROLE_TAIL;
    return CHARACTER_ROLE_NONE;
}

/* ---- matrices ------------------------------------------------------------- */

/* 3x4 row-major helpers.  A matrix is 12 floats: three rows of
 * (m00 m01 m02 m03).  The fourth row is always 0 0 0 1. */

static void mat_identity(float* m)
{
    memset(m, 0, 12 * sizeof(float));
    m[0] = m[5] = m[10] = 1.0f;
}

static void mat_mul(const float* a, const float* b, float* out)
{
    float tmp[12];
    int i, j;
    for (i = 0; i < 3; ++i)
    {
        for (j = 0; j < 4; ++j)
        {
            tmp[i * 4 + j] = a[i * 4 + 0] * b[0 * 4 + j] +
                             a[i * 4 + 1] * b[1 * 4 + j] +
                             a[i * 4 + 2] * b[2 * 4 + j] +
                             (j == 3 ? a[i * 4 + 3] : 0.0f);
        }
    }
    memcpy(out, tmp, sizeof tmp);
}

/* Rotate ``m`` about ``axis`` through the point ``pivot``, in place. */
static void mat_rotate_about(float* m, const float* axis, float angle,
                             const float* pivot)
{
    float c = cosf(angle), s = sinf(angle);
    float t = 1.0f - c;
    float x = axis[0], y = axis[1], z = axis[2];
    float r[12];
    float tmp[12];
    r[0] = t * x * x + c;      r[1] = t * x * y - s * z;  r[2] = t * x * z + s * y;
    r[4] = t * x * y + s * z;  r[5] = t * y * y + c;      r[6] = t * y * z - s * x;
    r[8] = t * x * z - s * y;  r[9] = t * y * z + s * x;  r[10] = t * z * z + c;
    r[3] = pivot[0] - (r[0] * pivot[0] + r[1] * pivot[1] + r[2] * pivot[2]);
    r[7] = pivot[1] - (r[4] * pivot[0] + r[5] * pivot[1] + r[6] * pivot[2]);
    r[11] = pivot[2] - (r[8] * pivot[0] + r[9] * pivot[1] + r[10] * pivot[2]);
    mat_mul(r, m, tmp);
    memcpy(m, tmp, sizeof tmp);
}

/* Resolve the bind-pose world matrix of every bone.  Bones are written in
 * hierarchy order, but a cycle or an out-of-order parent must not hang the
 * loader, so the pass repeats until nothing new resolves. */
static void resolve_bind(Character* ch)
{
    bool done[CHARACTER_MAX_BONES];
    int i, pass, next = 0;

    memset(done, 0, sizeof done);
    for (pass = 0; pass < ch->bone_count; ++pass)
    {
        bool progress = false;
        for (i = 0; i < ch->bone_count; ++i)
        {
            int parent = ch->bones[i].parent;
            if (done[i])
                continue;
            if (parent >= 0 && parent < ch->bone_count && !done[parent])
                continue;
            if (parent >= 0 && parent < ch->bone_count)
                mat_mul(ch->bind[parent], ch->bones[i].local, ch->bind[i]);
            else
                memcpy(ch->bind[i], ch->bones[i].local, 12 * sizeof(float));
            done[i] = true;
            ch->order[next++] = (u16)i;
            progress = true;
        }
        if (!progress)
            break;
    }
    for (i = 0; i < ch->bone_count; ++i)
    {
        if (done[i])
            continue;
        memcpy(ch->bind[i], ch->bones[i].local, 12 * sizeof(float));
        ch->order[next++] = (u16)i;
    }
}

/* Measure how far each upper arm has to rotate to hang down.  The bind pose is
 * a T-pose, but the exact angle varies per outfit, so the drop is derived from
 * the shoulder-to-elbow vector instead of being a constant. */
static void measure_arm_drop(Character* ch)
{
    int i, j;

    ch->arm_drop[0] = 0.0f;
    ch->arm_drop[1] = 0.0f;
    for (i = 0; i < ch->bone_count; ++i)
    {
        u16 role = ch->bones[i].role;
        u16 want;
        int side, child = -1;
        float dx, dz, angle, target, drop;

        if (role == CHARACTER_ROLE_UPPERARM_L)
        {
            side = 0;
            want = CHARACTER_ROLE_FOREARM_L;
        }
        else if (role == CHARACTER_ROLE_UPPERARM_R)
        {
            side = 1;
            want = CHARACTER_ROLE_FOREARM_R;
        }
        else
            continue;

        for (j = 0; j < ch->bone_count; ++j)
        {
            if (ch->bones[j].parent == i && ch->bones[j].role == want)
            {
                child = j;
                break;
            }
        }
        if (child < 0)
            continue;
        dx = ch->bind[child][3] - ch->bind[i][3];
        dz = ch->bind[child][11] - ch->bind[i][11];
        if (fabsf(dx) < 1e-3f && fabsf(dz) < 1e-3f)
            continue;
        angle = atan2f(dz, dx);
        target = side == 0 ? CHARACTER_ARM_TARGET_L : CHARACTER_ARM_TARGET_R;
        drop = angle - target;
        if (drop > CHARACTER_ARM_DROP_LIMIT)
            drop = CHARACTER_ARM_DROP_LIMIT;
        if (drop < -CHARACTER_ARM_DROP_LIMIT)
            drop = -CHARACTER_ARM_DROP_LIMIT;
        ch->arm_drop[side] = drop;
    }
}

/* ---- loading -------------------------------------------------------------- */

void character_unload(Character* ch)
{
    if (!ch)
        return;
    free(ch->vertices);
    free(ch->indices);
    memset(ch, 0, sizeof *ch);
}

bool character_load_memory(Character* ch, const void* data_in, size_t size)
{
    const u8* data = (const u8*)data_in;
    size_t p;
    int i;

    if (!ch || !data)
        return false;
    memset(ch, 0, sizeof *ch);
    if (size < C3M_HEADER_SIZE || memcmp(data, "C3M1", 4) != 0)
        return false;
    if (read_u16(data + 4) != 1)
        return false;
    ch->bone_count = read_u16(data + 6);
    ch->mesh_count = read_u16(data + 8);
    ch->vertex_count = (int)read_u16(data + 10);
    ch->index_count = (int)read_u32(data + 12);
    ch->texture_count = read_u16(data + 16);
    for (i = 0; i < 3; ++i)
    {
        ch->bounds_min[i] = read_f32(data + 20 + i * 4);
        ch->bounds_max[i] = read_f32(data + 32 + i * 4);
    }
    if (ch->bone_count <= 0 || ch->bone_count > CHARACTER_MAX_BONES ||
        ch->mesh_count <= 0 || ch->mesh_count > CHARACTER_MAX_MESHES ||
        ch->vertex_count <= 0 || ch->vertex_count > CHARACTER_MAX_VERTICES ||
        ch->index_count <= 0 || ch->index_count > CHARACTER_MAX_INDICES ||
        ch->texture_count > CHARACTER_MAX_MESHES)
    {
        memset(ch, 0, sizeof *ch);
        return false;
    }

    p = C3M_HEADER_SIZE;
    if (p + (size_t)ch->bone_count * C3M_BONE_SIZE > size)
        goto truncated;
    for (i = 0; i < ch->bone_count; ++i)
    {
        CharacterBone* bone = &ch->bones[i];
        const u8* rec = data + p;
        int k;
        memcpy(bone->name, rec, CHARACTER_NAME_MAX - 1);
        bone->name[CHARACTER_NAME_MAX - 1] = 0;
        bone->parent = read_s16(rec + 24);
        for (k = 0; k < 12; ++k)
            bone->local[k] = read_f32(rec + 28 + k * 4);
        bone->role = character_role_for(bone->name);
        p += C3M_BONE_SIZE;
    }

    if (p + (size_t)ch->mesh_count * C3M_MESH_SIZE > size)
        goto truncated;
    for (i = 0; i < ch->mesh_count; ++i)
    {
        CharacterMesh* mesh = &ch->meshes[i];
        const u8* rec = data + p;
        mesh->first_vertex = read_u16(rec + 0);
        mesh->vertex_count = read_u16(rec + 2);
        mesh->first_index = read_u32(rec + 4);
        mesh->index_count = read_u32(rec + 8);
        mesh->texture = read_u16(rec + 12);
        mesh->flags = read_u16(rec + 14);
        mesh->origin[0] = read_f32(rec + 16);
        mesh->origin[1] = read_f32(rec + 20);
        mesh->origin[2] = read_f32(rec + 24);
        mesh->scale = read_f32(rec + 28);
        if (mesh->scale < 1e-6f)
            mesh->scale = 1.0f;
        p += C3M_MESH_SIZE;
    }

    if (p + (size_t)ch->vertex_count * C3M_VERTEX_SIZE > size)
        goto truncated;
    ch->vertices = (CharacterVertex*)malloc((size_t)ch->vertex_count *
                                            sizeof(CharacterVertex));
    if (!ch->vertices)
        goto truncated;
    for (i = 0; i < ch->vertex_count; ++i)
    {
        CharacterVertex* v = &ch->vertices[i];
        const u8* rec = data + p;
        v->pos[0] = read_s16(rec + 0);
        v->pos[1] = read_s16(rec + 2);
        v->pos[2] = read_s16(rec + 4);
        v->pad = 0;
        v->uv[0] = read_f32(rec + 8);
        v->uv[1] = read_f32(rec + 12);
        v->normal[0] = (s8)rec[16];
        v->normal[1] = (s8)rec[17];
        v->normal[2] = (s8)rec[18];
        v->normal[3] = 0;
        memcpy(v->bone, rec + 20, CHARACTER_INFLUENCES);
        memcpy(v->weight, rec + 24, CHARACTER_INFLUENCES);
        /* Descending by weight, so character_pose() can take the first N and
         * still get the bones that actually drive the vertex.  Insertion sort
         * over four entries, once per vertex at load. */
        for (int a = 1; a < CHARACTER_INFLUENCES; ++a)
        {
            u8 w = v->weight[a];
            u8 b = v->bone[a];
            int j = a - 1;
            while (j >= 0 && v->weight[j] < w)
            {
                v->weight[j + 1] = v->weight[j];
                v->bone[j + 1] = v->bone[j];
                --j;
            }
            v->weight[j + 1] = w;
            v->bone[j + 1] = b;
        }
        p += C3M_VERTEX_SIZE;
    }

    if (p + (size_t)ch->index_count * 2 > size)
        goto truncated;
    ch->indices = (u16*)malloc((size_t)ch->index_count * sizeof(u16));
    if (!ch->indices)
        goto truncated;
    for (i = 0; i < ch->index_count; ++i)
        ch->indices[i] = read_u16(data + p + i * 2);
    p += (size_t)ch->index_count * 2;

    /* The file stores each mesh's triangles relative to that mesh's own first
     * vertex, because the writer emits the meshes one after another and a
     * mesh's indices only ever address its own vertices.  The poser, however,
     * writes every mesh into one contiguous vertex buffer and the draw call
     * binds that whole buffer, so the indices have to be rebased here.  Without
     * this a multi-mesh actor draws its head and bandana with the body's
     * vertices, which reads as a triangle soup filling the silhouette. */
    for (i = 0; i < ch->mesh_count; ++i)
    {
        CharacterMesh* mesh = &ch->meshes[i];
        u32 end = mesh->first_index + mesh->index_count;
        u32 k;
        if (end > (u32)ch->index_count)
            end = (u32)ch->index_count;
        for (k = mesh->first_index; k < end; ++k)
        {
            u32 v = (u32)ch->indices[k] + mesh->first_vertex;
            ch->indices[k] = (u16)(v < (u32)ch->vertex_count ? v : 0u);
        }
    }

    for (i = 0; i < ch->texture_count; ++i)
    {
        if (p + C3M_TEXTURE_SIZE > size)
            goto truncated;
        memcpy(ch->textures[i], data + p, CHARACTER_PATH_MAX - 1);
        ch->textures[i][CHARACTER_PATH_MAX - 1] = 0;
        p += C3M_TEXTURE_SIZE;
    }

    resolve_bind(ch);
    measure_arm_drop(ch);
    return true;

truncated:
    character_unload(ch);
    return false;
}

/* ---- chunked loading ----------------------------------------------------- */

bool character_stream_begin(CharacterStream* stream, Character* ch,
                            const char* path)
{
    long size;
    if (!stream || !ch || !path || !path[0])
        return false;
    memset(stream, 0, sizeof *stream);
    character_unload(ch);
    stream->file = fopen(path, "rb");
    if (!stream->file)
        return false;
    if (fseek(stream->file, 0, SEEK_END) != 0)
        goto failed;
    size = ftell(stream->file);
    if (size <= (long)C3M_HEADER_SIZE ||
        (unsigned long)size > CHARACTER_STREAM_MAX_BYTES ||
        fseek(stream->file, 0, SEEK_SET) != 0)
        goto failed;
    stream->data = (u8*)malloc((size_t)size);
    if (!stream->data)
        goto failed;
    stream->size = (size_t)size;
    stream->read = 0;
    stream->target = ch;
    stream->active = true;
    stream->failed = false;
    return true;

failed:
    fclose(stream->file);
    stream->file = NULL;
    stream->failed = true;
    return false;
}

int character_stream_step(CharacterStream* stream, u32 budget)
{
    size_t ask;
    if (!stream || !stream->active)
        return -1;
    if (budget == 0)
        budget = 1;
    ask = stream->size - stream->read;
    if (ask > (size_t)budget)
        ask = (size_t)budget;
    if (ask > 0 &&
        fread(stream->data + stream->read, 1, ask, stream->file) != ask)
        goto failed;
    stream->read += ask;
    if (stream->read < stream->size)
        return 0;
    {
        bool ok = character_load_memory(stream->target, stream->data,
                                        stream->size);
        free(stream->data);
        stream->data = NULL;
        fclose(stream->file);
        stream->file = NULL;
        stream->active = false;
        if (!ok)
            stream->failed = true;
        return ok ? 1 : -1;
    }

failed:
    character_stream_cancel(stream);
    return -1;
}

void character_stream_cancel(CharacterStream* stream)
{
    if (!stream)
        return;
    if (stream->file)
        fclose(stream->file);
    free(stream->data);
    if (stream->target)
        character_unload(stream->target);
    stream->file = NULL;
    stream->data = NULL;
    stream->size = 0;
    stream->read = 0;
    stream->active = false;
}

bool character_load(Character* ch, const char* path)
{
    CharacterStream stream;
    int result;
    if (!character_stream_begin(&stream, ch, path))
        return false;
    result = character_stream_step(&stream, CHARACTER_STREAM_MAX_BYTES);
    if (result != 1)
    {
        character_stream_cancel(&stream);
        return false;
    }
    return true;
}

/* ---- posing --------------------------------------------------------------- */

/* Per-role rotation for the current frame, in radians, about the actor's
 * right axis (limb swing) or forward axis (arm drop). */
static float role_swing(u16 role, float phase, float speed, bool moving)
{
    float s = sinf(phase);
    float c = cosf(phase);
    if (!moving)
        return 0.0f;
    switch (role)
    {
        case CHARACTER_ROLE_THIGH_L:   return s * CHARACTER_THIGH_SWING * speed;
        case CHARACTER_ROLE_THIGH_R:   return -s * CHARACTER_THIGH_SWING * speed;
        case CHARACTER_ROLE_CALF_L:
            return (c < 0.0f ? c : 0.0f) * CHARACTER_CALF_BEND * speed;
        case CHARACTER_ROLE_CALF_R:
            return (c > 0.0f ? -c : 0.0f) * CHARACTER_CALF_BEND * speed;
        case CHARACTER_ROLE_UPPERARM_L: return -s * CHARACTER_ARM_SWING * speed;
        case CHARACTER_ROLE_UPPERARM_R: return s * CHARACTER_ARM_SWING * speed;
        case CHARACTER_ROLE_FOREARM_L:
            return (0.5f - 0.5f * c) * CHARACTER_FOREARM_BEND * speed;
        case CHARACTER_ROLE_FOREARM_R:
            return (0.5f + 0.5f * c) * CHARACTER_FOREARM_BEND * speed;
        case CHARACTER_ROLE_SPINE:     return s * CHARACTER_SPINE_LEAN * speed;
        default:                       return 0.0f;
    }
}

/* lrintf() honours the current rounding mode and is not inlined; the vertex
 * packing only needs nearest-integer, and this loop runs over every vertex of
 * every visible actor every frame. */
static s16 round_s16(float v)
{
    return (s16)(v >= 0.0f ? v + 0.5f : v - 0.5f);
}

int character_pose(Character* ch, float yaw, float phase, float speed,
                   bool moving, CharacterOutVertex* out, int max_influences)
{
    /* The bind pose is authored in NIF space: +X is the actor's right, +Y is
     * forward and +Z is up.  The procedural rotations are therefore built in
     * NIF space and the actor's yaw is folded in once, at the root, so the
     * whole hierarchy inherits it. */
    static const float nif_right[3] = { 1.0f, 0.0f, 0.0f };
    static const float nif_forward[3] = { 0.0f, 1.0f, 0.0f };
    static const float up[3] = { 0.0f, 0.0f, 1.0f };
    static const float origin[3] = { 0.0f, 0.0f, 0.0f };
    float yaw_m[12];
    float breath;
    int i, k, v, mesh_index;

    if (!ch || !ch->vertices || !out || ch->bone_count <= 0)
        return 0;
    if (speed < 0.0f) speed = 0.0f;
    if (speed > 1.0f) speed = 1.0f;
    if (max_influences < 1) max_influences = 1;
    if (max_influences > CHARACTER_INFLUENCES)
        max_influences = CHARACTER_INFLUENCES;

    /* NIF +Y is the actor's facing, and the runtime's yaw is measured from +X,
     * so the mesh turns by yaw - 90 degrees. */
    mat_identity(yaw_m);
    mat_rotate_about(yaw_m, up, yaw - 1.5707963f, origin);

    breath = sinf(phase * 0.35f) * CHARACTER_BREATH;

    /* Each bone contributes a rotation about its own bind origin.  The skinning
     * matrix is the parent's skinning matrix times that rotation, which is
     * exactly ``boneWorld * inverse(bindWorld)``: in the bind pose every delta
     * is the identity and the vertices pass through untouched. */
    for (k = 0; k < ch->bone_count; ++k)
    {
        int i = ch->order[k];
        CharacterBone* bone = &ch->bones[i];
        float delta[12];
        float parent[12];
        float pivot[3];
        float angle;
        bool rotated = false;

        pivot[0] = ch->bind[i][3];
        pivot[1] = ch->bind[i][7];
        pivot[2] = ch->bind[i][11];
        mat_identity(delta);

        /* Arms start in a T-pose; drop them before anything else. */
        if (bone->role == CHARACTER_ROLE_UPPERARM_L ||
            bone->role == CHARACTER_ROLE_UPPERARM_R)
        {
            mat_rotate_about(delta, nif_forward,
                             ch->arm_drop[bone->role == CHARACTER_ROLE_UPPERARM_L
                                              ? 0 : 1],
                             pivot);
            rotated = true;
        }

        angle = role_swing(bone->role, phase, speed, moving);
        if (angle != 0.0f)
        {
            mat_rotate_about(delta, nif_right, angle, pivot);
            rotated = true;
        }

        if (!moving &&
            (bone->role == CHARACTER_ROLE_SPINE ||
             bone->role == CHARACTER_ROLE_CHEST))
        {
            mat_rotate_about(delta, nif_right, breath, pivot);
            rotated = true;
        }

        if (bone->parent >= 0 && bone->parent < ch->bone_count)
        {
            memcpy(parent, ch->skin[bone->parent], sizeof parent);
            if (rotated)
                mat_mul(parent, delta, ch->skin[i]);
            else
                memcpy(ch->skin[i], parent, sizeof parent);
        }
        else
        {
            /* Root: the yaw goes in front of the delta. */
            mat_mul(yaw_m, delta, ch->skin[i]);
        }
    }

    /* Vertical bob: the whole body rises and falls twice per stride. */
    if (moving)
    {
        float bob = sinf(phase * 2.0f) * CHARACTER_BOB * speed;
        for (i = 0; i < ch->bone_count; ++i)
            ch->skin[i][11] += bob;
    }

    /* Skin.  Every vertex is transformed by its four influences and written in
     * the packed F3M layout the world shader already understands. */
    mesh_index = 0;
    {
    int cur_mesh = -1;
    float inv_scale = 1.0f;
    for (v = 0; v < ch->vertex_count; ++v)
    {
        const CharacterVertex* src = &ch->vertices[v];
        CharacterOutVertex* dst = &out[v];
        const CharacterMesh* mesh;
        float px, py, pz;
        float nx = 0.0f, ny = 0.0f, nz = 0.0f;
        float ox = 0.0f, oy = 0.0f, oz = 0.0f;
        float wsum = 0.0f;
        int k;

        while (mesh_index + 1 < ch->mesh_count &&
               v >= ch->meshes[mesh_index].first_vertex +
                        ch->meshes[mesh_index].vertex_count)
            ++mesh_index;
        mesh = &ch->meshes[mesh_index];
        /* The dequantisation scale is constant per mesh, so the reciprocal is
         * computed once instead of three divisions per vertex. */
        if (mesh_index != cur_mesh)
        {
            cur_mesh = mesh_index;
            inv_scale = mesh->scale != 0.0f ? 1.0f / mesh->scale : 1.0f;
        }

        px = (float)src->pos[0] * inv_scale + mesh->origin[0];
        py = (float)src->pos[1] * inv_scale + mesh->origin[1];
        pz = (float)src->pos[2] * inv_scale + mesh->origin[2];
        for (k = 0; k < max_influences; ++k)
        {
            int bone = src->bone[k];
            float w = (float)src->weight[k] * (1.0f / 255.0f);
            const float* mat;
            if (w <= 0.0f || bone == CHARACTER_UNUSED_BONE ||
                bone >= ch->bone_count)
                continue;
            mat = ch->skin[bone];
            wsum += w;
            ox += w * (mat[0] * px + mat[1] * py + mat[2] * pz + mat[3]);
            oy += w * (mat[4] * px + mat[5] * py + mat[6] * pz + mat[7]);
            oz += w * (mat[8] * px + mat[9] * py + mat[10] * pz + mat[11]);
            nx += w * (mat[0] * src->normal[0] + mat[1] * src->normal[1] +
                       mat[2] * src->normal[2]);
            ny += w * (mat[4] * src->normal[0] + mat[5] * src->normal[1] +
                       mat[6] * src->normal[2]);
            nz += w * (mat[8] * src->normal[0] + mat[9] * src->normal[1] +
                       mat[10] * src->normal[2]);
        }
        /* A vertex whose influences do not sum to one is pulled toward the
         * origin, which reads as a spike out of the mesh.  The asset pipeline
         * normalises them, but one bad vertex is invisible in the file and
         * very visible on screen, so the runtime renormalises too.  The
         * transform is linear in the weights, so dividing the accumulated
         * result is the same as scaling every weight. */
        if (wsum > 1e-4f && fabsf(wsum - 1.0f) > 1e-3f)
        {
            float inv = 1.0f / wsum;
            ox *= inv;
            oy *= inv;
            oz *= inv;
        }
        dst->pos[0] = round_s16(ox);
        dst->pos[1] = round_s16(oy);
        dst->pos[2] = round_s16(oz);
        dst->pad = 0;
        dst->uv[0] = src->uv[0];
        dst->uv[1] = src->uv[1];
        {
            /* The skinning matrices are rotations and the weights sum to one,
             * so a well-formed vertex comes out of the blend already unit.
             * Only pay for the square root when it did not. */
            float len2 = nx * nx + ny * ny + nz * nz;
            if (len2 > 1e-12f)
            {
                if (fabsf(len2 - 1.0f) > 0.01f)
                {
                    float inv = 1.0f / sqrtf(len2);
                    nx *= inv;
                    ny *= inv;
                    nz *= inv;
                }
            }
            else
            {
                nx = 0.0f;
                ny = 0.0f;
                nz = 1.0f;
            }
        }
        dst->normal[0] = (s8)round_s16(nx * 127.0f);
        dst->normal[1] = (s8)round_s16(ny * 127.0f);
        dst->normal[2] = (s8)round_s16(nz * 127.0f);
        dst->normal[3] = 0;
        dst->tangent[0] = 127;
        dst->tangent[1] = 0;
        dst->tangent[2] = 0;
        dst->tangent[3] = 0;
    }
    }
    return ch->vertex_count;
}

const float* character_bone_pose(const Character* ch, u16 role)
{
    int i;
    if (!ch)
        return NULL;
    for (i = 0; i < ch->bone_count; ++i)
    {
        if (ch->bones[i].role == role)
            return ch->skin[i];
    }
    return NULL;
}
