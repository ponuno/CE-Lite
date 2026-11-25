/* Short-lived visual effects: muzzle flash, tracers, blood and sparks.
 *
 * The module is a bounded particle pool with no allocation and no platform
 * dependency, so the host tests can step it and check lifetimes.  It owns no
 * GPU state: render_f3m.c draws the pool as one batched billboard pass.
 *
 * Everything is deterministic per call sequence (an LCG, not rand()), so a
 * test can reproduce a burst exactly.
 */
#ifndef FNVLOAD_EFFECTS_H
#define FNVLOAD_EFFECTS_H

#include "pipboy_types.h"

#ifdef __cplusplus
extern "C" {
#endif

#define EFFECT_MAX 96

typedef enum EffectKind
{
    EFFECT_KIND_MUZZLE = 0,
    EFFECT_KIND_TRACER,
    EFFECT_KIND_BLOOD,
    EFFECT_KIND_SPARK,
    EFFECT_KIND_COUNT
} EffectKind;

typedef struct EffectParticle
{
    float pos[3];
    float vel[3];
    float life;        /* seconds remaining */
    float max_life;
    float size;        /* world units, the billboard half-extent */
    u32 color;         /* 0xRRGGBBAA */
    u8 kind;
} EffectParticle;

void effects_init(void);
void effects_clear(void);
int effects_count(void);
const EffectParticle* effects_at(int index);

/* Muzzle flash just in front of the eye, along the shot direction. */
void effects_muzzle(const float eye[3], const float dir[3]);
/* A tracer travelling from the muzzle to the impact point. */
void effects_tracer(const float from[3], const float to[3]);
/* A blood burst at the impact point, pushed back along the shot. */
void effects_blood(const float pos[3], const float dir[3]);
/* Sparks for a hit on a solid body. */
void effects_spark(const float pos[3], const float dir[3]);

/* Advances lifetimes and positions, and retires dead particles. */
void effects_update(float dt);

#ifdef __cplusplus
}
#endif

#endif
