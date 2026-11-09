/* fnvviewer: minimal citro3d viewer for meshes converted from Fallout: NV.
 *
 * Assets (from tools/assets/convert_model.py):
 *   sdmc:/3ds/fnvviewer/scene.f3m
 *   sdmc:/3ds/fnvviewer/textures/... (t3x files)
 *
 * The F3M1 file is little-endian; all geometry is pre-transformed into the
 * NIF root's space (Z-up) and stored as position, UV, normal.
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

typedef struct
{
    float position[3];
    float uv[2];
    float normal[3];
} Vertex;

typedef struct
{
    u32 vertex_count;
    u32 index_count;
    Vertex* vertices;
    u16* indices;
    C3D_Tex tex;
    bool has_texture;
    Tex3DS_Texture tex3ds;
    float color[4];
} Mesh;

static Mesh s_meshes[MAX_MESHES];
static int s_mesh_count;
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
        !read_exact(f, &version, 4) || version != 1 ||
        !read_exact(f, &count, 4) || count > MAX_MESHES ||
        !read_exact(f, s_min, sizeof s_min) ||
        !read_exact(f, s_max, sizeof s_max))
    {
        printf("%s: not a valid F3M1 scene\n", path);
        fclose(f);
        return false;
    }

    for (u32 i = 0; i < count; ++i)
    {
        Mesh* m = &s_meshes[s_mesh_count];
        u32 tex_len;
        if (!read_exact(f, &m->vertex_count, 4) ||
            !read_exact(f, &m->index_count, 4) ||
            !read_exact(f, m->color, sizeof m->color) ||
            !read_exact(f, &tex_len, 4))
            goto bad;

        char* texpath = NULL;
        if (tex_len)
        {
            texpath = (char*)malloc(tex_len + 1);
            if (!texpath || !read_exact(f, texpath, tex_len)) goto bad;
            texpath[tex_len] = 0;
        }

        m->vertices = (Vertex*)linearAlloc(m->vertex_count * sizeof(Vertex));
        m->indices = (u16*)linearAlloc(m->index_count * sizeof(u16));
        if (!m->vertices || !m->indices) goto bad;
        if (!read_exact(f, m->vertices, m->vertex_count * sizeof(Vertex)) ||
            !read_exact(f, m->indices, m->index_count * sizeof(u16)))
            goto bad;

        if (texpath)
        {
            char full[512];
            snprintf(full, sizeof full, "%s%s", ASSET_ROOT, texpath);
            FILE* tf = fopen(full, "rb");
            if (tf)
            {
                m->tex3ds = Tex3DS_TextureImportStdio(tf, &m->tex, NULL, false);
                fclose(tf);
            }
            if (m->tex3ds)
            {
                m->has_texture = true;
                C3D_TexSetFilter(&m->tex, GPU_LINEAR, GPU_LINEAR);
                printf("mesh %u: %u verts, %u tris, %s\n", (unsigned)i,
                       (unsigned)m->vertex_count, (unsigned)(m->index_count / 3), texpath);
            }
            else
            {
                printf("mesh %u: texture missing: %s\n", (unsigned)i, full);
            }
            free(texpath);
        }
        else
        {
            printf("mesh %u: %u verts, %u tris, untextured\n", (unsigned)i,
                   (unsigned)m->vertex_count, (unsigned)(m->index_count / 3));
        }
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

    C3D_TexEnv* env = C3D_GetTexEnv(0);
    C3D_TexEnvInit(env);

    for (int i = 0; i < s_mesh_count; ++i)
    {
        Mesh* m = &s_meshes[i];
        if (s_raw_texture && m->has_texture)
        {
            /* Diagnostic: show the texture without lighting/texenv modulation.
             * Enable with an empty sdmc:/3ds/fnvviewer/rawtex.txt. */
            C3D_TexEnvSrc(env, C3D_Both, GPU_TEXTURE0, 0, 0);
            C3D_TexEnvFunc(env, C3D_Both, GPU_REPLACE);
        }
        else
        {
            C3D_TexEnvSrc(env, C3D_Both,
                          m->has_texture ? GPU_TEXTURE0 : GPU_FRAGMENT_PRIMARY_COLOR,
                          m->has_texture ? GPU_FRAGMENT_PRIMARY_COLOR : 0, 0);
            C3D_TexEnvFunc(env, C3D_Both, GPU_MODULATE);
        }
        if (m->has_texture)
            C3D_TexBind(0, &m->tex);

        C3D_BufInfo* buf = C3D_GetBufInfo();
        BufInfo_Init(buf);
        BufInfo_Add(buf, m->vertices, sizeof(Vertex), 3, 0x210);
        C3D_DrawElements(GPU_TRIANGLES, m->index_count, C3D_UNSIGNED_SHORT, m->indices);
    }
}

static void scene_exit(void)
{
    for (int i = 0; i < s_mesh_count; ++i)
    {
        Mesh* m = &s_meshes[i];
        if (m->tex3ds) Tex3DS_TextureFree(m->tex3ds);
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
