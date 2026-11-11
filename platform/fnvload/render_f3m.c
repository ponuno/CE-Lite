/* F3M1/F3M2 loading and citro3d drawing.
 *
 * Stage 5 split this out of render_test.c so the debug viewer and the game
 * share exactly the same GPU path.  F3M2 is a container: only metadata is
 * read up front, geometry is loaded per cell by stream.c or the debug viewer.
 */

#include <3ds.h>
#include <citro3d.h>
#include <tex3ds.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <math.h>

#include "plat.h"
#include "read_delay.h"
#include "render_f3m.h"
#include "meshview_shbin.h"
#include "event_log.h"

static F3mCell s_cells[F3M_MAX_CELLS];
static F3mCell s_active;
static int s_cell_count;
static bool s_streaming;
static char s_scene_path[512];
static char s_asset_root[512];
static u32 s_version = 5;   /* F3M file version: 1 has 8-float vertices */

static DVLB_s* s_dvlb;
static shaderProgram_s s_program;
static int s_uLoc_projection;
static int s_uLoc_modelView;
static int s_uLoc_tex1scale;
static int s_uLoc_posscale;
static int s_uLoc_origin;
static C3D_Mtx s_projection;
/* View matrix captured by f3m_camera_begin().  The physics debug draw needs
 * it to place world-space boxes without re-deriving the camera. */
static C3D_Mtx s_view;
static bool s_view_valid;
static C3D_LightEnv s_light_env;
static C3D_Light s_light;
static C3D_LightLut s_lut;

/* Sky dome: a UV sphere and a small vertical gradient generated at startup.
 * Fallout's real sky comes from WTHR records; the clear Mojave day is a close
 * enough default for the offline world and, unlike the clear colour, it
 * keeps looking like a world when terrain does not reach the horizon. */
#define SKY_SEGMENTS 24
#define SKY_RINGS 12
static C3D_Tex s_sky_tex;
static bool s_sky_ready;
static F3mVertex* s_sky_verts;
static u16* s_sky_indices;
static void* s_sky_block;
static int s_sky_vertex_count;
static int s_sky_index_count;
static int s_sky_upper_index_count;   /* rings 0..SKY_RINGS/2 (theta <= 90) */
static C3D_Tex* s_sky_game_tex;
static Tex3DS_Texture s_sky_game_t3x;
static C3D_FogLut s_fog_lut;
static void* s_cross_block;
/* Physics debug draw: a unit cube in [-1,1] with flat per-face normals. */
#define F3M_DEBUG_BOX_VERTS 24
#define F3M_DEBUG_BOX_INDICES 36
static void* s_debug_box_block;
static u16 s_debug_box_index_count;
/* Per-mesh frustum state, captured by f3m_camera_begin().  PICA has no
 * hardware vertex clipper: every mesh behind or beside the camera still
 * costs its full vertex load, so rejecting whole AABBs is a real win. */
static float s_cam_eye[3];
static float s_cam_fwd[3];
static float s_cam_right[3];
static float s_cam_up[3];
static float s_cam_tan_h;
static float s_cam_tan_v;
static float s_cam_far;
static bool s_cull_enabled;
static F3mStats s_stats;
/* nocull.txt: keep the old whole-cell-only culling for A/B measurements. */
static bool s_dbg_nocull;
/* nostate.txt: disable the redundant-state cache for A/B measurements. */
static bool s_dbg_nostate;
/* nodist.txt: keep small distant meshes that the distance filter drops. */
static bool s_dbg_nodist;
/* drawtrace.txt: log each submitted mesh (last line before a GPU hang). */
static bool s_dbg_drawtrace;
/* Debug: sdmc:/3ds/fnv/batchcolors.txt draws every mesh as one flat colour
 * (stable per mesh index) so a visual artefact can be traced to its batch. */
static bool s_batch_colors;
/* Extra debug switches (all opt-in files, for isolating render artefacts):
 *   notex.txt    - draw textured meshes as REPLACE(TEXTURE0), no lighting
 *   noalpha.txt  - force alpha test and blending off
 *   notrans.txt  - skip the transparent pass entirely */
static bool s_dbg_notex;
static bool s_dbg_noalpha;
static bool s_dbg_noatestblend;
static bool s_dbg_noatest;
static bool s_dbg_atest_opaque;
static bool s_dbg_nowater;
static bool s_dbg_noeffects;
static bool s_dbg_notrans_untex;
static bool s_dbg_all_opaque;
static bool s_dbg_notrans_big;
static bool s_dbg_big_meshes;
static bool s_dbg_notrans;
/* nomip.txt: sample only mip level 0.  Useful for telling a texture-content
 * artefact (visible at any distance) from a mip-chain artefact (only far). */
static bool s_dbg_nomip;
/* nocollect.txt: keep unused textures resident (streaming A/B only). */
static bool s_dbg_nocollect;
/* texrefs.txt: log texture cache refcount changes (streaming debugging). */
static bool s_dbg_texrefs;
/* loadtrace.txt: log every streaming-load phase (header, vertices, texture).
 * The last line then names the exact SD read that stalled on hardware. */
static bool s_dbg_loadtrace;
/* nodetail.txt / nonormal.txt: isolate a PICA hang to the terrain detail
 * TEV stage or to the bump-mapped path. */
static bool s_dbg_nodetail;
static bool s_dbg_nonormal;
/* nocloudsky.txt: draw only the procedural gradient dome, not the game's
 * compressed cloud plane. */
static bool s_dbg_nocloudsky;

void f3m_stats_reset(void)
{
    memset(&s_stats, 0, sizeof s_stats);
}

const F3mStats* f3m_stats(void)
{
    return &s_stats;
}

static bool debug_file(const char* name)
{
    char path[128];
    snprintf(path, sizeof path, "sdmc:/3ds/fnv/%s", name);
    FILE* f = fopen(path, "rb");
    if (!f) return false;
    fclose(f);
    return true;
}

static u32 batch_color(int index)
{
    /* Golden-ratio hue walk: neighbouring meshes get very different hues. */
    float h = (float)index * 0.61803398875f;
    h -= (float)(int)h;
    float s = 1.0f, v = 1.0f;
    int sector = (int)(h * 6.0f) % 6;
    float f = h * 6.0f - (float)sector;
    float p = v * (1.0f - s);
    float q = v * (1.0f - s * f);
    float t = v * (1.0f - s * (1.0f - f));
    float r = 0.0f, g = 0.0f, b = 0.0f;
    switch (sector)
    {
        case 0: r = v; g = t; b = p; break;
        case 1: r = q; g = v; b = p; break;
        case 2: r = p; g = v; b = t; break;
        case 3: r = p; g = q; b = v; break;
        case 4: r = t; g = p; b = v; break;
        default: r = v; g = p; b = q; break;
    }
    u8 ri = (u8)(r * 255.0f + 0.5f);
    u8 gi = (u8)(g * 255.0f + 0.5f);
    u8 bi = (u8)(b * 255.0f + 0.5f);
    /* TEV constants are ABGR. */
    return 0xFF000000u | ((u32)bi << 16) | ((u32)gi << 8) | ri;
}

static int s_cross_index_count;

/* Top-screen HUD batch.  Vertices match the F3M shader attributes (position,
 * UV, packed normal, packed tangent) but are only 28 bytes each.  The batch is
 * built once per frame and submitted as one draw per colour run, so the vertex
 * buffer is never overwritten while the GPU may still be reading it. */
typedef struct
{
    float position[3];
    float uv[2];
    s8 normal[4];
    s8 tangent[4];
} F3mUiVertex;

#define F3M_UI_MAX_QUADS 1024
#define F3M_UI_MAX_VERTS (F3M_UI_MAX_QUADS * 6)
#define F3M_UI_MAX_RUNS  96

typedef struct
{
    int first;
    int count;
    u32 color;
} F3mUiRun;

static F3mUiVertex* s_ui_verts;
static u16* s_ui_indices;
static F3mUiRun s_ui_runs[F3M_UI_MAX_RUNS];
static int s_ui_vert_count;
static int s_ui_run_count;
static u32 s_ui_color;
static bool s_ui_has_color;
static C3D_TexEnv* s_ui_env0;

/* Path-keyed texture cache shared by every resident cell.  A streamed world
 * repeats the same wall/terrain textures in neighbouring cells; importing a
 * .t3x once keeps the linear heap flat and avoids SD reads on every swap. */
#define F3M_TEX_CACHE_MAX 256
typedef struct
{
    char key[512];
    C3D_Tex* tex;
    Tex3DS_Texture t3x;
    int refs;
    bool failed;
    bool on_vram;
    size_t bytes;
} F3mTexEntry;
static F3mTexEntry s_tex_cache[F3M_TEX_CACHE_MAX];
static int s_tex_cache_count;
/* Keep a slice of VRAM free for the render target/depth and for the next
 * texture.  The 3DS has 6 MiB of VRAM; five full Goodsprings cells otherwise
 * consume almost all of it, and allocations at that point are where the
 * emulator's Vulkan backend becomes unstable. */
#define F3M_TEX_VRAM_BUDGET  (4u * 1024u * 1024u)
#define F3M_TEX_VRAM_RESERVE (768u * 1024u)
static size_t s_tex_vram_bytes;
static size_t s_tex_linear_bytes;
/* Frees are deferred until the next draw, which happens after
 * C3D_FrameBegin(SYNCDRAW) has waited for the previous frame. */
static bool s_collect_pending;
/* Streamed cell geometry has the same lifetime rule as textures: unloads run
 * before C3D_FrameBegin(SYNCDRAW), while the GPU may still be reading the
 * previous frame's vertex/index buffers.  linearFree() would hand that memory
 * straight to the next cell, so only queue it here and release it at the same
 * safe point as the textures. */
#define F3M_DEFERRED_FREE_MAX 4096
static void* s_deferred_free[F3M_DEFERRED_FREE_MAX];
static int s_deferred_free_count;

static void defer_linear_free(void* ptr)
{
    if (!ptr) return;
    if (s_deferred_free_count < F3M_DEFERRED_FREE_MAX)
    {
        s_deferred_free[s_deferred_free_count++] = ptr;
        return;
    }
    /* Should not happen with the 5-cell ring, but never let the queue grow
     * into an overflow: leak one block rather than free memory the GPU may
     * still be reading. */
    plat_log("render: deferred free queue full; leaking %p\n", ptr);
}

static void flush_deferred_frees(void)
{
    for (int i = 0; i < s_deferred_free_count; ++i)
        linearFree(s_deferred_free[i]);
    s_deferred_free_count = 0;
}

int f3m_deferred_free_count(void)
{
    return s_deferred_free_count;
}

static void release_texture_slot(int slot)
{
    if (slot < 0 || slot >= s_tex_cache_count) return;
    F3mTexEntry* entry = &s_tex_cache[slot];
    if (entry->refs > 0) --entry->refs;
    if (s_dbg_texrefs)
        plat_log("render: texref - %d -> %d %s\n", slot, entry->refs,
                 entry->key);
}

int f3m_texture_cache_count(void)
{
    int n = 0;
    for (int i = 0; i < s_tex_cache_count; ++i)
        if (s_tex_cache[i].t3x && !s_tex_cache[i].failed) ++n;
    return n;
}

void f3m_texture_cache_bytes(size_t* vram, size_t* linear)
{
    if (vram) *vram = s_tex_vram_bytes;
    if (linear) *linear = s_tex_linear_bytes;
}

static void free_texture_entry(F3mTexEntry* entry)
{
    if (entry->t3x) Tex3DS_TextureFree(entry->t3x);
    if (entry->tex)
    {
        if (entry->tex->data) C3D_TexDelete(entry->tex);
        free(entry->tex);
    }
    if (entry->bytes)
    {
        if (entry->on_vram)
            s_tex_vram_bytes = s_tex_vram_bytes > entry->bytes
                             ? s_tex_vram_bytes - entry->bytes : 0;
        else
            s_tex_linear_bytes = s_tex_linear_bytes > entry->bytes
                               ? s_tex_linear_bytes - entry->bytes : 0;
    }
    memset(entry, 0, sizeof *entry);
}

void f3m_texture_cache_clear(void)
{
    /* Never wait for VBlank here: on shutdown the loop has already exited
     * and the console may be in the power menu, where C3D_FrameSync would
     * block forever.  Process teardown releases the GPU resources. */
    s_collect_pending = false;
    for (int i = 0; i < s_tex_cache_count; ++i)
        free_texture_entry(&s_tex_cache[i]);
    s_tex_cache_count = 0;
    s_tex_vram_bytes = 0;
    s_tex_linear_bytes = 0;
}

int f3m_texture_cache_collect(void)
{
    if (s_dbg_nocollect) return 0;
    /* Cells come and go all the time while streaming.  Keep only textures a
     * resident cell still references: an unused entry otherwise pins its
     * VRAM/linear block until the cache is full. */
    int unused = 0;
    for (int i = 0; i < s_tex_cache_count; ++i)
        if (s_tex_cache[i].key[0] && s_tex_cache[i].refs == 0) ++unused;
    if (!unused) return 0;
    int freed = 0;
    size_t bytes = 0;
    for (int i = 0; i < s_tex_cache_count; ++i)
    {
        F3mTexEntry* entry = &s_tex_cache[i];
        if (!entry->key[0] || entry->refs > 0) continue;
        if (entry->tex) bytes += C3D_TexCalcTotalSize(entry->tex->size,
                                                      entry->tex->maxLevel);
        if (s_dbg_texrefs)
            plat_log("render: texture cache free %s\n", entry->key);
        free_texture_entry(entry);
        ++freed;
    }
    if (freed)
    {
        plat_log("render: texture cache collect %d (%u KiB), vram free %u KiB, "
                 "linear free %u KiB\n", freed, (unsigned)(bytes >> 10),
                 (unsigned)(vramSpaceFree() >> 10),
                 (unsigned)(linearSpaceFree() >> 10));
        event_log_write(EVT_GPU,
                        "event=texture_collect freed=%d bytes=%u entries=%d "
                        "cache_vram=%u cache_linear=%u vram_free=%u "
                        "linear_free=%u",
                        freed, (unsigned)bytes, f3m_texture_cache_count(),
                        (unsigned)s_tex_vram_bytes,
                        (unsigned)s_tex_linear_bytes,
                        (unsigned)vramSpaceFree(),
                        (unsigned)linearSpaceFree());
    }
    return freed;
}

/* Reuse an empty slot first, then grow the table, then evict a texture the
 * resident cells no longer reference. */
static int alloc_texture_slot(void)
{
    for (int i = 0; i < s_tex_cache_count; ++i)
        if (!s_tex_cache[i].key[0])
            return i;
    if (s_tex_cache_count < F3M_TEX_CACHE_MAX)
        return s_tex_cache_count++;
    for (int i = 0; i < s_tex_cache_count; ++i)
        if (s_tex_cache[i].refs == 0)
        {
            free_texture_entry(&s_tex_cache[i]);
            return i;
        }
    return -1;
}

static int find_texture(const char* key)
{
    for (int i = 0; i < s_tex_cache_count; ++i)
        if (s_tex_cache[i].key[0] && !strcmp(s_tex_cache[i].key, key))
            return i;
    return -1;
}


static bool read_exact(FILE* f, void* out, size_t size)
{
    return fread(out, 1, size, f) == size;
}

/* Bytes of GPU vertex/index storage a cell currently owns. */
static size_t cell_gpu_bytes(const F3mCell* c)
{
    size_t bytes = 0;
    int count = c ? c->mesh_count : 0;
    if (count < 0) count = 0;
    if (count > F3M_MAX_MESHES) count = F3M_MAX_MESHES;
    for (int i = 0; i < count; ++i)
    {
        const F3mMesh* m = &c->meshes[i];
        bytes += (size_t)m->vertex_count * m->vertex_stride;
        bytes += (size_t)m->index_count * sizeof(u16);
    }
    return bytes;
}

/* Optional camera.txt for a single F3M1 scene: "x y z yaw_deg pitch_deg". */
static bool read_camera(const char* asset_root, float eye[3], float* yaw,
                        float* pitch)
{
    char path[640];
    snprintf(path, sizeof path, "%scamera.txt", asset_root);
    FILE* f = fopen(path, "rb");
    if (!f) return false;
    float x, y, z, a, b;
    int n = fscanf(f, "%f %f %f %f %f", &x, &y, &z, &a, &b);
    fclose(f);
    if (n != 5)
    {
        plat_log("render: %s must contain x y z yaw pitch\n", path);
        return false;
    }
    eye[0] = x; eye[1] = y; eye[2] = z;
    *yaw = a;
    *pitch = b;
    return true;
}

