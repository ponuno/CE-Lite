/* Host tests for the actor body cache: the CHR1 index and the C3M LRU.
 *
 * The tests write a synthetic ``characters.idx`` and a handful of synthetic
 * ``characters/<key>.c3m`` files into a temporary directory, so they need
 * neither the game data nor the converter.  Run with:
 *
 *   make -C platform/fnvload/tests run
 */

#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "character_set.h"

static int s_checks;
static int s_failures;

static void check(bool ok, const char* what)
{
    ++s_checks;
    if (!ok)
    {
        ++s_failures;
        printf("FAIL %s\n", what);
    }
}

/* ---- synthetic files ----------------------------------------------------- */

static void put_u16(u8* p, unsigned v)
{
    p[0] = (u8)(v & 0xFF);
    p[1] = (u8)((v >> 8) & 0xFF);
}

static void put_u32(u8* p, unsigned v)
{
    p[0] = (u8)(v & 0xFF);
    p[1] = (u8)((v >> 8) & 0xFF);
    p[2] = (u8)((v >> 16) & 0xFF);
    p[3] = (u8)((v >> 24) & 0xFF);
}

static void put_f32(u8* p, float v)
{
    unsigned bits;
    memcpy(&bits, &v, sizeof bits);
    put_u32(p, bits);
}

/* One bone at the origin, one triangle, one texture.  Enough for
 * character_load() to accept the file and for the cache to tell two assets
 * apart by their texture name. */
static bool write_test_c3m(const char* path, const char* texture)
{
    size_t size = 44 + 76 + 32 + 3 * 28 + 3 * 2 + 64;
    u8* data = (u8*)calloc(1, size);
    u8* p;
    FILE* f;
    int i;

    if (!data)
        return false;
    p = data;
    memcpy(p, "C3M1", 4);
    put_u16(p + 4, 1);
    put_u16(p + 6, 1);
    put_u16(p + 8, 1);
    put_u16(p + 10, 3);
    put_u32(p + 12, 3);
    put_u16(p + 16, 1);
    put_u16(p + 18, 0);
    put_f32(p + 20, -10.0f);
    put_f32(p + 24, -10.0f);
    put_f32(p + 28, 0.0f);
    put_f32(p + 32, 10.0f);
    put_f32(p + 36, 10.0f);
    put_f32(p + 40, 100.0f);
    p += 44;

    memcpy(p, "Bip01 Pelvis", 12);
    put_u16(p + 24, (unsigned)(s16)-1);
    put_u16(p + 26, 0);
    put_f32(p + 28, 1.0f);
    put_f32(p + 32, 0.0f);
    put_f32(p + 36, 0.0f);
    put_f32(p + 40, 0.0f);
    put_f32(p + 44, 0.0f);
    put_f32(p + 48, 1.0f);
    put_f32(p + 52, 0.0f);
    put_f32(p + 56, 0.0f);
    put_f32(p + 60, 0.0f);
    put_f32(p + 64, 0.0f);
    put_f32(p + 68, 1.0f);
    put_f32(p + 72, 0.0f);
    p += 76;

    put_u16(p + 0, 0);
    put_u16(p + 2, 3);
    put_u32(p + 4, 0);
    put_u32(p + 8, 3);
    put_u16(p + 12, 0);
    put_u16(p + 14, 0);
    put_f32(p + 16, 0.0f);
    put_f32(p + 20, 0.0f);
    put_f32(p + 24, 0.0f);
    put_f32(p + 28, 1.0f);
    p += 32;

    for (i = 0; i < 3; ++i)
    {
        put_u16(p + 0, (unsigned)(s16)(i * 4));
        put_u16(p + 2, 0);
        put_u16(p + 4, 0);
        put_u16(p + 6, 0);
        put_f32(p + 8, (float)i * 0.5f);
        put_f32(p + 12, 0.0f);
        p[16] = 0;
        p[17] = 0;
        p[18] = 127;
        p[19] = 0;
        p[20] = 0;
        p[21] = CHARACTER_UNUSED_BONE;
        p[22] = CHARACTER_UNUSED_BONE;
        p[23] = CHARACTER_UNUSED_BONE;
        p[24] = 255;
        p[25] = 0;
        p[26] = 0;
        p[27] = 0;
        p += 28;
    }

    put_u16(p + 0, 0);
    put_u16(p + 2, 1);
    put_u16(p + 4, 2);
    p += 6;

    {
        size_t n = strlen(texture);
        if (n > 63)
            n = 63;
        memcpy(p, texture, n);
    }

    f = fopen(path, "wb");
    if (!f)
    {
        free(data);
        return false;
    }
    if (fwrite(data, 1, size, f) != size)
    {
        fclose(f);
        free(data);
        return false;
    }
    fclose(f);
    free(data);
    return true;
}

