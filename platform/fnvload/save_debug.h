/* Diagnostics for the save layer.
 *
 * The runtime installs a callback backed by plat_log(); host tests leave it
 * unset and stay silent.  Verbose mode may include the full path, but the
 * default log only names the slot, so portable reports do not leak private
 * user paths. */
#ifndef FNVLOAD_SAVE_DEBUG_H
#define FNVLOAD_SAVE_DEBUG_H

#include "save_format.h"

#ifdef __cplusplus
extern "C" {
#endif

typedef void (*SaveLogFn)(const char* line);

void save_debug_set_log(SaveLogFn fn);
void save_debug_set_verbose(bool verbose);
bool save_debug_verbose(void);
void save_debug_log(const char* fmt, ...)
    __attribute__((format(printf, 1, 2)));

/* One-line section summary, used by both save and load. */
void save_debug_log_section(int slot, const char* direction, u32 type,
                            u32 version, u32 size, SaveResult result);

#ifdef __cplusplus
}
#endif

#endif
