#include "f3m_validate.h"

bool f3m_mul_overflow(size_t a, size_t b, size_t* out)
{
    if (a != 0 && b > (size_t)-1 / a) return true;
    if (out) *out = a * b;
    return false;
}

F3mValidResult f3m_validate_mesh(size_t vertex_stride, uint32_t vertex_count,
                                 uint32_t index_count)
{
    size_t vertex_bytes = 0;
    if (vertex_stride == 0) return F3M_VALID_SIZE_OVERFLOW;
    if (vertex_count == 0 || index_count == 0) return F3M_VALID_EMPTY;
    if (vertex_count > F3M_VALID_MAX_VERTICES) return F3M_VALID_VERTEX_LIMIT;
    if (index_count > F3M_VALID_MAX_INDICES) return F3M_VALID_INDEX_LIMIT;
    if (f3m_mul_overflow((size_t)vertex_count, vertex_stride, &vertex_bytes))
        return F3M_VALID_SIZE_OVERFLOW;
    if (f3m_mul_overflow((size_t)index_count, sizeof(uint16_t), NULL))
        return F3M_VALID_SIZE_OVERFLOW;
    return F3M_VALID_OK;
}

F3mValidResult f3m_validate_path(uint32_t length)
{
    if (length == 0) return F3M_VALID_EMPTY;
    if (length > F3M_VALID_MAX_PATH) return F3M_VALID_PATH_LIMIT;
    return F3M_VALID_OK;
}

F3mValidResult f3m_validate_slice(size_t remaining, size_t vertex_bytes,
                                  size_t index_bytes)
{
    if (vertex_bytes > remaining) return F3M_VALID_SLICE_SHORT;
    remaining -= vertex_bytes;
    if (index_bytes > remaining) return F3M_VALID_SLICE_SHORT;
    return F3M_VALID_OK;
}

const char* f3m_valid_reason(F3mValidResult result)
{
    switch (result)
    {
    case F3M_VALID_OK:            return "ok";
    case F3M_VALID_EMPTY:         return "empty";
    case F3M_VALID_VERTEX_LIMIT:  return "vertex_limit";
    case F3M_VALID_INDEX_LIMIT:   return "index_limit";
    case F3M_VALID_SIZE_OVERFLOW: return "size_overflow";
    case F3M_VALID_PATH_LIMIT:    return "path_limit";
    case F3M_VALID_SLICE_SHORT:   return "slice_short";
    default:                      return "unknown";
    }
}