/* ``CHR1``, version 1, then one row per link: u32 FormID + 32-byte key. */
static bool write_test_index(const char* path, const u32* ids,
                             const char* const* keys, int count)
{
    size_t size = 8 + (size_t)count * 36;
    u8* data = (u8*)calloc(1, size);
    u8* p;
    FILE* f;
    int i;

    if (!data)
        return false;
    p = data;
    memcpy(p, "CHR1", 4);
    put_u16(p + 4, 1);
    put_u16(p + 6, (unsigned)count);
    p += 8;
    for (i = 0; i < count; ++i)
    {
        size_t n = strlen(keys[i]);
        if (n > 31)
            n = 31;
        put_u32(p, ids[i]);
        memcpy(p + 4, keys[i], n);
        p += 36;
    }

    f = fopen(path, "wb");
    if (!f)
    {
        free(data);
        return false;
    }
    if (fwrite(data, 1, size, f) != size)
    {
        fclose(f);
        free(data);
        return false;
    }
    fclose(f);
    free(data);
    return true;
}

/* ---- fixture ------------------------------------------------------------- */

#define TEST_DIR "character_set_test_out"

static bool make_dir(void)
{
#ifdef _WIN32
    return system("mkdir " TEST_DIR " 2>NUL") == 0 ||
           system("if not exist " TEST_DIR " mkdir " TEST_DIR) == 0;
#else
    return system("mkdir -p " TEST_DIR) == 0;
#endif
}

static void remove_dir(void)
{
#ifdef _WIN32
    system("rmdir /s /q " TEST_DIR " 2>NUL");
#else
    system("rm -rf " TEST_DIR);
#endif
}

static bool write_asset(const char* key, const char* texture)
{
    char path[256];
    snprintf(path, sizeof path, TEST_DIR "/characters/%s.c3m", key);
    return write_test_c3m(path, texture);
}

/* ---- tests --------------------------------------------------------------- */

static void test_index(void)
{
    CharacterPool set;
    const u32 ids[] = {0x000E4A6C, 0x00104C1A, 0x00000000};
    const char* keys[] = {"republican_02", "coyote", "orphan"};
    char path[256];

    snprintf(path, sizeof path, TEST_DIR "/characters.idx");
    check(write_test_index(path, ids, keys, 3), "write index");

    character_set_init(&set);
    check(character_set_load_index(&set, path), "load index");
    /* The zero FormID row is dropped, so two links survive. */
    check(set.link_count == 2, "index drops the zero FormID row");
    check(!strcmp(character_set_key_for(&set, 0x000E4A6C), "republican_02"),
          "key_for the first actor");
    check(!strcmp(character_set_key_for(&set, 0x00104C1A), "coyote"),
          "key_for the second actor");
    check(character_set_key_for(&set, 0x00000000) == NULL,
          "key_for a zero FormID is NULL");
    check(character_set_key_for(&set, 0xDEADBEEF) == NULL,
          "key_for an unknown FormID is NULL");
    character_set_free(&set);

    /* A missing file is not an error: the actors keep their billboards. */
    character_set_init(&set);
    check(!character_set_load_index(&set, TEST_DIR "/nope.idx"),
          "missing index returns false");
    check(set.link_count == 0, "missing index leaves the table empty");
    check(character_set_key_for(&set, 0x000E4A6C) == NULL,
          "missing index maps nothing");
    character_set_free(&set);

    /* A truncated header is rejected rather than read past. */
    {
        FILE* f = fopen(TEST_DIR "/bad.idx", "wb");
        check(f != NULL, "open a truncated index");
        if (f)
        {
            fwrite("CHR", 1, 3, f);
            fclose(f);
        }
        character_set_init(&set);
        check(!character_set_load_index(&set, TEST_DIR "/bad.idx"),
              "truncated index returns false");
        character_set_free(&set);
    }
}

