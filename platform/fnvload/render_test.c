/* Stage 4: load converted F3M1/F3M2 scenes and draw them with citro3d inside
 * the game process, after Stage 3 has left the runtime and the loaded data in
 * place.  F3M2 is a multi-cell container: L/R switch cells.
 */

#include <3ds.h>
#include <citro3d.h>
#include <tex3ds.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <math.h>

#include "plat.h"
#include "render_test.h"
#include "meshview_shbin.h"

#define MAX_MESHES 160
#define MAX_CELLS 32
#define CELL_NAME 64

typedef struct
{
    float position[3];
    float uv[2];
    float normal[3];
    float tangent[3];
} Vertex;

/* F3M material flags (see tools/assets/f3m.py). */
#define F3M_FLAG_UNLIT       0x01
#define F3M_FLAG_ALPHA_TEST  0x02
#define F3M_FLAG_TWO_SIDED   0x04
#define F3M_FLAG_WATER       0x10
#define F3M_ALPHA_SHIFT      8
#define F3M_ALPHA_FUNC_SHIFT 16
#define F3M_ALPHA_FUNC_MASK  0xF
#define F3M_BLEND_SRC_SHIFT  20
#define F3M_BLEND_DST_SHIFT  24
#define F3M_BLEND_MASK       0xF

typedef struct
{
    u32 vertex_count;
    u32 index_count;
    Vertex* vertices;
    u16* indices;
    C3D_Tex tex;
    bool has_texture;
    C3D_Tex normal_tex;
    bool has_normal;
    bool transparent;
    bool unlit;
    bool alpha_test;
    bool two_sided;
    bool water;
    u8 alpha_threshold;
    u8 alpha_func;             /* Gamebryo test function */
    u8 blend_src, blend_dst;   /* Gamebryo AlphaFunction */
    float alpha;
    u32 tint;                  /* material colour for untextured geometry */
    Tex3DS_Texture tex3ds;
    Tex3DS_Texture normal_tex3ds;
} Mesh;

typedef struct
{
    char name[CELL_NAME];
    Mesh meshes[MAX_MESHES];
    int mesh_count;
    long offset;
    long size;
    float min[3], max[3];
    float center[3];
    float distance;
    bool has_camera;
    float eye[3];
    float yaw;
    float pitch;
    float angle;
    int grid_x, grid_y;
    bool is_cell;
    bool is_lod;
    bool loaded;
    bool failed;
} Cell;

static Cell s_cells[MAX_CELLS];
static Cell s_active;
static Cell s_resident[MAX_CELLS];
static int s_cell_count;
static int s_cell;
static bool s_streaming;
static float s_cam_eye[3];
static float s_cam_yaw;
static float s_cam_pitch;
static int s_stream_radius = 1;
static char s_scene_path[512];
static char s_asset_root[512];
static u32 s_version = 2;   /* F3M file version: 1 has 8-float vertices */

static DVLB_s* s_dvlb;
static shaderProgram_s s_program;
static int s_uLoc_projection;
static int s_uLoc_modelView;
static C3D_Mtx s_projection;
static C3D_LightEnv s_light_env;
static C3D_Light s_light;
static C3D_LightLut s_lut;

static bool read_exact(FILE* f, void* out, size_t size)
{
    return fread(out, 1, size, f) == size;
}

/* Opt-in diagnostic: sdmc:/3ds/fnv/autocycle.txt switches cells every 240
 * frames, so an unattended auto.txt run exercises all of them. */
static bool auto_cycle(void)
{
    static int v = -1;
    if (v < 0)
    {
        FILE* f = fopen("sdmc:/3ds/fnv/autocycle.txt", "rb");
        v = f != NULL;
        if (f) fclose(f);
    }
    return v != 0;
}

static void setup_cell(Cell* c);

