/* Host tests for the C3M character loader and the procedural poser.
 *
 * The tests build a synthetic C3M in memory and write it to a temporary file,
 * so they do not need the game data or the converter.  Run with:
 *
 *   make -C platform/fnvload/tests run
 */

#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "character.h"

static int s_checks;
static int s_failures;

static void check(bool ok, const char* what)
{
    ++s_checks;
    if (!ok)
    {
        ++s_failures;
        printf("FAIL %s\n", what);
    }
}

static void check_near(float got, float want, float tolerance,
                       const char* what)
{
    ++s_checks;
    if (!(fabsf(got - want) <= tolerance))
    {
        ++s_failures;
        printf("FAIL %s: got %.4f want %.4f\n", what, (double)got,
               (double)want);
    }
}

/* ---- synthetic C3M writer ------------------------------------------------ */

typedef struct TestBone
{
    const char* name;
    int parent;
    float tx, ty, tz;
} TestBone;

typedef struct TestVertex
{
    float x, y, z;
    int bone;
} TestVertex;

static void put_u16(u8* p, unsigned v)
{
    p[0] = (u8)(v & 0xFF);
    p[1] = (u8)((v >> 8) & 0xFF);
}

static void put_u32(u8* p, unsigned v)
{
    p[0] = (u8)(v & 0xFF);
    p[1] = (u8)((v >> 8) & 0xFF);
    p[2] = (u8)((v >> 16) & 0xFF);
    p[3] = (u8)((v >> 24) & 0xFF);
}

static void put_f32(u8* p, float v)
{
    unsigned bits;
    memcpy(&bits, &v, sizeof bits);
    put_u32(p, bits);
}

/* A vertex with an explicit influence list, so the influence budget can be
 * exercised.  The weights are written in file order and the loader has to sort
 * them descending, because character_pose() takes the first N and expects the
 * dominant bones to be among them. */
typedef struct TestWeightedVertex
{
    float x, y, z;
    u8 bone[4];
    u8 weight[4];
} TestWeightedVertex;

#define TEST_MAX_VERTS 16

/* Writes a one-mesh C3M.  ``scale`` is 1 and the origin is zero, so the stored
 * int16 positions are the bind-pose positions rounded. */