static Tex3DS_Texture load_texture(const char* asset_root, const char* rel,
                                   C3D_Tex** tex, bool* has, s16* slot_out)
{
    *has = false;
    *tex = NULL;
    *slot_out = -1;
    char full[512];
    snprintf(full, sizeof full, "%s%s", asset_root, rel);
    int slot = find_texture(full);
    if (slot >= 0)
    {
        F3mTexEntry* entry = &s_tex_cache[slot];
        if (entry->failed || !entry->tex) return NULL;
        ++entry->refs;
        if (s_dbg_texrefs)
            plat_log("render: texref + %d -> %d %s\n", slot, entry->refs, full);
        *tex = entry->tex;
        *has = true;
        *slot_out = (s16)slot;
        return entry->t3x;
    }
    slot = alloc_texture_slot();
    if (slot < 0)
    {
        plat_log("render: texture cache full (%d in use), dropping %s\n",
                 s_tex_cache_count, full);
        return NULL;
    }
    F3mTexEntry* entry = &s_tex_cache[slot];
    memset(entry, 0, sizeof *entry);
    snprintf(entry->key, sizeof entry->key, "%s", full);
    entry->tex = (C3D_Tex*)calloc(1, sizeof(C3D_Tex));
    if (!entry->tex) return NULL;
    void* data = NULL;
    size_t size = 0;
    unsigned long long import_start = os_ticks();
    if (!read_file_delayed(full, &data, &size))
    {
        plat_log("render: texture missing: %s\n", full);
        entry->failed = true;
        return NULL;
    }
    /* Exteriors repeat the same wall/terrain textures in every cell.  PICA
     * samples ETC1 straight out of VRAM, so keeping them there leaves the
     * 12 MiB linear heap to streamed mesh data.  VRAM is a separate 6 MiB
     * pool; keep a budget for the render target/depth and for the next
     * texture, and fall back to linear memory before the pool is full.  The
     * .t3x is read via read_file_delayed() so the optional test latency
     * applies to textures too. */
    bool try_vram = true;
#ifdef __3DS__
    /* The .t3x payload is already the compressed image data, so its size is a
     * good upper-bound estimate of the VRAM block. */
    if (s_tex_vram_bytes + size + 8192u > F3M_TEX_VRAM_BUDGET ||
        vramSpaceFree() < F3M_TEX_VRAM_RESERVE + size + 8192u)
        try_vram = false;
#endif
    bool on_vram = try_vram;
    Tex3DS_Texture t3x = Tex3DS_TextureImport(data, size, entry->tex, NULL,
                                              try_vram);
    if (!t3x && try_vram)
    {
        memset(entry->tex, 0, sizeof *entry->tex);
        on_vram = false;
        t3x = Tex3DS_TextureImport(data, size, entry->tex, NULL, false);
    }
    free(data);
    if (!t3x)
    {
        plat_log("render: texture import failed: %s\n", full);
        entry->failed = true;
        return NULL;
    }
    entry->t3x = t3x;
    entry->refs = 1;
    entry->on_vram = on_vram;
    /* Account for the allocated block before maxLevel is clamped for the
     * no-mipmap path below; otherwise mipmapped textures are undercounted. */
    entry->bytes = C3D_TexCalcTotalSize(entry->tex->size, entry->tex->maxLevel);
    if (on_vram)
        s_tex_vram_bytes += entry->bytes;
    else
        s_tex_linear_bytes += entry->bytes;
    event_log_write(EVT_GPU,
                    "event=texture_import path=%s w=%u h=%u fmt=%d bytes=%u "
                    "where=%s cache_vram=%u cache_linear=%u vram_free=%u "
                    "linear_free=%u",
                    rel, (unsigned)entry->tex->width,
                    (unsigned)entry->tex->height, (int)entry->tex->fmt,
                    (unsigned)entry->bytes, on_vram ? "vram" : "linear",
                    (unsigned)s_tex_vram_bytes,
                    (unsigned)s_tex_linear_bytes,
                    (unsigned)vramSpaceFree(),
                    (unsigned)linearSpaceFree());
    unsigned long long freq = os_tick_freq();
    if (freq)
    {
        float ms = (float)((double)(os_ticks() - import_start) * 1000.0 /
                           (double)freq);
        if (ms >= 40.0f)
            plat_log("render: slow texture %s: %.0f ms\n", rel, ms);
    }
    *tex = entry->tex;
    *has = true;
    *slot_out = (s16)slot;
    plat_log("render: texture %s %ux%u fmt %d (%u KiB, %s, vram free %u KiB)\n",
             rel, (unsigned)entry->tex->width, (unsigned)entry->tex->height,
             (int)entry->tex->fmt,
             (unsigned)(C3D_TexCalcTotalSize(entry->tex->size,
                                             entry->tex->maxLevel) >> 10),
             on_vram ? "vram" : "linear",
             (unsigned)(vramSpaceFree() >> 10));
    C3D_TexSetFilter(entry->tex, GPU_LINEAR, GPU_LINEAR);
    C3D_TexSetFilterMipmap(entry->tex, GPU_LINEAR);
    if (s_dbg_nomip)
    {
        entry->tex->maxLevel = 0;
        entry->tex->minLevel = 0;
    }
    /* Terrain/water UVs tile across cells; Gamebryo textures wrap by default. */
    C3D_TexSetWrap(entry->tex, GPU_REPEAT, GPU_REPEAT);
    return t3x;
}

/* Gamebryo NiAlphaProperty test function -> PICA200 comparison. */
static GPU_TESTFUNC alpha_test_func(u8 func)
{
    /* Gamebryo TestFunction: ALWAYS, LESS, EQUAL, LESSEQUAL,
     * GREATER, NOTEQUAL, GEQUAL, NEVER. */
    static const GPU_TESTFUNC map[8] =
    {
        GPU_ALWAYS, GPU_LESS, GPU_EQUAL, GPU_LEQUAL,
        GPU_GREATER, GPU_NOTEQUAL, GPU_GEQUAL, GPU_NEVER,
    };
    return map[func & 7];
}

/* Gamebryo AlphaFunction -> PICA200 blend factor. */
static GPU_BLENDFACTOR blend_factor(u8 func)
{
    static const GPU_BLENDFACTOR map[11] =
    {
        GPU_ONE, GPU_ZERO, GPU_SRC_COLOR, GPU_ONE_MINUS_SRC_COLOR,
        GPU_DST_COLOR, GPU_ONE_MINUS_DST_COLOR, GPU_SRC_ALPHA,
        GPU_ONE_MINUS_SRC_ALPHA, GPU_DST_ALPHA, GPU_ONE_MINUS_DST_ALPHA,
        GPU_SRC_ALPHA_SATURATE,
    };
    return func < 11 ? map[func] : GPU_ONE;
}

static void fallback_tangent(float tangent[3], const float n[3])
{
    /* Any vector perpendicular to the interpolated normal is enough for the
     * shader's Gram-Schmidt step; v1 files have no tangents at all. */
    if (fabsf(n[0]) < 0.9f) { tangent[0] = 1.0f; tangent[1] = 0.0f; }
    else                    { tangent[0] = 0.0f; tangent[1] = 1.0f; }
    tangent[2] = 0.0f;
}

/* Authored _lod.nif meshes sometimes ship without normals, and a zero
 * normal/tangent makes the quaternion code produce NaN — PICA200 hangs on
 * that.  Repair packed vertices once at load time. */
static void fix_packed_vectors(void* vertices, u32 count, bool v5)
{
    for (u32 i = 0; i < count; ++i)
    {
        s8* n;
        s8* t;
        if (v5)
        {
            F3mPacked5Vertex* v = &((F3mPacked5Vertex*)vertices)[i];
            n = v->normal;
            t = v->tangent;
        }
        else
        {
            F3mPackedVertex* v = &((F3mPackedVertex*)vertices)[i];
            n = v->normal;
            t = v->tangent;
        }
        if (n[0] == 0 && n[1] == 0 && n[2] == 0)
        {
            n[0] = 0; n[1] = 0; n[2] = 127;
        }
        n[3] = 127;
        if (t[0] == 0 && t[1] == 0 && t[2] == 0)
        {
            const float nx = (float)n[0], ny = (float)n[1], nz = (float)n[2];
            float tx, ty, tz;
            if (fabsf(nz) < 0.9f * 127.0f)
            {
                tx = -ny; ty = nx; tz = 0.0f;
            }
            else
            {
                tx = 0.0f; ty = 127.0f; tz = 0.0f;
            }
            float len = sqrtf(tx * tx + ty * ty + tz * tz);
            if (len < 1e-6f) { tx = 127.0f; ty = 0.0f; tz = 0.0f; len = 127.0f; }
            t[0] = (s8)lrintf(tx * 127.0f / len);
            t[1] = (s8)lrintf(ty * 127.0f / len);
            t[2] = (s8)lrintf(tz * 127.0f / len);
        }
        t[3] = 127;
    }
}

static bool load_mesh(FILE* f, F3mMesh* m, const char* asset_root,
                      const char* label, int index)
{
    u32 tex_len, normal_len = 0, flags = 0;
    float color[4];
    float origin[3] = { 0.0f, 0.0f, 0.0f };
    float qscale = 0.0f;
    m->tex_slot = -1;
    m->normal_slot = -1;
    if (s_dbg_loadtrace)
        plat_log("render: load mesh %d begin (%s)\n", index, label);
    if (!read_exact(f, &m->vertex_count, 4) ||
        !read_exact(f, &m->index_count, 4) ||
        !read_exact(f, color, sizeof color))
        return false;
    if (s_version >= 2)
    {
        if (!read_exact(f, &flags, 4) ||
            !read_exact(f, &tex_len, 4) ||
            !read_exact(f, &normal_len, 4))
            return false;
        if (s_version >= 5 &&
            (!read_exact(f, origin, sizeof origin) ||
             !read_exact(f, &qscale, 4)))
            return false;
    }
    else if (!read_exact(f, &tex_len, 4))
        return false;

    m->alpha = color[3];
    {
        u32 r = (u32)(fminf(fmaxf(color[0], 0.0f), 1.0f) * 255.0f + 0.5f);
        u32 g = (u32)(fminf(fmaxf(color[1], 0.0f), 1.0f) * 255.0f + 0.5f);
        u32 b = (u32)(fminf(fmaxf(color[2], 0.0f), 1.0f) * 255.0f + 0.5f);
        /* TEV constant colours are ABGR (the 3DS register layout). */
        m->tint = r | (g << 8) | (b << 16);
    }
    m->unlit = (flags & F3M_FLAG_UNLIT) != 0;
    m->alpha_test = (flags & F3M_FLAG_ALPHA_TEST) != 0;
    m->two_sided = (flags & F3M_FLAG_TWO_SIDED) != 0;
    m->water = (flags & F3M_FLAG_WATER) != 0;
    m->detail = (flags & F3M_FLAG_DETAIL) != 0;
    /* Version 3 marks the blended pass explicitly.  Older files only have the
     * alpha value, so keep their historical "alpha < 1 = blended" reading;
     * a v3 cut-out carries alpha-test with alpha 1.0 and stays opaque. */
    {
        bool blend_flag = (flags & F3M_FLAG_ALPHA_BLEND) != 0;
        m->transparent = m->alpha < 0.999f &&
                         (s_version >= 3 ? blend_flag : true);
    }
    m->alpha_threshold = (u8)((flags >> F3M_ALPHA_SHIFT) & 0xFF);
    {
        u8 raw = (u8)((flags >> F3M_ALPHA_FUNC_SHIFT) & F3M_ALPHA_FUNC_MASK);
        /* Older v2 files stored 0 here; they all used GREATER. */
        m->alpha_func = raw ? (u8)((raw - 1) & 7) : 4;
    }
    {
        u8 src = (u8)((flags >> F3M_BLEND_SRC_SHIFT) & F3M_BLEND_MASK);
        u8 dst = (u8)((flags >> F3M_BLEND_DST_SHIFT) & F3M_BLEND_MASK);
        m->blend_src = src ? (u8)(src - 1) : 6;
        m->blend_dst = dst ? (u8)(dst - 1) : 7;
    }

    char* texpath = NULL;
    char* nrmpath = NULL;
    if (tex_len)
    {
        texpath = (char*)malloc(tex_len + 1);
        if (!texpath || !read_exact(f, texpath, tex_len))
        {
            free(texpath);
            return false;
        }
        texpath[tex_len] = 0;
    }
    if (normal_len)
    {
        nrmpath = (char*)malloc(normal_len + 1);
        if (!nrmpath || !read_exact(f, nrmpath, normal_len))
        {
            free(texpath);
            free(nrmpath);
            return false;
        }
        nrmpath[normal_len] = 0;
    }

    if (s_dbg_loadtrace)
        plat_log("render: load mesh %d header: %u verts, %u tris, tex '%s'\n",
                 index, (unsigned)m->vertex_count,
                 (unsigned)(m->index_count / 3), texpath ? texpath : "");
    m->packed = s_version >= 4;
    m->quantized = s_version >= 5 && qscale > 0.0f;
    m->vertex_stride = m->quantized ? (u32)sizeof(F3mPacked5Vertex)
                     : m->packed    ? (u32)sizeof(F3mPackedVertex)
                                    : (u32)sizeof(F3mVertex);
    m->origin[0] = origin[0];
    m->origin[1] = origin[1];
    m->origin[2] = origin[2];
    /* PICA does not normalise integer attributes: the shader receives the raw
     * int16/int8 value as a float (Citra/Azahar implement it the same way).
     * The vertex shader multiplies positions by 1/scale and then adds origin;
     * normals/tangents are normalised by the shader itself. */
    m->pos_scale = m->quantized ? 1.0f / qscale : 1.0f;
    size_t vertex_bytes = (size_t)m->vertex_count * m->vertex_stride;
    m->vertices = linearAlloc(vertex_bytes);
    m->indices = (u16*)linearAlloc(m->index_count * sizeof(u16));
    if (!m->vertices || !m->indices || m->vertex_count == 0 || m->index_count == 0)
    {
        free(texpath);
        free(nrmpath);
        return false;
    }
    if (m->packed)
    {
        if (!read_exact(f, m->vertices, vertex_bytes))
        {
            free(texpath);
            free(nrmpath);
            return false;
        }
        fix_packed_vectors(m->vertices, m->vertex_count, m->quantized);
    }
    else if (s_version >= 2)
    {
        F3mVertex* verts = (F3mVertex*)m->vertices;
        if (!read_exact(f, verts, vertex_bytes))
        {
            free(texpath);
            free(nrmpath);
            return false;
        }
        for (u32 i = 0; i < m->vertex_count; ++i)
        {
            float* t = verts[i].tangent;
            if (t[0] == 0.0f && t[1] == 0.0f && t[2] == 0.0f)
                fallback_tangent(t, verts[i].normal);
        }
    }
    else
    {
        /* v1: position[3], uv[2], normal[3] only. */
        F3mVertex* verts = (F3mVertex*)m->vertices;
        for (u32 i = 0; i < m->vertex_count; ++i)
        {
            float v[8];
            if (!read_exact(f, v, sizeof v))
            {
                free(texpath);
                free(nrmpath);
                return false;
            }
            F3mVertex* out = &verts[i];
            out->position[0] = v[0]; out->position[1] = v[1]; out->position[2] = v[2];
            out->uv[0] = v[3]; out->uv[1] = v[4];
            out->normal[0] = v[5]; out->normal[1] = v[6]; out->normal[2] = v[7];
            fallback_tangent(out->tangent, out->normal);
        }
    }
    /* Bounds for the per-mesh frustum test.  The scan is free compared to the
     * SD read and avoids storing them in the file format. */
    m->min[0] = m->min[1] = m->min[2] = 1e30f;
    m->max[0] = m->max[1] = m->max[2] = -1e30f;
    for (u32 i = 0; i < m->vertex_count; ++i)
    {
        float p[3];
        if (m->quantized)
        {
            const F3mPacked5Vertex* v = &((const F3mPacked5Vertex*)m->vertices)[i];
            p[0] = (float)v->position[0] / qscale + origin[0];
            p[1] = (float)v->position[1] / qscale + origin[1];
            p[2] = (float)v->position[2] / qscale + origin[2];
        }
        else if (m->packed)
            memcpy(p, ((const F3mPackedVertex*)m->vertices)[i].position,
                   sizeof p);
        else
            memcpy(p, ((const F3mVertex*)m->vertices)[i].position, sizeof p);
        for (int k = 0; k < 3; ++k)
        {
            if (p[k] < m->min[k]) m->min[k] = p[k];
            if (p[k] > m->max[k]) m->max[k] = p[k];
        }
    }
    if (!read_exact(f, m->indices, m->index_count * sizeof(u16)))
    {
        free(texpath);
        free(nrmpath);
        return false;
    }
    GSPGPU_FlushDataCache(m->vertices, vertex_bytes);
    GSPGPU_FlushDataCache(m->indices, m->index_count * sizeof(u16));
    if (s_dbg_loadtrace)
        plat_log("render: load mesh %d geometry done\n", index);

    if (texpath)
    {
        if (s_dbg_loadtrace)
            plat_log("render: load mesh %d texture begin\n", index);
        m->tex3ds = load_texture(asset_root, texpath, &m->tex,
                                 &m->has_texture, &m->tex_slot);
        /* The mesh references a diffuse map but the import failed (VRAM and
         * linear both full, or a missing .t3x).  Drawing it with the material
         * tint (usually black for converted Gamebryo statics) turns the cell
         * into a black hole.  A neutral grey keeps the silhouette readable
         * and makes the failure obvious in the log instead of in the scene. */
        if (!m->has_texture)
            m->tint = 0x00808080u;
    }
    if (nrmpath)
        m->normal_tex3ds = load_texture(asset_root, nrmpath, &m->normal_tex,
                                        &m->has_normal, &m->normal_slot);
    if (s_dbg_loadtrace)
        plat_log("render: load mesh %d texture done\n", index);
    free(texpath);
    free(nrmpath);

    plat_log("render: %s mesh %d: %u verts, %u tris%s%s%s%s%s, alpha %.2f\n",
             label, index, (unsigned)m->vertex_count,
             (unsigned)(m->index_count / 3),
             m->has_texture ? ", textured" : ", untextured",
             m->has_normal ? ", normal-mapped" : "",
             m->unlit ? ", unlit" : "",
             m->alpha_test ? ", alpha-test" : "",
             m->transparent ? ", transparent" : "", m->alpha);
    if (s_batch_colors)
        plat_log("render: batch %s mesh %d colour %08X\n",
                 label, index, (unsigned)batch_color(index));
    return true;
}

