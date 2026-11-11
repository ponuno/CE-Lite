/* Shared platform types for the Pip-Boy lower screen.
 *
 * The UI logic modules (state, input, settings, notifications, inventory,
 * map, game state) are platform-neutral so they can be built and tested on a
 * host with -DPIPBOY_HOST.  Only the renderer and the 3DS input poller include
 * libctru directly.
 */
#ifndef PIPBOY_TYPES_H
#define PIPBOY_TYPES_H

#ifdef __3DS__
#include <3ds.h>
#else
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

typedef uint8_t u8;
typedef uint16_t u16;
typedef uint32_t u32;
typedef uint64_t u64;
typedef int8_t s8;
typedef int16_t s16;
typedef int32_t s32;
typedef int64_t s64;

/* hidKeysDown()/hidKeysHeld() values used by the default bindings.  The host
 * tests only care that the bits are distinct, so mirror libctru's layout. */
#define KEY_A      (1u << 0)
#define KEY_B      (1u << 1)
#define KEY_SELECT (1u << 2)
#define KEY_START  (1u << 3)
#define KEY_DRIGHT (1u << 4)
#define KEY_DLEFT  (1u << 5)
#define KEY_DUP    (1u << 6)
#define KEY_DDOWN  (1u << 7)
#define KEY_R      (1u << 8)
#define KEY_L      (1u << 9)
#define KEY_X      (1u << 10)
#define KEY_Y      (1u << 11)
#define KEY_ZL     (1u << 14)
#define KEY_ZR     (1u << 15)
#endif

#endif