/* Optional camera.txt for a single F3M1 scene: "x y z yaw_deg pitch_deg". */
static bool read_camera(const char* asset_root, float eye[3], float* yaw,
                        float* pitch)
{
    char path[512];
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
                                   C3D_Tex* tex, bool* has)
{
    *has = false;
    char full[512];
    snprintf(full, sizeof full, "%s%s", asset_root, rel);
    FILE* tf = fopen(full, "rb");
    if (!tf)
    {
        plat_log("render: texture missing: %s\n", full);
        return NULL;
    }
    Tex3DS_Texture t3x = Tex3DS_TextureImportStdio(tf, tex, NULL, false);
    fclose(tf);
    if (!t3x)
    {
        plat_log("render: texture import failed: %s\n", full);
        return NULL;
    }
    *has = true;
    C3D_TexSetFilter(tex, GPU_LINEAR, GPU_LINEAR);
    C3D_TexSetFilterMipmap(tex, GPU_LINEAR);
    /* Terrain/water UVs tile across cells; Gamebryo textures wrap by default. */
    C3D_TexSetWrap(tex, GPU_REPEAT, GPU_REPEAT);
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

static bool load_mesh(FILE* f, Mesh* m, const char* asset_root,
                      const char* label, int index)
{
    u32 tex_len, normal_len = 0, flags = 0;
    float color[4];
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

    m->vertices = (Vertex*)linearAlloc(m->vertex_count * sizeof(Vertex));
    m->indices = (u16*)linearAlloc(m->index_count * sizeof(u16));
    if (!m->vertices || !m->indices || m->vertex_count == 0 || m->index_count == 0)
    {
        free(texpath);
        free(nrmpath);
        return false;
    }
    if (s_version >= 2)
    {
        if (!read_exact(f, m->vertices, m->vertex_count * sizeof(Vertex)))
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
            Vertex* out = &m->vertices[i];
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
    GSPGPU_FlushDataCache(m->vertices, m->vertex_count * sizeof(Vertex));
    GSPGPU_FlushDataCache(m->indices, m->index_count * sizeof(u16));

    if (texpath)
        m->tex3ds = load_texture(asset_root, texpath, &m->tex,
                                 &m->has_texture);
    if (nrmpath)
        m->normal_tex3ds = load_texture(asset_root, nrmpath, &m->normal_tex,
                                        &m->has_normal);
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

static void free_meshes(Cell* c)
{
    for (int i = 0; i < MAX_MESHES; ++i)
    {
        Mesh* m = &c->meshes[i];
        if (m->tex3ds) Tex3DS_TextureFree(m->tex3ds);
        if (m->has_texture) C3D_TexDelete(&m->tex);
        if (m->normal_tex3ds) Tex3DS_TextureFree(m->normal_tex3ds);
        if (m->has_normal) C3D_TexDelete(&m->normal_tex);
        if (m->vertices) linearFree(m->vertices);
        if (m->indices) linearFree(m->indices);
    }
    memset(c->meshes, 0, sizeof c->meshes);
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
        ? (long)sizeof(Vertex) : 8L * (long)sizeof(float);
    long skip = (long)tex_len + (long)normal_len +
                (long)vertex_count * vertex_size + (long)index_count * 2L;
    return fseek(f, skip, SEEK_CUR) == 0;
}

static bool load_f3m1(FILE* f, const char* path)
{
    char magic[4];
    u32 version, count;
    Cell* c = &s_cells[0];
    memset(c, 0, sizeof *c);
    snprintf(c->name, sizeof c->name, "cell");
    if (!read_exact(f, magic, 4) || memcmp(magic, "F3M1", 4) ||
        !read_exact(f, &version, 4) || (version != 1 && version != 2) ||
        !read_exact(f, &count, 4) || count > MAX_MESHES ||
        !read_exact(f, c->min, sizeof c->min) ||
        !read_exact(f, c->max, sizeof c->max))
    {
        plat_log("render: %s is not a valid F3M1 scene\n", path);
        return false;
    }
    s_version = version;
    c->offset = ftell(f);
    c->mesh_count = (int)count;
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
        !read_exact(f, &count, 4) || count > MAX_CELLS || count == 0)
    {
        plat_log("render: %s is not a valid F3M2 scene\n", path);
        return false;
    }
    s_version = version;
    s_streaming = false;
    for (u32 ci = 0; ci < count; ++ci)
    {
        Cell* c = &s_cells[ci];
        memset(c, 0, sizeof *c);
        u32 name_len, mesh_count;
        float min[3], max[3], eye[3], yaw, pitch;
        if (!read_exact(f, &name_len, 4) ||
            !read_exact(f, min, sizeof min) ||
            !read_exact(f, max, sizeof max) ||
            !read_exact(f, eye, sizeof eye) ||
            !read_exact(f, &yaw, 4) ||
            !read_exact(f, &pitch, 4) ||
            !read_exact(f, &mesh_count, 4) ||
            mesh_count > MAX_MESHES || name_len >= sizeof c->name)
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

static bool load_scene(const char* path, const char* asset_root)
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

static void unload_cell(Cell* c)
{
    free_meshes(c);
    memset(c, 0, sizeof *c);
}

/* Load one cell's geometry into ``dst``.  The metadata stays in s_cells so
 * F3M2 can switch/stream cells without keeping all vertex buffers alive.
 * The metadata (including the 160-entry mesh array) is copied field by field:
 * copying a whole Cell onto the stack is too large for the 3DS main thread. */
static bool load_cell_into(int index, Cell* dst)
{
    if (index < 0 || index >= s_cell_count)
        return false;
    unload_cell(dst);

    Cell* src = &s_cells[index];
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
    dst->grid_x = src->grid_x;
    dst->grid_y = src->grid_y;
    dst->is_cell = src->is_cell;
    dst->is_lod = src->is_lod;

    FILE* f = fopen(s_scene_path, "rb");
    if (!f)
    {
        plat_log("render: cannot reopen %s\n", s_scene_path);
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
            unload_cell(dst);
            return false;
        }
    }
    fclose(f);
    dst->loaded = true;
    setup_cell(dst);
    return true;
}

/* Legacy F3M2 path: keep exactly one cell resident and switch with L/R. */
static bool activate_cell(int index)
{
    if (!load_cell_into(index, &s_active))
        return false;
    s_cell = index;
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
        { 0.35f, 0.35f, 0.35f },
        { 0.85f, 0.85f, 0.85f },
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

    C3D_FVec light_pos = FVec4_New(0.6f, 0.9f, 1.0f, 1.0f);
    C3D_LightInit(&s_light, &s_light_env);
    C3D_LightColor(&s_light, 1.0f, 1.0f, 1.0f);
    C3D_LightPosition(&s_light, &light_pos);
}

static void setup_cell(Cell* c)
{
    for (int i = 0; i < 3; ++i)
        c->center[i] = (c->min[i] + c->max[i]) * 0.5f;
    float extent = 0.0f;
    for (int i = 0; i < 3; ++i)
    {
        float e = c->max[i] - c->min[i];
        if (e > extent) extent = e;
    }
    if (extent < 1.0f) extent = 1.0f;
    c->distance = extent / (2.0f * tanf(C3D_AngleFromDegrees(20.0f))) * 1.35f;
    c->angle = 0.0f;
    if (c->has_camera)
        plat_log("render: cell '%s' camera eye %.1f %.1f %.1f yaw %.1f pitch %.1f\n",
                 c->name, c->eye[0], c->eye[1], c->eye[2], c->yaw, c->pitch);
}

static void draw_meshes(Cell* c, bool transparent, int water_filter)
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
        Mesh* m = &c->meshes[i];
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
            C3D_LightEnvBumpMode(&s_light_env, m->has_normal
                                 ? GPU_BUMP_AS_BUMP : GPU_BUMP_NOT_USED);
            if (m->has_normal) C3D_TexBind(1, &m->normal_tex);
        }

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
        if (m->has_texture) C3D_TexBind(0, &m->tex);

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
        BufInfo_Add(buf, m->vertices, sizeof(Vertex), 4, 0x3210);
        C3D_DrawElements(GPU_TRIANGLES, m->index_count, C3D_UNSIGNED_SHORT, m->indices);
    }
    C3D_AlphaTest(false, GPU_ALWAYS, 0);
}

