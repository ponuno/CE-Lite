/* Executing the converted script IR.
 *
 * Design notes that matter for correctness:
 *
 * - The stack is fixed (64 values).  A script with a deeper expression is a
 *   conversion bug, not something to allocate for at runtime; the VM stops.
 * - Every jump target is bounds-checked before use.  A truncated pack must not
 *   read outside its buffer.
 * - Integer arithmetic stays integer; any float operand promotes.  This is a
 *   hypothesis about FNV's coercion and is documented in
 *   docs/formats/G6M.md; it is tested on the values the shipped scripts use.
 * - A command that the host cannot run stops the script.  It is not turned into
 *   zero or false: the plan's rule is that an unsupported command must not
 *   silently satisfy a condition or grant a reward.
 * - The step budget is per run, not per frame.  The caller can bound a whole
 *   frame by summing steps across the scripts it dispatches.
 */
#include <math.h>
#include <string.h>

#include "script_vm.h"

static void vm_error(ScriptVm* vm, const char* message)
{
    vm->error = message;
    if (vm->host && vm->host->diag && message)
        vm->host->diag(vm->host->user, message);
}

static bool push(ScriptVm* vm, ScriptValue v)
{
    if (vm->sp >= SCRIPT_VM_MAX_STACK)
    {
        vm_error(vm, "script stack overflow");
        return false;
    }
    vm->stack[vm->sp++] = v;
    return true;
}

static bool pop(ScriptVm* vm, ScriptValue* out)
{
    if (vm->sp <= 0)
    {
        vm_error(vm, "script stack underflow");
        return false;
    }
    *out = vm->stack[--vm->sp];
    return true;
}

double script_value_number(ScriptValue v)
{
    switch (v.type)
    {
    case SCRIPT_VAL_INT: return (double)v.u.i;
    case SCRIPT_VAL_FLOAT: return (double)v.u.f;
    case SCRIPT_VAL_FORM: return (double)v.u.form;
    default: return 0.0;
    }
}

bool script_value_truthy(ScriptValue v)
{
    switch (v.type)
    {
    case SCRIPT_VAL_INT: return v.u.i != 0;
    case SCRIPT_VAL_FLOAT: return v.u.f != 0.0f;
    case SCRIPT_VAL_FORM: return v.u.form != 0;
    case SCRIPT_VAL_STRING: return v.u.string != 0xFFFFFFFFu;
    default: return false;
    }
}

static bool numeric(ScriptValue v)
{
    return v.type == SCRIPT_VAL_INT || v.type == SCRIPT_VAL_FLOAT ||
           v.type == SCRIPT_VAL_FORM;
}

static ScriptValue make_int_from_double(double d)
{
    if (d > 2147483647.0) d = 2147483647.0;
    if (d < -2147483648.0) d = -2147483648.0;
    return script_value_int((int32_t)d);
}