static void init_cell_slots(F3mCell* c)
{
    for (int i = 0; i < F3M_MAX_MESHES; ++i)
    {
        c->meshes[i].tex_slot = -1;
        c->meshes[i].normal_slot = -1;
    }
}

static void free_meshes(F3mCell* c)
{
    /* Only the meshes this cell actually loaded.  A zeroed F3mCell has
     * tex_slot == 0 in every entry (not -1), so walking all F3M_MAX_MESHES
     * would release slot 0 160 times and corrupt the shared cache refcounts
     * whenever a fresh LOD/cell slot is reloaded. */
    int count = c->mesh_count;
    if (count < 0) count = 0;
    if (count > F3M_MAX_MESHES) count = F3M_MAX_MESHES;
    for (int i = 0; i < count; ++i)
    {
        F3mMesh* m = &c->meshes[i];
        if (s_dbg_texrefs && (m->tex_slot >= 0 || m->normal_slot >= 0))
            plat_log("render: texref mesh '%s'[%d] tex %d nrm %d\n",
                     c->name, i, m->tex_slot, m->normal_slot);
        if (m->tex_slot >= 0) release_texture_slot(m->tex_slot);
        if (m->normal_slot >= 0) release_texture_slot(m->normal_slot);
        m->tex_slot = -1;
        m->normal_slot = -1;
        /* The GPU may still be reading these buffers from the previous
         * frame; release them only after the next SYNCDRAW. */
        if (m->vertices) defer_linear_free(m->vertices);
        if (m->indices) defer_linear_free(m->indices);
        m->vertices = NULL;
        m->indices = NULL;
    }
    memset(c->meshes, 0, sizeof c->meshes);
    init_cell_slots(c);
    c->mesh_count = 0;
}

static bool skip_mesh(FILE* f)
{
    u32 vertex_count, index_count, tex_len, normal_len = 0, flags;
    float color[4];
    if (!read_exact(f, &vertex_count, 4) ||
        !read_exact(f, &index_count, 4) ||
        !read_exact(f, color, sizeof color))
        return false;
    if (s_version >= 2)
    {
        if (!read_exact(f, &flags, 4) ||
            !read_exact(f, &tex_len, 4) ||
            !read_exact(f, &normal_len, 4))
            return false;
        if (s_version >= 5)
        {
            float origin[3], qscale;
            if (!read_exact(f, origin, sizeof origin) ||
                !read_exact(f, &qscale, 4))
                return false;
        }
    }
    else if (!read_exact(f, &tex_len, 4))
        return false;
    long vertex_size = (s_version >= 5)
        ? (long)sizeof(F3mPacked5Vertex)
        : (s_version >= 4) ? (long)sizeof(F3mPackedVertex)
                           : (s_version >= 2) ? (long)sizeof(F3mVertex)
                                             : 8L * (long)sizeof(float);
    long skip = (long)tex_len + (long)normal_len +
                (long)vertex_count * vertex_size + (long)index_count * 2L;
    return fseek(f, skip, SEEK_CUR) == 0;
}

static bool load_f3m1(FILE* f, const char* path)
{
    char magic[4];
    u32 version, count;
    F3mCell* c = &s_cells[0];
    memset(c, 0, sizeof *c);
    init_cell_slots(c);
    snprintf(c->name, sizeof c->name, "cell");
    if (!read_exact(f, magic, 4) || memcmp(magic, "F3M1", 4) ||
        !read_exact(f, &version, 4) || (version < 1 || version > 5) ||
        !read_exact(f, &count, 4) || count > F3M_MAX_MESHES ||
        !read_exact(f, c->min, sizeof c->min) ||
        !read_exact(f, c->max, sizeof c->max))
    {
        plat_log("render: %s is not a valid F3M1 scene\n", path);
        return false;
    }
    s_version = version;
    c->offset = ftell(f);
    c->mesh_count = (int)count;
    c->version = version;
    snprintf(c->path, sizeof c->path, "%s", path);
    s_streaming = false;
    float eye[3], yaw, pitch;
    if (read_camera(s_asset_root, eye, &yaw, &pitch))
    {
        c->has_camera = true;
        c->eye[0] = eye[0]; c->eye[1] = eye[1]; c->eye[2] = eye[2];
        c->yaw = yaw;
        c->pitch = pitch;
    }
    s_cell_count = 1;
    return count > 0;
}

static bool load_f3m2(FILE* f, const char* path)
{
    char magic[4];
    u32 version, count;
    if (!read_exact(f, magic, 4) || memcmp(magic, "F3M2", 4) ||
        !read_exact(f, &version, 4) || (version < 1 || version > 5) ||
        !read_exact(f, &count, 4) || count > F3M_MAX_CELLS || count == 0)
    {
        plat_log("render: %s is not a valid F3M2 scene\n", path);
        return false;
    }
    s_version = version;
    s_streaming = false;
    for (u32 ci = 0; ci < count; ++ci)
    {
        F3mCell* c = &s_cells[ci];
        memset(c, 0, sizeof *c);
        init_cell_slots(c);
        u32 name_len, mesh_count;
        float min[3], max[3], eye[3], yaw, pitch;
        if (!read_exact(f, &name_len, 4) ||
            !read_exact(f, min, sizeof min) ||
            !read_exact(f, max, sizeof max) ||
            !read_exact(f, eye, sizeof eye) ||
            !read_exact(f, &yaw, 4) ||
            !read_exact(f, &pitch, 4) ||
            !read_exact(f, &mesh_count, 4) ||
            mesh_count > F3M_MAX_MESHES || name_len >= sizeof c->name)
            return false;
        if (!read_exact(f, c->name, name_len))
            return false;
        c->name[name_len] = 0;
        c->is_cell = sscanf(c->name, "cell_%d_%d", &c->grid_x, &c->grid_y) == 2;
        c->is_lod = strcmp(c->name, "lod") == 0;
        if (c->is_cell || c->is_lod)
            s_streaming = true;
        memcpy(c->min, min, sizeof min);
        memcpy(c->max, max, sizeof max);
        memcpy(c->eye, eye, sizeof eye);
        c->yaw = yaw;
        c->pitch = pitch;
        c->has_camera = true;
        c->mesh_count = (int)mesh_count;
        c->offset = ftell(f);
        c->version = version;
        snprintf(c->path, sizeof c->path, "%s", path);
        for (u32 mi = 0; mi < mesh_count; ++mi)
        {
            if (!skip_mesh(f))
                return false;
        }
        c->size = ftell(f) - c->offset;
    }
    s_cell_count = (int)count;
    return true;
}

bool f3m_load_scene(const char* path, const char* asset_root)
{
    snprintf(s_scene_path, sizeof s_scene_path, "%s", path);
    snprintf(s_asset_root, sizeof s_asset_root, "%s", asset_root);
    FILE* f = fopen(path, "rb");
    if (!f)
    {
        plat_log("render: cannot open %s\n", path);
        return false;
    }
    char magic[4];
    if (!read_exact(f, magic, 4))
    {
        fclose(f);
        return false;
    }
    fseek(f, 0, SEEK_SET);
    bool ok;
    if (!memcmp(magic, "F3M1", 4))
        ok = load_f3m1(f, path);
    else if (!memcmp(magic, "F3M2", 4))
        ok = load_f3m2(f, path);
    else
    {
        plat_log("render: %s is neither F3M1 nor F3M2\n", path);
        ok = false;
    }
    fclose(f);
    return ok;
}

int f3m_cell_count(void)
{
    return s_cell_count;
}

F3mCell* f3m_cell(int index)
{
    if (index < 0 || index >= s_cell_count) return NULL;
    return &s_cells[index];
}

F3mCell* f3m_active(void)
{
    return &s_active;
}

bool f3m_streaming(void)
{
    return s_streaming;
}

/* Read a stand-alone F3M1 header into ``meta``.  The file is one cell, so the
 * mesh data starts right after the header; f3m_load_cell_into() reopens it. */
bool f3m_load_cell_file(const char* path, const char* asset_root,
                        F3mCell* meta)
{
    if (!meta || !path) return false;
    memset(meta, 0, sizeof *meta);
    init_cell_slots(meta);
    read_delay_pause();       /* header/open costs one SD transaction */
    FILE* f = fopen(path, "rb");
    if (!f)
    {
        plat_log("render: cannot open cell %s\n", path);
        return false;
    }
    char magic[4];
    u32 version, count;
    if (!read_exact(f, magic, 4) || memcmp(magic, "F3M1", 4) ||
        !read_exact(f, &version, 4) || (version < 1 || version > 5) ||
        !read_exact(f, &count, 4) || count > F3M_MAX_MESHES ||
        !read_exact(f, meta->min, sizeof meta->min) ||
        !read_exact(f, meta->max, sizeof meta->max))
    {
        plat_log("render: %s is not a valid F3M1 cell\n", path);
        fclose(f);
        return false;
    }
    s_version = version;
    meta->version = version;
    meta->mesh_count = (int)count;
    meta->offset = ftell(f);
    meta->is_cell = true;
    snprintf(meta->name, sizeof meta->name, "cell");
    snprintf(meta->path, sizeof meta->path, "%s", path);
    snprintf(s_asset_root, sizeof s_asset_root, "%s", asset_root);
    /* The file was written by our converter: the geometry is everything
     * after the header.  Walking every mesh header here used to cost one
     * small SD read per mesh before the real load even started. */
    if (fseek(f, 0, SEEK_END) != 0)
    {
        fclose(f);
        return false;
    }
    long end = ftell(f);
    if (end < meta->offset)
    {
        fclose(f);
        return false;
    }
    meta->size = end - meta->offset;
    fclose(f);
    return count > 0;
}

bool f3m_reload_cell_file(const F3mCell* meta, F3mCell* dst)
{
    if (!meta || !dst) return false;
    f3m_unload_cell(dst);
    snprintf(dst->name, sizeof dst->name, "%s", meta->name);
    memcpy(dst->min, meta->min, sizeof dst->min);
    memcpy(dst->max, meta->max, sizeof dst->max);
    dst->offset = meta->offset;
    dst->size = meta->size;
    dst->mesh_count = meta->mesh_count;
    dst->version = meta->version;
    dst->grid_x = meta->grid_x;
    dst->grid_y = meta->grid_y;
    snprintf(dst->path, sizeof dst->path, "%s", meta->path);
    dst->is_cell = true;
    s_version = meta->version ? meta->version : s_version;
    void* buffer = NULL;
    size_t file_size = 0;
    if (!read_file_delayed(meta->path, &buffer, &file_size))
    {
        plat_log("render: cannot reopen %s\n", meta->path);
        return false;
    }
    FILE* f = fmemopen(buffer, file_size, "rb");
    if (!f || fseek(f, dst->offset, SEEK_SET) != 0)
    {
        if (f) fclose(f);
        free(buffer);
        return false;
    }
    for (int i = 0; i < dst->mesh_count; ++i)
    {
        if (!load_mesh(f, &dst->meshes[i], s_asset_root, dst->name, i))
        {
            plat_log("render: cell '%s' mesh %d failed (linear free %u)\n",
                     dst->name, i, (unsigned)linearSpaceFree());
            fclose(f);
            free(buffer);
            f3m_unload_cell(dst);
            return false;
        }
    }
    fclose(f);
    free(buffer);
    dst->loaded = true;
    for (int i = 0; i < 3; ++i)
        dst->center[i] = (dst->min[i] + dst->max[i]) * 0.5f;
    return true;
}

void f3m_texture_cache_flush(void)
{
    flush_deferred_frees();
    if (!s_collect_pending) return;
    s_collect_pending = false;
    f3m_texture_cache_collect();
}

void f3m_unload_cell(F3mCell* c)
{
    if (!c) return;
    if (c->mesh_count > 0)
    {
        event_log_write(EVT_STREAM,
                        "event=cell_unload name=%s meshes=%d gpu_bytes=%u "
                        "linear_free=%u",
                        c->name[0] ? c->name : "-", c->mesh_count,
                        (unsigned)cell_gpu_bytes(c),
                        (unsigned)linearSpaceFree());
    }
    free_meshes(c);
    memset(c, 0, sizeof *c);
    init_cell_slots(c);
    /* Do not free textures here: world_update() runs before FrameBegin and
     * the previous frame may still be sampling them.  The next draw flushes
     * this after C3D_FRAME_SYNCDRAW. */
    s_collect_pending = true;
}

/* ---- incremental cell loading ------------------------------------------- */

static FILE* s_load_file;
static void* s_load_buffer;
static F3mCell* s_load_dst;
static int s_load_next;
static unsigned long long s_load_start_ticks;

static void log_cell_loaded(const F3mCell* dst)
{
    unsigned long long freq = os_tick_freq();
    float ms = 0.0f;
    int big = 0;
    for (int i = 0; i < dst->mesh_count && i < F3M_MAX_MESHES; ++i)
    {
        const F3mMesh* m = &dst->meshes[i];
        if (m->vertex_count > 32767u ||
            (m->transparent && m->index_count > 16384u * 3u))
            ++big;
    }
    if (freq)
        ms = (float)((double)(os_ticks() - s_load_start_ticks) * 1000.0 /
                     (double)freq);
    event_log_write(EVT_STREAM,
                    "event=cell_loaded name=%s gx=%d gy=%d meshes=%d "
                    "big_meshes=%d gpu_bytes=%u ms=%.1f linear_free=%u path=%s",
                    dst->name[0] ? dst->name : "-", dst->grid_x, dst->grid_y,
                    dst->mesh_count, big,
                    (unsigned)cell_gpu_bytes(dst), ms,
                    (unsigned)linearSpaceFree(), dst->path);
    if (big && !s_dbg_big_meshes)
        event_log_write(EVT_GPU,
                        "event=mesh_skipped reason=vertices meshes=%d "
                        "threshold=32767v/16384t path=%s",
                        big, dst->path);
}