static bool write_weighted_c3m(const char* path, const TestBone* bones,
                               int bone_count,
                               const TestWeightedVertex* verts,
                               int vertex_count,
                               const u16* indices, int index_count,
                               const char* texture)
{
    size_t size = 44 + (size_t)bone_count * 76 + 32 +
                  (size_t)vertex_count * 28 + (size_t)index_count * 2 + 64;
    u8* data = (u8*)calloc(1, size);
    u8* p;
    FILE* f;
    int i;

    if (!data)
        return false;
    p = data;
    memcpy(p, "C3M1", 4);
    put_u16(p + 4, 1);
    put_u16(p + 6, (unsigned)bone_count);
    put_u16(p + 8, 1);
    put_u16(p + 10, (unsigned)vertex_count);
    put_u32(p + 12, (unsigned)index_count);
    put_u16(p + 16, 1);
    put_u16(p + 18, 0);
    put_f32(p + 20, -100.0f);
    put_f32(p + 24, -100.0f);
    put_f32(p + 28, -100.0f);
    put_f32(p + 32, 100.0f);
    put_f32(p + 36, 100.0f);
    put_f32(p + 40, 100.0f);
    p += 44;

    for (i = 0; i < bone_count; ++i)
    {
        size_t n = strlen(bones[i].name);
        if (n > 23)
            n = 23;
        memcpy(p, bones[i].name, n);
        put_u16(p + 24, (unsigned)(s16)bones[i].parent);
        put_u16(p + 26, 0);
        put_f32(p + 28, 1.0f);
        put_f32(p + 32, 0.0f);
        put_f32(p + 36, 0.0f);
        put_f32(p + 40, bones[i].tx);
        put_f32(p + 44, 0.0f);
        put_f32(p + 48, 1.0f);
        put_f32(p + 52, 0.0f);
        put_f32(p + 56, bones[i].ty);
        put_f32(p + 60, 0.0f);
        put_f32(p + 64, 0.0f);
        put_f32(p + 68, 1.0f);
        put_f32(p + 72, bones[i].tz);
        p += 76;
    }

    put_u16(p + 0, 0);
    put_u16(p + 2, (unsigned)vertex_count);
    put_u32(p + 4, 0);
    put_u32(p + 8, (unsigned)index_count);
    put_u16(p + 12, 0);
    put_u16(p + 14, 0);
    put_f32(p + 16, 0.0f);
    put_f32(p + 20, 0.0f);
    put_f32(p + 24, 0.0f);
    put_f32(p + 28, 1.0f);
    p += 32;

    for (i = 0; i < vertex_count; ++i)
    {
        put_u16(p + 0, (unsigned)(s16)lrintf(verts[i].x));
        put_u16(p + 2, (unsigned)(s16)lrintf(verts[i].y));
        put_u16(p + 4, (unsigned)(s16)lrintf(verts[i].z));
        put_u16(p + 6, 0);
        put_f32(p + 8, 0.0f);
        put_f32(p + 12, 0.0f);
        p[16] = 0;
        p[17] = 0;
        p[18] = 127;
        p[19] = 0;
        p[20] = verts[i].bone[0];
        p[21] = verts[i].bone[1];
        p[22] = verts[i].bone[2];
        p[23] = verts[i].bone[3];
        p[24] = verts[i].weight[0];
        p[25] = verts[i].weight[1];
        p[26] = verts[i].weight[2];
        p[27] = verts[i].weight[3];
        p += 28;
    }

    for (i = 0; i < index_count; ++i)
    {
        put_u16(p, indices[i]);
        p += 2;
    }

    {
        size_t n = strlen(texture);
        if (n > 63)
            n = 63;
        memcpy(p, texture, n);
    }

    f = fopen(path, "wb");
    if (!f)
    {
        free(data);
        return false;
    }
    if (fwrite(data, 1, size, f) != size)
    {
        fclose(f);
        free(data);
        return false;
    }
    fclose(f);
    free(data);
    return true;
}

/* The common case: one bone per vertex at full weight. */
static bool write_test_c3m(const char* path, const TestBone* bones, int bone_count,
                           const TestVertex* verts, int vertex_count,
                           const u16* indices, int index_count,
                           const char* texture)
{
    TestWeightedVertex w[TEST_MAX_VERTS];
    int i, k;

    if (vertex_count > TEST_MAX_VERTS)
        return false;
    for (i = 0; i < vertex_count; ++i)
    {
        w[i].x = verts[i].x;
        w[i].y = verts[i].y;
        w[i].z = verts[i].z;
        w[i].bone[0] = (u8)verts[i].bone;
        w[i].weight[0] = 255;
        for (k = 1; k < 4; ++k)
        {
            w[i].bone[k] = CHARACTER_UNUSED_BONE;
            w[i].weight[k] = 0;
        }
    }
    return write_weighted_c3m(path, bones, bone_count, w, vertex_count,
                              indices, index_count, texture);
}

/* Writes a two-mesh C3M whose second mesh repeats the index range 0..2.  The
 * file format stores each mesh's triangles relative to that mesh's own first
 * vertex, so both meshes legitimately index 0, 1 and 2. */