static bool apply_binary(ScriptVm* vm, uint8_t op, ScriptValue a, ScriptValue b,
                         ScriptValue* out)
{
    bool use_float = a.type == SCRIPT_VAL_FLOAT || b.type == SCRIPT_VAL_FLOAT;
    if (op <= SCRIPT_BINOP_MOD)
    {
        if (!numeric(a) || !numeric(b))
        {
            vm_error(vm, "arithmetic on a non-numeric value");
            return false;
        }
        if (op == SCRIPT_BINOP_MOD)
        {
            int32_t ib = b.type == SCRIPT_VAL_INT ? b.u.i : (int32_t)b.u.f;
            int32_t ia = a.type == SCRIPT_VAL_INT ? a.u.i : (int32_t)a.u.f;
            if (ib == 0)
            {
                vm_error(vm, "division by zero");
                return false;
            }
            *out = script_value_int(ia % ib);
            return true;
        }
        if (use_float)
        {
            double da = script_value_number(a);
            double db = script_value_number(b);
            double r = op == SCRIPT_BINOP_ADD ? da + db
                     : op == SCRIPT_BINOP_SUB ? da - db
                     : op == SCRIPT_BINOP_MUL ? da * db : da / db;
            *out = script_value_float((float)r);
            return true;
        }
        int32_t ia = (int32_t)script_value_number(a);
        int32_t ib = (int32_t)script_value_number(b);
        int32_t r;
        switch (op)
        {
        case SCRIPT_BINOP_ADD: r = ia + ib; break;
        case SCRIPT_BINOP_SUB: r = ia - ib; break;
        case SCRIPT_BINOP_MUL: r = ia * ib; break;
        case SCRIPT_BINOP_DIV:
            if (ib == 0)
            {
                vm_error(vm, "division by zero");
                return false;
            }
            r = ia / ib;
            break;
        default: r = 0; break;
        }
        *out = script_value_int(r);
        return true;
    }

    /* Comparisons and logical operators. */
    if (op == SCRIPT_BINOP_AND || op == SCRIPT_BINOP_OR)
    {
        bool ta = script_value_truthy(a);
        bool tb = script_value_truthy(b);
        *out = script_value_int(op == SCRIPT_BINOP_AND ? (ta && tb) : (ta || tb));
        return true;
    }
    if (!numeric(a) || !numeric(b))
    {
        /* References may be compared only for identity. */
        bool equal = a.type == b.type && a.u.form == b.u.form;
        if (op == SCRIPT_BINOP_EQ || op == SCRIPT_BINOP_NE)
        {
            *out = script_value_int(op == SCRIPT_BINOP_EQ ? equal : !equal);
            return true;
        }
        vm_error(vm, "comparison on a non-numeric value");
        return false;
    }
    double da = script_value_number(a);
    double db = script_value_number(b);
    bool r;
    switch (op)
    {
    case SCRIPT_BINOP_EQ: r = da == db; break;
    case SCRIPT_BINOP_NE: r = da != db; break;
    case SCRIPT_BINOP_GT: r = da > db; break;
    case SCRIPT_BINOP_GE: r = da >= db; break;
    case SCRIPT_BINOP_LT: r = da < db; break;
    case SCRIPT_BINOP_LE: r = da <= db; break;
    default:
        vm_error(vm, "unknown operator");
        return false;
    }
    *out = script_value_int(r ? 1 : 0);
    return true;
}

static bool read_u16(const uint8_t* code, uint32_t size, uint32_t* pc,
                     uint16_t* out)
{
    if (*pc + 2 > size) return false;
    *out = (uint16_t)(code[*pc] | (code[*pc + 1] << 8));
    *pc += 2;
    return true;
}

static bool read_u32(const uint8_t* code, uint32_t size, uint32_t* pc,
                     uint32_t* out)
{
    if (*pc + 4 > size) return false;
    *out = (uint32_t)code[*pc] | ((uint32_t)code[*pc + 1] << 8) |
           ((uint32_t)code[*pc + 2] << 16) | ((uint32_t)code[*pc + 3] << 24);
    *pc += 4;
    return true;
}

static bool read_f32(const uint8_t* code, uint32_t size, uint32_t* pc,
                     float* out)
{
    uint32_t bits;
    if (!read_u32(code, size, pc, &bits)) return false;
    memcpy(out, &bits, sizeof(float));
    return true;
}

void script_vm_init(ScriptVm* vm, const ScriptVmHost* host,
                    uint32_t self_form, uint32_t calling_form)
{
    memset(vm, 0, sizeof(*vm));
    vm->host = host;
    vm->self_form = self_form;
    vm->calling_form = calling_form;
}