static void load_abort_current(void)
{
    if (s_load_file) fclose(s_load_file);   /* fmemopen: does not own buffer */
    s_load_file = NULL;
    free(s_load_buffer);
    s_load_buffer = NULL;
    s_load_dst = NULL;
    s_load_next = 0;
}

bool f3m_cell_load_active(const F3mCell* dst)
{
    return dst != NULL && s_load_dst == dst && s_load_file != NULL;
}

bool f3m_cell_load_begin(const F3mCell* meta, F3mCell* dst)
{
    if (!meta || !dst) return false;
    if (s_load_dst == dst) load_abort_current();
    f3m_unload_cell(dst);
    snprintf(dst->name, sizeof dst->name, "%s", meta->name);
    memcpy(dst->min, meta->min, sizeof dst->min);
    memcpy(dst->max, meta->max, sizeof dst->max);
    dst->offset = meta->offset;
    dst->size = meta->size;
    dst->mesh_count = meta->mesh_count;
    dst->version = meta->version;
    dst->grid_x = meta->grid_x;
    dst->grid_y = meta->grid_y;
    snprintf(dst->path, sizeof dst->path, "%s", meta->path);
    dst->is_cell = true;
    dst->loaded = false;
    s_load_start_ticks = os_ticks();
    /* load_mesh() reads the version of the file it is parsing; another cell
     * (or an LOD block) may have changed it since the metadata was read. */
    s_version = meta->version ? meta->version : s_version;
    /* Read the whole cell in one sequential pass.  On the 3DS SD card every
     * small fread costs tens of milliseconds, so parsing the file in-place
     * (header, paths, vertices, indices per mesh, ~100 reads) made one cell
     * take many seconds.  A single large read then fmemopen() keeps the same
     * parser but removes the per-read latency. */
    size_t total = (size_t)meta->offset + (size_t)meta->size;
    event_log_write(EVT_STREAM,
                    "event=cell_load_begin name=%s gx=%d gy=%d path=%s "
                    "meshes=%d file_bytes=%u linear_free=%u",
                    dst->name, dst->grid_x, dst->grid_y, dst->path,
                    dst->mesh_count, (unsigned)total,
                    (unsigned)linearSpaceFree());
    if (total < (size_t)meta->offset || total == 0 || total > 64u * 1024u * 1024u)
    {
        plat_log("render: %s: bad size %u\n", meta->path, (unsigned)total);
        return false;
    }
    unsigned long long read_start = os_ticks();
    if (s_dbg_loadtrace)
        plat_log("render: cell read begin %s: %u KiB\n", meta->path,
                 (unsigned)(total >> 10));
    void* buffer = NULL;
    size_t file_size = 0;
    if (!read_file_delayed(meta->path, &buffer, &file_size) ||
        file_size < total)
    {
        plat_log("render: %s: read %u of %u bytes\n", meta->path,
                 (unsigned)file_size, (unsigned)total);
        free(buffer);
        return false;
    }
    FILE* f = fmemopen(buffer, file_size, "rb");
    if (!f)
    {
        plat_log("render: fmemopen failed for %s\n", meta->path);
        free(buffer);
        return false;
    }
    if (fseek(f, dst->offset, SEEK_SET) != 0)
    {
        fclose(f);
        free(buffer);
        return false;
    }
    unsigned long long freq = os_tick_freq();
    if (freq)
    {
        float ms = (float)((double)(os_ticks() - read_start) * 1000.0 /
                           (double)freq);
        if (ms >= 20.0f)
            plat_log("render: cell read %s: %u KiB in %.0f ms\n", meta->path,
                     (unsigned)(total >> 10), ms);
    }
    s_load_file = f;
    s_load_buffer = buffer;
    s_load_dst = dst;
    s_load_next = 0;
    if (s_dbg_loadtrace)
        plat_log("render: cell read done %u KiB\n", (unsigned)(total >> 10));
    return true;
}

int f3m_cell_load_step(F3mCell* dst)
{
    if (!dst || s_load_dst != dst || !s_load_file) return -1;
    if (s_load_next >= dst->mesh_count)
    {
        load_abort_current();
        dst->loaded = true;
        for (int i = 0; i < 3; ++i)
            dst->center[i] = (dst->min[i] + dst->max[i]) * 0.5f;
        log_cell_loaded(dst);
        return 1;
    }
    int index = s_load_next;
    if (s_dbg_loadtrace)
        plat_log("render: cell step %d/%d\n", index, dst->mesh_count);
    if (!load_mesh(s_load_file, &dst->meshes[index], s_asset_root, dst->name,
                   index))
    {
        plat_log("render: cell '%s' mesh %d failed (linear free %u)\n",
                 dst->name, index, (unsigned)linearSpaceFree());
        event_log_write(EVT_ERROR,
                        "event=cell_load_failed name=%s mesh=%d linear_free=%u",
                        dst->name, index, (unsigned)linearSpaceFree());
        load_abort_current();
        f3m_unload_cell(dst);
        return -1;
    }
    ++s_load_next;
    if (s_load_next >= dst->mesh_count)
    {
        load_abort_current();
        dst->loaded = true;
        for (int i = 0; i < 3; ++i)
            dst->center[i] = (dst->min[i] + dst->max[i]) * 0.5f;
        log_cell_loaded(dst);
        return 1;
    }
    return 0;
}

void f3m_cell_load_abort(F3mCell* dst)
{
    if (!dst) return;
    if (s_load_dst == dst) load_abort_current();
    f3m_unload_cell(dst);
}

/* Load one cell's geometry into ``dst``.  The metadata stays in s_cells so
 * F3M2 can switch/stream cells without keeping all vertex buffers alive.
 * The metadata (including the 160-entry mesh array) is copied field by field:
 * copying a whole F3mCell onto the stack is too large for the 3DS main thread. */
bool f3m_load_cell_into(int index, F3mCell* dst)
{
    if (!dst || index < 0 || index >= s_cell_count)
        return false;
    f3m_unload_cell(dst);

    F3mCell* src = &s_cells[index];
    snprintf(dst->name, sizeof dst->name, "%s", src->name);
    memcpy(dst->min, src->min, sizeof dst->min);
    memcpy(dst->max, src->max, sizeof dst->max);
    memcpy(dst->eye, src->eye, sizeof dst->eye);
    dst->yaw = src->yaw;
    dst->pitch = src->pitch;
    dst->has_camera = src->has_camera;
    dst->offset = src->offset;
    dst->size = src->size;
    dst->mesh_count = src->mesh_count;
    dst->version = src->version;
    snprintf(dst->path, sizeof dst->path, "%s", src->path);
    dst->grid_x = src->grid_x;
    dst->grid_y = src->grid_y;
    dst->is_cell = src->is_cell;
    dst->is_lod = src->is_lod;

    const char* path = src->path[0] ? src->path : s_scene_path;
    s_version = src->version ? src->version : s_version;
    FILE* f = fopen(path, "rb");
    if (!f)
    {
        plat_log("render: cannot reopen %s\n", path);
        return false;
    }
    if (fseek(f, dst->offset, SEEK_SET) != 0)
    {
        fclose(f);
        return false;
    }
    for (int i = 0; i < dst->mesh_count; ++i)
    {
        if (!load_mesh(f, &dst->meshes[i], s_asset_root, dst->name, i))
        {
            plat_log("render: cell '%s' mesh %d failed (linear free %u)\n",
                     dst->name, i, (unsigned)linearSpaceFree());
            fclose(f);
            f3m_unload_cell(dst);
            return false;
        }
    }
    fclose(f);
    dst->loaded = true;
    /* Bounds/framing for the debug viewer. */
    for (int i = 0; i < 3; ++i)
        dst->center[i] = (dst->min[i] + dst->max[i]) * 0.5f;
    float extent = 0.0f;
    for (int i = 0; i < 3; ++i)
    {
        float e = dst->max[i] - dst->min[i];
        if (e > extent) extent = e;
    }
    if (extent < 1.0f) extent = 1.0f;
    dst->distance = extent / (2.0f * tanf(C3D_AngleFromDegrees(20.0f))) * 1.35f;
    dst->angle = 0.0f;
    if (dst->has_camera)
        plat_log("render: cell '%s' camera eye %.1f %.1f %.1f yaw %.1f pitch %.1f\n",
                 dst->name, dst->eye[0], dst->eye[1], dst->eye[2],
                 dst->yaw, dst->pitch);
    return true;
}

void f3m_free_scene(void)
{
    free_meshes(&s_active);
    memset(&s_active, 0, sizeof s_active);
    memset(s_cells, 0, sizeof s_cells);
    s_cell_count = 0;
    s_streaming = false;
}

/* ---- GPU ----------------------------------------------------------------- */

static u8 sky_channel(float v, const float stop[6][4], int channel)
{
    const float* a = stop[0];
    const float* b = stop[5];
    for (int i = 0; i < 5; ++i)
    {
        if (v <= stop[i][0])
        {
            a = stop[i];
            b = stop[i + 1];
            break;
        }
        if (i == 5 - 1)
        {
            a = stop[4];
            b = stop[5];
        }
    }
    float t = 0.0f;
    if (b[0] > a[0])
    {
        t = (v - a[0]) / (b[0] - a[0]);
        if (t < 0.0f) t = 0.0f;
        if (t > 1.0f) t = 1.0f;
    }
    float value = a[1 + channel] + (b[1 + channel] - a[1 + channel]) * t;
    if (value < 0.0f) value = 0.0f;
    if (value > 1.0f) value = 1.0f;
    return (u8)(value * 255.0f + 0.5f);
}

static bool setup_sky(void)
{
    /* Vertical gradient: v=0 is straight down, v=0.5 the horizon, v=1 the
     * zenith.  Values are linear RGB; the top screen looks best with a pale
     * desert-blue zenith and a warm haze below the horizon. */
    static const float stops[6][4] = {
        { 0.00f, 0.36f, 0.32f, 0.28f },   /* ground haze below the horizon */
        { 0.40f, 0.58f, 0.54f, 0.46f },
        { 0.50f, 0.80f, 0.81f, 0.78f },   /* horizon */
        { 0.62f, 0.62f, 0.72f, 0.87f },
        { 0.80f, 0.40f, 0.58f, 0.84f },
        { 1.00f, 0.26f, 0.46f, 0.78f },   /* zenith */
    };
    const int tex_w = 8, tex_h = 256;
    if (!C3D_TexInit(&s_sky_tex, tex_w, tex_h, GPU_RGBA8))
    {
        plat_log("render: sky texture init failed (%dx%d)\n", tex_w, tex_h);
        return false;
    }
    u8* pixels = (u8*)malloc(tex_w * tex_h * 4);
    if (!pixels)
    {
        plat_log("render: sky texture upload buffer failed\n");
        return false;
    }
    for (int y = 0; y < tex_h; ++y)
    {
        /* Same convention as tex3ds textures: row 0 is sampled at v=1. */
        float v = 1.0f - (float)y / (float)(tex_h - 1);
        u8 r = sky_channel(v, stops, 0);
        u8 g = sky_channel(v, stops, 1);
        u8 b = sky_channel(v, stops, 2);
        for (int x = 0; x < tex_w; ++x)
        {
            u8* p = pixels + (y * tex_w + x) * 4;
            /* PICA RGBA8 is stored as the 32-bit word 0xRRGGBBAA, i.e. bytes
             * A,B,G,R from the lowest address (verified on Azahar). */
            p[0] = 255; p[1] = b; p[2] = g; p[3] = r;
        }
    }
    C3D_TexUpload(&s_sky_tex, pixels);
    C3D_TexSetFilter(&s_sky_tex, GPU_LINEAR, GPU_LINEAR);
    C3D_TexSetWrap(&s_sky_tex, GPU_CLAMP_TO_EDGE, GPU_CLAMP_TO_EDGE);
    C3D_TexFlush(&s_sky_tex);
    free(pixels);

    s_sky_vertex_count = (SKY_SEGMENTS + 1) * (SKY_RINGS + 1);
    s_sky_index_count = SKY_SEGMENTS * SKY_RINGS * 6;
    s_sky_upper_index_count = SKY_SEGMENTS * (SKY_RINGS / 2) * 6;
    /* citro3d silently drops a draw when the index buffer's physical address
     * is below the vertex base (drawElements.c: pa < base).  Keep both in one
     * allocation, vertices first. */
    size_t vb = (size_t)s_sky_vertex_count * sizeof(F3mVertex);
    s_sky_block = linearAlloc(vb + (size_t)s_sky_index_count * sizeof(u16));
    if (!s_sky_block) return false;
    memset(s_sky_block, 0, vb + (size_t)s_sky_index_count * sizeof(u16));
    s_sky_verts = (F3mVertex*)s_sky_block;
    s_sky_indices = (u16*)((u8*)s_sky_block + vb);
    for (int ring = 0; ring <= SKY_RINGS; ++ring)
    {
        float theta = C3D_AngleFromDegrees(180.0f) *
                      (float)ring / (float)SKY_RINGS;
        float st = sinf(theta), ct = cosf(theta);
        for (int seg = 0; seg <= SKY_SEGMENTS; ++seg)
        {
            float phi = C3D_AngleFromDegrees(360.0f) *
                        (float)seg / (float)SKY_SEGMENTS;
            F3mVertex* v = &s_sky_verts[ring * (SKY_SEGMENTS + 1) + seg];
            v->position[0] = st * cosf(phi);
            v->position[1] = st * sinf(phi);
            v->position[2] = ct;
            v->uv[0] = (float)seg / (float)SKY_SEGMENTS;
            v->uv[1] = 1.0f - (float)ring / (float)SKY_RINGS;
            v->normal[0] = 0.0f;
            v->normal[1] = 0.0f;
            v->normal[2] = 1.0f;
            v->tangent[0] = 1.0f;
            v->tangent[1] = 0.0f;
            v->tangent[2] = 0.0f;
        }
    }
    int n = 0;
    for (int ring = 0; ring < SKY_RINGS; ++ring)
    {
        for (int seg = 0; seg < SKY_SEGMENTS; ++seg)
        {
            u16 a = (u16)(ring * (SKY_SEGMENTS + 1) + seg);
            u16 b = (u16)(a + 1);
            u16 c = (u16)(a + SKY_SEGMENTS + 1);
            u16 d = (u16)(c + 1);
            s_sky_indices[n++] = a; s_sky_indices[n++] = c;
            s_sky_indices[n++] = b;
            s_sky_indices[n++] = b; s_sky_indices[n++] = c;
            s_sky_indices[n++] = d;
        }
    }
    s_sky_ready = true;
    return true;
}

bool f3m_sky_texture_load(const char* path)
{
    if (s_sky_game_tex) return true;
    FILE* f = fopen(path, "rb");
    if (!f)
    {
        plat_log("render: sky texture missing: %s\n", path);
        return false;
    }
    s_sky_game_tex = (C3D_Tex*)calloc(1, sizeof(C3D_Tex));
    if (!s_sky_game_tex)
    {
        fclose(f);
        return false;
    }
    /* The cloud plane is ETC1.  World textures already live in VRAM because
     * PICA200 sampling of compressed textures from linear memory is not a
     * supported path (Azahar tolerates it, hardware can hang).  Try VRAM
     * first, fall back to linear only if the pool is full. */
    long start = ftell(f);
    s_sky_game_t3x = Tex3DS_TextureImportStdio(f, s_sky_game_tex, NULL, true);
    if (!s_sky_game_t3x && start >= 0 && fseek(f, start, SEEK_SET) == 0)
    {
        memset(s_sky_game_tex, 0, sizeof *s_sky_game_tex);
        s_sky_game_t3x = Tex3DS_TextureImportStdio(f, s_sky_game_tex, NULL,
                                                   false);
    }
    fclose(f);
    if (!s_sky_game_t3x)
    {
        plat_log("render: sky texture import failed: %s\n", path);
        free(s_sky_game_tex);
        s_sky_game_tex = NULL;
        return false;
    }
    C3D_TexSetFilter(s_sky_game_tex, GPU_LINEAR, GPU_LINEAR);
    C3D_TexSetFilterMipmap(s_sky_game_tex, GPU_LINEAR);
    C3D_TexSetWrap(s_sky_game_tex, GPU_REPEAT, GPU_CLAMP_TO_EDGE);
    plat_log("render: sky texture %s (%dx%d)\n", path,
             s_sky_game_tex->width, s_sky_game_tex->height);
    return true;
}