static void test_acquire(void)
{
    CharacterPool set;
    int slot, again;

    character_set_init(&set);
    slot = character_set_acquire(&set, TEST_DIR, "republican_02");
    check(slot >= 0, "acquire loads a present asset");
    check(set.loads == 1, "acquire counts one load");
    check(set.failures == 0, "acquire reports no failure");
    check(character_set_find(&set, "republican_02") == slot,
          "find returns the loaded slot");

    {
        const Character* character = character_set_at(&set, slot);
        check(character != NULL, "at returns the loaded character");
        if (character)
        {
            check(character->bone_count == 1, "loaded bone count");
            check(character->mesh_count == 1, "loaded mesh count");
            check(character->vertex_count == 3, "loaded vertex count");
            check(character->index_count == 3, "loaded index count");
            check(character->texture_count == 1, "loaded texture count");
            check(!strcmp(character->textures[0], "tex/republican_02.t3x"),
                  "loaded texture path");
            check(character->bones[0].parent == -1, "root bone has no parent");
            check(character->order[0] == 0, "order starts at the root");
        }
    }

    /* A second acquire of the same key is a cache hit, not a reload. */
    again = character_set_acquire(&set, TEST_DIR, "republican_02");
    check(again == slot, "acquire returns the same slot for a resident key");
    check(set.loads == 1, "a cache hit does not reload");

    /* A trailing slash on the directory must not double the separator. */
    {
        int other = character_set_acquire(&set, TEST_DIR "/", "coyote");
        check(other >= 0, "acquire accepts a trailing slash");
        check(other != slot, "a different key gets a different slot");
        check(set.loads == 2, "the second asset loads once");
    }

    /* A missing asset fails without corrupting the cache. */
    check(character_set_acquire(&set, TEST_DIR, "ghost") < 0,
          "acquire fails for a missing asset");
    check(set.failures == 1, "the failure is counted");
    check(character_set_find(&set, "ghost") < 0,
          "a failed load leaves no slot behind");
    check(character_set_find(&set, "republican_02") == slot,
          "a failed load keeps the resident assets");

    check(character_set_at(&set, -1) == NULL, "at rejects a negative slot");
    check(character_set_at(&set, CHARACTER_SET_MAX) == NULL,
          "at rejects an out-of-range slot");
    check(character_set_at_mut(&set, slot) != NULL, "at_mut returns the slot");
    check(character_set_find(&set, "") < 0, "find rejects an empty key");
    check(character_set_acquire(&set, TEST_DIR, "") < 0,
          "acquire rejects an empty key");

    character_set_free(&set);
    check(set.count == 0, "free clears the cache");
    check(character_set_find(&set, "republican_02") < 0,
          "free drops the keys");
}

static void test_eviction(void)
{
    CharacterPool set;
    char key[32];
    int i, first;

    character_set_init(&set);
    first = character_set_acquire(&set, TEST_DIR, "asset00");
    check(first == 0, "the first asset takes slot 0");

    /* Touch slot 0 so it is no longer the least recently used. */
    for (i = 1; i < CHARACTER_SET_MAX; ++i)
    {
        snprintf(key, sizeof key, "asset%02d", i);
        check(character_set_acquire(&set, TEST_DIR, key) >= 0,
              "fill the cache");
    }
    check(set.evictions == 0, "no eviction while slots are free");
    check(set.count == CHARACTER_SET_MAX, "the cache is full");
    check(character_set_acquire(&set, TEST_DIR, "asset00") == first,
          "re-acquire the first asset");
    check(set.loads == CHARACTER_SET_MAX, "re-acquiring does not reload");

    /* One more asset must evict the least recently used, which is asset01. */
    check(character_set_acquire(&set, TEST_DIR, "asset99") >= 0,
          "acquire past the cache size evicts");
    check(set.evictions == 1, "one eviction");
    check(character_set_find(&set, "asset01") < 0,
          "the least recently used asset is evicted");
    check(character_set_find(&set, "asset00") >= 0,
          "the recently used asset survives");
    check(character_set_find(&set, "asset99") >= 0,
          "the new asset is resident");

    character_set_free(&set);
}

static void test_frame_pinning(void)
{
    CharacterPool set;
    char key[32];
    int slots[CHARACTER_SET_MAX];
    int i;

    character_set_init(&set);
    character_set_begin_frame(&set);
    for (i = 0; i < CHARACTER_SET_MAX; ++i)
    {
        snprintf(key, sizeof key, "asset%02d", i);
        slots[i] = character_set_acquire(&set, TEST_DIR, key);
        check(slots[i] == i, "a pinned acquire takes a fresh slot");
    }
    check(set.evictions == 0, "no eviction while a frame is being prepared");

    /* A seventeenth distinct body cannot be loaded without reusing a slot the
     * caller is still going to draw.  Refusing is correct; evicting would make
     * the earlier actor draw the new body's meshes. */
    check(character_set_acquire(&set, TEST_DIR, "asset99") < 0,
          "acquire refuses to evict a body pinned this frame");
    check(set.evictions == 0, "the refusal does not evict");
    for (i = 0; i < CHARACTER_SET_MAX; ++i)
    {
        snprintf(key, sizeof key, "asset%02d", i);
        check(character_set_find(&set, key) == slots[i],
              "every pinned body is still resident");
    }

    /* The next prepare pass may evict bodies from the previous one. */
    character_set_begin_frame(&set);
    check(character_set_acquire(&set, TEST_DIR, "asset99") >= 0,
          "a new frame may evict a body from the previous one");
    check(set.evictions == 1, "exactly one eviction");
    check(character_set_find(&set, "asset00") < 0,
          "the least recently used body is the one evicted");

    character_set_free(&set);
}

