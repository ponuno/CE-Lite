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
#include "render_f3m.h"
#include "meshview_shbin.h"

static F3mCell s_cells[F3M_MAX_CELLS];
static F3mCell s_active;
static int s_cell_count;
static bool s_streaming;
static char s_scene_path[512];
static char s_asset_root[512];
static u32 s_version = 2;   /* F3M file version: 1 has 8-float vertices */

static DVLB_s* s_dvlb;
static shaderProgram_s s_program;
static int s_uLoc_projection;
static int s_uLoc_modelView;
static int s_uLoc_tex1scale;
static C3D_Mtx s_projection;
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
static int s_cross_index_count;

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
} F3mTexEntry;
static F3mTexEntry s_tex_cache[F3M_TEX_CACHE_MAX];
static int s_tex_cache_count;

static void release_texture_slot(int slot)
{
    if (slot < 0 || slot >= s_tex_cache_count) return;
    F3mTexEntry* entry = &s_tex_cache[slot];
    if (entry->refs > 0) --entry->refs;
}

int f3m_texture_cache_count(void)
{
    int n = 0;
    for (int i = 0; i < s_tex_cache_count; ++i)
        if (s_tex_cache[i].t3x && !s_tex_cache[i].failed) ++n;
    return n;
}

static void free_texture_entry(F3mTexEntry* entry)
{
    if (entry->t3x) Tex3DS_TextureFree(entry->t3x);
    if (entry->tex) { C3D_TexDelete(entry->tex); free(entry->tex); }
    memset(entry, 0, sizeof *entry);
}

void f3m_texture_cache_clear(void)
{
    for (int i = 0; i < s_tex_cache_count; ++i)
        free_texture_entry(&s_tex_cache[i]);
    s_tex_cache_count = 0;
}

/* Reuse a slot whose last user was unloaded; keep every texture still
 * referenced by a resident cell. */
static int alloc_texture_slot(void)
{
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
        if (!strcmp(s_tex_cache[i].key, key)) return i;
    return -1;
}


static bool read_exact(FILE* f, void* out, size_t size)
{
    return fread(out, 1, size, f) == size;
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
        *tex = entry->tex;
        *has = true;
        *slot_out = (s16)slot;
        return entry->t3x;
    }
    if (s_tex_cache_count >= F3M_TEX_CACHE_MAX)
    {
        int reused = alloc_texture_slot();
        if (reused < 0)
        {
            plat_log("render: texture cache full (%d in use), dropping %s\n",
                     s_tex_cache_count, full);
            return NULL;
        }
        slot = reused;
    }
    else
        slot = s_tex_cache_count++;
    F3mTexEntry* entry = &s_tex_cache[slot];
    memset(entry, 0, sizeof *entry);
    snprintf(entry->key, sizeof entry->key, "%s", full);
    entry->tex = (C3D_Tex*)calloc(1, sizeof(C3D_Tex));
    if (!entry->tex) return NULL;
    FILE* tf = fopen(full, "rb");
    if (!tf)
    {
        plat_log("render: texture missing: %s\n", full);
        entry->failed = true;
        return NULL;
    }
    Tex3DS_Texture t3x = Tex3DS_TextureImportStdio(tf, entry->tex, NULL, false);
    fclose(tf);
    if (!t3x)
    {
        plat_log("render: texture import failed: %s\n", full);
        entry->failed = true;
        return NULL;
    }
    entry->t3x = t3x;
    entry->refs = 1;
    *tex = entry->tex;
    *has = true;
    *slot_out = (s16)slot;
    C3D_TexSetFilter(entry->tex, GPU_LINEAR, GPU_LINEAR);
    C3D_TexSetFilterMipmap(entry->tex, GPU_LINEAR);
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