static bool setup_crosshair(void)
{
    /* Two thin bars in normalised device coordinates.  The HUD is drawn
     * with the projection/modelView set to identity, so these are screen
     * coordinates and do not depend on the camera. */
    const int verts = 8, indices = 12;
    size_t vb = (size_t)verts * sizeof(F3mVertex);
    s_cross_block = linearAlloc(vb + (size_t)indices * sizeof(u16));
    if (!s_cross_block) return false;
    memset(s_cross_block, 0, vb + (size_t)indices * sizeof(u16));
    F3mVertex* v = (F3mVertex*)s_cross_block;
    u16* idx = (u16*)((u8*)s_cross_block + vb);
    const float hx = 0.0180f, hy = 0.0027f;   /* horizontal bar half size */
    const float vx = 0.0027f, vy = 0.0240f;   /* vertical bar half size */
    const float coords[8][2] = {
        {-hx, -hy}, {hx, -hy}, {hx, hy}, {-hx, hy},
        {-vx, -vy}, {vx, -vy}, {vx, vy}, {-vx, vy},
    };
    for (int i = 0; i < 8; ++i)
    {
        v[i].position[0] = coords[i][0];
        v[i].position[1] = coords[i][1];
        v[i].position[2] = 0.5f;
        v[i].normal[2] = 1.0f;
        v[i].tangent[0] = 1.0f;
    }
    static const u16 order[12] = {0, 1, 2, 0, 2, 3, 4, 5, 6, 4, 6, 7};
    for (int i = 0; i < 12; ++i) idx[i] = order[i];
    s_cross_index_count = indices;
    GSPGPU_FlushDataCache(s_cross_block, vb + indices * sizeof(u16));
    return true;
}

static bool setup_debug_box(void)
{
    /* Unit cube in [-1,1] with one quad per face so the normals stay flat.
     * f3m_draw_debug_box scales it by the body's half extents. */
    size_t vb = (size_t)F3M_DEBUG_BOX_VERTS * sizeof(F3mVertex);
    s_debug_box_block = linearAlloc(vb +
                                    (size_t)F3M_DEBUG_BOX_INDICES * sizeof(u16));
    if (!s_debug_box_block) return false;
    memset(s_debug_box_block, 0,
           vb + (size_t)F3M_DEBUG_BOX_INDICES * sizeof(u16));
    F3mVertex* v = (F3mVertex*)s_debug_box_block;
    u16* idx = (u16*)((u8*)s_debug_box_block + vb);
    static const float axes[6][3] = {
        { 1.0f, 0.0f, 0.0f}, {-1.0f, 0.0f, 0.0f},
        { 0.0f, 1.0f, 0.0f}, { 0.0f, -1.0f, 0.0f},
        { 0.0f, 0.0f, 1.0f}, { 0.0f, 0.0f, -1.0f},
    };
    for (int f = 0; f < 6; ++f)
    {
        const float* n = axes[f];
        float u[3] = { 0.0f, 0.0f, 0.0f };
        if (fabsf(n[0]) > 0.5f) u[1] = 1.0f;
        else u[0] = 1.0f;
        float w[3] = {
            n[1] * u[2] - n[2] * u[1],
            n[2] * u[0] - n[0] * u[2],
            n[0] * u[1] - n[1] * u[0],
        };
        for (int c = 0; c < 4; ++c)
        {
            float su = (c == 0 || c == 3) ? -1.0f : 1.0f;
            float sw = (c < 2) ? -1.0f : 1.0f;
            F3mVertex* vert = &v[f * 4 + c];
            for (int k = 0; k < 3; ++k)
            {
                vert->position[k] = n[k] + u[k] * su + w[k] * sw;
                vert->normal[k] = (s8)(n[k] * 127.0f);
                vert->tangent[k] = (s8)(u[k] * 127.0f);
            }
            vert->uv[0] = 0.0f;
            vert->uv[1] = 0.0f;
        }
        u16 base = (u16)(f * 4);
        idx[f * 6 + 0] = base;
        idx[f * 6 + 1] = (u16)(base + 1);
        idx[f * 6 + 2] = (u16)(base + 2);
        idx[f * 6 + 3] = base;
        idx[f * 6 + 4] = (u16)(base + 2);
        idx[f * 6 + 5] = (u16)(base + 3);
    }
    s_debug_box_index_count = F3M_DEBUG_BOX_INDICES;
    GSPGPU_FlushDataCache(s_debug_box_block,
                          vb + F3M_DEBUG_BOX_INDICES * sizeof(u16));
    return true;
}

static void setup_vertex_attrs(bool packed, bool quantized)
{
    C3D_AttrInfo* attr = C3D_GetAttrInfo();
    AttrInfo_Init(attr);
    /* v5 positions are int16 (expanded by posScale/meshOrigin); v4/float use
     * three floats.  Normals/tangents are bytes from v4 on. */
    AttrInfo_AddLoader(attr, 0, quantized ? GPU_SHORT : GPU_FLOAT,
                       quantized ? 4 : 3);
    AttrInfo_AddLoader(attr, 1, GPU_FLOAT, 2);   /* uv */
    AttrInfo_AddLoader(attr, 2, packed ? GPU_BYTE : GPU_FLOAT, packed ? 4 : 3);
    AttrInfo_AddLoader(attr, 3, packed ? GPU_BYTE : GPU_FLOAT, packed ? 4 : 3);
}

static void set_position_uniforms(float scale, float ox, float oy, float oz)
{
    C3D_FVUnifSet(GPU_VERTEX_SHADER, s_uLoc_posscale, scale, 0.0f, 0.0f, 0.0f);
    C3D_FVUnifSet(GPU_VERTEX_SHADER, s_uLoc_origin, ox, oy, oz, 0.0f);
}

static void setup_gpu(void)
{
    s_dvlb = DVLB_ParseFile((u32*)meshview_shbin, meshview_shbin_size);
    shaderProgramInit(&s_program);
    shaderProgramSetVsh(&s_program, &s_dvlb->DVLE[0]);
    C3D_BindProgram(&s_program);
    s_uLoc_projection = shaderInstanceGetUniformLocation(s_program.vertexShader, "projection");
    s_uLoc_modelView = shaderInstanceGetUniformLocation(s_program.vertexShader, "modelView");
    s_uLoc_tex1scale = shaderInstanceGetUniformLocation(s_program.vertexShader, "tex1Scale");
    s_uLoc_posscale = shaderInstanceGetUniformLocation(s_program.vertexShader, "posScale");
    s_uLoc_origin = shaderInstanceGetUniformLocation(s_program.vertexShader, "meshOrigin");
    plat_log("render: uniforms projection=%d modelView=%d tex1Scale=%d "
             "posScale=%d meshOrigin=%d\n", s_uLoc_projection, s_uLoc_modelView,
             s_uLoc_tex1scale, s_uLoc_posscale, s_uLoc_origin);
    C3D_FVUnifSet(GPU_VERTEX_SHADER, s_uLoc_tex1scale, 1.0f, 0.0f, 0.0f, 0.0f);
    set_position_uniforms(1.0f, 0.0f, 0.0f, 0.0f);

    setup_vertex_attrs(false, false);

    C3D_CullFace(GPU_CULL_NONE);
    C3D_DepthTest(true, GPU_GEQUAL, GPU_WRITE_ALL);

    static const C3D_Material material =
    {
        /* Warm sun + cool sky fill, the way Gamebryo lights an exterior.
         * The ambient is deliberately high (sky bounce) and a small emission
         * floor keeps weathered dark wood from reading as black holes; the
         * diffuse carries the low Mojave sun. */
        { 0.55f, 0.58f, 0.64f },   /* ambient (sky bounce) */
        { 0.50f, 0.47f, 0.42f },   /* diffuse (sun) */
        { 0.06f, 0.06f, 0.06f },
        { 0.0f, 0.0f, 0.0f },
        { 0.05f, 0.045f, 0.04f },  /* emission floor: lift the darkest texels */
    };
    C3D_LightEnvInit(&s_light_env);
    C3D_LightEnvBind(&s_light_env);
    C3D_LightEnvMaterial(&s_light_env, &material);
    /* Normal maps live in texture unit 1 and carry all three components. */
    C3D_LightEnvBumpSel(&s_light_env, 1);
    C3D_LightEnvBumpNormalZ(&s_light_env, true);
    LightLut_Phong(&s_lut, 16);
    C3D_LightEnvLut(&s_light_env, GPU_LUT_D0, GPU_LUTINPUT_LN, false, &s_lut);

    /* The actual direction is updated per frame from the camera's view
     * matrix (f3m_camera_begin): PICA lights live in view space, and a fixed
     * view-space vector would make the sun follow the camera. */
    C3D_FVec light_pos = FVec4_New(0.50f, 0.38f, 0.55f, 0.0f);
    C3D_LightInit(&s_light, &s_light_env);
    C3D_LightColor(&s_light, 1.0f, 0.90f, 0.75f);
    C3D_LightPosition(&s_light, &light_pos);

    if (!setup_sky())
        plat_log("render: sky setup failed; keeping clear colour\n");
    if (!setup_crosshair())
        plat_log("render: crosshair setup failed\n");
    if (!setup_debug_box())
        plat_log("render: physics debug box setup failed\n");
    s_ui_verts = linearAlloc((size_t)F3M_UI_MAX_QUADS * 6u *
                             sizeof(F3mUiVertex));
    s_ui_indices = (u16*)linearAlloc((size_t)F3M_UI_MAX_VERTS * sizeof(u16));
    if (!s_ui_verts || !s_ui_indices)
    {
        plat_log("render: top UI batch allocation failed\n");
        if (s_ui_verts) { linearFree(s_ui_verts); s_ui_verts = NULL; }
        if (s_ui_indices) { linearFree(s_ui_indices); s_ui_indices = NULL; }
    }
    else
    {
        for (int i = 0; i < F3M_UI_MAX_VERTS; ++i)
            s_ui_indices[i] = (u16)i;
        GSPGPU_FlushDataCache(s_ui_indices,
                              (size_t)F3M_UI_MAX_VERTS * sizeof(u16));
        plat_log("render: top UI batch %d quads, %u bytes + %u indices\n",
                 F3M_UI_MAX_QUADS,
                 (unsigned)((size_t)F3M_UI_MAX_QUADS * 6u *
                            sizeof(F3mUiVertex)),
                 (unsigned)F3M_UI_MAX_VERTS);
    }
    event_log_write(EVT_GPU,
                    "event=static_gpu ui_verts_bytes=%u ui_index_bytes=%u "
                    "sky_verts_bytes=%u sky_index_bytes=%u crosshair_bytes=%u "
                    "debug_box_bytes=%u linear_free=%u vram_free=%u",
                    (unsigned)((size_t)F3M_UI_MAX_QUADS * 6u *
                               sizeof(F3mUiVertex)),
                    (unsigned)((size_t)F3M_UI_MAX_VERTS * sizeof(u16)),
                    (unsigned)((size_t)s_sky_vertex_count * sizeof(F3mVertex)),
                    (unsigned)((size_t)s_sky_index_count * sizeof(u16)),
                    (unsigned)(8 * sizeof(F3mVertex) +
                               (size_t)s_cross_index_count * sizeof(u16)),
                    (unsigned)((size_t)F3M_DEBUG_BOX_VERTS * sizeof(F3mVertex) +
                               (size_t)F3M_DEBUG_BOX_INDICES * sizeof(u16)),
                    (unsigned)linearSpaceFree(), (unsigned)vramSpaceFree());
}

bool f3m_gpu_init(C3D_RenderTarget** target)
{
    *target = NULL;
    if (!C3D_Init(0x80000))
    {
        plat_log("render: C3D_Init failed\n");
        return false;
    }
    C3D_RenderTarget* t = C3D_RenderTargetCreate(240, 400, GPU_RB_RGBA8,
                                                 GPU_RB_DEPTH24_STENCIL8);
    if (!t)
    {
        plat_log("render: render target allocation failed\n");
        C3D_Fini();
        return false;
    }
    C3D_RenderTargetSetOutput(t, GFX_TOP, GFX_LEFT,
        GX_TRANSFER_FLIP_VERT(0) | GX_TRANSFER_OUT_TILED(0) | GX_TRANSFER_RAW_COPY(0) |
        GX_TRANSFER_IN_FORMAT(GX_TRANSFER_FMT_RGBA8) |
        GX_TRANSFER_OUT_FORMAT(GX_TRANSFER_FMT_RGB8) |
        GX_TRANSFER_SCALING(GX_TRANSFER_SCALE_NO));
    setup_gpu();
    s_batch_colors = false;
    {
        FILE* bf = fopen("sdmc:/3ds/fnv/batchcolors.txt", "rb");
        if (bf)
        {
            s_batch_colors = true;
            fclose(bf);
            plat_log("render: batch colour debug ON\n");
        }
    }
    s_dbg_notex = debug_file("notex.txt");
    s_dbg_noalpha = debug_file("noalpha.txt");
    s_dbg_noatestblend = debug_file("noatestblend.txt");
    s_dbg_noatest = debug_file("noatest.txt");
    s_dbg_atest_opaque = debug_file("atestopaque.txt");
    s_dbg_nowater = debug_file("nowater.txt");
    s_dbg_noeffects = debug_file("noeffects.txt");
    s_dbg_notrans_untex = debug_file("notransuntex.txt");
    s_dbg_all_opaque = debug_file("allopaque.txt");
    s_dbg_notrans_big = debug_file("notransbig.txt");
    /* Very large merged meshes (the maize field is 33-46k vertices) are the
     * class that trips the emulator's Vulkan backend.  Keep them opt-in via
     * bigmeshes.txt so hardware can still A/B the full asset. */
    s_dbg_big_meshes = debug_file("bigmeshes.txt");
    s_dbg_notrans = debug_file("notrans.txt");
    s_dbg_nomip = !debug_file("mips.txt");
    if (debug_file("nomip.txt")) s_dbg_nomip = true;
    s_dbg_nocollect = debug_file("nocollect.txt");
    s_dbg_texrefs = debug_file("texrefs.txt");
    s_dbg_loadtrace = debug_file("loadtrace.txt");
    s_dbg_nodetail = debug_file("nodetail.txt");
    s_dbg_nonormal = debug_file("nonormal.txt");
    s_dbg_nocloudsky = debug_file("nocloudsky.txt");
    s_dbg_nocull = debug_file("nocull.txt");
    s_dbg_nostate = debug_file("nostate.txt");
    s_dbg_nodist = debug_file("nodist.txt");
    s_dbg_drawtrace = debug_file("drawtrace.txt");
    if (s_dbg_notex || s_dbg_noalpha || s_dbg_notrans || s_dbg_nomip ||
        s_dbg_nocollect || s_dbg_texrefs || s_dbg_loadtrace ||
        s_dbg_nodetail || s_dbg_nonormal || s_dbg_nocloudsky ||
        s_dbg_nocull || s_dbg_nostate || s_dbg_nodist || s_dbg_drawtrace)
        plat_log("render: debug switches notex=%d noalpha=%d notrans=%d "
                 "nomip=%d nocollect=%d texrefs=%d loadtrace=%d "
                 "nodetail=%d nonormal=%d nocloudsky=%d nocull=%d "
                 "nostate=%d nodist=%d drawtrace=%d\n", s_dbg_notex,
                 s_dbg_noalpha, s_dbg_notrans, s_dbg_nomip, s_dbg_nocollect,
                 s_dbg_texrefs, s_dbg_loadtrace, s_dbg_nodetail,
                 s_dbg_nonormal, s_dbg_nocloudsky, s_dbg_nocull,
                 s_dbg_nostate, s_dbg_nodist, s_dbg_drawtrace);
    *target = t;
    return true;
}

void f3m_gpu_begin_frame(void)
{
    /* Restore the world renderer's state after another GPU pass changed it.
     * Per-mesh TEV/attribute/buffer state is still set by the draw path. */
    if (!s_dvlb)
        return;
    C3D_BindProgram(&s_program);
    C3D_DepthTest(true, GPU_GEQUAL, GPU_WRITE_ALL);
    C3D_CullFace(GPU_CULL_NONE);
    C3D_LightEnvBind(&s_light_env);
}

