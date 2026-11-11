/* Material-key sorting for the F3M draw pass.
 *
 * PICA200 charges for every state change: a new shader program, a texture
 * bind, a TEV reconfiguration, a blend or cull change.  The renderer used to
 * submit meshes in cell order, so neighbouring draws rarely shared state.
 * This module builds a complete material key per mesh and produces a draw
 * order that groups equal keys, then counts the transitions that remain so
 * the win can be reported instead of assumed.
 *
 * The key covers the fields the optimization contract lists:
 *   shader variant, texture set, normal-map state, alpha-test state,
 *   blend state, culling state, TEV configuration, wrap/filter mode.
 *
 * Ordering rules:
 *   - the pass group (textured first, then water) is preserved, because the
 *     renderer relies on it for correct TEV and blending behaviour;
 *   - opaque meshes sort by material key, which is what removes state
 *     changes;
 *   - transparent meshes sort back-to-front by view depth, with the material
 *     key as a tie-break.  Sorting blended geometry by material alone would
 *     break the blend result, so depth stays the primary key there.
 *
 * The module is platform-neutral (pipboy_types.h only) so the ordering and
 * the transition accounting are unit tested on the host.
 */
#ifndef FNVLOAD_RENDER_SORT_H
#define FNVLOAD_RENDER_SORT_H

#include "pipboy_types.h"

#ifdef __cplusplus
extern "C" {
#endif

/* Shader variants the runtime can bind.  Keep in sync with the shader
 * manifest in docs/RENDERING.md. */
typedef enum F3mShaderVariant
{
    F3M_VARIANT_PLAIN = 0,   /* lit, no normal map */
    F3M_VARIANT_BUMP,        /* lit + normal map */
    F3M_VARIANT_DETAIL,      /* terrain detail stage */
    F3M_VARIANT_UNLIT,       /* emissive / water / glow */
    F3M_VARIANT_COUNT
} F3mShaderVariant;

/* One mesh as the sorter sees it.  ``texture`` and ``normal_texture`` are
 * opaque ids (the runtime passes the C3D_Tex pointer); 0 means "none". */
typedef struct F3mSortDesc
{
    u32 shader_variant;
    u32 texture;
    u32 normal_texture;
    u32 tev0;
    u32 tev1;
    u32 wrap_filter;
    u8 alpha_test;        /* 0 = disabled, otherwise the Gamebryo function */
    u8 alpha_threshold;
    u8 blend_src;
    u8 blend_dst;
    u8 cull;              /* 0 = none, 1 = back-face */
    u8 transparent;       /* blended pass membership */
    u8 water;             /* water sub-pass */
    u8 textured;          /* textured-first ordering */
    float depth;          /* view-space depth, used for transparent order */
} F3mSortDesc;

/* Transition counts for one draw order.  Each field counts how many times a
 * draw had to change that piece of state compared with the previous draw. */
typedef struct F3mSortTransitions
{
    int shader;
    int texture;
    int normal;
    int tev;
    int blend;
    int cull;
    int alpha;
    int wrap;
    int total;
} F3mSortTransitions;

/* Fill ``order`` with mesh indices in submission order.  ``order`` must hold
 * ``count`` entries.  The sort is stable: equal keys keep their input order,
 * so the result is deterministic for a given cell. */
void f3m_sort_build_order(const F3mSortDesc* descs, int count, int* order);

/* Count state transitions for an explicit order.  Pass the identity order
 * (0..count-1) to measure the unsorted baseline. */
void f3m_sort_count_transitions(const F3mSortDesc* descs, const int* order,
                                int count, F3mSortTransitions* out);

/* True when ``a`` must be submitted before ``b``.  Exposed for tests. */
bool f3m_sort_before(const F3mSortDesc* a, const F3mSortDesc* b);

#ifdef __cplusplus
}
#endif

#endif
