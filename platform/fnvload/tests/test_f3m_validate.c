/* Host tests for the F3M header/slice validation (HF-1). */
#include <stdio.h>
#include <string.h>

#include "../f3m_validate.h"

static int checks;
static int failed;

static void check(int cond, const char* what)
{
    ++checks;
    if (!cond)
    {
        ++failed;
        printf("FAIL %s\n", what);
    }
}

int main(void)
{
    check(f3m_validate_mesh(24, 1000, 3000) == F3M_VALID_OK,
          "normal mesh accepted");
    check(f3m_validate_mesh(24, 0, 3000) == F3M_VALID_EMPTY,
          "zero vertices rejected");
    check(f3m_validate_mesh(24, 1000, 0) == F3M_VALID_EMPTY,
          "zero indices rejected");
    check(f3m_validate_mesh(24, 65535, 3000) == F3M_VALID_OK,
          "65535 vertices is the u16 limit and accepted");
    check(f3m_validate_mesh(24, 65536, 3000) == F3M_VALID_VERTEX_LIMIT,
          "65536 vertices rejected");
    check(f3m_validate_mesh(24, 1000, F3M_VALID_MAX_INDICES + 1) ==
          F3M_VALID_INDEX_LIMIT, "giant index count rejected");
    check(f3m_validate_mesh(0, 10, 30) == F3M_VALID_SIZE_OVERFLOW,
          "zero stride rejected");

    check(f3m_validate_path(12) == F3M_VALID_OK, "short path accepted");
    check(f3m_validate_path(0) == F3M_VALID_EMPTY, "empty path rejected");
    check(f3m_validate_path(F3M_VALID_MAX_PATH + 1) == F3M_VALID_PATH_LIMIT,
          "overlong path rejected");

    /* The caps above already keep the mesh products below 32 bits.  Verify
     * the overflow helper itself with values that overflow the host's
     * size_t, so the guard is not silently dead on a 64-bit test host. */
    size_t out = 123;
    check(f3m_mul_overflow((size_t)-1 / 2 + 1, 2, &out),
          "size_t overflow detected");
    check(!f3m_mul_overflow(2048u, 24u, &out) && out == 2048u * 24u,
          "in-range multiplication");

    check(f3m_validate_slice(4096, 4096, 0) == F3M_VALID_OK,
          "payload exactly fits");
    check(f3m_validate_slice(4095, 4096, 0) == F3M_VALID_SLICE_SHORT,
          "payload one byte too large rejected");
    check(f3m_validate_slice(4096, 4096, 2) == F3M_VALID_SLICE_SHORT,
          "index bytes past the slice rejected");

    check(strcmp(f3m_valid_reason(F3M_VALID_SLICE_SHORT), "slice_short") == 0,
          "reason string");

    printf("test_f3m_validate: %d checks, %d failed\n", checks, failed);
    return failed ? 1 : 0;
}
