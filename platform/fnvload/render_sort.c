/* Material-key sorting: ordering rules and transition accounting.
 *
 * See render_sort.h for the contract.  No platform dependency, so the host
 * suite covers the ordering, the stability and the counters.
 */
#include "render_sort.h"

#include <string.h>

/* Pass group: textured batches first, then water before the rest of the
 * blended geometry.  Mirrors the loop nesting in f3m_draw_cell_pass(). */
static int group_of(const F3mSortDesc* d)
{
    return (d->textured ? 2 : 0) + (d->water ? 1 : 0);
}

/* Complete material key, compared field by field in the order the GPU pays
 * for it: program, then texture set, then TEV, then fixed-function state. */
static int key_compare(const F3mSortDesc* a, const F3mSortDesc* b)
{
    if (a->shader_variant != b->shader_variant)
        return a->shader_variant < b->shader_variant ? -1 : 1;
    if (a->texture != b->texture)
        return a->texture < b->texture ? -1 : 1;
    if (a->normal_texture != b->normal_texture)
        return a->normal_texture < b->normal_texture ? -1 : 1;
    if (a->tev0 != b->tev0)
        return a->tev0 < b->tev0 ? -1 : 1;
    if (a->tev1 != b->tev1)
        return a->tev1 < b->tev1 ? -1 : 1;
    if (a->wrap_filter != b->wrap_filter)
        return a->wrap_filter < b->wrap_filter ? -1 : 1;
    if (a->alpha_test != b->alpha_test)
        return a->alpha_test < b->alpha_test ? -1 : 1;
    if (a->alpha_threshold != b->alpha_threshold)
        return a->alpha_threshold < b->alpha_threshold ? -1 : 1;
    if (a->blend_src != b->blend_src)
        return a->blend_src < b->blend_src ? -1 : 1;
    if (a->blend_dst != b->blend_dst)
        return a->blend_dst < b->blend_dst ? -1 : 1;
    if (a->cull != b->cull)
        return a->cull < b->cull ? -1 : 1;
    return 0;
}

bool f3m_sort_before(const F3mSortDesc* a, const F3mSortDesc* b)
{
    if (!a || !b) return false;
    int ga = group_of(a);
    int gb = group_of(b);
    if (ga != gb)
        return ga > gb;
    if (a->transparent != b->transparent)
        return a->transparent < b->transparent;
    if (a->transparent)
    {
        /* Blended geometry must stay back-to-front; the material key only
         * breaks ties between meshes at the same depth. */
        if (a->depth != b->depth)
            return a->depth > b->depth;
    }
    return key_compare(a, b) < 0;
}

void f3m_sort_build_order(const F3mSortDesc* descs, int count, int* order)
{
    if (!descs || !order || count <= 0)
        return;
    for (int i = 0; i < count; ++i)
        order[i] = i;
    /* Stable insertion sort: a cell holds at most F3M_MAX_MESHES entries, so
     * the quadratic worst case is bounded and the result is deterministic. */
    for (int i = 1; i < count; ++i)
    {
        int current = order[i];
        int j = i - 1;
        while (j >= 0 && f3m_sort_before(&descs[current], &descs[order[j]]))
        {
            order[j + 1] = order[j];
            --j;
        }
        order[j + 1] = current;
    }
}

void f3m_sort_count_transitions(const F3mSortDesc* descs, const int* order,
                                int count, F3mSortTransitions* out)
{
    if (!out) return;
    memset(out, 0, sizeof *out);
    if (!descs || !order || count <= 0)
        return;
    /* The first draw always pays for the full state set; counting it keeps
     * the before/after comparison honest instead of hiding a constant. */
    out->shader = 1;
    out->texture = 1;
    out->normal = 1;
    out->tev = 1;
    out->blend = 1;
    out->cull = 1;
    out->alpha = 1;
    out->wrap = 1;
    for (int i = 1; i < count; ++i)
    {
        const F3mSortDesc* prev = &descs[order[i - 1]];
        const F3mSortDesc* cur = &descs[order[i]];
        if (prev->shader_variant != cur->shader_variant) ++out->shader;
        if (prev->texture != cur->texture) ++out->texture;
        if (prev->normal_texture != cur->normal_texture) ++out->normal;
        if (prev->tev0 != cur->tev0 || prev->tev1 != cur->tev1) ++out->tev;
        if (prev->blend_src != cur->blend_src ||
            prev->blend_dst != cur->blend_dst) ++out->blend;
        if (prev->cull != cur->cull) ++out->cull;
        if (prev->alpha_test != cur->alpha_test ||
            prev->alpha_threshold != cur->alpha_threshold) ++out->alpha;
        if (prev->wrap_filter != cur->wrap_filter) ++out->wrap;
    }
    out->total = out->shader + out->texture + out->normal + out->tev +
                 out->blend + out->cull + out->alpha + out->wrap;
}
