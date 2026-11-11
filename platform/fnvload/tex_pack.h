#ifndef FNVLOAD_TEX_PACK_H
#define FNVLOAD_TEX_PACK_H

#include <stdbool.h>
#include <stddef.h>

#ifdef __cplusplus
extern "C" {
#endif

/* One archive for every .t3x in a world directory (see
 * tools/assets/pack_textures.py).
 *
 * The 3DS pays ~32 ms of fopen/fclose IPC per texture file and only ~4.5 ms
 * for the bytes, so a cell's ~22 textures cost ~800 ms of pure open/close.
 * The pack keeps one handle open for the whole session and reads each blob
 * with fseek+fread, which measured at ~5 ms.
 *
 * Everything degrades to the old per-file path when the pack is absent, so a
 * world directory without textures.pak still works. */

/* Open <world_dir>textures.pak and load its index.  Safe to call twice; a
 * missing pack is not an error, it just leaves the pack disabled. */
bool tex_pack_open(const char* world_dir);

/* Same, for a scene whose asset root is the directory its texture paths are
 * relative to.  Looks for <asset_root>textures.pak first, then
 * <asset_root>world/textures.pak, so the viewer root and the world directory
 * share one archive.  Safe to call twice. */
bool tex_pack_open_scene(const char* asset_root);
void tex_pack_close(void);
bool tex_pack_ready(void);

/* Read one texture by its full path (world_dir + "textures/...").  Returns
 * false when the pack is disabled or the path is not in it, so the caller can
 * fall back to read_file_delayed().  The caller owns *data. */
bool tex_pack_read(const char* full_path, void** data, size_t* size);

/* Diagnostics: entries in the index, and how many reads it has served. */
int tex_pack_count(void);
unsigned tex_pack_reads(void);

#ifdef __cplusplus
}
#endif

#endif
