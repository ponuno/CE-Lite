/* fnvviewer: minimal citro3d viewer for meshes converted from Fallout: NV.
 *
 * Assets (from tools/assets/convert_model.py):
 *   sdmc:/3ds/fnvviewer/scene.f3m
 *   sdmc:/3ds/fnvviewer/textures/... (t3x files)
 *
 * The F3M1 file is little-endian; all geometry is pre-transformed into the
 * NIF root's space (Z-up) and stored as position, UV, normal and tangent.
 * Materials may carry a normal map, an alpha-test threshold and an unlit flag.
 */

#include <3ds.h>
#include <citro3d.h>
#include <tex3ds.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <math.h>

#include "vshader_shbin.h"

#define SCENE_PATH  "sdmc:/3ds/fnvviewer/scene.f3m"
#define ASSET_ROOT  "sdmc:/3ds/fnvviewer/"
#define MAX_MESHES  32

#define F3M_FLAG_UNLIT       0x01
#define F3M_FLAG_ALPHA_TEST  0x02
#define F3M_FLAG_TWO_SIDED   0x04
#define F3M_ALPHA_SHIFT      8
#define F3M_ALPHA_FUNC_SHIFT 16
#define F3M_ALPHA_FUNC_MASK  0xF
#define F3M_BLEND_SRC_SHIFT  20
#define F3M_BLEND_DST_SHIFT  24
#define F3M_BLEND_MASK       0xF

typedef struct
{
    float position[3];
    float uv[2];
    float normal[3];
    float tangent[3];
} Vertex;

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
    Tex3DS_Texture tex3ds;
    Tex3DS_Texture normal_tex3ds;
    float color[4];
    bool transparent;
    bool unlit;
    bool alpha_test;
    bool two_sided;
    u8 alpha_threshold;
    u8 alpha_func;
    u8 blend_src, blend_dst;
} Mesh;

static Mesh s_meshes[MAX_MESHES];
static int s_mesh_count;
static u32 s_version = 2;
static float s_min[3] = { -1, -1, -1 };
static float s_max[3] = { 1, 1, 1 };

static DVLB_s* s_dvlb;
static shaderProgram_s s_program;
static int s_uLoc_projection;
static int s_uLoc_modelView;
static C3D_Mtx s_projection;

static C3D_LightEnv s_light_env;
static C3D_Light s_light;
static C3D_LightLut s_lut;

static float s_angle;
static bool s_raw_texture;

static bool file_exists(const char* path)
{
    FILE* f = fopen(path, "rb");
    if (f) { fclose(f); return true; }
    return false;
}
static float s_distance;
static float s_center[3];

static bool read_exact(FILE* f, void* out, size_t size)
{
    return fread(out, 1, size, f) == size;
}

static Tex3DS_Texture load_texture(const char* rel, C3D_Tex* tex, bool* has)
{
    *has = false;
    char full[512];
    snprintf(full, sizeof full, "%s%s", ASSET_ROOT, rel);
    FILE* tf = fopen(full, "rb");
    if (!tf)
    {
        printf("texture missing: %s\n", full);
        return NULL;
    }
    Tex3DS_Texture t3x = Tex3DS_TextureImportStdio(tf, tex, NULL, false);
    fclose(tf);
    if (!t3x)
    {
        printf("texture import failed: %s\n", full);
        return NULL;
    }
    *has = true;
    C3D_TexSetFilter(tex, GPU_LINEAR, GPU_LINEAR);
    C3D_TexSetFilterMipmap(tex, GPU_LINEAR);
    return t3x;
}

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
    if (fabsf(n[0]) < 0.9f) { tangent[0] = 1.0f; tangent[1] = 0.0f; }
    else                    { tangent[0] = 0.0f; tangent[1] = 1.0f; }
    tangent[2] = 0.0f;
}