static bool write_two_mesh_c3m(const char* path)
{
    static const float z[6] = {0.0f, 10.0f, 20.0f, 100.0f, 110.0f, 120.0f};
    size_t size = 44 + 76 + 2 * 32 + 6 * 28 + 6 * 2 + 64;
    u8* data = (u8*)calloc(1, size);
    u8* p;
    FILE* f;
    int i;

    if (!data)
        return false;
    p = data;
    memcpy(p, "C3M1", 4);
    put_u16(p + 4, 1);
    put_u16(p + 6, 1);          /* one bone */
    put_u16(p + 8, 2);          /* two meshes */
    put_u16(p + 10, 6);         /* six vertices */
    put_u32(p + 12, 6);         /* six indices */
    put_u16(p + 16, 1);         /* one texture */
    put_u16(p + 18, 0);
    put_f32(p + 20, -100.0f);
    put_f32(p + 24, -100.0f);
    put_f32(p + 28, -100.0f);
    put_f32(p + 32, 100.0f);
    put_f32(p + 36, 100.0f);
    put_f32(p + 40, 100.0f);
    p += 44;

    memcpy(p, "Root", 4);
    put_u16(p + 24, 0xFFFF);    /* parent -1 */
    put_u16(p + 26, 0);
    put_f32(p + 28, 1.0f);
    put_f32(p + 32, 0.0f);
    put_f32(p + 36, 0.0f);
    put_f32(p + 40, 0.0f);
    put_f32(p + 44, 0.0f);
    put_f32(p + 48, 1.0f);
    put_f32(p + 52, 0.0f);
    put_f32(p + 56, 0.0f);
    put_f32(p + 60, 0.0f);
    put_f32(p + 64, 0.0f);
    put_f32(p + 68, 1.0f);
    put_f32(p + 72, 0.0f);
    p += 76;

    for (i = 0; i < 2; ++i)
    {
        put_u16(p + 0, (unsigned)(i * 3));  /* first vertex */
        put_u16(p + 2, 3);                  /* vertex count */
        put_u32(p + 4, (unsigned)(i * 3));  /* first index */
        put_u32(p + 8, 3);                  /* index count */
        put_u16(p + 12, 0);
        put_u16(p + 14, 0);
        put_f32(p + 16, 0.0f);
        put_f32(p + 20, 0.0f);
        put_f32(p + 24, 0.0f);
        put_f32(p + 28, 1.0f);
        p += 32;
    }

    for (i = 0; i < 6; ++i)
    {
        put_u16(p + 0, 0);
        put_u16(p + 2, 0);
        put_u16(p + 4, (unsigned)(s16)lrintf(z[i]));
        put_u16(p + 6, 0);
        put_f32(p + 8, 0.0f);
        put_f32(p + 12, 0.0f);
        p[16] = 0;
        p[17] = 0;
        p[18] = 127;
        p[19] = 0;
        p[20] = 0;
        p[21] = CHARACTER_UNUSED_BONE;
        p[22] = CHARACTER_UNUSED_BONE;
        p[23] = CHARACTER_UNUSED_BONE;
        p[24] = 255;
        p[25] = 0;
        p[26] = 0;
        p[27] = 0;
        p += 28;
    }

    for (i = 0; i < 6; ++i)
    {
        put_u16(p, (unsigned)(i % 3));
        p += 2;
    }

    memcpy(p, "t.t3x", 5);

    f = fopen(path, "wb");
    if (!f)
    {
        free(data);
        return false;
    }
    if (fwrite(data, 1, size, f) != size)
    {
        fclose(f);
        free(data);
        return false;
    }
    fclose(f);
    free(data);
    return true;
}

/* ---- tests --------------------------------------------------------------- */

