#ifndef FNVLOAD_RENDER_F3M_H
#define FNVLOAD_RENDER_F3M_H

#include <3ds.h>
#include <citro3d.h>
#include <tex3ds.h>
#include <stdbool.h>

#include "tex_budget.h"

#ifdef __cplusplus
extern "C" {
#endif

#define F3M_MAX_MESHES 160
#define F3M_MAX_CELLS 32
#define F3M_CELL_NAME 64
/* Maximum indices per submitted draw.  Very large plant meshes are split into
 * chunks to keep one PICA/Vulkan draw bounded. */
#define F3M_MAX_CHUNK_INDICES (8192 * 3)

typedef struct
{
    float position[3];
    float uv[2];
    float normal[3];
    float tangent[3];
} F3mVertex;

/* F3M v4 on-disk vertex: position/UV stay float so the vertex shader needs no
 * change; normals/tangents are signed bytes and PICA expands them to floats.
 * 28 bytes instead of 44. */
typedef struct
{
    float position[3];
    float uv[2];
    s8 normal[4];
    s8 tangent[4];
} F3mPackedVertex;

/* F3M v5: positions are int16 around a per-mesh origin, expanded by the
 * vertex shader (posScale/meshOrigin uniforms).  24 bytes. */
typedef struct
{
    s16 position[4];
    float uv[2];
    s8 normal[4];
    s8 tangent[4];
} F3mPacked5Vertex;

/* F3M material flags (see tools/assets/f3m.py). */
#define F3M_FLAG_UNLIT       0x01
#define F3M_FLAG_ALPHA_TEST  0x02
#define F3M_FLAG_TWO_SIDED   0x04
#define F3M_FLAG_TERRAIN     0x08
#define F3M_FLAG_WATER       0x10
#define F3M_FLAG_DETAIL      0x20   /* normal_tex is a tiled detail map */
#define F3M_FLAG_ALPHA_BLEND 0x40   /* material wants the blended pass */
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
    void* vertices;            /* F3mVertex (v1-3), F3mPackedVertex (v4)
                                  or F3mPacked5Vertex (v5) */
    u32 vertex_stride;         /* sizeof of the matching vertex struct */
    bool packed;               /* v4/v5: byte normals/tangents */
    bool quantized;            /* v5: int16 positions + origin/pos_scale */
    float origin[3];
    float pos_scale;           /* 32767 / file scale, shader multiplier */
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
    bool detail;
    u8 alpha_threshold;
    u8 alpha_func;             /* Gamebryo test function */
    u8 blend_src, blend_dst;   /* Gamebryo AlphaFunction */
    float alpha;
    u32 tint;                  /* material colour for untextured geometry */
    /* World-space bounds, computed once while the vertices are read.  Used
     * for per-mesh frustum culling inside a cell. */
    float min[3];
    float max[3];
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

/* Per-frame renderer counters (draw submission and per-mesh culling). */
typedef struct
{
    int meshes;        /* meshes considered in draw passes */
    int draws;         /* C3D_DrawElements calls */
    int triangles;     /* triangles submitted */
    int culled;        /* meshes rejected by the per-mesh frustum test */
    int textured;      /* draws with a diffuse texture */
    int blended;       /* draws in the transparent pass */
    int tev_updates;   /* TEV stage reconfigurations actually emitted */
    int tex_binds;     /* C3D_TexBind calls actually emitted */
    /* Material-key transitions emitted after sorting, and what the unsorted
     * submission order would have cost.  The pair is the A/B measurement for
     * the sorting change; both count the first draw of a pass. */
    int state_changes;
    int state_changes_unsorted;
    int lod_culled;    /* meshes rejected by the screen-space size rule */
    /* Triangles split by whether the draw needs the normal-quaternion path.
     * The bump unit is the only consumer of that output, so a mesh drawn with
     * GPU_BUMP_NOT_USED does not need it.  The split sizes the shader-variant
     * opportunity: only the bump share can pay for the quaternion build. */
    int bump_triangles;
    int nobump_triangles;
} F3mStats;

void f3m_stats_reset(void);
const F3mStats* f3m_stats(void);

/* GPU lifetime.  f3m_gpu_init creates citro3d, the top render target and the
 * mesh shader; f3m_gpu_shutdown releases them. */
bool f3m_gpu_init(C3D_RenderTarget** target);
void f3m_gpu_shutdown(C3D_RenderTarget* target);
/* Restore the F3M shader program / depth / cull state after another GPU pass
 * changed it.  Call once per 3D frame, before drawing. */
void f3m_gpu_begin_frame(void);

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
/* GPU vertex + index bytes a loaded cell currently owns.  Used by the
 * streaming layer and the performance report. */
size_t f3m_cell_gpu_bytes(const F3mCell* cell);

/* Stand-alone F3M1 cell files (M5 world conversion): read the header into
 * ``meta`` and later load its meshes into ``dst`` with f3m_load_cell_into().
 * Textures are shared through an internal path-keyed cache. */
bool f3m_load_cell_file(const char* path, const char* asset_root,
                        F3mCell* meta);
bool f3m_reload_cell_file(const F3mCell* meta, F3mCell* dst);

/* Incremental cell loading.  A whole cell no longer has to be read in one
 * frame: begin() rewinds to the metadata offset, step() loads at most one
 * mesh and returns 1 when the cell is complete, 0 while work remains, or -1
 * on error (the partial cell is released).  Only one incremental load is
 * active at a time; abort() releases it.  This bounds the frame hit on the
 * streaming boundary to one mesh instead of a full cell. */
bool f3m_cell_load_begin(const F3mCell* meta, F3mCell* dst);
int f3m_cell_load_step(F3mCell* dst);
void f3m_cell_load_abort(F3mCell* dst);
bool f3m_cell_load_active(const F3mCell* dst);

/* Background read of a cell file.  The whole-cell read is the largest single
 * stall in streaming, and it is pure I/O, so a worker thread fills the buffer
 * while the main thread renders.  Ask for the next cell one frame early:
 * begin() then takes the finished buffer instead of blocking on the SD card.
 * A missed prefetch just falls back to the synchronous read. */
bool f3m_cell_prefetch(const char* path, long offset, size_t size);
bool f3m_cell_prefetch_pending(const char* path);

int f3m_texture_cache_count(void);
void f3m_texture_cache_bytes(size_t* vram, size_t* linear);
/* Resident-texture budget accounting: entries, referenced/pinned counts,
 * bytes used against the budget, evictions and over-budget frames. */
void f3m_texture_cache_stats(TexBudgetStats* out);
int f3m_deferred_free_count(void);
void f3m_texture_cache_clear(void);
/* Drop every cached texture no resident cell references any more.  Called by
 * f3m_unload_cell(); returns the number of freed entries. */
int f3m_texture_cache_collect(void);
/* Free textures whose last user was unloaded, at a safe point inside a
 * frame (after C3D_FrameBegin(SYNCDRAW)); f3m_unload_cell only marks them. */
void f3m_texture_cache_flush(void);

/* Camera setup shared by the streaming ring and the player.  Angles are in
 * degrees, matching camera.txt and the F3M2 cell metadata. */
void f3m_camera_begin(const float eye[3], float yaw_deg, float pitch_deg,
                      float far_plane);
/* Sky dome (weather gradient) drawn before exterior geometry.  It is
 * camera-centred, unlit and writes no depth, so any missing world geometry
 * shows sky instead of the clear colour. */
void f3m_draw_sky(const float eye[3], float yaw_deg, float pitch_deg,
                  float far_plane);
/* Replace the procedural upper sky with the game's WastelandNV cloud plane
 * (textures/sky/nv_wastelanduppersky.t3x from the world catalog). */
bool f3m_sky_texture_load(const char* path);
/* PICA fog around a distance range.  Gamebryo's exterior haze hides the
 * streaming ring edge and matches the original's distance fade. */
void f3m_fog_begin(float near_plane, float far_plane, float density,
                   float gradient, u32 color);
void f3m_fog_end(void);
void f3m_draw_cell_pass(F3mCell* cell, bool transparent, int water_filter);
/* Move a loaded cell down by ``units`` along world -Z.  The LOD carpet is a
 * coarse heightfield built from a different source than the streamed cells,
 * so it can sit above the real terrain and win the depth test where the two
 * overlap.  Sinking it keeps the depth test in favour of the real cells. */
void f3m_cell_sink(F3mCell* cell, float units);
/* Conservative whole-cell frustum test: skip cells whose bounding sphere is
 * completely outside the camera's field of view. */
bool f3m_cell_visible(const F3mCell* cell, const float eye[3],
                      float yaw_deg, float pitch_deg);
/* Minimal first-person crosshair in clip space, drawn after the world. */
void f3m_draw_crosshair(void);
/* Physics debug draw: an unlit box at a world-space centre with half extents
 * and a quaternion rotation, coloured 0xRRGGBBAA.  Call after the cell pass
 * and after f3m_camera_begin(); the camera modelView is restored before it
 * returns.  Does nothing until f3m_gpu_init() has run. */
void f3m_draw_debug_box(const float centre[3], const float half[3],
                        const float rotation[4], u32 rgba);
/* Screen-space 2D overlay batch for the top-screen HUD.  Coordinates are
 * normalised device coordinates (-1..1); call inside the active C3D frame
 * after the 3D pass.  Colours are 0xRRGGBBAA. */
void f3m_ui_begin(void);
/* Bind the atlas used by subsequent f3m_ui_quad_uv() calls.  A NULL texture
 * switches back to constant-colour quads. */
void f3m_ui_bind_texture(C3D_Tex* tex);
void f3m_ui_quad(float x0, float y0, float x1, float y1, u32 rgba);
void f3m_ui_quad_uv(float x0, float y0, float x1, float y1,
                    float u0, float v0, float u1, float v1, u32 rgba);
void f3m_ui_tri(float x0, float y0, float x1, float y1, float x2, float y2,
                u32 rgba);
void f3m_ui_end(void);
void f3m_draw_cell(C3D_RenderTarget* target, F3mCell* cell, const float eye[3],
                   float yaw_deg, float pitch_deg, float far_plane);
/* Debug viewer: use the cell camera or the old auto-orbit framing. */
void f3m_draw_cell_auto(C3D_RenderTarget* target, F3mCell* cell);

#ifdef __cplusplus
}
#endif

#endif
