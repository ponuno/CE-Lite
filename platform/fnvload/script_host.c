/* The command table declared in script_host.h, and a case-insensitive lookup. */
#include <ctype.h>
#include <string.h>

#include "script_host.h"

#define SCRIPT_CMD_DEF(id, name, mn, mx) { name, mn, mx },
const ScriptCommandDef SCRIPT_COMMANDS[SCRIPT_CMD_COUNT] = {
    SCRIPT_COMMAND_TABLE(SCRIPT_CMD_DEF)
};
#undef SCRIPT_CMD_DEF

uint32_t script_command_hash(void)
{
    uint32_t h = 2166136261u;
    for (int i = 0; i < SCRIPT_CMD_COUNT; ++i)
    {
        const char* p = SCRIPT_COMMANDS[i].name;
        while (*p)
        {
            h ^= (uint32_t)tolower((unsigned char)*p++);
            h *= 16777619u;
        }
        h ^= SCRIPT_COMMANDS[i].min_args;
        h *= 16777619u;
        h ^= SCRIPT_COMMANDS[i].max_args;
        h *= 16777619u;
    }
    return h;
}

uint32_t script_command_count(void)
{
    return (uint32_t)SCRIPT_CMD_COUNT;
}

static bool name_equal(const char* a, const char* b)
{
    if (!a || !b) return false;
    while (*a && *b)
    {
        if (tolower((unsigned char)*a) != tolower((unsigned char)*b))
            return false;
        ++a;
        ++b;
    }
    return *a == '\0' && *b == '\0';
}

ScriptCommandId script_command_lookup(const char* name)
{
    if (!name) return SCRIPT_CMD_COUNT;
    for (int i = 0; i < SCRIPT_CMD_COUNT; ++i)
    {
        if (name_equal(name, SCRIPT_COMMANDS[i].name))
            return (ScriptCommandId)i;
    }
    return SCRIPT_CMD_COUNT;
}