static void test_roles(void)
{
    check(character_role_for("Bip01 Pelvis") == CHARACTER_ROLE_PELVIS,
          "role: pelvis");
    check(character_role_for("Bip01 Spine1") == CHARACTER_ROLE_CHEST,
          "role: spine1 is the chest");
    check(character_role_for("Bip01 Spine") == CHARACTER_ROLE_SPINE,
          "role: spine");
    check(character_role_for("Bip01 Neck") == CHARACTER_ROLE_NECK,
          "role: neck");
    check(character_role_for("Bip01 Head") == CHARACTER_ROLE_HEAD,
          "role: head");
    check(character_role_for("Bip01 L Thigh") == CHARACTER_ROLE_THIGH_L,
          "role: left thigh");
    check(character_role_for("Bip01 R Thigh") == CHARACTER_ROLE_THIGH_R,
          "role: right thigh");
    check(character_role_for("Bip01 L Calf") == CHARACTER_ROLE_CALF_L,
          "role: left calf");
    check(character_role_for("Bip01 R UpperArm") == CHARACTER_ROLE_UPPERARM_R,
          "role: right upper arm");
    check(character_role_for("Bip01 L Forearm") == CHARACTER_ROLE_FOREARM_L,
          "role: left forearm");
    check(character_role_for("Bip01 L Clavicle") == CHARACTER_ROLE_CLAVICLE_L,
          "role: left clavicle");
    check(character_role_for("Bip01 L Foot") == CHARACTER_ROLE_FOOT_L,
          "role: left foot");
    check(character_role_for("Scene Root") == CHARACTER_ROLE_NONE,
          "role: scene root is not a limb");
    check(character_role_for("Bip01 L Finger0") == CHARACTER_ROLE_NONE,
          "role: fingers are not driven");
    check(character_role_for("") == CHARACTER_ROLE_NONE, "role: empty name");
    check(character_role_for(NULL) == CHARACTER_ROLE_NONE, "role: null name");
    /* Lower case and the creature spelling must both resolve. */
    check(character_role_for("bip01 l thigh") == CHARACTER_ROLE_THIGH_L,
          "role: lower case");
    check(character_role_for("l_thigh") == CHARACTER_ROLE_THIGH_L,
          "role: underscore spelling");
}

/* A skeleton with no recognisable bone names: the poser must leave it alone,
 * so skinning has to reproduce the bind pose exactly. */
static void test_bind_pose(const char* path)
{
    static const TestBone bones[] = {
        {"Root", -1, 0.0f, 0.0f, 0.0f},
        {"Bone01", 0, 0.0f, 0.0f, 10.0f},
    };
    static const TestVertex verts[] = {
        {0.0f, 0.0f, 0.0f, 0},
        {10.0f, 0.0f, 0.0f, 0},
        {0.0f, 10.0f, 0.0f, 1},
        {0.0f, 0.0f, 20.0f, 1},
    };
    static const u16 indices[] = {0, 1, 2, 1, 2, 3};
    Character ch;
    memset(&ch, 0, sizeof ch);
    CharacterOutVertex out[4];
    int written;
    int i;

    check(write_test_c3m(path, bones, 2, verts, 4, indices, 6,
                         "textures/test.t3x"), "bind: write fixture");
    check(character_load(&ch, path), "bind: load");
    check(ch.bone_count == 2, "bind: bone count");
    check(ch.mesh_count == 1, "bind: mesh count");
    check(ch.vertex_count == 4, "bind: vertex count");
    check(ch.index_count == 6, "bind: index count");
    check(ch.texture_count == 1, "bind: texture count");
    check(strcmp(ch.textures[0], "textures/test.t3x") == 0, "bind: texture path");
    check(strcmp(ch.bones[1].name, "Bone01") == 0, "bind: bone name");
    check(ch.bones[1].parent == 0, "bind: bone parent");
    check(ch.bones[0].role == CHARACTER_ROLE_NONE, "bind: root has no role");

    /* yaw = 90 degrees makes the yaw rotation the identity, so the bind pose
     * has to come back unchanged in NIF space. */
    written = character_pose(&ch, 1.5707963f, 0.0f, 0.0f, false, out, CHARACTER_INFLUENCES);
    check(written == 4, "bind: pose writes every vertex");
    for (i = 0; i < 4; ++i)
    {
        char what[64];
        snprintf(what, sizeof what, "bind: vertex %d pos x", i);
        check_near((float)out[i].pos[0], verts[i].x, 1.0f, what);
        snprintf(what, sizeof what, "bind: vertex %d pos y", i);
        check_near((float)out[i].pos[1], verts[i].y, 1.0f, what);
        snprintf(what, sizeof what, "bind: vertex %d pos z", i);
        check_near((float)out[i].pos[2], verts[i].z, 1.0f, what);
    }
    character_unload(&ch);
}

/* A T-posed arm: the hand sits out along +Y from the upper arm.  Dropping the
 * arm must move it down (-Z) and in towards the body. */
