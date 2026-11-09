/* Stage 4: load the converted sample mesh and draw it with citro3d inside the
 * game process, after Stage 3 has left the runtime and the loaded data in
 * place.  This is a bring-up test for the renderer in fnvload; the standalone
 * platform/3dsviewer app keeps its own copy of the same loading/drawing code.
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

#define MAX_MESHES 64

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
    bool transparent;
    float alpha;
    Tex3DS_Texture tex3ds;
} Mesh;

static Mesh s_meshes[MAX_MESHES];
static int s_mesh_count;
static float s_min[3], s_max[3];
static float s_center[3];
static float s_distance;
static float s_angle;
static bool s_has_camera;
static float s_eye[3];
static float s_yaw;
static float s_pitch;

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

/* Optional camera.txt next to the scene: "x y z yaw_deg pitch_deg".
 * Without it the old auto-fit + rotation is kept (scene.f3m compatibility). */
static void load_camera(const char* asset_root)
{
    char path[512];
    snprintf(path, sizeof path, "%scamera.txt", asset_root);
    FILE* f = fopen(path, "rb");
    if (!f) return;
    float x, y, z, yaw, pitch;
    int n = fscanf(f, "%f %f %f %f %f", &x, &y, &z, &yaw, &pitch);
    fclose(f);
    if (n != 5)
    {
        plat_log("render: %s must contain x y z yaw pitch\n", path);
        return;
    }
    s_has_camera = true;
    s_eye[0] = x; s_eye[1] = y; s_eye[2] = z;
    s_yaw = yaw;
    s_pitch = pitch;
    plat_log("render: camera eye %.1f %.1f %.1f yaw %.1f pitch %.1f\n",
             x, y, z, yaw, pitch);
}


static bool load_scene(const char* path, const char* asset_root)
{
    FILE* f = fopen(path, "rb");
    if (!f)
    {
        plat_log("render: cannot open %s\n", path);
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
        plat_log("render: %s is not a valid F3M1 scene\n", path);
        fclose(f);
        return false;
    }

    for (u32 i = 0; i < count; ++i)
    {
        Mesh* m = &s_meshes[s_mesh_count];
        u32 tex_len;
        float color[4];
        if (!read_exact(f, &m->vertex_count, 4) ||
            !read_exact(f, &m->index_count, 4) ||
            !read_exact(f, color, sizeof color) ||
            !read_exact(f, &tex_len, 4))
            goto bad;
        m->alpha = color[3];
        m->transparent = m->alpha < 0.999f;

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
        GSPGPU_FlushDataCache(m->vertices, m->vertex_count * sizeof(Vertex));
        GSPGPU_FlushDataCache(m->indices, m->index_count * sizeof(u16));

        if (texpath)
        {
            char full[512];
            snprintf(full, sizeof full, "%s%s", asset_root, texpath);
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
            }
            else
            {
                plat_log("render: texture missing: %s\n", full);
            }
            free(texpath);
        }
        plat_log("render: mesh %u: %u verts, %u tris%s%s, alpha %.2f\n",
                 (unsigned)i, (unsigned)m->vertex_count,
                 (unsigned)(m->index_count / 3),
                 m->has_texture ? ", textured" : ", untextured",
                 m->transparent ? ", transparent" : "", m->alpha);
        s_mesh_count++;
    }

    fclose(f);
    return s_mesh_count > 0;

bad:
    plat_log("render: %s is truncated or invalid\n", path);
    fclose(f);
    return false;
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
    LightLut_Phong(&s_lut, 16);
    C3D_LightEnvLut(&s_light_env, GPU_LUT_D0, GPU_LUTINPUT_LN, false, &s_lut);

    C3D_FVec light_pos = FVec4_New(0.6f, 0.9f, 1.0f, 1.0f);
    C3D_LightInit(&s_light, &s_light_env);
    C3D_LightColor(&s_light, 1.0f, 1.0f, 1.0f);
    C3D_LightPosition(&s_light, &light_pos);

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

static void draw_meshes(bool transparent)
{
    C3D_TexEnv* env = C3D_GetTexEnv(0);
    C3D_TexEnvInit(env);
    for (int i = 0; i < s_mesh_count; ++i)
    {
        Mesh* m = &s_meshes[i];
        if (m->transparent != transparent) continue;

        u32 alpha = (u32)(m->alpha * 255.0f);
        if (alpha > 255) alpha = 255;
        C3D_TexEnvColor(env, 0xFFFFFF00u | alpha);
        C3D_TexEnvSrc(env, C3D_Both,
                      m->has_texture ? GPU_TEXTURE0 : GPU_FRAGMENT_PRIMARY_COLOR,
                      GPU_CONSTANT, 0);
        C3D_TexEnvFunc(env, C3D_Both, GPU_MODULATE);
        if (m->has_texture) C3D_TexBind(0, &m->tex);

        C3D_BufInfo* buf = C3D_GetBufInfo();
        BufInfo_Init(buf);
        BufInfo_Add(buf, m->vertices, sizeof(Vertex), 3, 0x210);
        C3D_DrawElements(GPU_TRIANGLES, m->index_count, C3D_UNSIGNED_SHORT, m->indices);
    }
}