static void draw_frame(C3D_RenderTarget* target, Cell* c)
{
    C3D_Mtx view, model, mv;
    if (c->has_camera)
    {
        float yaw = C3D_AngleFromDegrees(c->yaw);
        float pitch = C3D_AngleFromDegrees(c->pitch);
        float cp = cosf(pitch);
        C3D_FVec eye = FVec4_New(c->eye[0], c->eye[1], c->eye[2], 1.0f);
        C3D_FVec at = FVec4_New(c->eye[0] + cp * cosf(yaw),
                                c->eye[1] + cp * sinf(yaw),
                                c->eye[2] + sinf(pitch), 1.0f);
        C3D_FVec up = FVec4_New(0.0f, 0.0f, 1.0f, 0.0f);
        Mtx_LookAt(&view, eye, at, up, false);
        Mtx_Identity(&model);
        Mtx_Multiply(&mv, &view, &model);
        Mtx_PerspTilt(&s_projection, C3D_AngleFromDegrees(55.0f),
                      C3D_AspectRatioTop, 1.0f, c->distance * 10.0f, false);
    }
    else
    {
        C3D_FVec eye = FVec4_New(c->center[0], c->center[1] - c->distance,
                                 c->center[2] + c->distance * 0.15f, 1.0f);
        C3D_FVec at = FVec4_New(c->center[0], c->center[1], c->center[2], 1.0f);
        C3D_FVec up = FVec4_New(0.0f, 0.0f, 1.0f, 0.0f);
        Mtx_LookAt(&view, eye, at, up, false);

        Mtx_Identity(&model);
        Mtx_Translate(&model, -c->center[0], -c->center[1], -c->center[2], true);
        Mtx_RotateZ(&model, c->angle, false);
        Mtx_Multiply(&mv, &view, &model);

        Mtx_PerspTilt(&s_projection, C3D_AngleFromDegrees(40.0f),
                      C3D_AspectRatioTop, 1.0f, c->distance * 10.0f, false);
    }
    C3D_FVUnifMtx4x4(GPU_VERTEX_SHADER, s_uLoc_projection, &s_projection);
    C3D_FVUnifMtx4x4(GPU_VERTEX_SHADER, s_uLoc_modelView, &mv);

    /* Opaque first, then alpha-blended meshes with depth writes disabled. */
    C3D_AlphaBlend(GPU_BLEND_ADD, GPU_BLEND_ADD,
                   GPU_ONE, GPU_ZERO, GPU_ONE, GPU_ZERO);
    C3D_DepthTest(true, GPU_GEQUAL, GPU_WRITE_ALL);
    draw_meshes(c, false, -1);

    C3D_AlphaBlend(GPU_BLEND_ADD, GPU_BLEND_ADD,
                   GPU_SRC_ALPHA, GPU_ONE_MINUS_SRC_ALPHA,
                   GPU_SRC_ALPHA, GPU_ONE_MINUS_SRC_ALPHA);
    C3D_DepthTest(true, GPU_GEQUAL, GPU_WRITE_COLOR);
    draw_meshes(c, true, -1);
}