static bool load_mesh(FILE* f, F3mMesh* m, const char* asset_root,
                      const char* label, int index)
{
    u32 tex_len, normal_len = 0, flags = 0;
    float color[4];
    m->tex_slot = -1;
    m->normal_slot = -1;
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
    }
    else if (!read_exact(f, &tex_len, 4))
        return false;

    m->alpha = color[3];
    m->transparent = m->alpha < 0.999f;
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

    m->vertices = (F3mVertex*)linearAlloc(m->vertex_count * sizeof(F3mVertex));
    m->indices = (u16*)linearAlloc(m->index_count * sizeof(u16));
    if (!m->vertices || !m->indices || m->vertex_count == 0 || m->index_count == 0)
    {
        free(texpath);
        free(nrmpath);
        return false;
    }
    if (s_version >= 2)
    {
        if (!read_exact(f, m->vertices, m->vertex_count * sizeof(F3mVertex)))
        {
            free(texpath);
            free(nrmpath);
            return false;
        }
        for (u32 i = 0; i < m->vertex_count; ++i)
        {
            float* t = m->vertices[i].tangent;
            if (t[0] == 0.0f && t[1] == 0.0f && t[2] == 0.0f)
                fallback_tangent(t, m->vertices[i].normal);
        }
    }
    else
    {
        /* v1: position[3], uv[2], normal[3] only. */
        for (u32 i = 0; i < m->vertex_count; ++i)
        {
            float v[8];
            if (!read_exact(f, v, sizeof v))
            {
                free(texpath);
                free(nrmpath);
                return false;
            }
            F3mVertex* out = &m->vertices[i];
            out->position[0] = v[0]; out->position[1] = v[1]; out->position[2] = v[2];
            out->uv[0] = v[3]; out->uv[1] = v[4];
            out->normal[0] = v[5]; out->normal[1] = v[6]; out->normal[2] = v[7];
            fallback_tangent(out->tangent, out->normal);
        }
    }
    if (!read_exact(f, m->indices, m->index_count * sizeof(u16)))
    {
        free(texpath);
        free(nrmpath);
        return false;
    }
    GSPGPU_FlushDataCache(m->vertices, m->vertex_count * sizeof(F3mVertex));
    GSPGPU_FlushDataCache(m->indices, m->index_count * sizeof(u16));

    if (texpath)
        m->tex3ds = load_texture(asset_root, texpath, &m->tex,
                                 &m->has_texture, &m->tex_slot);
    if (nrmpath)
        m->normal_tex3ds = load_texture(asset_root, nrmpath, &m->normal_tex,
                                        &m->has_normal, &m->normal_slot);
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
    for (int i = 0; i < F3M_MAX_MESHES; ++i)
    {
        F3mMesh* m = &c->meshes[i];
        if (m->tex_slot >= 0) release_texture_slot(m->tex_slot);
        if (m->normal_slot >= 0) release_texture_slot(m->normal_slot);
        m->tex_slot = -1;
        m->normal_slot = -1;
        if (m->vertices) linearFree(m->vertices);
        if (m->indices) linearFree(m->indices);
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
    }
    else if (!read_exact(f, &tex_len, 4))
        return false;
    long vertex_size = (s_version >= 2)
        ? (long)sizeof(F3mVertex) : 8L * (long)sizeof(float);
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
        !read_exact(f, &version, 4) || (version != 1 && version != 2) ||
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
        !read_exact(f, &version, 4) || (version != 1 && version != 2) ||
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
    FILE* f = fopen(path, "rb");
    if (!f)
    {
        plat_log("render: cannot open cell %s\n", path);
        return false;
    }
    char magic[4];
    u32 version, count;
    if (!read_exact(f, magic, 4) || memcmp(magic, "F3M1", 4) ||
        !read_exact(f, &version, 4) || (version != 1 && version != 2) ||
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
    for (u32 i = 0; i < count; ++i)
    {
        if (!skip_mesh(f)) { fclose(f); return false; }
    }
    meta->size = ftell(f) - meta->offset;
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
    snprintf(dst->path, sizeof dst->path, "%s", meta->path);
    dst->is_cell = true;
    s_version = meta->version ? meta->version : s_version;
    FILE* f = fopen(meta->path, "rb");
    if (!f)
    {
        plat_log("render: cannot reopen %s\n", meta->path);
        return false;
    }
    if (fseek(f, dst->offset, SEEK_SET) != 0) { fclose(f); return false; }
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
    for (int i = 0; i < 3; ++i)
        dst->center[i] = (dst->min[i] + dst->max[i]) * 0.5f;
    return true;
}