static void test_arm_drop(const char* path)
{
    /* A T-posed left arm: the shoulder is at (-10, 0, 60) and the elbow 30
     * units further out along -X, drooping 8 units.  The hand sits at the end
     * of the forearm. */
    static const TestBone bones[] = {
        {"Bip01 Pelvis", -1, 0.0f, 0.0f, 0.0f},
        {"Bip01 Spine", 0, 0.0f, 0.0f, 20.0f},
        {"Bip01 L UpperArm", 1, -10.0f, 0.0f, 40.0f},
        {"Bip01 L Forearm", 2, -30.0f, 0.0f, -8.0f},
        {"Bip01 L Hand", 3, -10.0f, 0.0f, 0.0f},
    };
    static const TestVertex verts[] = {
        {0.0f, 0.0f, 0.0f, 0},          /* pelvis, must not move */
        {-50.0f, 0.0f, 52.0f, 4},       /* hand, must drop */
        {-10.0f, 0.0f, 60.0f, 2},       /* the shoulder joint itself */
    };
    static const u16 indices[] = {0, 1, 2};
    Character ch;
    memset(&ch, 0, sizeof ch);
    CharacterOutVertex out[3];
    const float* hand;
    float bind_z;

    check(write_test_c3m(path, bones, 5, verts, 3, indices, 3, "t.t3x"),
          "arm: write fixture");
    check(character_load(&ch, path), "arm: load");
    check(ch.bones[2].role == CHARACTER_ROLE_UPPERARM_L, "arm: upper arm role");
    check(ch.bones[3].role == CHARACTER_ROLE_FOREARM_L, "arm: forearm role");
    check(ch.bones[4].role == CHARACTER_ROLE_NONE, "arm: hand has no role");
    check(ch.arm_drop[0] < -0.2f, "arm: the left drop is measured");

    bind_z = 52.0f;
    character_pose(&ch, 1.5707963f, 0.0f, 0.0f, false, out, CHARACTER_INFLUENCES);
    check_near((float)out[0].pos[2], 0.0f, 1.0f, "arm: pelvis stays put");
    check((float)out[1].pos[2] < bind_z - 10.0f, "arm: hand drops");
    check((float)out[1].pos[0] > -50.0f, "arm: hand comes in");
    /* A vertex sitting exactly on the shoulder joint is the pivot, so the
     * rotation must leave it where it was. */
    check_near((float)out[2].pos[0], -10.0f, 1.0f, "arm: joint x");
    check_near((float)out[2].pos[1], 0.0f, 1.0f, "arm: joint y");
    check_near((float)out[2].pos[2], 60.0f, 1.0f, "arm: joint z");

    hand = character_bone_pose(&ch, CHARACTER_ROLE_UPPERARM_L);
    check(hand != NULL, "arm: bone pose lookup");
    if (hand)
        /* The drop rotates about the NIF's +Y axis, so the rotation lands in
         * the XZ block of the matrix. */
        check(fabsf(hand[2]) > 0.1f,
              "arm: the skinning matrix is not the identity");
    check(character_bone_pose(&ch, CHARACTER_ROLE_TAIL) == NULL,
          "arm: missing role returns NULL");
    character_unload(&ch);
}

