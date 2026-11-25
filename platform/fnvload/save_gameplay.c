/* GAMEPLAY section framing; see save_gameplay.h. */

#include <string.h>

#include "save_gameplay.h"

SaveResult save_gameplay_write(SaveWriter* w, const u8* payload, u32 size)
{
    if (!w)
        return SAVE_INTERNAL_ERROR;
    if (size > SAVE_MAX_GAMEPLAY || (size > 0 && !payload))
        return SAVE_BAD_SECTION;
    if (!save_writer_section_begin(w, SAVE_SECTION_GAMEPLAY,
                                   SAVE_GAMEPLAY_VERSION))
        return w->error;
    if (size > 0)
        save_writer_bytes(w, payload, size);
    if (!save_writer_section_end(w))
        return w->error;
    return SAVE_OK;
}

SaveResult save_gameplay_read(SaveReader* r, u32 section_version, u32 size,
                              u8* out, u32 capacity, u32* out_size)
{
    if (!r || !out_size)
        return SAVE_INTERNAL_ERROR;
    *out_size = 0;
    if (section_version != SAVE_GAMEPLAY_VERSION)
        return SAVE_BAD_VERSION;
    if (size > SAVE_MAX_GAMEPLAY || size > capacity)
        return SAVE_BAD_SECTION;
    if (size > 0 && !out)
        return SAVE_INTERNAL_ERROR;
    if (size > 0 && !save_reader_bytes(r, out, size))
        return r->error != SAVE_OK ? r->error : SAVE_BAD_SECTION;
    if (!save_reader_exhausted(r))
        return r->error != SAVE_OK ? r->error : SAVE_BAD_SECTION;
    *out_size = size;
    return SAVE_OK;
}
