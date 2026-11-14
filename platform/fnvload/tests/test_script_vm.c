/* Host tests for the script IR executor.  No game files, no pack. */
#include <math.h>
#include <stdio.h>
#include <string.h>

#include "../script_vm.h"

static int g_failures;
static int g_checks;

#define CHECK(cond)                                                            \
    do {                                                                       \
        ++g_checks;                                                            \
        if (!(cond)) {                                                         \
            ++g_failures;                                                      \
            printf("%s:%d: CHECK failed: %s\n", __FILE__, __LINE__, #cond);    \
        }                                                                      \
    } while (0)

typedef struct Builder
{
    uint8_t code[512];
    uint32_t len;
} Builder;

static void b_u8(Builder* b, uint8_t v) { b->code[b->len++] = v; }
static void b_u16(Builder* b, uint16_t v)
{
    b_u8(b, (uint8_t)(v & 0xFF));
    b_u8(b, (uint8_t)(v >> 8));
}
static void b_u32(Builder* b, uint32_t v)
{
    b_u16(b, (uint16_t)(v & 0xFFFF));
    b_u16(b, (uint16_t)(v >> 16));
}
static void b_i32(Builder* b, int32_t v) { b_u32(b, (uint32_t)v); }
static void b_f32(Builder* b, float f)
{
    uint32_t bits;
    memcpy(&bits, &f, sizeof(bits));
    b_u32(b, bits);
}
static void b_op(Builder* b, uint8_t op) { b_u8(b, op); }
static void b_push_int(Builder* b, int32_t v)
{
    b_op(b, SCRIPT_OP_PUSH_INT);
    b_i32(b, v);
}
static void b_push_float(Builder* b, float f)
{
    b_op(b, SCRIPT_OP_PUSH_FLOAT);
    b_f32(b, f);
}
static void b_bin(Builder* b, uint8_t op)
{
    b_op(b, SCRIPT_OP_BINARY);
    b_u8(b, op);
}

typedef struct TestHost
{
    int calls;
    uint16_t last_command;
    uint32_t last_recv;
    uint8_t last_argc;
    int32_t last_arg;
    int fail_command;
    int32_t member_value;
    uint16_t stored_index;
    ScriptValue stored_value;
    int store_calls;
    int diag_calls;
} TestHost;

static bool host_command(void* user, uint16_t command, uint32_t recv,
                         const ScriptValue* args, uint8_t argc,
                         ScriptValue* result)
{
    TestHost* h = (TestHost*)user;
    h->calls++;
    h->last_command = command;
    h->last_recv = recv;
    h->last_argc = argc;
    h->last_arg = argc ? args[0].u.i : 0;
    if (h->fail_command && command == h->last_command) return false;
    *result = script_value_int(42);
    return true;
}

static bool host_load_member(void* user, uint32_t form, uint16_t var,
                             ScriptValue* out)
{
    TestHost* h = (TestHost*)user;
    (void)form;
    (void)var;
    *out = script_value_int(h->member_value);
    return true;
}

static bool host_store_member(void* user, uint32_t form, uint16_t var,
                              ScriptValue value)
{
    TestHost* h = (TestHost*)user;
    (void)form;
    h->stored_index = var;
    h->stored_value = value;
    h->store_calls++;
    return true;
}

static void host_diag(void* user, const char* message)
{
    TestHost* h = (TestHost*)user;
    (void)message;
    h->diag_calls++;
}

static ScriptVmHost make_host(TestHost* h)
{
    ScriptVmHost host;
    host.user = h;
    host.command = host_command;
    host.load_member = host_load_member;
    host.store_member = host_store_member;
    host.diag = host_diag;
    return host;
}

static ScriptRunStatus run(Builder* b, TestHost* h, ScriptValue* locals,
                           int local_count, ScriptValue* result)
{
    ScriptVmHost host = make_host(h);
    ScriptVm vm;
    script_vm_init(&vm, &host, 0x777, 0);
    return script_vm_run(&vm, b->code, b->len, locals, local_count, result);
}

static void test_integer_arithmetic(void)
{
    Builder b = { 0 };
    b_push_int(&b, 2);
    b_push_int(&b, 3);
    b_bin(&b, SCRIPT_BINOP_ADD);
    b_op(&b, SCRIPT_OP_RETURN);
    b_u8(&b, 1);
    TestHost h = { 0 };
    ScriptValue result;
    CHECK(run(&b, &h, NULL, 0, &result) == SCRIPT_RUN_RETURNED);
    CHECK(result.type == SCRIPT_VAL_INT);
    CHECK(result.u.i == 5);
}

static void test_integer_division_truncates(void)
{
    Builder b = { 0 };
    b_push_int(&b, 7);
    b_push_int(&b, 2);
    b_bin(&b, SCRIPT_BINOP_DIV);
    b_op(&b, SCRIPT_OP_HALT);
    TestHost h = { 0 };
    ScriptValue result;
    CHECK(run(&b, &h, NULL, 0, &result) == SCRIPT_RUN_OK);
    CHECK(result.type == SCRIPT_VAL_NONE);
}

static void test_float_promotion(void)
{
    Builder b = { 0 };
    b_push_int(&b, 1);
    b_push_float(&b, 1.5f);
    b_bin(&b, SCRIPT_BINOP_ADD);
    b_op(&b, SCRIPT_OP_RETURN);
    b_u8(&b, 1);
    TestHost h = { 0 };
    ScriptValue result;
    CHECK(run(&b, &h, NULL, 0, &result) == SCRIPT_RUN_RETURNED);
    CHECK(result.type == SCRIPT_VAL_FLOAT);
    CHECK(fabsf(result.u.f - 2.5f) < 1e-6f);
}

static void test_division_by_zero_is_an_error(void)
{
    Builder b = { 0 };
    b_push_int(&b, 1);
    b_push_int(&b, 0);
    b_bin(&b, SCRIPT_BINOP_DIV);
    b_op(&b, SCRIPT_OP_HALT);
    TestHost h = { 0 };
    ScriptValue result;
    CHECK(run(&b, &h, NULL, 0, &result) == SCRIPT_RUN_ERROR);
    CHECK(h.diag_calls == 1);
}

static void test_locals(void)
{
    Builder b = { 0 };
    b_push_int(&b, 7);
    b_op(&b, SCRIPT_OP_STORE);
    b_u16(&b, 1);
    b_op(&b, SCRIPT_OP_LOAD);
    b_u16(&b, 1);
    b_op(&b, SCRIPT_OP_RETURN);
    b_u8(&b, 1);
    ScriptValue locals[4] = { script_value_int(0), script_value_int(0),
                              script_value_int(0), script_value_int(0) };
    TestHost h = { 0 };
    ScriptValue result;
    CHECK(run(&b, &h, locals, 4, &result) == SCRIPT_RUN_RETURNED);
    CHECK(result.u.i == 7);
    CHECK(locals[1].u.i == 7);
}

static void test_local_out_of_range(void)
{
    Builder b = { 0 };
    b_op(&b, SCRIPT_OP_LOAD);
    b_u16(&b, 9);
    b_op(&b, SCRIPT_OP_HALT);
    ScriptValue locals[1];
    TestHost h = { 0 };
    ScriptValue result;
    CHECK(run(&b, &h, locals, 1, &result) == SCRIPT_RUN_ERROR);
}

static void test_jump_over_statement(void)
{
    Builder b = { 0 };
    b_push_int(&b, 0);          /* cond */
    b_op(&b, SCRIPT_OP_JUMP_IF_ZERO);
    uint32_t patch = b.len;
    b_i32(&b, 0);
    b_push_int(&b, 1);          /* skipped */
    b_op(&b, SCRIPT_OP_POP);
    int32_t target = (int32_t)b.len;
    b_push_int(&b, 9);
    b_op(&b, SCRIPT_OP_RETURN);
    b_u8(&b, 1);
    memcpy(&b.code[patch], &target, sizeof(target));
    TestHost h = { 0 };
    ScriptValue result;
    CHECK(run(&b, &h, NULL, 0, &result) == SCRIPT_RUN_RETURNED);
    CHECK(result.u.i == 9);
}

static void test_command_call(void)
{
    Builder b = { 0 };
    b_push_int(&b, 10);
    b_push_int(&b, 20);
    b_op(&b, SCRIPT_OP_CALL);
    b_u16(&b, 3);
    b_u8(&b, 2);
    b_u8(&b, 0);
    b_op(&b, SCRIPT_OP_HALT);
    TestHost h = { 0 };
    ScriptValue result;
    CHECK(run(&b, &h, NULL, 0, &result) == SCRIPT_RUN_OK);
    CHECK(h.calls == 1);
    CHECK(h.last_command == 3);
    CHECK(h.last_argc == 2);
    CHECK(h.last_arg == 10);
    CHECK(h.last_recv == 0x777);
}

static void test_command_receiver(void)
{
    Builder b = { 0 };
    b_op(&b, SCRIPT_OP_PUSH_FORM);
    b_u32(&b, 0x1234);
    b_push_int(&b, 5);
    b_op(&b, SCRIPT_OP_CALL);
    b_u16(&b, 1);
    b_u8(&b, 1);
    b_u8(&b, SCRIPT_CALL_HAS_RECV);
    b_op(&b, SCRIPT_OP_HALT);
    TestHost h = { 0 };
    ScriptValue result;
    CHECK(run(&b, &h, NULL, 0, &result) == SCRIPT_RUN_OK);
    CHECK(h.last_recv == 0x1234);
    CHECK(h.last_argc == 1);
    CHECK(h.last_arg == 5);
}

static void test_unsupported_command_stops(void)
{
    Builder b = { 0 };
    b_op(&b, SCRIPT_OP_CALL);
    b_u16(&b, 0);
    b_u8(&b, 0);
    b_u8(&b, 0);
    b_op(&b, SCRIPT_OP_HALT);
    TestHost h = { 0 };
    h.fail_command = 1;
    h.last_command = 0;
    ScriptValue result;
    CHECK(run(&b, &h, NULL, 0, &result) == SCRIPT_RUN_UNSUPPORTED);
    CHECK(result.type == SCRIPT_VAL_NONE);
}

static void test_member_load_and_store(void)
{
    Builder b = { 0 };
    b_op(&b, SCRIPT_OP_LOAD_MEMBER);
    b_u32(&b, 0x1000);
    b_u16(&b, 2);
    b_op(&b, SCRIPT_OP_STORE_MEMBER);
    b_u32(&b, 0x1000);
    b_u16(&b, 3);
    b_op(&b, SCRIPT_OP_HALT);
    TestHost h = { 0 };
    h.member_value = 77;
    ScriptValue result;
    CHECK(run(&b, &h, NULL, 0, &result) == SCRIPT_RUN_OK);
    CHECK(h.store_calls == 1);
    CHECK(h.stored_index == 3);
    CHECK(h.stored_value.u.i == 77);
}

static void test_unbounded_loop_hits_budget(void)
{
    Builder b = { 0 };
    b_op(&b, SCRIPT_OP_JUMP);
    b_i32(&b, 0);
    TestHost h = { 0 };
    ScriptValue result;
    CHECK(run(&b, &h, NULL, 0, &result) == SCRIPT_RUN_BUDGET);
}

static void test_truncated_code_is_an_error(void)
{
    Builder b = { 0 };
    b_op(&b, SCRIPT_OP_PUSH_INT);
    b_u8(&b, 1);
    TestHost h = { 0 };
    ScriptValue result;
    CHECK(run(&b, &h, NULL, 0, &result) == SCRIPT_RUN_ERROR);
}

static void test_stack_underflow(void)
{
    Builder b = { 0 };
    b_bin(&b, SCRIPT_BINOP_ADD);
    b_op(&b, SCRIPT_OP_HALT);
    TestHost h = { 0 };
    ScriptValue result;
    CHECK(run(&b, &h, NULL, 0, &result) == SCRIPT_RUN_ERROR);
}

static void test_comparisons(void)
{
    struct { uint8_t op; int32_t a; int32_t b; int32_t expected; } cases[] = {
        { SCRIPT_BINOP_EQ, 2, 2, 1 },
        { SCRIPT_BINOP_NE, 2, 2, 0 },
        { SCRIPT_BINOP_GT, 3, 2, 1 },
        { SCRIPT_BINOP_GE, 2, 2, 1 },
        { SCRIPT_BINOP_LT, 2, 3, 1 },
        { SCRIPT_BINOP_LE, 3, 2, 0 },
        { SCRIPT_BINOP_AND, 1, 0, 0 },
        { SCRIPT_BINOP_OR, 0, 2, 1 },
    };
    for (unsigned i = 0; i < sizeof(cases) / sizeof(cases[0]); ++i)
    {
        Builder b = { 0 };
        b_push_int(&b, cases[i].a);
        b_push_int(&b, cases[i].b);
        b_bin(&b, cases[i].op);
        b_op(&b, SCRIPT_OP_RETURN);
        b_u8(&b, 1);
        TestHost h = { 0 };
        ScriptValue result;
        CHECK(run(&b, &h, NULL, 0, &result) == SCRIPT_RUN_RETURNED);
        CHECK(result.u.i == cases[i].expected);
    }
}

int main(void)
{
    test_integer_arithmetic();
    test_integer_division_truncates();
    test_float_promotion();
    test_division_by_zero_is_an_error();
    test_locals();
    test_local_out_of_range();
    test_jump_over_statement();
    test_command_call();
    test_command_receiver();
    test_unsupported_command_stops();
    test_member_load_and_store();
    test_unbounded_loop_hits_budget();
    test_truncated_code_is_an_error();
    test_stack_underflow();
    test_comparisons();
    printf("%d checks, %d failures\n", g_checks, g_failures);
    return g_failures ? 1 : 0;
}
