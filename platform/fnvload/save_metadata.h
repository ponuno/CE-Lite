/* METADATA section: small, stable summary used by the slot list and by the
 * Pip-Boy.  It duplicates values that also live in PLAYER/TIME on purpose: a
 * menu can render the list without parsing the whole save. */
#ifndef FNVLOAD_SAVE_METADATA_H
#define FNVLOAD_SAVE_METADATA_H

#include "save_format.h"

#ifdef __cplusplus
extern "C" {
#endif

SaveResult save_metadata_write(SaveWriter* w, const SaveMetadata* metadata);
SaveResult save_metadata_read(SaveReader* r, u32 section_version,
                              u32 section_size, SaveMetadata* out);

#ifdef __cplusplus
}
#endif

#endif
