/* One archive for every .t3x in a world directory (see tex_pack.h).
 *
 * Measured with readtime.txt on Azahar over 179 textures: open 17.2 ms,
 * read 4.5 ms, close 14.5 ms per file.  The bytes are 12% of the cost, so
 * the pack keeps a single handle open and only seeks and reads. */

#include <3ds.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "tex_pack.h"
#include "plat.h"

#define TEX_PACK_MAGIC "TXP1"
#define TEX_PACK_MAX_ENTRIES 65536

typedef struct
{
    u32 offset;
    u32 size;
    char* path;         /* relative to the world dir, forward slashes */
} TexPackEntry;

static FILE* s_pak;
static TexPackEntry* s_entries;
static int s_count;
static char s_root[512];
static size_t s_root_len;
static bool s_tried;
static unsigned s_reads;

static void release(void)
{
    if (s_pak)
    {
        fclose(s_pak);
        s_pak = NULL;
    }
    if (s_entries)
    {
        for (int i = 0; i < s_count; ++i) free(s_entries[i].path);
        free(s_entries);
        s_entries = NULL;
    }
    s_count = 0;
}

/* Open <pak_dir>textures.pak and index it.  ``strip_prefix`` is removed from
 * the caller's full path before the lookup, so the archive can live in a
 * subdirectory of the tree its entries are relative to.  Returns false
 * without logging when the file is absent; the public wrappers report. */
static bool open_at(const char* pak_dir, const char* strip_prefix)
{
    if (!pak_dir || !strip_prefix) return false;
    snprintf(s_root, sizeof s_root, "%s", strip_prefix);
    s_root_len = strlen(s_root);

    char path[640];
    snprintf(path, sizeof path, "%stextures.pak", pak_dir);
    FILE* f = fopen(path, "rb");
    if (!f) return false;

    char magic[4];
    u32 count = 0;
    if (fread(magic, 1, 4, f) != 4 || memcmp(magic, TEX_PACK_MAGIC, 4) != 0 ||
        fread(&count, 4, 1, f) != 1 || count == 0 ||
        count > TEX_PACK_MAX_ENTRIES)
    {
        plat_log("texpack: %s is not a TXP1 index\n", path);
        fclose(f);
        return false;
    }

    TexPackEntry* entries =
        (TexPackEntry*)calloc(count, sizeof(TexPackEntry));
    if (!entries)
    {
        fclose(f);
        return false;
    }

    int loaded = 0;
    for (u32 i = 0; i < count; ++i)
    {
        u32 offset = 0, size = 0;
        u16 path_len = 0;
        if (fread(&offset, 4, 1, f) != 1 || fread(&size, 4, 1, f) != 1 ||
            fread(&path_len, 2, 1, f) != 1 || path_len == 0)
            break;
        char* rel = (char*)malloc((size_t)path_len + 1);
        if (!rel) break;
        if (fread(rel, 1, path_len, f) != path_len)
        {
            free(rel);
            break;
        }
        rel[path_len] = 0;
        entries[i].offset = offset;
        entries[i].size = size;
        entries[i].path = rel;
        ++loaded;
    }

    if (loaded != (int)count)
    {
        plat_log("texpack: %s: truncated index (%d of %u)\n", path, loaded,
                 (unsigned)count);
        for (int i = 0; i < loaded; ++i) free(entries[i].path);
        free(entries);
        fclose(f);
        return false;
    }

    s_pak = f;
    s_entries = entries;
    s_count = loaded;
    plat_log("texpack: %d textures in %s\n", s_count, path);
    return true;
}

bool tex_pack_open(const char* world_dir)
{
    if (s_tried) return s_pak != NULL;
    s_tried = true;
    if (!world_dir) return false;
    if (open_at(world_dir, world_dir)) return true;
    plat_log("texpack: no %stextures.pak; reading textures one file at a time\n",
             world_dir);
    return false;
}

bool tex_pack_open_scene(const char* asset_root)
{
    if (s_tried) return s_pak != NULL;
    s_tried = true;
    if (!asset_root) return false;
    /* The viewer root holds the scene and the textures/ tree its meshes name,
     * while the archive is built next to the world index in world/.  Prefer
     * the archive that sits beside the textures the scene actually names, so
     * a viewer tree with normal maps is not served by the world tree's
     * diffuse-only pack. */
    if (open_at(asset_root, asset_root)) return true;
    char pak[640];
    snprintf(pak, sizeof pak, "%sworld/", asset_root);
    if (open_at(pak, asset_root)) return true;
    plat_log("texpack: no textures.pak under %s; reading textures one file at a time\n",
             asset_root);
    return false;
}

void tex_pack_close(void)
{
    release();
    s_tried = false;
    s_root[0] = 0;
    s_root_len = 0;
    s_reads = 0;
}

bool tex_pack_ready(void)
{
    return s_pak != NULL;
}

int tex_pack_count(void)
{
    return s_count;
}

unsigned tex_pack_reads(void)
{
    return s_reads;
}

bool tex_pack_read(const char* full_path, void** data, size_t* size)
{
    *data = NULL;
    *size = 0;
    if (!s_pak || !full_path) return false;

    const char* rel = full_path;
    if (s_root_len && strncmp(full_path, s_root, s_root_len) == 0)
        rel = full_path + s_root_len;

    for (int i = 0; i < s_count; ++i)
    {
        const TexPackEntry* entry = &s_entries[i];
        if (strcmp(entry->path, rel) != 0) continue;
        void* buffer = malloc(entry->size ? entry->size : 1);
        if (!buffer) return false;
        if (fseek(s_pak, (long)entry->offset, SEEK_SET) != 0 ||
            fread(buffer, 1, entry->size, s_pak) != entry->size)
        {
            free(buffer);
            return false;
        }
        *data = buffer;
        *size = entry->size;
        ++s_reads;
        return true;
    }
    return false;
}
