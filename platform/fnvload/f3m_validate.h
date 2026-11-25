/* Bounds checks for F3M mesh headers (host-testable, no libctru).
 *
 * A cell file is written by our own converter, but a truncated file, a
 * misaligned parser or a wrong slice must never be able to turn a corrupted
 * vertex/index count into an oversized read or an arithmetic wrap.  The
 * loader calls these helpers before it allocates or reads anything. */

#ifndef FNVLOAD_F3M_VALIDATE_H
#define FNVLOAD_F3M_VALIDATE_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

/* PICA200 indices are 16-bit: a mesh with more than 65535 vertices cannot be
 * addressed by its own index buffer.  1M indices is far above any authored
 * mesh but still small enough that a bogus count cannot wrap size_t. */
#define F3M_VALID_MAX_VERTICES 65535u
#define F3M_VALID_MAX_INDICES (1024u * 1024u)
/* Mesh texture/normal paths are relative paths under textures/. */
#define F3M_VALID_MAX_PATH 260u

typedef enum
{
    F3M_VALID_OK = 0,
    F3M_VALID_EMPTY,
    F3M_VALID_VERTEX_LIMIT,
    F3M_VALID_INDEX_LIMIT,
    F3M_VALID_SIZE_OVERFLOW,
    F3M_VALID_PATH_LIMIT,
    F3M_VALID_SLICE_SHORT,
} F3mValidResult;

/* Validate one mesh header.  ``vertex_stride`` is the size of the vertex the
 * file version declares.  Returns F3M_VALID_OK or the first failure. */
F3mValidResult f3m_validate_mesh(size_t vertex_stride, uint32_t vertex_count,
                                 uint32_t index_count);

/* Validate a texture/normal path length read from the file. */
F3mValidResult f3m_validate_path(uint32_t length);

/* Check that the declared payload fits in the remaining bytes of the cell
 * slice.  ``vertex_bytes``/``index_bytes`` must already be overflow-checked. */
F3mValidResult f3m_validate_slice(size_t remaining, size_t vertex_bytes,
                                  size_t index_bytes);

/* Overflow-checking multiply for the size arithmetic (32-bit size_t). */
bool f3m_mul_overflow(size_t a, size_t b, size_t* out);

/* Stable name for a diagnostic line. */
const char* f3m_valid_reason(F3mValidResult result);

#endif