/* The walk cycle has to actually move the legs, and the idle must not. */
static void test_walk_cycle(const char* path)
{
    static const TestBone bones[] = {
        {"Bip01 Pelvis", -1, 0.0f, 0.0f, 0.0f},
        {"Bip01 L Thigh", 0, 5.0f, 0.0f, 0.0f},
        {"Bip01 L Calf", 1, 0.0f, 0.0f, -40.0f},
    };
    static const TestVertex verts[] = {
        {5.0f, 0.0f, -40.0f, 2},
    };
    static const u16 indices[] = {0, 0, 0};
    Character ch;
    memset(&ch, 0, sizeof ch);
    CharacterOutVertex idle[1];
    CharacterOutVertex walk[1];
    float idle_x, walk_x;

    check(write_test_c3m(path, bones, 3, verts, 1, indices, 3, "t.t3x"),
          "walk: write fixture");
    check(character_load(&ch, path), "walk: load");

    character_pose(&ch, 1.5707963f, 0.0f, 0.0f, false, idle, CHARACTER_INFLUENCES);
    character_pose(&ch, 1.5707963f, 1.5707963f, 1.0f, true, walk, CHARACTER_INFLUENCES);
    /* The leg swings about the NIF's +X axis, so it moves along Y. */
    idle_x = (float)idle[0].pos[1];
    walk_x = (float)walk[0].pos[1];
    check(fabsf(walk_x - idle_x) > 1.0f, "walk: the leg swings");

    /* A full cycle returns to the start. */
    character_pose(&ch, 1.5707963f, 0.0f, 1.0f, true, walk, CHARACTER_INFLUENCES);
    check_near((float)walk[0].pos[1], idle_x, 2.0f,
               "walk: phase 0 matches the idle pose");
    character_unload(&ch);
}

/* An outfit lists its bones in file order, not hierarchy order: ``Bip01 L
 * Hand`` can come before ``Bip01 L Forearm``.  The poser has to walk a
 * topological order or the hand would be treated as a root. */
static void test_out_of_order(const char* path)
{
    static const TestBone bones[] = {
        {"Bip01 L Hand", 1, -10.0f, 0.0f, 0.0f},
        {"Bip01 L Forearm", 2, -30.0f, 0.0f, -8.0f},
        {"Bip01 L UpperArm", -1, -10.0f, 0.0f, 40.0f},
    };
    static const TestVertex verts[] = {
        {-50.0f, 0.0f, 52.0f, 0},
    };
    static const u16 indices[] = {0, 0, 0};
    Character ch;
    memset(&ch, 0, sizeof ch);
    CharacterOutVertex out[1];

    check(write_test_c3m(path, bones, 3, verts, 1, indices, 3, "t.t3x"),
          "order: write fixture");
    check(character_load(&ch, path), "order: load");
    check(ch.order[0] == 2, "order: the root comes first");
    check(ch.order[1] == 1, "order: the forearm comes second");
    check(ch.order[2] == 0, "order: the hand comes last");
    character_pose(&ch, 1.5707963f, 0.0f, 0.0f, false, out, CHARACTER_INFLUENCES);
    check((float)out[0].pos[2] < 52.0f - 10.0f,
          "order: the hand inherits the arm drop");
    character_unload(&ch);
}

/* A multi-mesh actor must draw each mesh with its own vertices.  The file
 * stores per-mesh relative indices, so the loader has to rebase them onto the
 * concatenated vertex buffer; without that the head is drawn with the body's
 * vertices and the actor reads as a triangle soup. */
static void test_mesh_indices_are_rebased(const char* path)
{
    Character ch;
    memset(&ch, 0, sizeof ch);
    CharacterOutVertex out[6];
    int i;

    check(write_two_mesh_c3m(path), "rebase: write fixture");
    check(character_load(&ch, path), "rebase: load");
    check(ch.mesh_count == 2, "rebase: two meshes");
    check(ch.indices[0] == 0 && ch.indices[1] == 1 && ch.indices[2] == 2,
          "rebase: the first mesh keeps its indices");
    check(ch.indices[3] == 3 && ch.indices[4] == 4 && ch.indices[5] == 5,
          "rebase: the second mesh is offset by its first vertex");

    check(character_pose(&ch, 0.0f, 0.0f, 0.0f, false, out, CHARACTER_INFLUENCES) == 6,
          "rebase: pose writes every vertex");
    for (i = 3; i < 6; ++i)
        check(out[i].pos[2] >= 100,
              "rebase: the second mesh stays at its own height");
    character_unload(&ch);
}

/* Distant actors are posed with fewer bone influences to cut the skinning
 * cost.  That is only safe because the loader sorts the influences by weight:
 * character_pose() takes the first N, so an unsorted vertex would drop the bone
 * that actually drives it and the limb would snap to a different transform. */
