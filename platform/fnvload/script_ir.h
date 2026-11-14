/* Versioned IR for Fallout: New Vegas scripts, and the values it runs on.
 *
 * The converter (tools/gameref/pack.py) compiles the game's own script source
 * into this instruction set; the runtime executes it.  The instructions are
 * deliberately flat: a small stack machine with jumps, because that is the
 * cheapest thing to validate, log and budget on a 3DS.  Nothing here knows what
 * a quest or an actor is - see script_host.h for the command table and
 * gameplay.h for the state those commands read and write.
 *
 * Encoding: little-endian, no alignment, no padding.  Every instruction is one
 * u8 opcode followed by a fixed operand list (see the comments).  Strings and
 * forms are indices/IDs resolved by the converter, never pointers, so a core
 * dump or a trace can be compared against the converter's report.
 *
 * Compatibility: the pack header carries IR_VERSION.  The reader refuses a
 * different version instead of guessing; a newer pack must be converted again.
 */
#ifndef FNVLOAD_SCRIPT_IR_H
#define FNVLOAD_SCRIPT_IR_H

#include <stdbool.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

#define SCRIPT_IR_VERSION 1u

/* Value types.  FNV scripts are dynamically typed; keeping the tag explicit
 * makes the integer/float conversion rules visible in one place instead of
 * implicit in every command. */
typedef enum ScriptValueType
{
    SCRIPT_VAL_NONE = 0,
    SCRIPT_VAL_INT = 1,
    SCRIPT_VAL_FLOAT = 2,
    SCRIPT_VAL_FORM = 3,
    SCRIPT_VAL_STRING = 4
} ScriptValueType;

typedef struct ScriptValue
{
    uint8_t type;
    union
    {
        int32_t i;
        float f;
        uint32_t form;
        uint32_t string;   /* index into the pack's string table */
    } u;
} ScriptValue;

static inline ScriptValue script_value_int(int32_t v)
{
    ScriptValue s;
    s.type = SCRIPT_VAL_INT;
    s.u.i = v;
    return s;
}

static inline ScriptValue script_value_float(float v)
{
    ScriptValue s;
    s.type = SCRIPT_VAL_FLOAT;
    s.u.f = v;
    return s;
}

static inline ScriptValue script_value_form(uint32_t v)
{
    ScriptValue s;
    s.type = SCRIPT_VAL_FORM;
    s.u.form = v;
    return s;
}

static inline ScriptValue script_value_none(void)
{
    ScriptValue s;
    s.type = SCRIPT_VAL_NONE;
    s.u.i = 0;
    return s;
}

/* Instruction opcodes.  Operands follow the opcode in the order listed. */
typedef enum ScriptOpcode
{
    SCRIPT_OP_HALT = 0,         /* end of unit */
    SCRIPT_OP_PUSH_INT = 1,     /* i32 */
    SCRIPT_OP_PUSH_FLOAT = 2,   /* f32 */
    SCRIPT_OP_PUSH_STRING = 3,  /* u32 string index */
    SCRIPT_OP_PUSH_FORM = 4,    /* u32 form id */
    SCRIPT_OP_PUSH_SELF = 5,    /* the unit's owning form (quest/ref) */
    SCRIPT_OP_LOAD = 6,         /* u16 variable index (local table) */
    SCRIPT_OP_LOAD_MEMBER = 7,  /* u32 form id, u16 variable index */
    SCRIPT_OP_CALL = 8,         /* u16 command id, u8 argc, u8 flags */
    SCRIPT_OP_BINARY = 9,       /* u8 operator */
    SCRIPT_OP_UNARY = 10,       /* u8 operator */
    SCRIPT_OP_STORE = 11,       /* u16 variable index */
    SCRIPT_OP_STORE_MEMBER = 12,/* u32 form id, u16 variable index */
    SCRIPT_OP_POP = 13,
    SCRIPT_OP_JUMP_IF_ZERO = 14,/* i32 absolute byte offset */
    SCRIPT_OP_JUMP = 15,        /* i32 absolute byte offset */
    SCRIPT_OP_RETURN = 16,      /* u8 has_value */
    SCRIPT_OP_COUNT
} ScriptOpcode;

/* CALL flags. */
#define SCRIPT_CALL_HAS_RECV 0x01u

/* Binary/unary operators, matching the source symbols. */
typedef enum ScriptOperator
{
    SCRIPT_BINOP_ADD = 0,
    SCRIPT_BINOP_SUB = 1,
    SCRIPT_BINOP_MUL = 2,
    SCRIPT_BINOP_DIV = 3,
    SCRIPT_BINOP_MOD = 4,
    SCRIPT_BINOP_EQ = 5,
    SCRIPT_BINOP_NE = 6,
    SCRIPT_BINOP_GT = 7,
    SCRIPT_BINOP_GE = 8,
    SCRIPT_BINOP_LT = 9,
    SCRIPT_BINOP_LE = 10,
    SCRIPT_BINOP_AND = 11,
    SCRIPT_BINOP_OR = 12,
    SCRIPT_BINOP_NEG = 13,
    SCRIPT_BINOP_COUNT
} ScriptOperator;

/* Runtime budgets.  A script that runs past these is stopped with a structured
 * error and the rest of the frame continues; the plan's rule is that an
 * insane script must not hang the game. */
#define SCRIPT_VM_MAX_STEPS 4096
#define SCRIPT_VM_MAX_STACK 64
#define SCRIPT_VM_MAX_DEPTH 8

#ifdef __cplusplus
}
#endif

#endif