/* ---- exterior streaming --------------------------------------------------- */

static int resident_count(void)
{
    int n = 0;
    for (int i = 0; i < s_cell_count; ++i)
        if (s_resident[i].loaded) ++n;
    return n;
}

static void init_stream_camera(void)
{
    for (int i = 0; i < s_cell_count; ++i)
    {
        if (s_cells[i].is_cell && s_cells[i].has_camera)
        {
            memcpy(s_cam_eye, s_cells[i].eye, sizeof s_cam_eye);
            s_cam_yaw = s_cells[i].yaw;
            s_cam_pitch = s_cells[i].pitch;
            return;
        }
    }
    for (int i = 0; i < s_cell_count; ++i)
    {
        if (s_cells[i].has_camera)
        {
            memcpy(s_cam_eye, s_cells[i].eye, sizeof s_cam_eye);
            s_cam_yaw = s_cells[i].yaw;
            s_cam_pitch = s_cells[i].pitch;
            return;
        }
    }
}

static void update_stream_camera(void)
{
    u32 held = hidKeysHeld();
    float yaw = C3D_AngleFromDegrees(s_cam_yaw);
    float pitch = C3D_AngleFromDegrees(s_cam_pitch);
    float cp = cosf(pitch);
    float fx = cp * cosf(yaw), fy = cp * sinf(yaw), fz = sinf(pitch);
    float rx = sinf(yaw), ry = -cosf(yaw);
    const float speed = 40.0f;

    if (held & KEY_CPAD_UP)    { s_cam_eye[0] += fx * speed; s_cam_eye[1] += fy * speed; s_cam_eye[2] += fz * speed; }
    if (held & KEY_CPAD_DOWN)  { s_cam_eye[0] -= fx * speed; s_cam_eye[1] -= fy * speed; s_cam_eye[2] -= fz * speed; }
    if (held & KEY_CPAD_LEFT)  { s_cam_eye[0] -= rx * speed; s_cam_eye[1] -= ry * speed; }
    if (held & KEY_CPAD_RIGHT) { s_cam_eye[0] += rx * speed; s_cam_eye[1] += ry * speed; }
    if (held & KEY_DLEFT)      s_cam_yaw -= 1.2f;
    if (held & KEY_DRIGHT)     s_cam_yaw += 1.2f;
    if (held & KEY_DUP)        s_cam_pitch += 1.0f;
    if (held & KEY_DDOWN)      s_cam_pitch -= 1.0f;
    if (held & KEY_CSTICK_LEFT)  s_cam_yaw -= 1.8f;
    if (held & KEY_CSTICK_RIGHT) s_cam_yaw += 1.8f;
    if (held & KEY_CSTICK_UP)    s_cam_pitch += 1.3f;
    if (held & KEY_CSTICK_DOWN)  s_cam_pitch -= 1.3f;
    if (s_cam_pitch > 85.0f) s_cam_pitch = 85.0f;
    if (s_cam_pitch < -85.0f) s_cam_pitch = -85.0f;

    /* Unattended streaming test: autocycle.txt walks horizontally forward. */
    if (auto_cycle())
    {
        s_cam_eye[0] += cosf(yaw) * 24.0f;
        s_cam_eye[1] += sinf(yaw) * 24.0f;
    }
}