static void test_influence_budget(const char* path)
{
    static const TestBone bones[] = {
        {"Bip01 Pelvis", -1, 0.0f, 0.0f, 0.0f},
        {"Bip01 L Thigh", 0, -12.0f, 0.0f, 0.0f},
        {"Bip01 R Thigh", 0, 12.0f, 0.0f, 0.0f},
        {"Bip01 L UpperArm", 0, -30.0f, 0.0f, 40.0f},
    };
    /* Deliberately out of order: the dominant bone is last in the file. */
    static const TestWeightedVertex verts[] = {
        {-12.0f, 0.0f, -40.0f, {2, 1, 3, 0}, {10, 15, 30, 200}},
    };
    static const u16 indices[] = {0, 0, 0};
    Character ch;
    memset(&ch, 0, sizeof ch);
    CharacterOutVertex one[1], two[1], four[1];
    float d1, d2;

    check(write_weighted_c3m(path, bones, 4, verts, 1, indices, 3, "t.t3x"),
          "influence: write fixture");
    check(character_load(&ch, path), "influence: load");
    check(ch.vertices[0].weight[0] == 200,
          "influence: the heaviest bone sorts first");
    check(ch.vertices[0].weight[1] == 30,
          "influence: the second bone follows");
    check(ch.vertices[0].weight[2] == 15,
          "influence: the third bone follows");
    check(ch.vertices[0].weight[3] == 10,
          "influence: the lightest bone sorts last");
    check(ch.vertices[0].bone[0] == 0 && ch.vertices[0].bone[1] == 3 &&
              ch.vertices[0].bone[2] == 1 && ch.vertices[0].bone[3] == 2,
          "influence: the weights carry their bones");

    /* yaw 90 degrees cancels the root's -90 degree turn, so only the limb
     * swings move the vertex and the comparison is about influences alone. */
    character_pose(&ch, 1.5707963f, 1.0f, 1.0f, true, one, 1);
    character_pose(&ch, 1.5707963f, 1.0f, 1.0f, true, two, 2);
    character_pose(&ch, 1.5707963f, 1.0f, 1.0f, true, four, CHARACTER_INFLUENCES);

    d1 = fabsf((float)one[0].pos[0] - (float)four[0].pos[0]) +
         fabsf((float)one[0].pos[2] - (float)four[0].pos[2]);
    d2 = fabsf((float)two[0].pos[0] - (float)four[0].pos[0]) +
         fabsf((float)two[0].pos[2] - (float)four[0].pos[2]);
    check(d1 > 0.5f, "influence: dropping influences moves the vertex");
    check(d2 < d1, "influence: two influences stay closer than one");
    character_unload(&ch);
}

static void test_rejects(const char* path){
    static const TestBone bones[] = {{"Root", -1, 0.0f, 0.0f, 0.0f}};
    static const TestVertex verts[] = {{0.0f, 0.0f, 0.0f, 0}};
    static const u16 indices[] = {0, 0, 0};
    Character ch;
    memset(&ch, 0, sizeof ch);
    FILE* f;

    check(!character_load(&ch, "does/not/exist.c3m"), "reject: missing file");
    check(!character_load(&ch, ""), "reject: empty path");
    check(!character_load(NULL, path), "reject: null character");

    check(write_test_c3m(path, bones, 1, verts, 1, indices, 3, "t.t3x"),
          "reject: write fixture");
    f = fopen(path, "r+b");
    check(f != NULL, "reject: reopen fixture");
    if (f)
    {
        fputc('X', f);
        fclose(f);
    }
    check(!character_load(&ch, path), "reject: bad magic");

    /* A header that claims far more vertices than the file carries. */
    {
        u8 header[44];
        FILE* g;
        memset(header, 0, sizeof header);
        memcpy(header, "C3M1", 4);
        put_u16(header + 4, 1);
        put_u16(header + 6, 1);
        put_u16(header + 8, 1);
        put_u16(header + 10, 4000);
        put_u32(header + 12, 12000);
        put_u16(header + 16, 1);
        g = fopen(path, "wb");
        check(g != NULL, "reject: rewrite header");
        if (g)
        {
            fwrite(header, 1, sizeof header, g);
            fclose(g);
        }
    }
    check(!character_load(&ch, path), "reject: truncated body");

    /* A valid file cut in the middle of the bone table. */
    check(write_test_c3m(path, bones, 1, verts, 1, indices, 3, "t.t3x"),
          "reject: rewrite fixture");
    {
        FILE* g = fopen(path, "r+b");
        if (g)
        {
            /* 44-byte header + 40 of the 76-byte bone record. */
            fclose(g);
            {
                FILE* cut = fopen(path, "rb");
                u8 keep[84];
                size_t got = cut ? fread(keep, 1, sizeof keep, cut) : 0;
                if (cut)
                    fclose(cut);
                check(got == sizeof keep, "reject: read fixture prefix");
                g = fopen(path, "wb");
                if (g)
                {
                    fwrite(keep, 1, got, g);
                    fclose(g);
                }
            }
        }
    }
    check(!character_load(&ch, path), "reject: truncated bone table");
}

