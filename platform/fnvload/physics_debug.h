/* Physics counters and debug visualization.
 *
 * The draw path is a callback so this module stays platform-neutral: the
 * renderer supplies a function that draws one oriented box, and the debug
 * layer decides which bodies to show and in what colour.
 */
#ifndef FNVLOAD_PHYSICS_DEBUG_H
#define FNVLOAD_PHYSICS_DEBUG_H

#include "pipboy_types.h"
#include "physics.h"

#ifdef __cplusplus
extern "C" {
#endif

typedef void (*PhysicsDebugDrawFn)(void* user, const float centre[3],
                                   const float half[3],
                                   const float rotation[4], u32 rgba);

/* Draws every enabled body as an oriented box.  ``only_awake`` skips sleeping
 * bodies, which is what the on-device overlay wants. */
void physics_debug_draw(const PhysicsWorld* world, PhysicsDebugDrawFn fn,
                        void* user, bool only_awake);
/* One-line metrics string for the log. */
void physics_debug_format(const PhysicsMetrics* metrics, char* out, int cap);
/* Colour by state: sleeping, awake, held, broken, kinematic. */
u32 physics_debug_color(const PhysicsBody* body, const PhysicsBodyRuntime* rt);

#ifdef __cplusplus
}
#endif

#endif