static void stream_update(void)
{
    int cgx = (int)floorf(s_cam_eye[0] / 4096.0f);
    int cgy = (int)floorf(s_cam_eye[1] / 4096.0f);

    /* Unload first so a ring swap does not peak above the linear heap. */
    for (int i = 0; i < s_cell_count; ++i)
    {
        Cell* meta = &s_cells[i];
        if (!meta->is_cell) continue;
        int dx = meta->grid_x - cgx;
        int dy = meta->grid_y - cgy;
        if (dx < 0) dx = -dx;
        if (dy < 0) dy = -dy;
        bool want = dx <= s_stream_radius && dy <= s_stream_radius;
        if (!want && s_resident[i].loaded)
        {
            plat_log("stream: unload '%s' (camera cell %d,%d)\n",
                     meta->name, cgx, cgy);
            unload_cell(&s_resident[i]);
        }
    }

    for (int i = 0; i < s_cell_count; ++i)
    {
        Cell* meta = &s_cells[i];
        bool want;
        if (meta->is_lod)
            want = true;
        else if (meta->is_cell)
        {
            int dx = meta->grid_x - cgx;
            int dy = meta->grid_y - cgy;
            if (dx < 0) dx = -dx;
            if (dy < 0) dy = -dy;
            want = dx <= s_stream_radius && dy <= s_stream_radius;
        }
        else
            continue;
        if (!want || s_resident[i].loaded || s_resident[i].failed)
            continue;
        /* Keep headroom for textures/command buffers; skip this frame if the
         * cell's geometry does not fit, and retry after another unload. */
        if (linearSpaceFree() < (size_t)meta->size + 256 * 1024)
        {
            plat_log("stream: defer '%s' (%ld bytes, linear free %u)\n",
                     meta->name, meta->size,
                     (unsigned)linearSpaceFree());
            continue;
        }
        if (load_cell_into(i, &s_resident[i]))
            plat_log("stream: load '%s' (camera cell %d,%d, resident %d)\n",
                     meta->name, cgx, cgy, resident_count());
        else
        {
            plat_log("stream: failed to load '%s'\n", meta->name);
            s_resident[i].failed = true;
        }
    }
}

