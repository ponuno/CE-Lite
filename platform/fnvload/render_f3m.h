#ifndef FNVLOAD_RENDER_F3M_H
#define FNVLOAD_RENDER_F3M_H

#include <3ds.h>
#include <citro3d.h>
#include <tex3ds.h>
#include <stdbool.h>

#ifdef __cplusplus
extern "C" {
#endif

#define F3M_MAX_MESHES 160
#define F3M_MAX_CELLS 32
#define F3M_CELL_NAME 64

typedef struct
{
    float position[3];
    float uv[2];
    float normal[3];
    float tangent[3];
} F3mVertex;

/* F3M material flags (see tools/assets/f3m.py). */
#define F3M_FLAG_UNLIT       0x01
#define F3M_FLAG_ALPHA_TEST  0x02
#define F3M_FLAG_TWO_SIDED   0x04
#define F3M_FLAG_TERRAIN     0x08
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
    F3mVertex* vertices;
    u16* indices;
    C3D_Tex* tex;
    bool has_texture;
    C3D_Tex* normal_tex;
    bool has_normal;
    s16 tex_slot;
    s16 normal_slot;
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
} F3mMesh;

typedef struct
{
    char name[F3M_CELL_NAME];
    char path[512];
    u32 version;
    F3mMesh meshes[F3M_MAX_MESHES];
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
} F3mCell;

/* GPU lifetime.  f3m_gpu_init creates citro3d, the top render target and the
 * mesh shader; f3m_gpu_shutdown releases them. */
bool f3m_gpu_init(C3D_RenderTarget** target);
void f3m_gpu_shutdown(C3D_RenderTarget* target);

/* Scene metadata: reads F3M1/F3M2 headers and skips geometry.  Cell geometry
 * is loaded on demand with f3m_load_cell_into so streaming keeps only a ring
 * resident. */
bool f3m_load_scene(const char* path, const char* asset_root);
void f3m_free_scene(void);
int f3m_cell_count(void);
F3mCell* f3m_cell(int index);
F3mCell* f3m_active(void);
bool f3m_streaming(void);

bool f3m_load_cell_into(int index, F3mCell* dst);
void f3m_unload_cell(F3mCell* dst);

/* Stand-alone F3M1 cell files (M5 world conversion): read the header into
 * ``meta`` and later load its meshes into ``dst`` with f3m_load_cell_into().
 * Textures are shared through an internal path-keyed cache. */
bool f3m_load_cell_file(const char* path, const char* asset_root,
                        F3mCell* meta);
bool f3m_reload_cell_file(const F3mCell* meta, F3mCell* dst);
int f3m_texture_cache_count(void);
void f3m_texture_cache_clear(void);

/* Camera setup shared by the streaming ring and the player.  Angles are in
 * degrees, matching camera.txt and the F3M2 cell metadata. */
void f3m_camera_begin(const float eye[3], float yaw_deg, float pitch_deg,
                      float far_plane);
void f3m_draw_cell_pass(F3mCell* cell, bool transparent, int water_filter);
void f3m_draw_cell(C3D_RenderTarget* target, F3mCell* cell, const float eye[3],
                   float yaw_deg, float pitch_deg, float far_plane);
/* Debug viewer: use the cell camera or the old auto-orbit framing. */
void f3m_draw_cell_auto(C3D_RenderTarget* target, F3mCell* cell);

#ifdef __cplusplus
}
#endif

#endif
