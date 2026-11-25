/* Skinned character meshes for placed actors.
 *
 * The world renderer draws static geometry straight from an F3M cell.  An actor
 * cannot work that way: its body is a skinned mesh whose vertices move with a
 * skeleton, so the runtime has to pose the bones and skin the vertices on the
 * CPU every frame before handing the result to the GPU.
 *
 * The asset is a C3M file (see docs/formats/C3M.md).  It carries the skeleton,
 * the bind-pose vertices and up to four bone influences per vertex, but no
 * animation: the pose is generated procedurally from the bone names, which is
 * what lets one asset serve every actor that wears the same outfit.
 *
 * The module is platform-neutral.  It never touches libctru or the renderer, so
 * the host tests can drive it with a synthetic skeleton.
 */
#ifndef FNVLOAD_CHARACTER_H
#define FNVLOAD_CHARACTER_H

#include <stdbool.h>
#include <stddef.h>
#include <stdio.h>

#include "pipboy_types.h"

#ifdef __cplusplus
extern "C" {
#endif

#define CHARACTER_MAX_BONES 96
/* An actor is not one mesh: the outfit, the head, the hair, the eyebrows, the
 * beard, both eyes and both hands are separate models with separate textures,
 * and each one is a draw call.  Twelve covers the worst case the converter
 * produces after it folds meshes that share a texture. */
#define CHARACTER_MAX_MESHES 12
/* Measured on the shipped Goodsprings/Khan/Powder-Ganger bodies: the largest
 * merged body is 10,854 vertices (securitron) and 40,644 indices; the biggest
 * human is 8,353 vertices.  The old 4096 ceiling rejected every human body, so
 * the whole actor had no mesh.  Both arrays are heap-allocated per loaded
 * body, so this raises validation headroom, not static memory: the worst case
 * is ~0.4 MiB per body and the LRU keeps at most eight. */
#define CHARACTER_MAX_VERTICES 16384
/* An actor with hair, eyes, a beard and hands is ~6200 triangles, which is
 * 18600 indices; the observed maximum is 40644.  Indices are u16, so 65535 is
 * the format ceiling. */
#define CHARACTER_MAX_INDICES 65535
#define CHARACTER_NAME_MAX 24
#define CHARACTER_PATH_MAX 64
#define CHARACTER_INFLUENCES 4
#define CHARACTER_UNUSED_BONE 0xFF

/* Mesh flags, matching c3m.py. */
#define CHARACTER_FLAG_ALPHA_BLEND 0x0001
#define CHARACTER_FLAG_ALPHA_TEST 0x0002
#define CHARACTER_FLAG_TWO_SIDED 0x0004
#define CHARACTER_FLAG_UNLIT 0x0008

typedef struct CharacterBone
{
    char name[CHARACTER_NAME_MAX];
    s16 parent;
    u16 role;                    /* CharacterRole, resolved once at load */
    float local[12];             /* bind pose, 3x4 row-major */
} CharacterBone;

typedef struct CharacterMesh
{
    u16 first_vertex;
    u16 vertex_count;
    u32 first_index;
    u32 index_count;
    u16 texture;
    u16 flags;
    float origin[3];
    float scale;
} CharacterMesh;

typedef struct CharacterVertex
{
    s16 pos[3];
    s16 pad;
    float uv[2];
    s8 normal[4];
    u8 bone[CHARACTER_INFLUENCES];
    u8 weight[CHARACTER_INFLUENCES];
} CharacterVertex;

/* Skinned output, byte-identical to F3mPackedVertex so the world shader can
 * draw it without a second program. */
typedef struct CharacterOutVertex
{
    s16 pos[3];
    s16 pad;
    float uv[2];
    s8 normal[4];
    s8 tangent[4];
} CharacterOutVertex;

typedef struct Character
{
    int bone_count;
    int mesh_count;
    int vertex_count;
    int index_count;
    int texture_count;
    CharacterBone bones[CHARACTER_MAX_BONES];
    CharacterMesh meshes[CHARACTER_MAX_MESHES];
    CharacterVertex* vertices;
    u16* indices;
    char textures[CHARACTER_MAX_MESHES][CHARACTER_PATH_MAX];
    float bounds_min[3];
    float bounds_max[3];
    /* Bone indices in hierarchy order: a parent always precedes its children.
     * The file's own order is not topological (an outfit lists ``Bip01 L Hand``
     * before ``Bip01 L Forearm``), so the poser walks this instead. */
    u16 order[CHARACTER_MAX_BONES];
    /* Bind-pose world matrices, resolved once at load. */
    float bind[CHARACTER_MAX_BONES][12];
    /* Skinning matrices for the current pose: ``bind`` pre-multiplied by the
     * accumulated procedural delta.  Identity in the bind pose. */
    float skin[CHARACTER_MAX_BONES][12];
    /* Rotation that turns the bind pose's T-pose arms into a relaxed A-pose,
     * measured from the bind pose at load time: [0] left, [1] right. */
    float arm_drop[2];
} Character;

/* Bone roles the procedural animation drives.  Resolved from the bone name at
 * load time so the per-frame code never compares strings. */
typedef enum CharacterRole
{
    CHARACTER_ROLE_NONE = 0,
    CHARACTER_ROLE_PELVIS,
    CHARACTER_ROLE_SPINE,
    CHARACTER_ROLE_CHEST,
    CHARACTER_ROLE_NECK,
    CHARACTER_ROLE_HEAD,
    CHARACTER_ROLE_CLAVICLE_L,
    CHARACTER_ROLE_CLAVICLE_R,
    CHARACTER_ROLE_UPPERARM_L,
    CHARACTER_ROLE_UPPERARM_R,
    CHARACTER_ROLE_FOREARM_L,
    CHARACTER_ROLE_FOREARM_R,
    CHARACTER_ROLE_THIGH_L,
    CHARACTER_ROLE_THIGH_R,
    CHARACTER_ROLE_CALF_L,
    CHARACTER_ROLE_CALF_R,
    CHARACTER_ROLE_FOOT_L,
    CHARACTER_ROLE_FOOT_R,
    CHARACTER_ROLE_TAIL,
    CHARACTER_ROLE_COUNT
} CharacterRole;

/* Map a bone name to a role.  Exposed for the tests. */
u16 character_role_for(const char* name);

/* Load a C3M into ``ch``.  Returns false and leaves ``ch`` empty on failure. */
bool character_load(Character* ch, const char* path);
/* Parse a complete C3M image already in memory.  Shared with the chunked
 * loader and the host tests. */
bool character_load_memory(Character* ch, const void* data, size_t size);
void character_unload(Character* ch);

/* Chunked load for the detail tier.  The file is read in caller-sized steps so
 * a dialogue transition does not spend one frame on the whole SD read; the
 * parse runs once when the last byte arrives. */
#define CHARACTER_STREAM_MAX_BYTES (2u * 1024u * 1024u)
typedef struct CharacterStream
{
    FILE* file;
    u8* data;
    size_t size;
    size_t read;
    Character* target;
    bool active;
    bool failed;
} CharacterStream;

bool character_stream_begin(CharacterStream* stream, Character* ch,
                            const char* path);
/* Reads up to ``budget`` bytes.  Returns 1 when the asset is loaded, 0 while
 * more data is needed, -1 on a read/parse/allocation failure. */
int character_stream_step(CharacterStream* stream, u32 budget);
/* Abort and free the partial buffer; the target is left empty. */
void character_stream_cancel(CharacterStream* stream);

/* Pose the skeleton and skin every vertex into ``out``.  ``max_influences``
 * caps how many bones a vertex blends (1..CHARACTER_INFLUENCES); the loader
 * sorts each vertex's influences by weight, so a reduced budget keeps the
 * dominant bones.  Distant actors use 2 and are indistinguishable.
 *
 * ``yaw`` is the actor's facing in radians, ``phase`` advances with distance
 * travelled (one full walk cycle per 2*pi), ``speed`` is 0..1 and ``moving``
 * selects the walk cycle over the idle breathing.  ``out`` must hold at least
 * ``ch->vertex_count`` entries; the return value is the number written. */
int character_pose(Character* ch, float yaw, float phase, float speed,
                   bool moving, CharacterOutVertex* out, int max_influences);

/* The skinning matrix of ``role`` for the current pose, or NULL.  It is the
 * bind-pose world matrix pre-multiplied by the procedural delta, so it maps a
 * bind-pose vertex straight to its posed position.  Used by the tests. */
const float* character_bone_pose(const Character* ch, u16 role);

#ifdef __cplusplus
}
#endif

#endif
