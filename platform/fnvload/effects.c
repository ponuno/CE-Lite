/* Short-lived visual effects.  See effects.h for the contract. */

#include <math.h>
#include <string.h>

#include "effects.h"

/* Lifetimes in seconds.  A muzzle flash is one or two frames at 60 Hz, a
 * tracer crosses its whole path in a tenth of a second, blood hangs for a
 * moment. */
#define MUZZLE_LIFE 0.05f
#define TRACER_LIFE 0.10f
#define BLOOD_LIFE 0.45f
#define SPARK_LIFE 0.25f

#define MUZZLE_SIZE 6.0f
#define TRACER_SIZE 2.5f
#define BLOOD_SIZE 3.0f
#define SPARK_SIZE 2.0f

#define BLOOD_PARTICLES 5
#define SPARK_PARTICLES 4

static EffectParticle s_particles[EFFECT_MAX];
static int s_count;
static u32 s_rng = 0x9E3779B9u;

static u32 next_random(void)
{
    s_rng = (s_rng * 1664525u) + 1013904223u;
    return s_rng;
}

/* -1..1 from the RNG. */
static float random_signed(void)
{
    return (float)(next_random() >> 8) * (2.0f / 16777216.0f) - 1.0f;
}

void effects_init(void)
{
    memset(s_particles, 0, sizeof s_particles);
    s_count = 0;
    s_rng = 0x9E3779B9u;
}

void effects_clear(void)
{
    s_count = 0;
}

int effects_count(void)
{
    return s_count;
}

const EffectParticle* effects_at(int index)
{
    if (index < 0 || index >= s_count)
        return NULL;
    return &s_particles[index];
}

/* Takes the next slot, overwriting the oldest particle when the pool is full.
 * Effects are cosmetic, so dropping the oldest is better than dropping the
 * newest: the newest is the one the player just caused. */
static EffectParticle* alloc_particle(void)
{
    EffectParticle* p;
    if (s_count < EFFECT_MAX)
    {
        p = &s_particles[s_count++];
    }
    else
    {
        int i, oldest = 0;
        float best = s_particles[0].life;
        for (i = 1; i < EFFECT_MAX; ++i)
        {
            if (s_particles[i].life < best)
            {
                best = s_particles[i].life;
                oldest = i;
            }
        }
        p = &s_particles[oldest];
    }
    memset(p, 0, sizeof *p);
    return p;
}

void effects_muzzle(const float eye[3], const float dir[3])
{
    EffectParticle* p;
    if (!eye || !dir)
        return;
    p = alloc_particle();
    p->kind = EFFECT_KIND_MUZZLE;
    /* Just in front of the eye so the flash is not clipped by the near
     * plane, and slightly below the crosshair like a held weapon. */
    p->pos[0] = eye[0] + dir[0] * 12.0f;
    p->pos[1] = eye[1] + dir[1] * 12.0f;
    p->pos[2] = eye[2] + dir[2] * 12.0f - 4.0f;
    p->life = MUZZLE_LIFE;
    p->max_life = MUZZLE_LIFE;
    p->size = MUZZLE_SIZE;
    p->color = 0xFFE08CFFu;
}

void effects_tracer(const float from[3], const float to[3])
{
    EffectParticle* p;
    float dx, dy, dz;
    if (!from || !to)
        return;
    dx = to[0] - from[0];
    dy = to[1] - from[1];
    dz = to[2] - from[2];
    if (dx * dx + dy * dy + dz * dz < 1.0f)
        return;
    p = alloc_particle();
    p->kind = EFFECT_KIND_TRACER;
    p->pos[0] = from[0];
    p->pos[1] = from[1];
    p->pos[2] = from[2];
    /* Constant velocity over the lifetime: the particle arrives at ``to``
     * exactly when it expires. */
    p->vel[0] = dx / TRACER_LIFE;
    p->vel[1] = dy / TRACER_LIFE;
    p->vel[2] = dz / TRACER_LIFE;
    p->life = TRACER_LIFE;
    p->max_life = TRACER_LIFE;
    p->size = TRACER_SIZE;
    p->color = 0xFFD27AFFu;
}

void effects_blood(const float pos[3], const float dir[3])
{
    int i;
    if (!pos)
        return;
    for (i = 0; i < BLOOD_PARTICLES; ++i)
    {
        EffectParticle* p = alloc_particle();
        p->kind = EFFECT_KIND_BLOOD;
        p->pos[0] = pos[0];
        p->pos[1] = pos[1];
        p->pos[2] = pos[2];
        /* Spray back along the shot with a little scatter. */
        p->vel[0] = (dir ? dir[0] * 40.0f : 0.0f) + random_signed() * 30.0f;
        p->vel[1] = (dir ? dir[1] * 40.0f : 0.0f) + random_signed() * 30.0f;
        p->vel[2] = (dir ? dir[2] * 40.0f : 0.0f) + random_signed() * 30.0f
                    + 20.0f;
        p->life = BLOOD_LIFE;
        p->max_life = BLOOD_LIFE;
        p->size = BLOOD_SIZE;
        p->color = 0x8B1A1AFFu;
    }
}

void effects_spark(const float pos[3], const float dir[3])
{
    int i;
    if (!pos)
        return;
    for (i = 0; i < SPARK_PARTICLES; ++i)
    {
        EffectParticle* p = alloc_particle();
        p->kind = EFFECT_KIND_SPARK;
        p->pos[0] = pos[0];
        p->pos[1] = pos[1];
        p->pos[2] = pos[2];
        p->vel[0] = (dir ? -dir[0] * 60.0f : 0.0f) + random_signed() * 50.0f;
        p->vel[1] = (dir ? -dir[1] * 60.0f : 0.0f) + random_signed() * 50.0f;
        p->vel[2] = (dir ? -dir[2] * 60.0f : 0.0f) + random_signed() * 50.0f
                    + 40.0f;
        p->life = SPARK_LIFE;
        p->max_life = SPARK_LIFE;
        p->size = SPARK_SIZE;
        p->color = 0xFFC24AFFu;
    }
}

void effects_update(float dt)
{
    int i;
    if (dt <= 0.0f)
        return;
    if (dt > 0.1f)
        dt = 0.1f;
    for (i = 0; i < s_count; )
    {
        EffectParticle* p = &s_particles[i];
        p->life -= dt;
        if (p->life <= 0.0f)
        {
            /* Swap-remove keeps the pool dense without a memmove per death. */
            s_particles[i] = s_particles[s_count - 1];
            --s_count;
            continue;
        }
        p->pos[0] += p->vel[0] * dt;
        p->pos[1] += p->vel[1] * dt;
        p->pos[2] += p->vel[2] * dt;
        /* Blood and sparks fall; a tracer and a flash do not. */
        if (p->kind == EFFECT_KIND_BLOOD || p->kind == EFFECT_KIND_SPARK)
            p->vel[2] -= 180.0f * dt;
        ++i;
    }
}