void f3m_unload_cell(F3mCell* c)
{
    if (!c) return;
    free_meshes(c);
    memset(c, 0, sizeof *c);
    init_cell_slots(c);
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
    s_sky_game_t3x = Tex3DS_TextureImportStdio(f, s_sky_game_tex, NULL, false);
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

static void setup_gpu(void)
{
    s_dvlb = DVLB_ParseFile((u32*)meshview_shbin, meshview_shbin_size);
    shaderProgramInit(&s_program);
    shaderProgramSetVsh(&s_program, &s_dvlb->DVLE[0]);
    C3D_BindProgram(&s_program);
    s_uLoc_projection = shaderInstanceGetUniformLocation(s_program.vertexShader, "projection");
    s_uLoc_modelView = shaderInstanceGetUniformLocation(s_program.vertexShader, "modelView");
    s_uLoc_tex1scale = shaderInstanceGetUniformLocation(s_program.vertexShader, "tex1Scale");
    C3D_FVUnifSet(GPU_VERTEX_SHADER, s_uLoc_tex1scale, 1.0f, 0.0f, 0.0f, 0.0f);

    C3D_AttrInfo* attr = C3D_GetAttrInfo();
    AttrInfo_Init(attr);
    AttrInfo_AddLoader(attr, 0, GPU_FLOAT, 3);
    AttrInfo_AddLoader(attr, 1, GPU_FLOAT, 2);
    AttrInfo_AddLoader(attr, 2, GPU_FLOAT, 3);
    AttrInfo_AddLoader(attr, 3, GPU_FLOAT, 3);   /* tangent */

    C3D_CullFace(GPU_CULL_NONE);
    C3D_DepthTest(true, GPU_GEQUAL, GPU_WRITE_ALL);

    static const C3D_Material material =
    {
        { 0.48f, 0.48f, 0.48f },
        { 0.80f, 0.80f, 0.80f },
        { 0.0f, 0.0f, 0.0f },
        { 0.0f, 0.0f, 0.0f },
        { 0.0f, 0.0f, 0.0f },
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
    C3D_FVec light_pos = FVec4_New(0.35f, 0.45f, 0.82f, 0.0f);
    C3D_LightInit(&s_light, &s_light_env);
    C3D_LightColor(&s_light, 1.0f, 1.0f, 1.0f);
    C3D_LightPosition(&s_light, &light_pos);

    if (!setup_sky())
        plat_log("render: sky setup failed; keeping clear colour\n");
    if (!setup_crosshair())
        plat_log("render: crosshair setup failed\n");
}

bool f3m_gpu_init(C3D_RenderTarget** target)
{
    *target = NULL;
    if (!C3D_Init(C3D_DEFAULT_CMDBUF_SIZE))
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
    *target = t;
    return true;
}

void f3m_gpu_shutdown(C3D_RenderTarget* target)
{
    C3D_FrameSync();
    if (s_cross_block)
    {
        linearFree(s_cross_block);
        s_cross_block = NULL;
        s_cross_index_count = 0;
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
    /* Keep the sun fixed in world space: rotate its direction into view
     * space.  (0.35, 0.45, 0.82) is a high Mojave midday sun. */
    {
        C3D_FVec sun = Mtx_MultiplyFVec3(&view,
                                         FVec4_New(0.35f, 0.45f, 0.82f, 0.0f));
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
    GSPGPU_FlushDataCache(s_sky_verts,
                          s_sky_vertex_count * sizeof(F3mVertex));
    C3D_BufInfo* buf = C3D_GetBufInfo();
    BufInfo_Init(buf);
    BufInfo_Add(buf, s_sky_verts, sizeof(F3mVertex), 4, 0x3210);
    C3D_DrawElements(GPU_TRIANGLES, s_sky_index_count,
                     C3D_UNSIGNED_SHORT, s_sky_indices);

    if (s_sky_game_tex)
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

    C3D_BufInfo* buf = C3D_GetBufInfo();
    BufInfo_Init(buf);
    BufInfo_Add(buf, s_cross_block, sizeof(F3mVertex), 4, 0x3210);
    u16* idx = (u16*)((u8*)s_cross_block + 8 * sizeof(F3mVertex));
    C3D_DrawElements(GPU_TRIANGLES, s_cross_index_count,
                     C3D_UNSIGNED_SHORT, idx);
    C3D_DepthTest(true, GPU_GEQUAL, GPU_WRITE_ALL);
}

void f3m_draw_cell_pass(F3mCell* c, bool transparent, int water_filter)
{
    C3D_TexEnv* env = C3D_GetTexEnv(0);
    C3D_TexEnvInit(env);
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
        if (m->transparent != transparent) continue;
        if (transparent && (int)m->water != water) continue;
        if ((int)m->has_texture != textured) continue;

        /* Keep the light environment bound even for unlit materials: the TEV
         * REPLACE below ignores lighting, but un-binding it here made the
         * following lit meshes in the same pass lose their diffuse texture. */
        C3D_LightEnvBind(&s_light_env);
        if (m->unlit)
            C3D_LightEnvBumpMode(&s_light_env, GPU_BUMP_NOT_USED);
        else
        {
            C3D_LightEnvBumpMode(&s_light_env,
                                 (m->has_normal && !m->detail)
                                 ? GPU_BUMP_AS_BUMP : GPU_BUMP_NOT_USED);
            if (m->has_normal) C3D_TexBind(1, m->normal_tex);
        }
        /* Normal maps use the vertex UV unchanged; terrain detail maps tile
         * the same UV several times per cell. */
        C3D_FVUnifSet(GPU_VERTEX_SHADER, s_uLoc_tex1scale,
                      m->detail ? 8.0f : 1.0f, 0.0f, 0.0f, 0.0f);

        u32 alpha = (u32)(m->alpha * 255.0f);
        if (alpha > 255) alpha = 255;
        /* Textures already carry the diffuse colour; only untextured
         * geometry (window glows, water, small props) uses the material
         * colour.  TEV colours are ABGR. */
        u32 tint = m->has_texture ? 0x00FFFFFFu : m->tint;
        C3D_TexEnvColor(env, (alpha << 24) | tint);
        if (m->unlit)
        {
            if (m->has_texture)
            {
                /* No lighting, but keep the material alpha/tint. */
                C3D_TexEnvSrc(env, C3D_Both, GPU_TEXTURE0, GPU_CONSTANT, 0);
                C3D_TexEnvFunc(env, C3D_Both, GPU_MODULATE);
            }
            else
            {
                C3D_TexEnvSrc(env, C3D_Both, GPU_CONSTANT, 0, 0);
                C3D_TexEnvFunc(env, C3D_Both, GPU_REPLACE);
            }
        }
        else
        {
            C3D_TexEnvSrc(env, C3D_Both,
                          m->has_texture ? GPU_TEXTURE0
                                         : GPU_FRAGMENT_PRIMARY_COLOR,
                          GPU_CONSTANT, 0);
            C3D_TexEnvFunc(env, C3D_Both, GPU_MODULATE);
        }
        C3D_TexEnv* env1 = C3D_GetTexEnv(1);
        C3D_TexEnvInit(env1);
        if (m->detail)
        {
            /* PICA interpolate is (A - B) * C + B.  Blend 25% tiled ground
             * detail (unit 1) over 75% of the baked cell texture, using the
             * constant's alpha broadcast to RGB as the factor. */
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
        if (m->has_texture) C3D_TexBind(0, m->tex);
        /* Gamebryo marks two-sided materials with NiStencilProperty.  Culling
         * the rest roughly halves fragment work for walls and terrain; it is
         * disabled only where the original really draws both faces. */
        C3D_CullFace(m->two_sided ? GPU_CULL_NONE : GPU_CULL_BACK_CCW);

        if (transparent)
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
        C3D_AlphaTest(m->alpha_test, alpha_test_func(m->alpha_func),
                      m->alpha_threshold);

        C3D_BufInfo* buf = C3D_GetBufInfo();
        BufInfo_Init(buf);
        BufInfo_Add(buf, m->vertices, sizeof(F3mVertex), 4, 0x3210);
        C3D_DrawElements(GPU_TRIANGLES, m->index_count, C3D_UNSIGNED_SHORT,
                         m->indices);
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
{
    if (c->has_camera)
    {
        f3m_draw_cell(target, c, c->eye, c->yaw, c->pitch, c->distance * 10.0f);
        return;
    }
    C3D_FVec eye = FVec4_New(c->center[0], c->center[1] - c->distance,
                             c->center[2] + c->distance * 0.15f, 1.0f);
    C3D_FVec at = FVec4_New(c->center[0], c->center[1], c->center[2], 1.0f);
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
