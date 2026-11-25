#ifndef FNVLOAD_RENDER_F3M_H
#define FNVLOAD_RENDER_F3M_H

#include <3ds.h>
#include <citro3d.h>
#include <tex3ds.h>
#include <stdbool.h>

#include "character.h"
#include "occlusion.h"
#include "tex_budget.h"

#ifdef __cplusplus
extern "C" {
#endif

/* Per-cell mesh cap.  The converter's --mesh-bin splits merged material
 * batches into spatial squares, so this is a function of the bin size: at
 * --mesh-bin 1024 the busiest Goodsprings cell reaches 165.  A cell that
 * exceeds the cap fails the whole load, so the value carries headroom and
 * tools/assets/convert_area.py refuses to write a scene that overflows it. */
#define F3M_MAX_MESHES 192
/* An area file now carries up to three entries per cell (full, .mid, and the
 * shared 'lod' carpet), so the table has to hold more than the cell count. */
#define F3M_MAX_CELLS 48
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
    bool terrain;              /* F3M_FLAG_TERRAIN: the cell's ground mesh */
    bool detail;
    /* Soft additive glow/light-shaft texture (FXSoftGlowBeam/Spot).  The
     * converter has no per-mesh intensity, and several refs stack additively,
     * so these get the glowscale.txt multiplier while ordinary blended
     * materials do not. */
    bool glow;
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
    /* Simplified copy of a cell (``cell_<gx>_<gy>.mid``): authored _lod.nif
     * geometry with small decor dropped.  Drawn in the ring outside the full
     * bubble, never together with the full entry of the same cell. */
    bool is_mid;
    bool loaded;
    bool failed;
} F3mCell;

