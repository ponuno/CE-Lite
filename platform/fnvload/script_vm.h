/* Executing the converted script IR.  Platform-neutral; no game knowledge. */
#ifndef FNVLOAD_SCRIPT_VM_H
#define FNVLOAD_SCRIPT_VM_H

#include <stdbool.h>
#include <stdint.h>

#include "script_ir.h"

#ifdef __cplusplus
extern "C" {
#endif

#define SCRIPT_VM_LOCALS_MAX 64

typedef enum ScriptRunStatus
{
    SCRIPT_RUN_OK = 0,       /* HALT reached */
    SCRIPT_RUN_RETURNED,     /* explicit `return` */
    SCRIPT_RUN_BUDGET,       /* step limit hit; script did not finish */
    SCRIPT_RUN_ERROR,        /* malformed code, stack under/overflow, divide by 0 */
    SCRIPT_RUN_UNSUPPORTED   /* host refused a command or an unresolved value */
} ScriptRunStatus;

typedef struct ScriptVmHost
{
    void* user;

    /* Runs one command.  `recv` is the calling reference or 0 for "self".
     * Returns false when the command is not available in this build; the VM
     * then stops with SCRIPT_RUN_UNSUPPORTED instead of inventing a result. */
    bool (*command)(void* user, uint16_t command, uint32_t recv,
                    const ScriptValue* args, uint8_t argc,
                    ScriptValue* result);

    /* Quest/script variables that live outside the unit (`Quest.var`). */
    bool (*load_member)(void* user, uint32_t form, uint16_t var,
                        ScriptValue* out);
    bool (*store_member)(void* user, uint32_t form, uint16_t var,
                         ScriptValue value);

    /* Non-fatal diagnostics: a script that stops is reported once. */
    void (*diag)(void* user, const char* message);
} ScriptVmHost;

typedef struct ScriptVm
{
    const ScriptVmHost* host;
    ScriptValue stack[SCRIPT_VM_MAX_STACK];
    int sp;
    int steps;
    uint32_t self_form;
    uint32_t calling_form;
    const char* error;
} ScriptVm;

void script_vm_init(ScriptVm* vm, const ScriptVmHost* host,
                    uint32_t self_form, uint32_t calling_form);

/* Runs `code`, whose local variables are `locals[local_count]`.
 * On success `*result` is the value left by an explicit `return`, or NONE.
 * The caller owns the local array, so a quest's variables persist between
 * fragment runs while a temporary script's do not. */
ScriptRunStatus script_vm_run(ScriptVm* vm, const uint8_t* code, uint32_t size,
                              ScriptValue* locals, int local_count,
                              ScriptValue* result);

/* Value helpers, shared with the host and the tests. */
double script_value_number(ScriptValue v);
bool script_value_truthy(ScriptValue v);

#ifdef __cplusplus
}
#endif

#endif