void f3m_gpu_shutdown(C3D_RenderTarget* target)
{    /* No C3D_FrameSync here: after the main loop exits (or the power menu
     * is open) VBlank callbacks may no longer run, and the sync would block
     * forever, preventing the console from powering off. */
    plat_log("render: gpu shutdown begin\n");
    if (s_cross_block)
    {
        linearFree(s_cross_block);
        s_cross_block = NULL;
        s_cross_index_count = 0;
    }
    if (s_debug_box_block)
    {
        linearFree(s_debug_box_block);
        s_debug_box_block = NULL;
        s_debug_box_index_count = 0;
    }
    if (s_ui_verts)
    {
        linearFree(s_ui_verts);
        s_ui_verts = NULL;
        s_ui_vert_count = 0;
        s_ui_run_count = 0;
        s_ui_has_color = false;
        s_ui_env0 = NULL;
    }
    if (s_ui_indices)
    {
        linearFree(s_ui_indices);
        s_ui_indices = NULL;
    }
    if (s_sky_game_tex)
    {
        if (s_sky_game_t3x) Tex3DS_TextureFree(s_sky_game_t3x);
        free(s_sky_game_tex);
        s_sky_game_tex = NULL;
        s_sky_game_t3x = NULL;
    }
    if (s_sky_ready)
    {
        C3D_TexDelete(&s_sky_tex);
        linearFree(s_sky_block);
        s_sky_block = NULL;
        s_sky_verts = NULL;
        s_sky_indices = NULL;
        s_sky_ready = false;
    }
    shaderProgramFree(&s_program);
    if (s_dvlb) DVLB_Free(s_dvlb);
    s_dvlb = NULL;
    if (target) C3D_RenderTargetDelete(target);
    C3D_Fini();
    plat_log("render: gpu shutdown done\n");
}

/* ---- drawing ------------------------------------------------------------- */

void f3m_camera_begin(const float eye[3], float yaw_deg, float pitch_deg,
                      float far_plane)
{
    float yaw = C3D_AngleFromDegrees(yaw_deg);
    float pitch = C3D_AngleFromDegrees(pitch_deg);
    float cp = cosf(pitch);
    C3D_FVec e = FVec4_New(eye[0], eye[1], eye[2], 1.0f);
    C3D_FVec at = FVec4_New(eye[0] + cp * cosf(yaw),
                            eye[1] + cp * sinf(yaw),
                            eye[2] + sinf(pitch), 1.0f);
    C3D_FVec up = FVec4_New(0.0f, 0.0f, 1.0f, 0.0f);
    C3D_Mtx view, model, mv;
    Mtx_LookAt(&view, e, at, up, false);
    /* Cache the world-space frustum for per-mesh culling.  The projection is
     * 55 degrees vertically with the top screen's 5:3 aspect. */
    s_cam_eye[0] = eye[0];
    s_cam_eye[1] = eye[1];
    s_cam_eye[2] = eye[2];
    s_cam_fwd[0] = cp * cosf(yaw);
    s_cam_fwd[1] = cp * sinf(yaw);
    s_cam_fwd[2] = sinf(pitch);
    s_cam_right[0] = -sinf(yaw);
    s_cam_right[1] = cosf(yaw);
    s_cam_right[2] = 0.0f;
    s_cam_up[0] = -sinf(pitch) * cosf(yaw);
    s_cam_up[1] = -sinf(pitch) * sinf(yaw);
    s_cam_up[2] = cp;
    s_cam_tan_v = tanf(C3D_AngleFromDegrees(55.0f) * 0.5f);
    s_cam_tan_h = s_cam_tan_v * (400.0f / 240.0f);
    s_cam_far = far_plane;
    s_cull_enabled = true;
    /* Keep the sun fixed in world space: rotate its direction into view
     * space.  A low (~38 deg) Mojave sun gives the long, warm light the
     * original exteriors are graded around. */
    {
        C3D_FVec sun = Mtx_MultiplyFVec3(&view,
                                         FVec4_New(0.50f, 0.38f, 0.55f, 0.0f));
        float len = sqrtf(FVec4_Dot(sun, sun));
        if (len > 1e-6f)
            sun = FVec4_New(sun.x / len, sun.y / len, sun.z / len, 0.0f);
        C3D_LightPosition(&s_light, &sun);
    }
    Mtx_Identity(&model);
    Mtx_Multiply(&mv, &view, &model);
    Mtx_PerspTilt(&s_projection, C3D_AngleFromDegrees(55.0f),
                  C3D_AspectRatioTop, 1.0f, far_plane, false);
    C3D_FVUnifMtx4x4(GPU_VERTEX_SHADER, s_uLoc_projection, &s_projection);
    C3D_FVUnifMtx4x4(GPU_VERTEX_SHADER, s_uLoc_modelView, &mv);
    s_view = view;
    s_view_valid = true;
}

void f3m_draw_sky(const float eye[3], float yaw_deg, float pitch_deg,
                  float far_plane)
{
    if (!s_sky_ready) return;
    static bool logged;
    if (!logged)
    {
        logged = true;
        plat_log("render: sky dome %d verts, radius %.0f%s\n",
                 s_sky_vertex_count, far_plane * 0.9f,
                 s_sky_game_tex ? ", game cloud plane" : "");
    }
    float yaw = C3D_AngleFromDegrees(yaw_deg);
    float pitch = C3D_AngleFromDegrees(pitch_deg);
    float cp = cosf(pitch);
    C3D_FVec e = FVec4_New(eye[0], eye[1], eye[2], 1.0f);
    C3D_FVec at = FVec4_New(eye[0] + cp * cosf(yaw),
                            eye[1] + cp * sinf(yaw),
                            eye[2] + sinf(pitch), 1.0f);
    C3D_FVec up = FVec4_New(0.0f, 0.0f, 1.0f, 0.0f);
    C3D_Mtx view, model, mv;
    Mtx_LookAt(&view, e, at, up, false);
    /* Rebuild the dome in world space each frame.  This avoids any
     * model-matrix composition in PICA's transposed layout: the draw then
     * uses exactly the same identity-model path as the regular meshes. */
    Mtx_Identity(&model);
    float radius = far_plane * 0.9f;
    for (int ring = 0; ring <= SKY_RINGS; ++ring)
    {
        float theta = C3D_AngleFromDegrees(180.0f) *
                      (float)ring / (float)SKY_RINGS;
        float st = sinf(theta), ct = cosf(theta);
        for (int seg = 0; seg <= SKY_SEGMENTS; ++seg)
        {
            float phi = C3D_AngleFromDegrees(360.0f) *
                        (float)seg / (float)SKY_SEGMENTS;
            F3mVertex* v = &s_sky_verts[ring * (SKY_SEGMENTS + 1) + seg];
            v->position[0] = eye[0] + st * cosf(phi) * radius;
            v->position[1] = eye[1] + st * sinf(phi) * radius;
            v->position[2] = eye[2] + ct * radius;
            /* The mesh shader always builds a normal quaternion; uninitialized
             * normals/tangents can become NaN and make PICA200 misbehave. */
            v->normal[0] = 0.0f; v->normal[1] = 0.0f; v->normal[2] = 1.0f;
            v->tangent[0] = 1.0f; v->tangent[1] = 0.0f; v->tangent[2] = 0.0f;
            /* Gradient mapping, restored every frame because the optional
             * cloud plane rewrites the upper UVs below. */
            v->uv[0] = (float)seg / (float)SKY_SEGMENTS;
            v->uv[1] = 1.0f - (float)ring / (float)SKY_RINGS;
        }
    }
    Mtx_Multiply(&mv, &view, &model);
    Mtx_PerspTilt(&s_projection, C3D_AngleFromDegrees(55.0f),
                  C3D_AspectRatioTop, 1.0f, far_plane, false);
    C3D_FVUnifMtx4x4(GPU_VERTEX_SHADER, s_uLoc_projection, &s_projection);
    C3D_FVUnifMtx4x4(GPU_VERTEX_SHADER, s_uLoc_modelView, &mv);

    C3D_FogGasMode(GPU_NO_FOG, GPU_PLAIN_DENSITY, false);
    C3D_DepthTest(false, GPU_ALWAYS, GPU_WRITE_COLOR);
    C3D_CullFace(GPU_CULL_NONE);
    C3D_AlphaBlend(GPU_BLEND_ADD, GPU_BLEND_ADD,
                   GPU_ONE, GPU_ZERO, GPU_ONE, GPU_ZERO);
    C3D_LightEnvBind(&s_light_env);
    C3D_LightEnvBumpMode(&s_light_env, GPU_BUMP_NOT_USED);
    C3D_TexBind(0, &s_sky_tex);
    C3D_TexEnv* env = C3D_GetTexEnv(0);
    C3D_TexEnvInit(env);
    C3D_TexEnvSrc(env, C3D_Both, GPU_TEXTURE0, 0, 0);
    C3D_TexEnvFunc(env, C3D_Both, GPU_REPLACE);
    C3D_TexEnv* env1 = C3D_GetTexEnv(1);
    C3D_TexEnvInit(env1);
    C3D_TexEnvSrc(env1, C3D_Both, GPU_PREVIOUS, 0, 0);
    C3D_TexEnvFunc(env1, C3D_Both, GPU_REPLACE);
    C3D_AlphaTest(false, GPU_ALWAYS, 0);
    setup_vertex_attrs(false, false);
    set_position_uniforms(1.0f, 0.0f, 0.0f, 0.0f);
    GSPGPU_FlushDataCache(s_sky_verts,
                          s_sky_vertex_count * sizeof(F3mVertex));
    C3D_BufInfo* buf = C3D_GetBufInfo();
    BufInfo_Init(buf);
    BufInfo_Add(buf, s_sky_verts, sizeof(F3mVertex), 4, 0x3210);
    C3D_DrawElements(GPU_TRIANGLES, s_sky_index_count,
                     C3D_UNSIGNED_SHORT, s_sky_indices);

    if (s_sky_game_tex && !s_dbg_nocloudsky)
    {
        /* Project the square overhead cloud plane onto the upper hemisphere:
         * the texture centre is the zenith and its edge is the horizon. */
        for (int ring = 0; ring <= SKY_RINGS / 2; ++ring)
        {
            float theta = C3D_AngleFromDegrees(180.0f) *
                          (float)ring / (float)SKY_RINGS;
            float ct = cosf(theta);
            for (int seg = 0; seg <= SKY_SEGMENTS; ++seg)
            {
                float phi = C3D_AngleFromDegrees(360.0f) *
                            (float)seg / (float)SKY_SEGMENTS;
                F3mVertex* v = &s_sky_verts[
                    ring * (SKY_SEGMENTS + 1) + seg];
                /* Equirectangular: azimuth wraps around the dome, polar
                 * angle from the zenith maps to V.  This keeps cloud shapes
                 * instead of the radial streaks of a planar projection. */
                v->uv[0] = phi / C3D_AngleFromDegrees(360.0f);
                v->uv[1] = 0.5f + 0.5f * ct;
            }
        }
        GSPGPU_FlushDataCache(s_sky_verts,
                              s_sky_vertex_count * sizeof(F3mVertex));
        C3D_TexBind(0, s_sky_game_tex);
        C3D_DrawElements(GPU_TRIANGLES, s_sky_upper_index_count,
                         C3D_UNSIGNED_SHORT, s_sky_indices);
    }
    C3D_DepthTest(true, GPU_GEQUAL, GPU_WRITE_ALL);
}

void f3m_fog_begin(float near_plane, float far_plane, float density,
                   float gradient, u32 color)
{
    /* FogLut_Exp fills the table from the far plane (exp(-...)=~0) to the
     * near plane (~1).  PICA indexes it from the near end, so the depth
     * input is flipped: near stays clear and the far plane becomes fog. */
    FogLut_Exp(&s_fog_lut, density, gradient, near_plane, far_plane);
    C3D_FogGasMode(GPU_FOG, GPU_PLAIN_DENSITY, true);
    C3D_FogColor(color);
    C3D_FogLutBind(&s_fog_lut);
}

void f3m_fog_end(void)
{
    C3D_FogGasMode(GPU_NO_FOG, GPU_PLAIN_DENSITY, false);
}

bool f3m_cell_visible(const F3mCell* cell, const float eye[3],
                      float yaw_deg, float pitch_deg)
{
    if (!cell) return false;
    float center[3] = {
        (cell->min[0] + cell->max[0]) * 0.5f,
        (cell->min[1] + cell->max[1]) * 0.5f,
        (cell->min[2] + cell->max[2]) * 0.5f,
    };
    float dx = center[0] - eye[0];
    float dy = center[1] - eye[1];
    float dz = center[2] - eye[2];
    float radius = 0.5f * sqrtf(
        (cell->max[0] - cell->min[0]) * (cell->max[0] - cell->min[0]) +
        (cell->max[1] - cell->min[1]) * (cell->max[1] - cell->min[1]) +
        (cell->max[2] - cell->min[2]) * (cell->max[2] - cell->min[2]));
    float dist2 = dx * dx + dy * dy + dz * dz;
    if (dist2 <= radius * radius) return true;      /* camera inside */
    float dist = sqrtf(dist2);
    float yaw = C3D_AngleFromDegrees(yaw_deg);
    float pitch = C3D_AngleFromDegrees(pitch_deg);
    float cp = cosf(pitch);
    float fx = cp * cosf(yaw), fy = cp * sinf(yaw), fz = sinf(pitch);
    float dot = (dx * fx + dy * fy + dz * fz) / dist;
    /* Vertical half-FOV is 27.5 degrees; the aspect is 5:3, so the horizontal
     * half-angle is ~41.5.  Use a generous 75 degrees plus the cell's angular
     * radius: this only rejects cells that are truly behind or far to the
     * side, never something touching the screen edge. */
    const float cos_limit = 0.2588f;               /* cos(75 deg) */
    float angular = asinf(fminf(1.0f, radius / dist));
    float limit = cos_limit * cosf(angular) -
                  sqrtf(1.0f - cos_limit * cos_limit) * sinf(angular);
    return dot >= limit;
}

void f3m_draw_crosshair(void)
{
    if (!s_cross_block || s_cross_index_count == 0) return;
    C3D_Mtx identity;
    Mtx_Identity(&identity);
    C3D_FVUnifMtx4x4(GPU_VERTEX_SHADER, s_uLoc_projection, &identity);
    C3D_FVUnifMtx4x4(GPU_VERTEX_SHADER, s_uLoc_modelView, &identity);

    C3D_FogGasMode(GPU_NO_FOG, GPU_PLAIN_DENSITY, false);
    C3D_DepthTest(false, GPU_ALWAYS, GPU_WRITE_COLOR);
    C3D_CullFace(GPU_CULL_NONE);
    C3D_AlphaBlend(GPU_BLEND_ADD, GPU_BLEND_ADD,
                   GPU_SRC_ALPHA, GPU_ONE_MINUS_SRC_ALPHA,
                   GPU_SRC_ALPHA, GPU_ONE_MINUS_SRC_ALPHA);
    C3D_AlphaTest(false, GPU_ALWAYS, 0);
    C3D_LightEnvBind(&s_light_env);
    C3D_LightEnvBumpMode(&s_light_env, GPU_BUMP_NOT_USED);
    C3D_TexEnv* env = C3D_GetTexEnv(0);
    C3D_TexEnvInit(env);
    C3D_TexEnvColor(env, 0xC0FFFFFF);      /* white, ~75% alpha */
    C3D_TexEnvSrc(env, C3D_Both, GPU_CONSTANT, 0, 0);
    C3D_TexEnvFunc(env, C3D_Both, GPU_REPLACE);
    C3D_TexEnv* env1 = C3D_GetTexEnv(1);
    C3D_TexEnvInit(env1);
    C3D_TexEnvSrc(env1, C3D_Both, GPU_PREVIOUS, 0, 0);
    C3D_TexEnvFunc(env1, C3D_Both, GPU_REPLACE);

    setup_vertex_attrs(false, false);
    set_position_uniforms(1.0f, 0.0f, 0.0f, 0.0f);
    C3D_BufInfo* buf = C3D_GetBufInfo();
    BufInfo_Init(buf);
    BufInfo_Add(buf, s_cross_block, sizeof(F3mVertex), 4, 0x3210);
    u16* idx = (u16*)((u8*)s_cross_block + 8 * sizeof(F3mVertex));
    C3D_DrawElements(GPU_TRIANGLES, s_cross_index_count,
                     C3D_UNSIGNED_SHORT, idx);
    C3D_DepthTest(true, GPU_GEQUAL, GPU_WRITE_ALL);
}