static void draw_frame(C3D_RenderTarget* target)
{
    C3D_Mtx view, model, mv;
    if (s_has_camera)
    {
        float yaw = C3D_AngleFromDegrees(s_yaw);
        float pitch = C3D_AngleFromDegrees(s_pitch);
        float cp = cosf(pitch);
        C3D_FVec eye = FVec4_New(s_eye[0], s_eye[1], s_eye[2], 1.0f);
        C3D_FVec at = FVec4_New(s_eye[0] + cp * cosf(yaw),
                                s_eye[1] + cp * sinf(yaw),
                                s_eye[2] + sinf(pitch), 1.0f);
        C3D_FVec up = FVec4_New(0.0f, 0.0f, 1.0f, 0.0f);
        Mtx_LookAt(&view, eye, at, up, false);
        Mtx_Identity(&model);
        Mtx_Multiply(&mv, &view, &model);
        Mtx_PerspTilt(&s_projection, C3D_AngleFromDegrees(55.0f),
                      C3D_AspectRatioTop, 1.0f, s_distance * 10.0f, false);
    }
    else
    {
        C3D_FVec eye = FVec4_New(s_center[0], s_center[1] - s_distance,
                                 s_center[2] + s_distance * 0.15f, 1.0f);
        C3D_FVec at = FVec4_New(s_center[0], s_center[1], s_center[2], 1.0f);
        C3D_FVec up = FVec4_New(0.0f, 0.0f, 1.0f, 0.0f);
        Mtx_LookAt(&view, eye, at, up, false);

        Mtx_Identity(&model);
        Mtx_Translate(&model, -s_center[0], -s_center[1], -s_center[2], true);
        Mtx_RotateZ(&model, s_angle, false);
        Mtx_Multiply(&mv, &view, &model);

        Mtx_PerspTilt(&s_projection, C3D_AngleFromDegrees(40.0f),
                      C3D_AspectRatioTop, 1.0f, s_distance * 10.0f, false);
    }
    C3D_FVUnifMtx4x4(GPU_VERTEX_SHADER, s_uLoc_projection, &s_projection);
    C3D_FVUnifMtx4x4(GPU_VERTEX_SHADER, s_uLoc_modelView, &mv);

    /* Opaque first, then alpha-blended meshes with depth writes disabled. */
    C3D_AlphaBlend(GPU_BLEND_ADD, GPU_BLEND_ADD,
                   GPU_ONE, GPU_ZERO, GPU_ONE, GPU_ZERO);
    C3D_DepthTest(true, GPU_GEQUAL, GPU_WRITE_ALL);
    draw_meshes(false);

    C3D_AlphaBlend(GPU_BLEND_ADD, GPU_BLEND_ADD,
                   GPU_SRC_ALPHA, GPU_ONE_MINUS_SRC_ALPHA,
                   GPU_SRC_ALPHA, GPU_ONE_MINUS_SRC_ALPHA);
    C3D_DepthTest(true, GPU_GEQUAL, GPU_WRITE_COLOR);
    draw_meshes(true);
}

static void free_scene(void)
{
    for (int i = 0; i < MAX_MESHES; ++i)
    {
        Mesh* m = &s_meshes[i];
        if (m->tex3ds) Tex3DS_TextureFree(m->tex3ds);
        if (m->has_texture) C3D_TexDelete(&m->tex);
        if (m->vertices) linearFree(m->vertices);
        if (m->indices) linearFree(m->indices);
        memset(m, 0, sizeof *m);
    }
    s_mesh_count = 0;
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
    load_camera(asset_root);
    if (!load_scene(scene_path, asset_root))
    {
        free_scene();
        C3D_RenderTargetDelete(target);
        C3D_Fini();
        return -1;
    }
    int transparent = 0, textured = 0;
    for (int i = 0; i < s_mesh_count; ++i)
    {
        if (s_meshes[i].transparent) ++transparent;
        if (s_meshes[i].has_texture) ++textured;
    }
    plat_log("render: scene %s: %d meshes (%d textured, %d transparent), "
             "linear free %u -> %u bytes\n", scene_path, s_mesh_count,
             textured, transparent, (unsigned)linear_before,
             (unsigned)linearSpaceFree());
    s_angle = 0.0f;
    setup_gpu();

    int frames = 0;
    while (aptMainLoop())
    {
        hidScanInput();
        if (hidKeysDown() & KEY_START) break;
        if (max_frames > 0 && frames >= max_frames) break;

        if (!s_has_camera)
            s_angle += C3D_AngleFromDegrees(0.35f);
        C3D_FrameBegin(C3D_FRAME_SYNCDRAW);
        C3D_RenderTargetClear(target, C3D_CLEAR_ALL, 0x1A1A24FF, 0);
        C3D_FrameDrawOn(target);
        draw_frame(target);
        C3D_FrameEnd(0);
        ++frames;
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
