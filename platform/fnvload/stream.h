#ifndef FNVLOAD_STREAM_H
#define FNVLOAD_STREAM_H

#include <3ds.h>
#include <citro3d.h>
#include <stdbool.h>

#include "render_f3m.h"

#ifdef __cplusplus
extern "C" {
#endif

/* Streaming ring for F3M2 scenes: keeps a (2r+1)^2 ring of cell_<gx>_<gy>
 * entries around the camera and one 'lod' entry resident. */
void stream_init(void);
void stream_free(void);
void stream_update(const float eye[3]);
int stream_resident_count(void);
F3mCell* stream_resident(int index);
/* True when the cell with this grid coordinate is currently resident. */
bool stream_cell_resident(int gx, int gy);
/* How much of the ring the camera at ``eye`` needs is already resident.
 * ``wanted`` counts the cells inside the ring plus the LOD entry, ``ready``
 * how many of those are loaded.  The loading screen drives stream_update()
 * until the two are equal. */
void stream_progress(const float eye[3], int* wanted, int* ready);
void stream_draw(C3D_RenderTarget* target, const float eye[3],
                 float yaw_deg, float pitch_deg);
/* Split form of stream_draw().  stream_prepare() does the camera matrices,
 * the occlusion pre-pass and the per-mesh cull/sort without touching the GPU,
 * so it can run before C3D_FrameBegin; stream_submit() issues the draw calls
 * and must run inside the frame.  stream_draw() is both, in order. */
void stream_prepare(const float eye[3], float yaw_deg, float pitch_deg);
void stream_submit(const float eye[3], float yaw_deg, float pitch_deg);

#ifdef __cplusplus
}
#endif

#endif