/* Per-frame renderer counters (draw submission and per-mesh culling). */
typedef struct
{
    int meshes;        /* meshes considered in draw passes */
    int draws;         /* C3D_DrawElements calls */
    int triangles;     /* triangles submitted */
    /* World cell geometry only: excludes characters and billboards, which
     * share ``triangles``.  LOD accounting needs this split, because a mesh
     * LOD variant can only change the world share. */
    int world_triangles;
    /* Passes that could not use the prepared draw list and re-culled inline.
     * Non-zero means the deferred path overflowed or was not prepared; it is
     * the counter that makes a draw-list regression visible instead of silent. */
    int fallback;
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
    int occl_culled;   /* meshes rejected by the occlusion buffer */
    int occl_tris;     /* triangles rasterised into the occlusion buffer */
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
/* Select the half of the double-buffered per-frame arenas (sky, billboards,
 * character vertices, UI batch) that this frame writes.  Call once per frame
 * before any CPU-side prepare work, i.e. before f3m_gpu_begin_frame(). */
void f3m_frame_buffers_begin(void);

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

/* Load a stand-alone F3M1 model (a prop asset) into ``out``.  Unlike a cell,
 * the model is drawn at a caller-supplied transform; its vertices are in
 * body-local space.  Returns false and leaves ``out`` empty on error. */
bool f3m_load_model_file(const char* path, const char* asset_root,
                         F3mCell* out);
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
/* True while any incremental cell load is in progress. */
bool f3m_cell_load_busy(void);

/* Background read of a cell file.  The whole-cell read is the largest single
 * stall in streaming, and it is pure I/O, so a worker thread fills the buffer
 * while the main thread renders.  Ask for the next cell one frame early:
 * begin() then takes the finished buffer instead of blocking on the SD card.
 * A missed prefetch just falls back to the synchronous read. */
bool f3m_cell_prefetch(const char* path, long offset, size_t size);
/* True while the worker is reading exactly this slice.  Path alone is not an
 * identity: an F3M2 container stores every cell under the same file name. */
bool f3m_cell_prefetch_pending(const char* path, long offset, size_t size);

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
/* Reclaim queued geometry/texture memory at a GPU-safe point.  Waits for the
 * previous frame, then drains the deferred-free queue and unreferenced
 * textures.  Used by world admission when it evicts cells to make room. */
void f3m_memory_reclaim(void);
/* Deferred form, called once per frame from f3m_gpu_begin_frame().  Releases
 * what the previous frame marked, because a cell unload runs before
 * C3D_FrameBegin while the GPU may still be rendering from those buffers. */
void f3m_texture_cache_flush_deferred(void);

/* Camera setup shared by the streaming ring and the player.  Angles are in
 * degrees, matching camera.txt and the F3M2 cell metadata. */
void f3m_camera_begin(const float eye[3], float yaw_deg, float pitch_deg,
                      float far_plane);
/* Split form of f3m_camera_begin().  f3m_camera_setup() is pure CPU -- it
 * builds the matrices and caches the frustum -- so it can run before
 * C3D_FrameBegin; f3m_camera_upload() issues the uniform and light writes and
 * must run inside the frame.  f3m_camera_begin() is both, in order. */
void f3m_camera_setup(const float eye[3], float yaw_deg, float pitch_deg,
                      float far_plane);
void f3m_camera_upload(void);

/* Switch the shared light environment between the warm exterior sun and a
 * calmer interior fill.  The runtime has no per-cell LIGH/XCLL pass, and the
 * exterior material (high ambient + sun) blows out white interior walls;
 * BUGS B-02 tracks that.  Idempotent; call before drawing a scene. */
void f3m_lighting_interior(bool interior);

/* Coarse software occlusion culling.  The caller runs the three steps in
 * order between f3m_camera_begin() and the first f3m_draw_cell_pass():
 *
 *   f3m_occlusion_begin();                 clear, set the camera
 *   f3m_occlusion_add_cell(cell);          once per resident cell
 *   f3m_occlusion_build();                 build the max pyramid
 *
 * After that mesh_visible() rejects boxes that are entirely behind the
 * occluders.  Skipping the calls leaves the pass off, which is what the
 * debug viewer wants. */
void f3m_occlusion_begin(void);
void f3m_occlusion_add_cell(const F3mCell* cell);
void f3m_occlusion_build(void);
const OccBuffer* f3m_occlusion_stats(void);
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
/* Deferred world draw list.  A cell pass is split in two so the CPU half can
 * run before C3D_FrameBegin and overlap the previous frame's GPU work:
 *
 *   f3m_draw_list_reset();                       once per frame
 *   f3m_cell_pass_prepare(cell, trans, water);   cull + sort, no GPU calls
 *   ...                                          C3D_FrameBegin()
 *   f3m_draw_cell_pass(cell, trans, water);      draw calls only
 *
 * f3m_draw_cell_pass() consumes the range prepared for that exact
 * (cell, transparent, water_filter) triple and falls back to culling inline
 * when there is none, so the single-cell debug paths keep working. */
void f3m_draw_list_reset(void);
void f3m_cell_pass_prepare(F3mCell* cell, bool transparent, int water_filter);
/* Draw a model loaded with f3m_load_model_file() at a body transform.
 * ``rotation`` is a quaternion (x, y, z, w).  The model vertices are
 * body-local; the camera modelView is restored before returning.  Call after
 * the world pass and after f3m_camera_begin(). */
void f3m_draw_model(F3mCell* model, const float position[3],
                    const float rotation[4], bool transparent);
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

/* Most billboards one f3m_draw_billboards() call can take. */
#define F3M_BILLBOARD_MAX 128

/* One camera-facing quad.  Used for muzzle flashes, tracers, blood and the
 * actor capsules, which have no mesh of their own. */
typedef struct F3mBillboard
{
    float pos[3];
    float size;        /* half-extent in world units */
    u32 color;         /* 0xRRGGBBAA */
} F3mBillboard;

/* Skinned character draw.  ``verts`` are posed in world space relative to
 * ``origin`` (the actor's feet) in the packed F3M v5 layout, which is what
 * character_pose() writes.  ``tex`` may be NULL for an untextured actor.
 * ``flags`` are CHARACTER_FLAG_*.  Call after the cell pass and after
 * f3m_camera_begin(); the camera modelView is restored before it returns.
 *
 * The upload ceilings must match CHARACTER_MAX_VERTICES / MAX_INDICES in
 * character.h.  They are per-actor limits, not arena sizes: the frame arena is
 * 32768 vertices / 196608 indices, so two full human bodies fit.  The old
 * 4096 / 24576 values silently truncated every human (5.3-8.4k vertices). */
#define F3M_CHARACTER_MAX_VERTICES 16384
#define F3M_CHARACTER_MAX_INDICES 65535
/* Every actor drawn in one frame gets its own slice of the character arena.
 * The GPU reads the vertex and index buffers when it executes the command
 * list, which happens after the whole frame has been recorded, so a single
 * shared buffer would make every actor draw the last one's geometry.  The
 * arena is reset by f3m_stats_reset() at the start of each frame.  Eight actors
 * at full detail is 32k vertices and 196k indices. */
#define F3M_CHARACTER_ARENA_VERTICES 32768
#define F3M_CHARACTER_ARENA_INDICES 196608
/* Upload the posed vertices of the character about to be drawn.  A character
 * has up to four meshes with different textures, so the vertices are uploaded
 * once and then drawn per mesh.  Returns the vertex base to pass to
 * f3m_draw_character_mesh(), or -1 when the arena is full. */
int f3m_character_upload(const CharacterOutVertex* verts, int vertex_count);
/* Draw one mesh of the character uploaded at ``vertex_base``.  ``indices``
 * index the whole character vertex array, so pass
 * ``character->indices + mesh->first_index``. */
void f3m_draw_character_mesh(int vertex_base, const u16* indices,
                             int index_count, const float origin[3],
                             C3D_Tex* tex, u32 flags);

/* Acquire a texture by absolute path through the world texture cache.  The
 * reference is held until the cache is cleared, so a caller that keeps the
 * texture for the lifetime of a loaded asset should acquire it once. */
C3D_Tex* f3m_texture_acquire(const char* full_path);
/* Release one reference returned by f3m_texture_acquire(). */
void f3m_texture_release(C3D_Tex* tex);

/* Batched camera-facing quads: one draw call for the whole list.  Call after
 * the cell pass and after f3m_camera_begin().  Quads are unlit, depth-tested
 * and alpha-blended, so a translucent effect reads correctly against the
 * world.  Does nothing until f3m_gpu_init() has run. */
void f3m_draw_billboards(const F3mBillboard* list, int count);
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