static bool load_scene(const char* path)
{
    FILE* f = fopen(path, "rb");
    if (!f)
    {
        printf("cannot open %s\n", path);
        return false;
    }

    char magic[4];
    u32 version, count;
    if (!read_exact(f, magic, 4) || memcmp(magic, "F3M1", 4) ||
        !read_exact(f, &version, 4) || (version != 1 && version != 2) ||
        !read_exact(f, &count, 4) || count > MAX_MESHES ||
        !read_exact(f, s_min, sizeof s_min) ||
        !read_exact(f, s_max, sizeof s_max))
    {
        printf("%s: not a valid F3M1 scene\n", path);
        fclose(f);
        return false;
    }
    s_version = version;

    for (u32 i = 0; i < count; ++i)
    {
        Mesh* m = &s_meshes[s_mesh_count];
        u32 tex_len, normal_len = 0, flags = 0;
        if (!read_exact(f, &m->vertex_count, 4) ||
            !read_exact(f, &m->index_count, 4) ||
            !read_exact(f, m->color, sizeof m->color))
            goto bad;
        if (s_version >= 2)
        {
            if (!read_exact(f, &flags, 4) ||
                !read_exact(f, &tex_len, 4) ||
                !read_exact(f, &normal_len, 4))
                goto bad;
        }
        else if (!read_exact(f, &tex_len, 4))
            goto bad;

        m->transparent = m->color[3] < 0.999f;
        m->unlit = (flags & F3M_FLAG_UNLIT) != 0;
        m->alpha_test = (flags & F3M_FLAG_ALPHA_TEST) != 0;
        m->two_sided = (flags & F3M_FLAG_TWO_SIDED) != 0;
        m->alpha_threshold = (u8)((flags >> F3M_ALPHA_SHIFT) & 0xFF);
        {
            u8 raw = (u8)((flags >> F3M_ALPHA_FUNC_SHIFT) & F3M_ALPHA_FUNC_MASK);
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
            if (!texpath || !read_exact(f, texpath, tex_len)) goto bad;
            texpath[tex_len] = 0;
        }
        if (normal_len)
        {
            nrmpath = (char*)malloc(normal_len + 1);
            if (!nrmpath || !read_exact(f, nrmpath, normal_len))
            {
                free(texpath);
                goto bad;
            }
            nrmpath[normal_len] = 0;
        }

        m->vertices = (Vertex*)linearAlloc(m->vertex_count * sizeof(Vertex));
        m->indices = (u16*)linearAlloc(m->index_count * sizeof(u16));
        if (!m->vertices || !m->indices)
        {
            free(texpath);
            free(nrmpath);
            goto bad;
        }
        if (s_version >= 2)
        {
            if (!read_exact(f, m->vertices, m->vertex_count * sizeof(Vertex)))
            {
                free(texpath);
                free(nrmpath);
                goto bad;
            }
            for (u32 v = 0; v < m->vertex_count; ++v)
            {
                float* t = m->vertices[v].tangent;
                if (t[0] == 0.0f && t[1] == 0.0f && t[2] == 0.0f)
                    fallback_tangent(t, m->vertices[v].normal);
            }
        }
        else
        {
            for (u32 v = 0; v < m->vertex_count; ++v)
            {
                float raw[8];
                if (!read_exact(f, raw, sizeof raw))
                {
                    free(texpath);
                    free(nrmpath);
                    goto bad;
                }
                Vertex* out = &m->vertices[v];
                out->position[0] = raw[0];
                out->position[1] = raw[1];
                out->position[2] = raw[2];
                out->uv[0] = raw[3];
                out->uv[1] = raw[4];
                out->normal[0] = raw[5];
                out->normal[1] = raw[6];
                out->normal[2] = raw[7];
                fallback_tangent(out->tangent, out->normal);
            }
        }
        if (!read_exact(f, m->indices, m->index_count * sizeof(u16)))
        {
            free(texpath);
            free(nrmpath);
            goto bad;
        }
        GSPGPU_FlushDataCache(m->vertices,
                              m->vertex_count * sizeof(Vertex));
        GSPGPU_FlushDataCache(m->indices,
                              m->index_count * sizeof(u16));

        if (texpath)
            m->tex3ds = load_texture(texpath, &m->tex, &m->has_texture);
        if (nrmpath)
            m->normal_tex3ds = load_texture(nrmpath, &m->normal_tex,
                                            &m->has_normal);
        free(texpath);
        free(nrmpath);

        printf("mesh %u: %u verts, %u tris%s%s%s%s%s\n", (unsigned)i,
               (unsigned)m->vertex_count, (unsigned)(m->index_count / 3),
               m->has_texture ? ", textured" : ", untextured",
               m->has_normal ? ", normal-mapped" : "",
               m->unlit ? ", unlit" : "",
               m->alpha_test ? ", alpha-test" : "",
               m->transparent ? ", transparent" : "");
        s_mesh_count++;
    }

    fclose(f);
    printf("scene: %d meshes\n", s_mesh_count);
    return true;

bad:
    printf("%s: truncated or invalid mesh data\n", path);
    fclose(f);
    return false;
}