static void test_pose(void)
{
    CharacterPool set;
    int slot;
    Character* character;
    CharacterOutVertex out[3];

    character_set_init(&set);
    slot = character_set_acquire(&set, TEST_DIR, "republican_02");
    check(slot >= 0, "acquire for the pose test");
    character = character_set_at_mut(&set, slot);
    check(character != NULL, "at_mut for the pose test");
    if (!character)
    {
        character_set_free(&set);
        return;
    }

    /* The runtime's yaw is measured from +X and the mesh faces +Y, so a yaw of
     * a quarter turn is the bind pose: skinning must not move a vertex. */
    check(character_pose(character, 1.5707963f, 0.0f, 0.0f, false, out,
                            CHARACTER_INFLUENCES) == 3,
          "pose writes every vertex");
    check(out[0].pos[0] == 0 && out[0].pos[1] == 0 && out[0].pos[2] == 0,
          "the bind pose keeps vertex 0 at the origin");
    check(out[2].pos[0] == 8, "the bind pose keeps vertex 2 at x=8");
    check(out[2].pos[1] == 0, "the bind pose keeps vertex 2 at y=0");

    /* Yaw 0 turns the body a quarter turn clockwise, so the +X vertex lands on
     * -Y.  This is the check that the yaw is folded in at the root. */
    check(character_pose(character, 0.0f, 0.0f, 0.0f, false, out,
                            CHARACTER_INFLUENCES) == 3,
          "pose writes every vertex after a yaw");
    check(out[2].pos[0] == 0, "a quarter yaw zeroes the x of the +X vertex");
    check(out[2].pos[1] == -8, "a quarter yaw moves the +X vertex onto -Y");

    /* A walk cycle must not throw the mesh out of its bounds. */
    check(character_pose(character, 1.5707963f, 1.2f, 1.0f, true, out,
                            CHARACTER_INFLUENCES) == 3,
          "pose writes every vertex while walking");
    check(abs((int)out[2].pos[2]) < 200, "the walk cycle keeps the height sane");

    character_set_free(&set);
}

static void test_adopt_and_remove(void)
{
    CharacterPool set;
    Character detail;
    char key[32];
    int slot;
    int i;

    character_set_init(&set);
    check(character_set_acquire(&set, TEST_DIR, "republican_02") >= 0,
          "adopt: fixture loads");
    memset(&detail, 0, sizeof detail);
    check(character_load(&detail,
                         TEST_DIR "/characters/republican_02.c3m"),
          "adopt: detail body loads");
    slot = character_set_adopt(&set, "hq:republican_02", "HQROOT", &detail);
    check(slot >= 0, "adopt: gets a slot");
    check(detail.vertices == NULL && detail.vertex_count == 0,
          "adopt: source is moved");
    check(set.adopts == 1, "adopt: counter");
    check(character_set_find(&set, "hq:republican_02") == slot,
          "adopt: key is addressable");
    check(strcmp(character_set_root(&set, slot), "HQROOT") == 0,
          "adopt: texture root is kept");

    /* The pinned detail body survives a full cache and an extra acquire. */
    for (i = 0; i < CHARACTER_SET_MAX + 2; ++i)
    {
        snprintf(key, sizeof key, "asset%02d", i);
        character_set_acquire(&set, TEST_DIR, key);
    }
    check(character_set_find(&set, "hq:republican_02") == slot,
          "adopt: pinned body is not evicted");

    check(character_set_remove(&set, "hq:republican_02"),
          "remove: detail body");
    check(character_set_find(&set, "hq:republican_02") < 0,
          "remove: key is gone");
    check(set.removals == 1, "remove: counter");
    check(!character_set_remove(&set, "hq:republican_02"),
          "remove: second call is a no-op");

    character_set_free(&set);
}

int main(void)
{
    remove_dir();
    if (!make_dir())
    {
        printf("FAIL cannot create " TEST_DIR "\n");
        return 1;
    }
#ifdef _WIN32
    system("mkdir " TEST_DIR "\\characters 2>NUL");
#else
    system("mkdir -p " TEST_DIR "/characters");
#endif

    check(write_asset("republican_02", "tex/republican_02.t3x"),
          "write republican_02.c3m");
    check(write_asset("coyote", "tex/coyote.t3x"), "write coyote.c3m");
    {
        char key[32];
        int i;
        for (i = 0; i < CHARACTER_SET_MAX + 1; ++i)
        {
            snprintf(key, sizeof key, "asset%02d", i);
            check(write_asset(key, "tex/asset.t3x"), "write a filler asset");
        }
        check(write_asset("asset99", "tex/asset.t3x"), "write the overflow asset");
    }

    test_index();
    test_acquire();
    test_eviction();
    test_frame_pinning();
    test_adopt_and_remove();
    test_pose();

    remove_dir();
    printf("test_character_set: %d checks, %d failures\n", s_checks,
           s_failures);
    return s_failures ? 1 : 0;
}