/* ---- physics debug draw -------------------------------------------------- */

void f3m_draw_debug_box(const float centre[3], const float half[3],
                        const float rotation[4], u32 rgba)
{
    if (!s_debug_box_block || s_debug_box_index_count == 0) return;
    if (!s_view_valid) return;

    /* model = T(centre) * R(quat) * S(half), column-vector convention. */
    float x = rotation[0], y = rotation[1], z = rotation[2], w = rotation[3];
    float xx = x * x, yy = y * y, zz = z * z;
    float xy = x * y, xz = x * z, yz = y * z;
    float wx = w * x, wy = w * y, wz = w * z;
    C3D_Mtx model, mv;
    model.r[0].x = (1.0f - 2.0f * (yy + zz)) * half[0];
    model.r[0].y = (2.0f * (xy - wz)) * half[1];
    model.r[0].z = (2.0f * (xz + wy)) * half[2];
    model.r[0].w = centre[0];
    model.r[1].x = (2.0f * (xy + wz)) * half[0];
    model.r[1].y = (1.0f - 2.0f * (xx + zz)) * half[1];
    model.r[1].z = (2.0f * (yz - wx)) * half[2];
    model.r[1].w = centre[1];
    model.r[2].x = (2.0f * (xz - wy)) * half[0];
    model.r[2].y = (2.0f * (yz + wx)) * half[1];
    model.r[2].z = (1.0f - 2.0f * (xx + yy)) * half[2];
    model.r[2].w = centre[2];
    model.r[3].x = 0.0f;
    model.r[3].y = 0.0f;
    model.r[3].z = 0.0f;
    model.r[3].w = 1.0f;
    Mtx_Multiply(&mv, &s_view, &model);
    C3D_FVUnifMtx4x4(GPU_VERTEX_SHADER, s_uLoc_modelView, &mv);

    C3D_FogGasMode(GPU_NO_FOG, GPU_PLAIN_DENSITY, false);
    C3D_DepthTest(true, GPU_GEQUAL, GPU_WRITE_COLOR);
    C3D_CullFace(GPU_CULL_NONE);
    C3D_AlphaBlend(GPU_BLEND_ADD, GPU_BLEND_ADD,
                   GPU_SRC_ALPHA, GPU_ONE_MINUS_SRC_ALPHA,
                   GPU_SRC_ALPHA, GPU_ONE_MINUS_SRC_ALPHA);
    C3D_AlphaTest(false, GPU_ALWAYS, 0);
    C3D_LightEnvBind(&s_light_env);
    C3D_LightEnvBumpMode(&s_light_env, GPU_BUMP_NOT_USED);
    C3D_TexEnv* env = C3D_GetTexEnv(0);
    C3D_TexEnvInit(env);
    C3D_TexEnvColor(env, rgba);
    C3D_TexEnvSrc(env, C3D_Both, GPU_CONSTANT, 0, 0);
    C3D_TexEnvFunc(env, C3D_Both, GPU_REPLACE);
    C3D_TexEnv* env1 = C3D_GetTexEnv(1);
    C3D_TexEnvInit(env1);
    C3D_TexEnvSrc(env1, C3D_Both, GPU_PREVIOUS, 0, 0);
    C3D_TexEnvFunc(env1, C3D_Both, GPU_REPLACE);

    setup_vertex_attrs(false, false);
    set_position_uniforms(1.0f, 0.0f, 0.0f, 0.0f);
    C3D_BufInfo* buf = C3D_GetBufInfo();
    BufInfo_Init(buf);
    BufInfo_Add(buf, s_debug_box_block, sizeof(F3mVertex), 4, 0x3210);
    u16* idx = (u16*)((u8*)s_debug_box_block +
                      F3M_DEBUG_BOX_VERTS * sizeof(F3mVertex));
    C3D_DrawElements(GPU_TRIANGLES, s_debug_box_index_count,
                     C3D_UNSIGNED_SHORT, idx);

    /* Put the camera modelView back so the next pass is unaffected. */
    C3D_Mtx identity;
    Mtx_Identity(&identity);
    Mtx_Multiply(&mv, &s_view, &identity);
    C3D_FVUnifMtx4x4(GPU_VERTEX_SHADER, s_uLoc_modelView, &mv);
    C3D_DepthTest(true, GPU_GEQUAL, GPU_WRITE_ALL);
}

/* ---- top-screen HUD batch ------------------------------------------------ */

static u32 ui_tev_color(u32 rgba)
{
    u32 r = (rgba >> 24) & 0xFFu;
    u32 g = (rgba >> 16) & 0xFFu;
    u32 b = (rgba >> 8) & 0xFFu;
    u32 a = rgba & 0xFFu;
    /* TEV constants are ABGR. */
    return (a << 24) | (b << 16) | (g << 8) | r;
}

static void ui_prepare_vertex(F3mUiVertex* v, int index, float x, float y)
{
    (void)index;
    v->position[0] = x;
    v->position[1] = y;
    v->position[2] = 0.5f;
    v->uv[0] = 0.0f;
    v->uv[1] = 0.0f;
    v->normal[0] = 0;
    v->normal[1] = 0;
    v->normal[2] = 127;
    v->normal[3] = 0;
    v->tangent[0] = 127;
    v->tangent[1] = 0;
    v->tangent[2] = 0;
    v->tangent[3] = 0;
}

void f3m_ui_begin(void)
{
    C3D_Mtx projection;
    C3D_Mtx identity;
    C3D_TexEnv* env;
    C3D_TexEnv* env1;
    C3D_BufInfo* buf;
    if (!s_ui_verts)
        return;
    s_ui_vert_count = 0;
    s_ui_run_count = 0;
    s_ui_has_color = false;
    s_ui_color = 0;
    C3D_BindProgram(&s_program);

    /* The top screen is stored rotated.  Mtx_OrthoTilt applies the same
     * quarter-turn as Mtx_PerspTilt, so NDC y=+1 is physical up and NDC
     * x=+1 is physical right, exactly like the world pass. */
    Mtx_OrthoTilt(&projection, -1.0f, 1.0f, -1.0f, 1.0f, -1.0f, 1.0f,
                  false);
    Mtx_Identity(&identity);
    C3D_FVUnifMtx4x4(GPU_VERTEX_SHADER, s_uLoc_projection, &projection);
    C3D_FVUnifMtx4x4(GPU_VERTEX_SHADER, s_uLoc_modelView, &identity);

    C3D_FogGasMode(GPU_NO_FOG, GPU_PLAIN_DENSITY, false);
    C3D_DepthTest(false, GPU_ALWAYS, GPU_WRITE_COLOR);
    C3D_CullFace(GPU_CULL_NONE);
    C3D_AlphaBlend(GPU_BLEND_ADD, GPU_BLEND_ADD,
                   GPU_SRC_ALPHA, GPU_ONE_MINUS_SRC_ALPHA,
                   GPU_SRC_ALPHA, GPU_ONE_MINUS_SRC_ALPHA);
    C3D_AlphaTest(false, GPU_ALWAYS, 0);
    C3D_LightEnvBind(&s_light_env);
    C3D_LightEnvBumpMode(&s_light_env, GPU_BUMP_NOT_USED);

    env = C3D_GetTexEnv(0);
    C3D_TexEnvInit(env);
    C3D_TexEnvColor(env, 0xFFFFFFFF);
    C3D_TexEnvSrc(env, C3D_Both, GPU_CONSTANT, 0, 0);
    C3D_TexEnvFunc(env, C3D_Both, GPU_REPLACE);
    env1 = C3D_GetTexEnv(1);
    C3D_TexEnvInit(env1);
    C3D_TexEnvSrc(env1, C3D_Both, GPU_PREVIOUS, 0, 0);
    C3D_TexEnvFunc(env1, C3D_Both, GPU_REPLACE);
    s_ui_env0 = env;

    /* Packed byte normals/tangents, float positions: the F3mUiVertex layout. */
    setup_vertex_attrs(true, false);
    set_position_uniforms(1.0f, 0.0f, 0.0f, 0.0f);
    buf = C3D_GetBufInfo();
    BufInfo_Init(buf);
    BufInfo_Add(buf, s_ui_verts, sizeof(F3mUiVertex), 4, 0x3210);
}

void f3m_ui_quad(float x0, float y0, float x1, float y1, u32 rgba)
{
    F3mUiVertex* v;
    if (!s_ui_verts)
        return;
    if (s_ui_vert_count + 6 > F3M_UI_MAX_VERTS)
        return;
    if (!s_ui_has_color || s_ui_color != rgba)
    {
        if (s_ui_run_count >= F3M_UI_MAX_RUNS)
            return;
        s_ui_runs[s_ui_run_count].first = s_ui_vert_count;
        s_ui_runs[s_ui_run_count].count = 0;
        s_ui_runs[s_ui_run_count].color = rgba;
        ++s_ui_run_count;
        s_ui_color = rgba;
        s_ui_has_color = true;
    }
    v = &s_ui_verts[s_ui_vert_count];
    ui_prepare_vertex(v + 0, 0, x0, y0);
    ui_prepare_vertex(v + 1, 1, x1, y0);
    ui_prepare_vertex(v + 2, 2, x1, y1);
    ui_prepare_vertex(v + 3, 3, x0, y0);
    ui_prepare_vertex(v + 4, 4, x1, y1);
    ui_prepare_vertex(v + 5, 5, x0, y1);
    s_ui_vert_count += 6;
    s_ui_runs[s_ui_run_count - 1].count += 6;
}

void f3m_ui_tri(float x0, float y0, float x1, float y1, float x2, float y2,
                u32 rgba)
{
    F3mUiVertex* v;
    if (!s_ui_verts)
        return;
    if (s_ui_vert_count + 3 > F3M_UI_MAX_VERTS)
        return;
    if (!s_ui_has_color || s_ui_color != rgba)
    {
        if (s_ui_run_count >= F3M_UI_MAX_RUNS)
            return;
        s_ui_runs[s_ui_run_count].first = s_ui_vert_count;
        s_ui_runs[s_ui_run_count].count = 0;
        s_ui_runs[s_ui_run_count].color = rgba;
        ++s_ui_run_count;
        s_ui_color = rgba;
        s_ui_has_color = true;
    }
    v = &s_ui_verts[s_ui_vert_count];
    ui_prepare_vertex(v + 0, 0, x0, y0);
    ui_prepare_vertex(v + 1, 1, x1, y1);
    ui_prepare_vertex(v + 2, 2, x2, y2);
    s_ui_vert_count += 3;
    s_ui_runs[s_ui_run_count - 1].count += 3;
}

void f3m_ui_end(void)
{
    int i;
    if (!s_ui_verts || !s_ui_indices || s_ui_run_count == 0)
        return;
    GSPGPU_FlushDataCache(s_ui_verts,
                          (size_t)s_ui_vert_count * sizeof(F3mUiVertex));
    for (i = 0; i < s_ui_run_count; ++i)
    {
        if (s_ui_runs[i].count <= 0)
            continue;
        C3D_TexEnvColor(s_ui_env0, ui_tev_color(s_ui_runs[i].color));
        /* The constant is shadow state; mark it dirty or every run after the
         * first draws with the first colour of the frame. */
        C3D_DirtyTexEnv(s_ui_env0);
        /* The UI is a plain triangle list.  Indexed draws go through the same
         * PICA path as the world geometry; C3D_DrawArrays on the emulator is
         * both slower and, after long runs, a source of driver crashes. */
        C3D_DrawElements(GPU_TRIANGLES, s_ui_runs[i].count,
                         C3D_UNSIGNED_SHORT, s_ui_indices + s_ui_runs[i].first);
    }
    s_ui_vert_count = 0;
    s_ui_run_count = 0;
    s_ui_has_color = false;
    C3D_DepthTest(true, GPU_GEQUAL, GPU_WRITE_ALL);
}

/* Conservative per-mesh frustum test.  The AABB is treated as a sphere, so a
 * mesh is only rejected when it is fully outside all four side planes (or
 * behind the eye / past the far plane).  Meshes straddling the near plane are
 * always kept. */
static bool mesh_visible(const F3mMesh* m)
{
    if (!s_cull_enabled || s_dbg_nocull || m->vertex_count == 0)
        return true;
    float cx = (m->min[0] + m->max[0]) * 0.5f;
    float cy = (m->min[1] + m->max[1]) * 0.5f;
    float cz = (m->min[2] + m->max[2]) * 0.5f;
    float dx = cx - s_cam_eye[0];
    float dy = cy - s_cam_eye[1];
    float dz = cz - s_cam_eye[2];
    float ex = (m->max[0] - m->min[0]) * 0.5f;
    float ey = (m->max[1] - m->min[1]) * 0.5f;
    float ez = (m->max[2] - m->min[2]) * 0.5f;
    float radius = sqrtf(ex * ex + ey * ey + ez * ez);
    float depth = dx * s_cam_fwd[0] + dy * s_cam_fwd[1] + dz * s_cam_fwd[2];
    if (depth + radius < 0.0f) return false;
    if (depth - radius > s_cam_far) return false;
    /* Small props far away: fog and the LOD carpet already hide the hole,
     * and skipping them saves vertex shading and alpha-test overdraw. */
    if (!s_dbg_nodist && radius < 320.0f && depth - radius > 8000.0f)
        return false;
    if (depth < radius) return true;
    float h = fabsf(dx * s_cam_right[0] + dy * s_cam_right[1] +
                    dz * s_cam_right[2]);
    if (h > depth * s_cam_tan_h + radius) return false;
    float v = fabsf(dx * s_cam_up[0] + dy * s_cam_up[1] + dz * s_cam_up[2]);
    if (v > depth * s_cam_tan_v + radius) return false;
    return true;
}

/* TEV configurations used by the world batches. */
enum
{
    TEV0_LIT_TEX,
    TEV0_LIT_UNTEX,
    TEV0_UNLIT_TEX,
    TEV0_UNLIT_UNTEX,
    TEV0_DEBUG_TEX,
    TEV0_DEBUG_UNTEX,
    TEV0_FLAT,
};
enum { TEV1_PASS, TEV1_DETAIL };