static void draw_stream_frame(C3D_RenderTarget* target)
{
    C3D_Mtx view, model, mv;
    float yaw = C3D_AngleFromDegrees(s_cam_yaw);
    float pitch = C3D_AngleFromDegrees(s_cam_pitch);
    float cp = cosf(pitch);
    C3D_FVec eye = FVec4_New(s_cam_eye[0], s_cam_eye[1], s_cam_eye[2], 1.0f);
    C3D_FVec at = FVec4_New(s_cam_eye[0] + cp * cosf(yaw),
                            s_cam_eye[1] + cp * sinf(yaw),
                            s_cam_eye[2] + sinf(pitch), 1.0f);
    C3D_FVec up = FVec4_New(0.0f, 0.0f, 1.0f, 0.0f);
    Mtx_LookAt(&view, eye, at, up, false);
    Mtx_Identity(&model);
    Mtx_Multiply(&mv, &view, &model);
    Mtx_PerspTilt(&s_projection, C3D_AngleFromDegrees(55.0f),
                  C3D_AspectRatioTop, 1.0f, 400000.0f, false);
    C3D_FVUnifMtx4x4(GPU_VERTEX_SHADER, s_uLoc_projection, &s_projection);
    C3D_FVUnifMtx4x4(GPU_VERTEX_SHADER, s_uLoc_modelView, &mv);

    C3D_AlphaBlend(GPU_BLEND_ADD, GPU_BLEND_ADD,
                   GPU_ONE, GPU_ZERO, GPU_ONE, GPU_ZERO);
    C3D_DepthTest(true, GPU_GEQUAL, GPU_WRITE_ALL);
    for (int i = 0; i < s_cell_count; ++i)
        if (s_resident[i].loaded)
            draw_meshes(&s_resident[i], false, -1);

    C3D_AlphaBlend(GPU_BLEND_ADD, GPU_BLEND_ADD,
                   GPU_SRC_ALPHA, GPU_ONE_MINUS_SRC_ALPHA,
                   GPU_SRC_ALPHA, GPU_ONE_MINUS_SRC_ALPHA);
    C3D_DepthTest(true, GPU_GEQUAL, GPU_WRITE_COLOR);
    for (int i = 0; i < s_cell_count; ++i)
        if (s_resident[i].loaded)
            draw_meshes(&s_resident[i], true, 1);
    for (int i = 0; i < s_cell_count; ++i)
        if (s_resident[i].loaded)
            draw_meshes(&s_resident[i], true, 0);
}

static void free_scene(void)
{
    free_meshes(&s_active);
    memset(&s_active, 0, sizeof s_active);
    for (int i = 0; i < MAX_CELLS; ++i)
        unload_cell(&s_resident[i]);
    memset(s_cells, 0, sizeof s_cells);
    s_cell_count = 0;
    s_cell = 0;
    s_streaming = false;
}