static void test_chunked_stream(const char* path)
{
    static const TestBone bones[] = {
        { "Bip01 Pelvis", -1, 0.0f, 0.0f, 0.0f },
    };
    static const TestVertex verts[] = {
        { 0.0f, 0.0f, 0.0f, 0 },
    };
    static const u16 indices[] = { 0, 1, 2 };
    Character ch;
    CharacterStream stream;
    int steps = 0;
    int result = 0;
    FILE* f;
    u8* image;
    long size;
    memset(&ch, 0, sizeof ch);
    check(write_test_c3m(path, bones, 1, verts, 1, indices, 3, "t.t3x"),
          "stream: write fixture");

    check(character_stream_begin(&stream, &ch, path), "stream: begin");
    while (steps < 100000)
    {
        result = character_stream_step(&stream, 7);
        ++steps;
        if (result != 0)
            break;
    }
    check(result == 1, "stream: completes");
    check(steps > 2, "stream: more than one step");
    check(ch.vertex_count == 1 && ch.index_count == 3, "stream: parsed");
    check(!stream.active && stream.file == NULL && stream.data == NULL,
          "stream: released");

    /* Cancelling mid-load leaves the target empty and the file closed. */
    memset(&ch, 0, sizeof ch);
    check(character_stream_begin(&stream, &ch, path), "cancel: begin");
    check(character_stream_step(&stream, 11) == 0, "cancel: partial");
    character_stream_cancel(&stream);
    check(ch.vertex_count == 0 && ch.vertices == NULL, "cancel: target empty");
    check(!stream.active && stream.file == NULL, "cancel: released");
    check(character_load(&ch, path), "cancel: reload works");
    character_unload(&ch);

    /* The in-memory entry point parses the same bytes. */
    f = fopen(path, "rb");
    check(f != NULL, "memory: open fixture");
    if (!f)
        return;
    fseek(f, 0, SEEK_END);
    size = ftell(f);
    fseek(f, 0, SEEK_SET);
    image = (u8*)malloc((size_t)size);
    check(image != NULL, "memory: allocate");
    if (image && fread(image, 1, (size_t)size, f) == (size_t)size)
    {
        memset(&ch, 0, sizeof ch);
        check(character_load_memory(&ch, image, (size_t)size),
              "memory: parse");
        check(ch.vertex_count == 1, "memory: vertices");
        character_unload(&ch);
    }
    free(image);
    fclose(f);
}

int main(void)
{
    const char* path = "character_test.c3m";

    test_roles();
    test_bind_pose(path);
    test_arm_drop(path);
    test_walk_cycle(path);
    test_out_of_order(path);
    test_mesh_indices_are_rebased(path);
    test_influence_budget(path);
    test_rejects(path);
    test_chunked_stream(path);
    remove(path);

    printf("test_character: %d checks, %d failures\n", s_checks, s_failures);
    return s_failures == 0 ? 0 : 1;
}
