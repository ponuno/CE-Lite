/* STAT tab: live level/health/AP/XP/radiation/condition, effects, location,
 * time and the SPECIAL category selector. */
#ifndef PIPBOY_STAT_H
#define PIPBOY_STAT_H

#include "pipboy_types.h"
#include "pipboy.h"
#include "pipboy_input.h"

#ifdef __cplusplus
extern "C" {
#endif

void pipboy_stat_reset(void);
void pipboy_stat_update(const PipBoyInput* in, const PipBoySnapshot* snap);
void pipboy_stat_draw(const PipBoySnapshot* snap);

#ifdef __cplusplus
}
#endif

#endif