static void scene_init(void)
{
    s_dvlb = DVLB_ParseFile((u32*)vshader_shbin, vshader_shbin_size);
    shaderProgramInit(&s_program);
    shaderProgramSetVsh(&s_program, &s_dvlb->DVLE[0]);
    C3D_BindProgram(&s_program);

    s_uLoc_projection = shaderInstanceGetUniformLocation(s_program.vertexShader, "projection");
    s_uLoc_modelView = shaderInstanceGetUniformLocation(s_program.vertexShader, "modelView");

    C3D_AttrInfo* attr = C3D_GetAttrInfo();
    AttrInfo_Init(attr);
    AttrInfo_AddLoader(attr, 0, GPU_FLOAT, 3);   /* position */
    AttrInfo_AddLoader(attr, 1, GPU_FLOAT, 2);   /* texcoord */
    AttrInfo_AddLoader(attr, 2, GPU_FLOAT, 3);   /* normal */
    AttrInfo_AddLoader(attr, 3, GPU_FLOAT, 3);   /* tangent */

    C3D_CullFace(GPU_CULL_NONE);
    C3D_DepthTest(true, GPU_GEQUAL, GPU_WRITE_ALL);

    static const C3D_Material material =
    {
        { 0.35f, 0.35f, 0.35f },   /* ambient */
        { 0.85f, 0.85f, 0.85f },   /* diffuse */
        { 0.0f, 0.0f, 0.0f },      /* specular0 */
        { 0.0f, 0.0f, 0.0f },      /* specular1 */
        { 0.0f, 0.0f, 0.0f },      /* emission */
    };
    C3D_LightEnvInit(&s_light_env);
    C3D_LightEnvBind(&s_light_env);
    C3D_LightEnvMaterial(&s_light_env, &material);
    C3D_LightEnvBumpSel(&s_light_env, 1);
    C3D_LightEnvBumpNormalZ(&s_light_env, true);
    LightLut_Phong(&s_lut, 16);
    C3D_LightEnvLut(&s_light_env, GPU_LUT_D0, GPU_LUTINPUT_LN, false, &s_lut);

    C3D_FVec light_pos = FVec4_New(0.6f, 0.9f, 1.0f, 1.0f);
    C3D_LightInit(&s_light, &s_light_env);
    C3D_LightColor(&s_light, 1.0f, 1.0f, 1.0f);
    C3D_LightPosition(&s_light, &light_pos);

    /* Fit the camera to the scene bounds. Z is up in NIF space. */
    for (int i = 0; i < 3; ++i)
        s_center[i] = (s_min[i] + s_max[i]) * 0.5f;
    float extent = 0.0f;
    for (int i = 0; i < 3; ++i)
    {
        float e = s_max[i] - s_min[i];
        if (e > extent) extent = e;
    }
    if (extent < 1.0f) extent = 1.0f;
    s_distance = extent / (2.0f * tanf(C3D_AngleFromDegrees(20.0f))) * 1.35f;
}

