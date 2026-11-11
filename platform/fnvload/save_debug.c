/* Save-layer diagnostics. */

#include <stdarg.h>
#include <stdio.h>

#include "save_debug.h"

static SaveLogFn s_log;
static bool s_verbose;

void save_debug_set_log(SaveLogFn fn)
{
    s_log = fn;
}

void save_debug_set_verbose(bool verbose)
{
    s_verbose = verbose;
}

bool save_debug_verbose(void)
{
    return s_verbose;
}

void save_debug_log(const char* fmt, ...)
{
    char line[192];
    va_list ap;
    if (!s_log || !fmt)
        return;
    va_start(ap, fmt);
    vsnprintf(line, sizeof line, fmt, ap);
    va_end(ap);
    s_log(line);
}

static const char* section_name(u32 type)
{
    switch (type)
    {
    case SAVE_SECTION_PLAYER: return "PLAYER";
    case SAVE_SECTION_INVENTORY: return "INVENTORY";
    case SAVE_SECTION_QUEST: return "QUEST";
    case SAVE_SECTION_WORLD: return "WORLD";
    case SAVE_SECTION_DYNAMIC_OBJECTS: return "DYNAMIC_OBJECTS";
    case SAVE_SECTION_TIME: return "TIME";
    case SAVE_SECTION_METADATA: return "METADATA";
    default: return "UNKNOWN";
    }
}

void save_debug_log_section(int slot, const char* direction, u32 type,
                            u32 version, u32 size, SaveResult result)
{
    save_debug_log("slot %d %s %s v%u size %u: %s", slot,
                   direction ? direction : "?", section_name(type),
                   (unsigned)version, (unsigned)size,
                   save_result_name(result));
}
