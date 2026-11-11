/* ITEMS modal: category filtering, selection, equip/use, drop and favorite.
 * The screen talks to the provider vtable in pipboy_inventory.h. */
#ifndef PIPBOY_ITEMS_H
#define PIPBOY_ITEMS_H

#include "pipboy_types.h"
#include "pipboy.h"
#include "pipboy_input.h"

#ifdef __cplusplus
extern "C" {
#endif

void pipboy_items_reset(void);
void pipboy_items_refresh(void);
void pipboy_items_update(const PipBoyInput* in);
void pipboy_items_draw(void);

#ifdef __cplusplus
}
#endif

#endif