static void draw_pass(bool transparent)
{
    C3D_TexEnv* env = C3D_GetTexEnv(0);
    C3D_TexEnvInit(env);
    /* Textured first: an untextured first draw in a TEV pass makes PICA200
     * sample white for the following lit meshes. */
    for (int textured = 1; textured >= 0; --textured)
    for (int i = 0; i < s_mesh_count; ++i)
    {
        Mesh* m = &s_meshes[i];
        if (m->transparent != transparent) continue;
        if ((int)m->has_texture != textured) continue;

        C3D_LightEnvBind(&s_light_env);
        if (m->unlit)
            C3D_LightEnvBumpMode(&s_light_env, GPU_BUMP_NOT_USED);
        else
        {
            C3D_LightEnvBumpMode(&s_light_env, m->has_normal
                                 ? GPU_BUMP_AS_BUMP : GPU_BUMP_NOT_USED);
            if (m->has_normal) C3D_TexBind(1, &m->normal_tex);
        }

        if (s_raw_texture && m->has_texture)
        {
            /* Diagnostic: show the texture without lighting/texenv modulation.
             * Enable with an empty sdmc:/3ds/fnvviewer/rawtex.txt. */
            C3D_TexEnvSrc(env, C3D_Both, GPU_TEXTURE0, 0, 0);
            C3D_TexEnvFunc(env, C3D_Both, GPU_REPLACE);
        }
        else
        {
            u32 alpha = (u32)(m->color[3] * 255.0f);
            if (alpha > 255) alpha = 255;
            u32 tint = 0xFFFFFF00u;
            if (!m->has_texture)
            {
                u32 r = (u32)(fminf(fmaxf(m->color[0], 0.0f), 1.0f) * 255.0f + 0.5f);
                u32 g = (u32)(fminf(fmaxf(m->color[1], 0.0f), 1.0f) * 255.0f + 0.5f);
                u32 b = (u32)(fminf(fmaxf(m->color[2], 0.0f), 1.0f) * 255.0f + 0.5f);
                tint = (r << 24) | (g << 16) | (b << 8);
            }
            C3D_TexEnvColor(env, tint | alpha);
            if (m->unlit)
            {
                if (m->has_texture)
                {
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
        }
        if (m->has_texture)
            C3D_TexBind(0, &m->tex);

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

static void scene_render(void)
{
    C3D_Mtx view, model, mv;

    C3D_FVec eye = FVec4_New(s_center[0], s_center[1] - s_distance,
                             s_center[2] + s_distance * 0.15f, 1.0f);
    C3D_FVec target = FVec4_New(s_center[0], s_center[1], s_center[2], 1.0f);
    C3D_FVec up = FVec4_New(0.0f, 0.0f, 1.0f, 0.0f);
    Mtx_LookAt(&view, eye, target, up, false);

    Mtx_Identity(&model);
    Mtx_Translate(&model, -s_center[0], -s_center[1], -s_center[2], true);
    Mtx_RotateZ(&model, s_angle, false);

    Mtx_Multiply(&mv, &view, &model);

    Mtx_PerspTilt(&s_projection, C3D_AngleFromDegrees(40.0f), C3D_AspectRatioTop,
                  1.0f, s_distance * 10.0f, false);
    C3D_FVUnifMtx4x4(GPU_VERTEX_SHADER, s_uLoc_projection, &s_projection);
    C3D_FVUnifMtx4x4(GPU_VERTEX_SHADER, s_uLoc_modelView, &mv);

    /* Opaque first, then alpha-blended meshes with depth writes disabled. */
    C3D_AlphaBlend(GPU_BLEND_ADD, GPU_BLEND_ADD,
                   GPU_ONE, GPU_ZERO, GPU_ONE, GPU_ZERO);
    C3D_DepthTest(true, GPU_GEQUAL, GPU_WRITE_ALL);
    draw_pass(false);

    C3D_AlphaBlend(GPU_BLEND_ADD, GPU_BLEND_ADD,
                   GPU_SRC_ALPHA, GPU_ONE_MINUS_SRC_ALPHA,
                   GPU_SRC_ALPHA, GPU_ONE_MINUS_SRC_ALPHA);
    C3D_DepthTest(true, GPU_GEQUAL, GPU_WRITE_COLOR);
    draw_pass(true);
}

static void scene_exit(void)
{
    for (int i = 0; i < s_mesh_count; ++i)
    {
        Mesh* m = &s_meshes[i];
        if (m->tex3ds) Tex3DS_TextureFree(m->tex3ds);
        if (m->has_texture) C3D_TexDelete(&m->tex);
        if (m->normal_tex3ds) Tex3DS_TextureFree(m->normal_tex3ds);
        if (m->has_normal) C3D_TexDelete(&m->normal_tex);
        if (m->vertices) linearFree(m->vertices);
        if (m->indices) linearFree(m->indices);
    }
    shaderProgramFree(&s_program);
    DVLB_Free(s_dvlb);
}

int main(void)
{
    gfxInitDefault();
    consoleInit(GFX_BOTTOM, NULL);
    C3D_Init(C3D_DEFAULT_CMDBUF_SIZE);

    C3D_RenderTarget* target = C3D_RenderTargetCreate(240, 400, GPU_RB_RGBA8, GPU_RB_DEPTH24_STENCIL8);
    C3D_RenderTargetSetOutput(target, GFX_TOP, GFX_LEFT,
        GX_TRANSFER_FLIP_VERT(0) | GX_TRANSFER_OUT_TILED(0) | GX_TRANSFER_RAW_COPY(0) |
        GX_TRANSFER_IN_FORMAT(GX_TRANSFER_FMT_RGBA8) |
        GX_TRANSFER_OUT_FORMAT(GX_TRANSFER_FMT_RGB8) |
        GX_TRANSFER_SCALING(GX_TRANSFER_SCALE_NO));

    bool ok = load_scene(SCENE_PATH);
    s_raw_texture = file_exists("sdmc:/3ds/fnvviewer/rawtex.txt");
    if (s_raw_texture) printf("raw texture mode: lighting and texenv disabled\n");
    if (ok) scene_init();

    while (aptMainLoop())
    {
        hidScanInput();
        u32 kDown = hidKeysDown();
        if (kDown & KEY_START) break;
        if (!ok) continue;

        if (hidKeysHeld() & KEY_LEFT)  s_angle -= C3D_AngleFromDegrees(1.5f);
        if (hidKeysHeld() & KEY_RIGHT) s_angle += C3D_AngleFromDegrees(1.5f);
        s_angle += C3D_AngleFromDegrees(0.35f);

        C3D_FrameBegin(C3D_FRAME_SYNCDRAW);
        C3D_RenderTargetClear(target, C3D_CLEAR_ALL, 0x1A1A24FF, 0);
        C3D_FrameDrawOn(target);
        scene_render();
        C3D_FrameEnd(0);
    }

    if (ok) scene_exit();
    C3D_Fini();
    gfxExit();
    return 0;
}
