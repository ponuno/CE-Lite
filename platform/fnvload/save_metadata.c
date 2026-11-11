/* METADATA section serialization. */

#include <string.h>

#include "save_metadata.h"

#define SAVE_METADATA_SIZE \
    (4u + 4u + 4u + 4u + 7u * 4u + 4u + SAVE_LOCATION_MAX)

SaveResult save_metadata_write(SaveWriter* w, const SaveMetadata* metadata)
{
    int i;
    if (!w || !metadata)
        return SAVE_INTERNAL_ERROR;
    if (!save_writer_section_begin(w, SAVE_SECTION_METADATA,
                                   SAVE_METADATA_VERSION))
        return w->error;
    save_writer_u32(w, metadata->player_level);
    save_writer_u32(w, metadata->xp);
    save_writer_u32(w, metadata->xp_next);
    save_writer_u32(w, metadata->caps);
    for (i = 0; i < 7; ++i)
        save_writer_u32(w, metadata->special[i]);
    save_writer_u32(w, metadata->play_time_seconds);
    save_writer_string(w, metadata->location, SAVE_LOCATION_MAX);
    if (!save_writer_section_end(w))
        return w->error;
    return SAVE_OK;
}

SaveResult save_metadata_read(SaveReader* r, u32 section_version,
                              u32 section_size, SaveMetadata* out)
{
    int i;
    if (!r || !out)
        return SAVE_INTERNAL_ERROR;
    if (section_version != SAVE_METADATA_VERSION)
        return SAVE_BAD_VERSION;
    if (section_size != SAVE_METADATA_SIZE)
        return SAVE_BAD_SECTION;
    memset(out, 0, sizeof *out);
    save_reader_u32(r, &out->player_level);
    save_reader_u32(r, &out->xp);
    save_reader_u32(r, &out->xp_next);
    save_reader_u32(r, &out->caps);
    for (i = 0; i < 7; ++i)
        save_reader_u32(r, &out->special[i]);
    save_reader_u32(r, &out->play_time_seconds);
    if (!save_reader_string(r, out->location, SAVE_LOCATION_MAX,
                            SAVE_LOCATION_MAX))
        return r->error != SAVE_OK ? r->error : SAVE_BAD_SECTION;
    if (!save_reader_exhausted(r))
        return r->error != SAVE_OK ? r->error : SAVE_BAD_SECTION;
    return SAVE_OK;
}