ScriptRunStatus script_vm_run(ScriptVm* vm, const uint8_t* code, uint32_t size,
                              ScriptValue* locals, int local_count,
                              ScriptValue* result)
{
    uint32_t pc = 0;
    vm->sp = 0;
    vm->steps = 0;
    vm->error = NULL;
    if (result)
        *result = script_value_none();

    while (pc < size)
    {
        if (++vm->steps > SCRIPT_VM_MAX_STEPS)
        {
            vm_error(vm, "script step budget exhausted");
            return SCRIPT_RUN_BUDGET;
        }
        uint8_t op = code[pc++];
        switch (op)
        {
        case SCRIPT_OP_HALT:
            if (result)
                *result = script_value_none();
            return SCRIPT_RUN_OK;

        case SCRIPT_OP_PUSH_INT:
        {
            int32_t v;
            uint32_t bits;
            if (!read_u32(code, size, &pc, &bits))
            {
                vm_error(vm, "truncated integer operand");
                return SCRIPT_RUN_ERROR;
            }
            memcpy(&v, &bits, sizeof(v));
            if (!push(vm, script_value_int(v))) return SCRIPT_RUN_ERROR;
            break;
        }
        case SCRIPT_OP_PUSH_FLOAT:
        {
            float f;
            if (!read_f32(code, size, &pc, &f))
            {
                vm_error(vm, "truncated float operand");
                return SCRIPT_RUN_ERROR;
            }
            if (!push(vm, script_value_float(f))) return SCRIPT_RUN_ERROR;
            break;
        }
        case SCRIPT_OP_PUSH_STRING:
        {
            uint32_t s;
            if (!read_u32(code, size, &pc, &s))
            {
                vm_error(vm, "truncated string operand");
                return SCRIPT_RUN_ERROR;
            }
            ScriptValue v = script_value_none();
            v.type = SCRIPT_VAL_STRING;
            v.u.string = s;
            if (!push(vm, v)) return SCRIPT_RUN_ERROR;
            break;
        }
        case SCRIPT_OP_PUSH_FORM:
        {
            uint32_t f;
            if (!read_u32(code, size, &pc, &f))
            {
                vm_error(vm, "truncated form operand");
                return SCRIPT_RUN_ERROR;
            }
            if (!push(vm, script_value_form(f))) return SCRIPT_RUN_ERROR;
            break;
        }
        case SCRIPT_OP_PUSH_SELF:
            if (!push(vm, script_value_form(vm->self_form)))
                return SCRIPT_RUN_ERROR;
            break;
        case SCRIPT_OP_LOAD:
        {
            uint16_t var;
            if (!read_u16(code, size, &pc, &var))
            {
                vm_error(vm, "truncated variable operand");
                return SCRIPT_RUN_ERROR;
            }
            if (!locals || var >= local_count)
            {
                vm_error(vm, "local variable index out of range");
                return SCRIPT_RUN_ERROR;
            }
            if (!push(vm, locals[var])) return SCRIPT_RUN_ERROR;
            break;
        }
        case SCRIPT_OP_LOAD_MEMBER:
        {
            uint32_t form;
            uint16_t var;
            if (!read_u32(code, size, &pc, &form) ||
                !read_u16(code, size, &pc, &var))
            {
                vm_error(vm, "truncated member operand");
                return SCRIPT_RUN_ERROR;
            }
            ScriptValue v;
            if (!vm->host || !vm->host->load_member ||
                !vm->host->load_member(vm->host->user, form, var, &v))
            {
                vm_error(vm, "unknown member variable");
                return SCRIPT_RUN_UNSUPPORTED;
            }
            if (!push(vm, v)) return SCRIPT_RUN_ERROR;
            break;
        }
        case SCRIPT_OP_CALL:
        {
            uint16_t command;
            uint8_t argc, flags;
            if (!read_u16(code, size, &pc, &command) || pc + 2 > size)
            {
                vm_error(vm, "truncated call operand");
                return SCRIPT_RUN_ERROR;
            }
            argc = code[pc++];
            flags = code[pc++];
            if (argc > SCRIPT_VM_MAX_STACK || vm->sp < argc)
            {
                vm_error(vm, "call argument count out of range");
                return SCRIPT_RUN_ERROR;
            }
            ScriptValue args[SCRIPT_VM_MAX_STACK];
            uint32_t recv = vm->self_form;
            for (int i = argc - 1; i >= 0; --i)
            {
                if (!pop(vm, &args[i])) return SCRIPT_RUN_ERROR;
            }
            if (flags & SCRIPT_CALL_HAS_RECV)
            {
                ScriptValue rv;
                if (!pop(vm, &rv)) return SCRIPT_RUN_ERROR;
                if (rv.type == SCRIPT_VAL_FORM)
                    recv = rv.u.form;
                else if (rv.type == SCRIPT_VAL_INT)
                    recv = (uint32_t)rv.u.i;
                else
                {
                    vm_error(vm, "calling reference is not a form");
                    return SCRIPT_RUN_ERROR;
                }
            }
            ScriptValue call_result = script_value_none();
            if (!vm->host || !vm->host->command ||
                !vm->host->command(vm->host->user, command, recv, args, argc,
                                   &call_result))
            {
                vm_error(vm, "unsupported script command");
                return SCRIPT_RUN_UNSUPPORTED;
            }
            if (!push(vm, call_result)) return SCRIPT_RUN_ERROR;
            break;
        }
        case SCRIPT_OP_BINARY:
        {
            if (pc >= size)
            {
                vm_error(vm, "truncated operator");
                return SCRIPT_RUN_ERROR;
            }
            uint8_t oper = code[pc++];
            ScriptValue b, a, r;
            if (!pop(vm, &b) || !pop(vm, &a)) return SCRIPT_RUN_ERROR;
            if (!apply_binary(vm, oper, a, b, &r)) return SCRIPT_RUN_ERROR;
            if (!push(vm, r)) return SCRIPT_RUN_ERROR;
            break;
        }
        case SCRIPT_OP_UNARY:
        {
            if (pc >= size)
            {
                vm_error(vm, "truncated unary operator");
                return SCRIPT_RUN_ERROR;
            }
            uint8_t oper = code[pc++];
            ScriptValue a;
            if (!pop(vm, &a)) return SCRIPT_RUN_ERROR;
            if (oper == SCRIPT_BINOP_NEG && numeric(a))
            {
                ScriptValue r = a.type == SCRIPT_VAL_FLOAT
                    ? script_value_float(-a.u.f)
                    : make_int_from_double(-script_value_number(a));
                if (!push(vm, r)) return SCRIPT_RUN_ERROR;
            }
            else
            {
                vm_error(vm, "unknown unary operator");
                return SCRIPT_RUN_ERROR;
            }
            break;
        }
        case SCRIPT_OP_STORE:
        {
            uint16_t var;
            ScriptValue v;
            if (!read_u16(code, size, &pc, &var) || !pop(vm, &v))
                return SCRIPT_RUN_ERROR;
            if (!locals || var >= local_count)
            {
                vm_error(vm, "local variable index out of range");
                return SCRIPT_RUN_ERROR;
            }
            locals[var] = v;
            break;
        }
        case SCRIPT_OP_STORE_MEMBER:
        {
            uint32_t form;
            uint16_t var;
            ScriptValue v;
            if (!read_u32(code, size, &pc, &form) ||
                !read_u16(code, size, &pc, &var) || !pop(vm, &v))
                return SCRIPT_RUN_ERROR;
            if (!vm->host || !vm->host->store_member ||
                !vm->host->store_member(vm->host->user, form, var, v))
            {
                vm_error(vm, "unknown member variable");
                return SCRIPT_RUN_UNSUPPORTED;
            }
            break;
        }
        case SCRIPT_OP_POP:
        {
            ScriptValue ignored;
            if (!pop(vm, &ignored)) return SCRIPT_RUN_ERROR;
            break;
        }
        case SCRIPT_OP_JUMP:
        {
            uint32_t bits;
            int32_t target;
            if (!read_u32(code, size, &pc, &bits))
            {
                vm_error(vm, "truncated jump");
                return SCRIPT_RUN_ERROR;
            }
            memcpy(&target, &bits, sizeof(target));
            if (target < 0 || (uint32_t)target > size)
            {
                vm_error(vm, "jump outside the unit");
                return SCRIPT_RUN_ERROR;
            }
            pc = (uint32_t)target;
            break;
        }
        case SCRIPT_OP_JUMP_IF_ZERO:
        {
            uint32_t bits;
            int32_t target;
            ScriptValue cond;
            if (!read_u32(code, size, &pc, &bits) || !pop(vm, &cond))
            {
                vm_error(vm, "truncated conditional jump");
                return SCRIPT_RUN_ERROR;
            }
            memcpy(&target, &bits, sizeof(target));
            if (target < 0 || (uint32_t)target > size)
            {
                vm_error(vm, "jump outside the unit");
                return SCRIPT_RUN_ERROR;
            }
            if (!script_value_truthy(cond))
                pc = (uint32_t)target;
            break;
        }
        case SCRIPT_OP_RETURN:
        {
            uint8_t has_value;
            if (pc >= size)
            {
                vm_error(vm, "truncated return");
                return SCRIPT_RUN_ERROR;
            }
            has_value = code[pc++];
            ScriptValue v = script_value_none();
            if (has_value)
            {
                if (!pop(vm, &v)) return SCRIPT_RUN_ERROR;
            }
            if (result)
                *result = v;
            return SCRIPT_RUN_RETURNED;
        }
        default:
            vm_error(vm, "unknown opcode");
            return SCRIPT_RUN_ERROR;
        }
    }
    if (result)
        *result = script_value_none();
    return SCRIPT_RUN_OK;
}