void f3m_draw_cell_pass(F3mCell* c, bool transparent, int water_filter)
{
    /* Safe point: FrameBegin(SYNCDRAW) has already waited for the previous
     * frame, so textures whose last user was streamed out can be freed now. */
    f3m_texture_cache_flush();
    if (s_dbg_drawtrace || s_dbg_loadtrace)
        event_log_write(EVT_GPU,
                        "event=pass cell=%s gx=%d gy=%d transparent=%d water=%d "
                        "meshes=%d",
                        c->name[0] ? c->name : "-", c->grid_x, c->grid_y,
                        transparent ? 1 : 0, water_filter, c->mesh_count);
    if (s_dbg_nowater && transparent && water_filter == 1)
        return;
    C3D_TexEnv* env = C3D_GetTexEnv(0);
    C3D_TexEnv* env1 = C3D_GetTexEnv(1);
    /* Every C3D_* setter queues GPU commands.  Neighbouring world batches
     * usually share texture, blend, cull and TEV state, so remember the last
     * emitted value and skip redundant writes.  Sentinels mean "unknown" and
     * force the first batch of a pass to configure everything. */
    int st_tev0 = -1, st_tev1 = -1;
    int st_cull = -1, st_blend = -2, st_atest = -2, st_bump = -1;
    float st_scale = -1.0f;
    float st_pos_scale = -1.0f;
    float st_origin[3] = { 0.0f, 0.0f, 0.0f };
    u32 st_color = 0xFFFFFFFFu;
    C3D_Tex* st_tex0 = NULL;
    C3D_Tex* st_tex1 = NULL;
    int attr_layout = -1;
    C3D_LightEnvBind(&s_light_env);

    /* Textured meshes must come first.  If an untextured mesh is the first
     * draw of a TEV pass, PICA200 leaves the following lit meshes sampling
     * white instead of their diffuse map (seen with the window-glow batch).
     * In the transparent pass water goes before glass/props: it is the
     * background layer, everything else should blend over it.
     * water_filter: -1 = normal order, 0 = only non-water, 1 = only water. */
    int wstart = transparent ? (water_filter >= 0 ? water_filter : 1) : 0;
    int wend = transparent ? (water_filter >= 0 ? water_filter : 0) : 0;
    for (int textured = 1; textured >= 0; --textured)
    for (int water = wstart; water >= wend; --water)
    for (int i = 0; i < c->mesh_count; ++i)
    {
        F3mMesh* m = &c->meshes[i];
        /* Alpha-tested cutouts (foliage, fences, vehicle glass) are opaque for
         * depth purposes.  Drawing them in the blend pass with depth writes
         * off is both visually wrong and, on the emulator, the state that
         * precedes a driver fault in the transparent batch. */
        bool as_opaque = !m->transparent || s_dbg_all_opaque ||
                         (s_dbg_atest_opaque && m->alpha_test);
        if (as_opaque != !transparent) continue;
        if (s_dbg_notrans && transparent) continue;
        if (s_dbg_notrans_big && transparent &&
            m->index_count > 20000u * 3u) continue;
        if (s_dbg_notrans_untex && transparent && !m->has_texture) continue;
        if (s_dbg_noeffects && transparent && m->unlit) continue;
        if (transparent && (int)m->water != water) continue;
        if ((int)m->has_texture != textured) continue;
        ++s_stats.meshes;
        if (!s_dbg_big_meshes &&
            (m->vertex_count > 32767u ||
             (m->transparent && m->index_count > 16384u * 3u)))
        {
            /* 16-bit vertex indices and very large transparent foliage
             * batches are the two classes that crash the emulator driver. */
            ++s_stats.culled;
            continue;
        }
        if (!mesh_visible(m))
        {
            ++s_stats.culled;
            continue;
        }

        bool use_detail = m->detail && !s_dbg_nodetail;
        bool use_normal = m->has_normal && !s_dbg_nonormal && !use_detail;

        int bump = (!m->unlit && use_normal) ? 1 : 0;
        if (bump != st_bump)
        {
            C3D_LightEnvBumpMode(&s_light_env,
                                 bump ? GPU_BUMP_AS_BUMP
                                      : GPU_BUMP_NOT_USED);
            st_bump = bump;
        }
        if ((use_normal || use_detail) && m->normal_tex != st_tex1)
        {
            /* Unit 1 carries the normal map, or the tiled detail map for
             * terrain (FLAG_DETAIL).  The old code only bound it for normal
             * maps, so detail meshes sampled whatever unit 1 held last. */
            C3D_TexBind(1, m->normal_tex);
            st_tex1 = m->normal_tex;
            ++s_stats.tex_binds;
        }
        /* Normal maps use the vertex UV unchanged; terrain detail maps tile
         * the same UV several times per cell. */
        float scale = use_detail ? 8.0f : 1.0f;
        if (scale != st_scale)
        {
            C3D_FVUnifSet(GPU_VERTEX_SHADER, s_uLoc_tex1scale,
                          scale, 0.0f, 0.0f, 0.0f);
            st_scale = scale;
        }

        u32 alpha = (u32)(m->alpha * 255.0f);
        if (alpha > 255) alpha = 255;
        /* Textures already carry the diffuse colour; only untextured
         * geometry (window glows, water, small props) uses the material
         * colour.  TEV colours are ABGR. */
        u32 tint = m->has_texture ? 0x00FFFFFFu : m->tint;
        u32 color = (alpha << 24) | tint;
        int tev0;
        if (s_batch_colors)
        {
            int seed = i * 37 + (int)(((uintptr_t)c >> 6) & 0x7FFF);
            color = batch_color(seed);
            tev0 = TEV0_FLAT;
            static int s_batch_logged;
            if (s_batch_logged < 400)
            {
                plat_log("render: batchcell %08X mesh %d colour %08X\n",
                         (unsigned)(uintptr_t)c, i, (unsigned)color);
                ++s_batch_logged;
            }
        }
        else if (s_dbg_notex)
            tev0 = m->has_texture ? TEV0_DEBUG_TEX : TEV0_DEBUG_UNTEX;
        else if (m->unlit)
            tev0 = m->has_texture ? TEV0_UNLIT_TEX : TEV0_UNLIT_UNTEX;
        else
            tev0 = m->has_texture ? TEV0_LIT_TEX : TEV0_LIT_UNTEX;

        if (tev0 != st_tev0)
        {
            C3D_TexEnvInit(env);
            switch (tev0)
            {
                case TEV0_LIT_TEX:
                    C3D_TexEnvSrc(env, C3D_Both, GPU_TEXTURE0,
                                  GPU_FRAGMENT_PRIMARY_COLOR, 0);
                    C3D_TexEnvFunc(env, C3D_Both, GPU_MODULATE);
                    break;
                case TEV0_LIT_UNTEX:
                    C3D_TexEnvSrc(env, C3D_Both, GPU_FRAGMENT_PRIMARY_COLOR,
                                  GPU_CONSTANT, 0);
                    C3D_TexEnvFunc(env, C3D_Both, GPU_MODULATE);
                    break;
                case TEV0_UNLIT_TEX:
                    C3D_TexEnvSrc(env, C3D_Both, GPU_TEXTURE0, GPU_CONSTANT, 0);
                    C3D_TexEnvFunc(env, C3D_Both, GPU_MODULATE);
                    break;
                case TEV0_UNLIT_UNTEX:
                case TEV0_FLAT:
                    C3D_TexEnvSrc(env, C3D_Both, GPU_CONSTANT, 0, 0);
                    C3D_TexEnvFunc(env, C3D_Both, GPU_REPLACE);
                    break;
                case TEV0_DEBUG_TEX:
                    C3D_TexEnvSrc(env, C3D_Both, GPU_TEXTURE0, 0, 0);
                    C3D_TexEnvFunc(env, C3D_Both, GPU_REPLACE);
                    break;
                default:   /* TEV0_DEBUG_UNTEX */
                    C3D_TexEnvSrc(env, C3D_Both, GPU_CONSTANT, 0, 0);
                    C3D_TexEnvFunc(env, C3D_Both, GPU_REPLACE);
                    break;
            }
            st_tev0 = tev0;
            st_color = 0xFFFFFFFFu;   /* prove the constant below is rewritten */
            C3D_DirtyTexEnv(env);
            ++s_stats.tev_updates;
        }
        if (color != st_color || tev0 == TEV0_FLAT)
        {
            C3D_TexEnvColor(env, color);
            /* C3D_TexEnvColor only updates the shadow state; without this the
             * GPU keeps using the first colour of the pass for every mesh,
             * which breaks material tints and transparency. */
            C3D_DirtyTexEnv(env);
            st_color = color;
        }
        int tev1 = (use_detail && !s_dbg_notex && !s_batch_colors)
                 ? TEV1_DETAIL : TEV1_PASS;
        if (tev1 != st_tev1)
        {
            C3D_TexEnvInit(env1);
            if (tev1 == TEV1_DETAIL)
            {
                /* PICA interpolate is (A - B) * C + B.  Blend 25% tiled
                 * ground detail (unit 1) over 75% of the baked cell texture,
                 * using the constant's alpha broadcast to RGB as the factor. */
                C3D_TexEnvColor(env1, 0x40FFFFFFu);
                C3D_TexEnvSrc(env1, C3D_RGB,
                              GPU_TEXTURE1, GPU_PREVIOUS, GPU_CONSTANT);
                C3D_TexEnvOpRgb(env1, GPU_TEVOP_RGB_SRC_COLOR,
                                GPU_TEVOP_RGB_SRC_COLOR,
                                GPU_TEVOP_RGB_SRC_ALPHA);
                C3D_TexEnvFunc(env1, C3D_RGB, GPU_INTERPOLATE);
                C3D_TexEnvSrc(env1, C3D_Alpha, GPU_PREVIOUS, 0, 0);
                C3D_TexEnvFunc(env1, C3D_Alpha, GPU_REPLACE);
            }
            else
            {
                C3D_TexEnvSrc(env1, C3D_Both, GPU_PREVIOUS, 0, 0);
                C3D_TexEnvFunc(env1, C3D_Both, GPU_REPLACE);
            }
            st_tev1 = tev1;
            C3D_DirtyTexEnv(env1);
            ++s_stats.tev_updates;
        }
        if (m->has_texture && m->tex != st_tex0)
        {
            C3D_TexBind(0, m->tex);
            st_tex0 = m->tex;
            ++s_stats.tex_binds;
        }
        /* Gamebryo marks two-sided materials with NiStencilProperty.  Culling
         * the rest roughly halves fragment work for walls and terrain; it is
         * disabled only where the original really draws both faces. */
        int cull = m->two_sided ? 0 : 1;
        if (cull != st_cull)
        {
            C3D_CullFace(cull ? GPU_CULL_BACK_CCW : GPU_CULL_NONE);
            st_cull = cull;
        }

        int blend = 0;
        if (transparent && !s_dbg_noalpha && !s_batch_colors &&
            !(m->alpha_test && s_dbg_noatestblend))
            blend = 1 + ((int)m->blend_src << 8) + (int)m->blend_dst;
        if (blend != st_blend)
        {
            if (blend)
            {
                GPU_BLENDFACTOR src = blend_factor(m->blend_src);
                GPU_BLENDFACTOR dst = blend_factor(m->blend_dst);
                C3D_AlphaBlend(GPU_BLEND_ADD, GPU_BLEND_ADD, src, dst, src, dst);
            }
            else
            {
                C3D_AlphaBlend(GPU_BLEND_ADD, GPU_BLEND_ADD,
                               GPU_ONE, GPU_ZERO, GPU_ONE, GPU_ZERO);
            }
            st_blend = blend;
        }
        int atest = -1;
        if (!s_dbg_noalpha && !s_dbg_noatest && !s_batch_colors &&
            m->alpha_test)
            atest = ((int)m->alpha_func << 8) | m->alpha_threshold;
        if (atest != st_atest)
        {
            if (atest < 0)
                C3D_AlphaTest(false, GPU_ALWAYS, 0);
            else
                C3D_AlphaTest(true, alpha_test_func(m->alpha_func),
                              m->alpha_threshold);
            st_atest = atest;
        }

        ++s_stats.draws;
        s_stats.triangles += (int)(m->index_count / 3);
        if (m->has_texture) ++s_stats.textured;
        if (transparent) ++s_stats.blended;
        int layout = (m->packed ? 1 : 0) | (m->quantized ? 2 : 0);
        if (layout != attr_layout)
        {
            setup_vertex_attrs(m->packed, m->quantized);
            attr_layout = layout;
        }
        float want_scale = m->quantized ? m->pos_scale : 1.0f;
        float ox = m->quantized ? m->origin[0] : 0.0f;
        float oy = m->quantized ? m->origin[1] : 0.0f;
        float oz = m->quantized ? m->origin[2] : 0.0f;
        if (want_scale != st_pos_scale || ox != st_origin[0] ||
            oy != st_origin[1] || oz != st_origin[2])
        {
            set_position_uniforms(want_scale, ox, oy, oz);
            st_pos_scale = want_scale;
            st_origin[0] = ox;
            st_origin[1] = oy;
            st_origin[2] = oz;
        }
        C3D_BufInfo* buf = C3D_GetBufInfo();
        BufInfo_Init(buf);
        BufInfo_Add(buf, m->vertices, (int)m->vertex_stride, 4, 0x3210);
        if (s_dbg_drawtrace)
            plat_log("render: draw %s(%d,%d) mesh %d: %u verts, %u tris, %s%s\n",
                     c->name[0] ? c->name : "cell", c->grid_x, c->grid_y, i,
                     (unsigned)m->vertex_count,
                     (unsigned)(m->index_count / 3),
                     m->packed ? "packed" : "float",
                     m->quantized ? "+q" : "");
        {
            /* A single very large index batch (the maize/plant meshes are
             * ~40-55k triangles) is what the emulator's Vulkan backend trips
             * over.  Split it into bounded draws; the vertex buffer and all
             * state stay the same, only the index range changes. */
            int remaining = (int)m->index_count;
            int start = 0;
            int chunks = 0;
            while (remaining > 0)
            {
                int count = remaining;
                if (count > F3M_MAX_CHUNK_INDICES)
                    count = F3M_MAX_CHUNK_INDICES;
                count -= count % 3;
                if (count <= 0)
                    break;
                C3D_DrawElements(GPU_TRIANGLES, count, C3D_UNSIGNED_SHORT,
                                 m->indices + start);
                start += count;
                remaining -= count;
                ++chunks;
            }
            if (chunks > 1)
            {
                s_stats.draws += chunks - 1;
                if (s_dbg_drawtrace)
                    event_log_write(EVT_GPU,
                                    "event=mesh_chunks cell=%s gx=%d gy=%d "
                                    "mesh=%d verts=%u tris=%u chunks=%d",
                                    c->name[0] ? c->name : "-", c->grid_x,
                                    c->grid_y, i, (unsigned)m->vertex_count,
                                    (unsigned)(m->index_count / 3), chunks);
            }
        }
        if (s_dbg_nostate)
        {
            st_tev0 = st_tev1 = st_cull = st_blend = st_atest = st_bump = -1;
            st_scale = -1.0f;
            st_pos_scale = -1.0f;
            st_color = 0xFFFFFFFFu;
            st_tex0 = st_tex1 = NULL;
        }
    }
    C3D_AlphaTest(false, GPU_ALWAYS, 0);
}

void f3m_draw_cell(C3D_RenderTarget* target, F3mCell* c, const float eye[3],
                   float yaw_deg, float pitch_deg, float far_plane)
{
    f3m_camera_begin(eye, yaw_deg, pitch_deg, far_plane);
    C3D_AlphaBlend(GPU_BLEND_ADD, GPU_BLEND_ADD,
                   GPU_ONE, GPU_ZERO, GPU_ONE, GPU_ZERO);
    C3D_DepthTest(true, GPU_GEQUAL, GPU_WRITE_ALL);
    f3m_draw_cell_pass(c, false, -1);

    C3D_AlphaBlend(GPU_BLEND_ADD, GPU_BLEND_ADD,
                   GPU_SRC_ALPHA, GPU_ONE_MINUS_SRC_ALPHA,
                   GPU_SRC_ALPHA, GPU_ONE_MINUS_SRC_ALPHA);
    C3D_DepthTest(true, GPU_GEQUAL, GPU_WRITE_COLOR);
    f3m_draw_cell_pass(c, true, -1);
}

void f3m_draw_cell_auto(C3D_RenderTarget* target, F3mCell* c)
{    if (c->has_camera)
    {
        f3m_draw_cell(target, c, c->eye, c->yaw, c->pitch, c->distance * 10.0f);
        return;
    }
    C3D_FVec eye = FVec4_New(c->center[0], c->center[1] - c->distance,
                             c->center[2] + c->distance * 0.15f, 1.0f);
    C3D_FVec at = FVec4_New(c->center[0], c->center[1], c->center[2], 1.0f);
    /* The orbit camera applies a translate/rotate model matrix, so the mesh
     * AABBs (stored in vertex space) no longer match this frustum. */
    s_cull_enabled = false;
    C3D_FVec up = FVec4_New(0.0f, 0.0f, 1.0f, 0.0f);
    C3D_Mtx view, model, mv;
    Mtx_LookAt(&view, eye, at, up, false);
    Mtx_Identity(&model);
    Mtx_Translate(&model, -c->center[0], -c->center[1], -c->center[2], true);
    Mtx_RotateZ(&model, c->angle, false);
    Mtx_Multiply(&mv, &view, &model);
    Mtx_PerspTilt(&s_projection, C3D_AngleFromDegrees(40.0f),
                  C3D_AspectRatioTop, 1.0f, c->distance * 10.0f, false);
    C3D_FVUnifMtx4x4(GPU_VERTEX_SHADER, s_uLoc_projection, &s_projection);
    C3D_FVUnifMtx4x4(GPU_VERTEX_SHADER, s_uLoc_modelView, &mv);

    C3D_AlphaBlend(GPU_BLEND_ADD, GPU_BLEND_ADD,
                   GPU_ONE, GPU_ZERO, GPU_ONE, GPU_ZERO);
    C3D_DepthTest(true, GPU_GEQUAL, GPU_WRITE_ALL);
    f3m_draw_cell_pass(c, false, -1);

    C3D_AlphaBlend(GPU_BLEND_ADD, GPU_BLEND_ADD,
                   GPU_SRC_ALPHA, GPU_ONE_MINUS_SRC_ALPHA,
                   GPU_SRC_ALPHA, GPU_ONE_MINUS_SRC_ALPHA);
    C3D_DepthTest(true, GPU_GEQUAL, GPU_WRITE_COLOR);
    f3m_draw_cell_pass(c, true, -1);
}
