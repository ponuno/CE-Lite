#ifndef FNVLOAD_PROP_RENDER_H
#define FNVLOAD_PROP_RENDER_H

#include <stdbool.h>

#include "physics.h"

#ifdef __cplusplus
extern "C" {
#endif

/* Visible instances for dynamic props.
 *
 * The converter writes one ``props/<base_form_id>.f3m`` per movable base
 * object, with vertices in body-local space.  This module keeps a small cache
 * of those assets and draws one instance per used PhysicsBody at the body
 * transform.  It never simulates anything: the PhysicsWorld remains the only
 * owner of position/rotation.
 */

void prop_render_init(const char* asset_root);
void prop_render_shutdown(void);

/* Load the assets the current body set needs.  Must run before
 * C3D_FrameBegin: loading a texture inside the frame would upload into VRAM
 * the GPU is already reading. */
void prop_render_prepare(PhysicsWorld* world);

/* Draw every body that has a loaded asset.  Call after the world pass and
 * after f3m_camera_begin().  ``max_dist`` is a cheap distance cull. */
void prop_render_draw(PhysicsWorld* world, const float eye[3], float max_dist);

/* Diagnostics: how many assets are resident / failed, and how many instances
 * the last draw submitted. */
int prop_render_asset_count(void);
int prop_render_failed_count(void);
int prop_render_drawn_count(void);

#ifdef __cplusplus
}
#endif

#endif