int render_test_run(const char* scene_path, const char* asset_root, int max_frames)
{
    size_t linear_before = linearSpaceFree();
    /* Match fnvviewer: initialize citro3d before importing GPU resources. */
    if (!C3D_Init(C3D_DEFAULT_CMDBUF_SIZE))
    {
        plat_log("render: C3D_Init failed\n");
        return -1;
    }

    C3D_RenderTarget* target = C3D_RenderTargetCreate(240, 400, GPU_RB_RGBA8, GPU_RB_DEPTH24_STENCIL8);
    if (!target)
    {
        plat_log("render: render target allocation failed\n");
        C3D_Fini();
        return -1;
    }
    C3D_RenderTargetSetOutput(target, GFX_TOP, GFX_LEFT,
        GX_TRANSFER_FLIP_VERT(0) | GX_TRANSFER_OUT_TILED(0) | GX_TRANSFER_RAW_COPY(0) |
        GX_TRANSFER_IN_FORMAT(GX_TRANSFER_FMT_RGBA8) |
        GX_TRANSFER_OUT_FORMAT(GX_TRANSFER_FMT_RGB8) |
        GX_TRANSFER_SCALING(GX_TRANSFER_SCALE_NO));

    plat_log("render: GPU initialized before scene import; console on bottom\n");
    if (!load_scene(scene_path, asset_root))
    {
        free_scene();
        C3D_RenderTargetDelete(target);
        C3D_Fini();
        return -1;
    }
    int total_meshes = 0;
    for (int ci = 0; ci < s_cell_count; ++ci)
    {
        total_meshes += s_cells[ci].mesh_count;
        plat_log("render: cell %d/%d '%s': %d meshes\n", ci + 1,
                 s_cell_count, s_cells[ci].name, s_cells[ci].mesh_count);
    }

    setup_gpu();
    if (s_streaming)
    {
        init_stream_camera();
        stream_update();
        if (resident_count() == 0)
        {
            plat_log("render: stream scene has no resident cells\n");
            free_scene();
            shaderProgramFree(&s_program);
            DVLB_Free(s_dvlb);
            C3D_RenderTargetDelete(target);
            C3D_Fini();
            return -1;
        }
        int textured = 0, transparent = 0, normals = 0, unlit = 0, tested = 0, water = 0;
        for (int ci = 0; ci < s_cell_count; ++ci)
        {
            if (!s_resident[ci].loaded) continue;
            for (int i = 0; i < s_resident[ci].mesh_count; ++i)
            {
                Mesh* m = &s_resident[ci].meshes[i];
                if (m->has_texture) ++textured;
                if (m->transparent) ++transparent;
                if (m->has_normal) ++normals;
                if (m->unlit) ++unlit;
                if (m->alpha_test) ++tested;
                if (m->water) ++water;
            }
        }
        plat_log("render: stream scene %s: %d entries, %d resident, "
                 "%d meshes (%d textured, %d normal-mapped, %d unlit, "
                 "%d alpha-test, %d transparent, %d water), camera %.1f %.1f %.1f "
                 "yaw %.1f pitch %.1f, linear free %u -> %u bytes\n",
                 scene_path, s_cell_count, resident_count(), total_meshes,
                 textured, normals, unlit, tested, transparent, water,
                 s_cam_eye[0], s_cam_eye[1], s_cam_eye[2],
                 s_cam_yaw, s_cam_pitch, (unsigned)linear_before,
                 (unsigned)linearSpaceFree());
    }
    else
    {
        if (s_cell_count > 1)
            plat_log("render: press L/R to switch cells (only one cell is resident)\n");
        if (!activate_cell(0))
        {
            plat_log("render: cannot load the first cell\n");
            free_scene();
            shaderProgramFree(&s_program);
            DVLB_Free(s_dvlb);
            C3D_RenderTargetDelete(target);
            C3D_Fini();
            return -1;
        }
        int textured = 0, transparent = 0, normals = 0, unlit = 0, tested = 0, water = 0;
        for (int i = 0; i < s_active.mesh_count; ++i)
        {
            if (s_active.meshes[i].has_texture) ++textured;
            if (s_active.meshes[i].transparent) ++transparent;
            if (s_active.meshes[i].has_normal) ++normals;
            if (s_active.meshes[i].unlit) ++unlit;
            if (s_active.meshes[i].alpha_test) ++tested;
            if (s_active.meshes[i].water) ++water;
        }
        plat_log("render: scene %s: %d cells, %d meshes total; active '%s' has "
                 "%d meshes (%d textured, %d normal-mapped, %d unlit, %d alpha-test, "
                 "%d transparent, %d water), linear free %u -> %u bytes\n",
                 scene_path, s_cell_count, total_meshes, s_active.name,
                 s_active.mesh_count, textured, normals, unlit, tested,
                 transparent, water, (unsigned)linear_before,
                 (unsigned)linearSpaceFree());
    }

    int frames = 0;
    bool cycle = auto_cycle();
    while (aptMainLoop())
    {
        hidScanInput();
        u32 down = hidKeysDown();
        if (down & KEY_START) break;
        if (max_frames > 0 && frames >= max_frames) break;
        if (s_streaming)
        {
            update_stream_camera();
            stream_update();
        }
        else
        {
            if (cycle && s_cell_count > 1 && frames > 0 && (frames % 240) == 0)
            {
                int next = (s_cell + 1) % s_cell_count;
                if (activate_cell(next))
                    plat_log("render: autocycle -> %d/%d '%s'\n", s_cell + 1,
                             s_cell_count, s_active.name);
                else
                    plat_log("render: autocycle failed for cell %d/%d\n", next + 1,
                             s_cell_count);
            }
            if (s_cell_count > 1 && (down & (KEY_L | KEY_R)))
            {
                int next = s_cell;
                if (down & KEY_R) next = (s_cell + 1) % s_cell_count;
                if (down & KEY_L) next = (s_cell + s_cell_count - 1) % s_cell_count;
                if (next != s_cell)
                {
                    if (activate_cell(next))
                        plat_log("render: cell %d/%d '%s'\n", s_cell + 1,
                                 s_cell_count, s_active.name);
                    else
                        plat_log("render: cell %d/%d failed to load, keeping '%s'\n",
                                 next + 1, s_cell_count, s_active.name);
                }
            }
        }

        C3D_FrameBegin(C3D_FRAME_SYNCDRAW);
        C3D_RenderTargetClear(target, C3D_CLEAR_ALL, 0x1A1A24FF, 0);
        C3D_FrameDrawOn(target);
        if (s_streaming)
            draw_stream_frame(target);
        else
        {
            Cell* c = &s_active;
            if (!c->has_camera)
                c->angle += C3D_AngleFromDegrees(0.35f);
            draw_frame(target, c);
        }
        C3D_FrameEnd(0);
        ++frames;
        if (s_streaming && (frames % 120) == 0)
            plat_log("stream: frame %d eye %.0f %.0f %.0f, camera cell %d,%d, "
                     "resident %d, linear free %u\n",
                     frames, s_cam_eye[0], s_cam_eye[1], s_cam_eye[2],
                     (int)floorf(s_cam_eye[0] / 4096.0f),
                     (int)floorf(s_cam_eye[1] / 4096.0f), resident_count(),
                     (unsigned)linearSpaceFree());
    }

    plat_log("render: %d frames\n", frames);
    C3D_FrameSync();
    shaderProgramFree(&s_program);
    DVLB_Free(s_dvlb);
    free_scene();
    C3D_RenderTargetDelete(target);
    C3D_Fini();
    return frames;
}
