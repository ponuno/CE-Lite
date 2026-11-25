/* Host tests for the dialogue-tier character loader and its manifest. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "character_detail.h"

static int s_checks;
static int s_failures;

#define CHECK(cond) do { \
    ++s_checks; \
    if (!(cond)) { \
        ++s_failures; \
        printf("FAIL %s:%d: %s\n", __FILE__, __LINE__, #cond); \
    } \
} while (0)

static void put_u16(u8* p, unsigned v)
{
    p[0] = (u8)(v & 0xFF);
    p[1] = (u8)((v >> 8) & 0xFF);
}

static void put_u32(u8* p, unsigned v)
{
    put_u16(p, v & 0xFFFF);
    put_u16(p + 2, v >> 16);
}

static void put_f32(u8* p, float v)
{
    unsigned bits;
    memcpy(&bits, &v, 4);
    put_u32(p, bits);
}

/* A minimal but valid C3M: one bone, one mesh, three vertices, three indices. */
static bool write_c3m(const char* path)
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
    put_f32(p + 20, -10.0f);
    put_f32(p + 24, -10.0f);
    put_f32(p + 28, 0.0f);
    put_f32(p + 32, 10.0f);
    put_f32(p + 36, 10.0f);
    put_f32(p + 40, 100.0f);
    p += 44;
    memcpy(p, "Bip01 Pelvis", 12);
    put_u16(p + 24, 0xFFFF);
    put_f32(p + 28, 1.0f);
    put_f32(p + 48, 1.0f);
    put_f32(p + 68, 1.0f);
    p += 76;
    put_u16(p + 0, 0);
    put_u16(p + 2, 3);
    put_u32(p + 4, 0);
    put_u32(p + 8, 3);
    put_u16(p + 12, 0);
    put_f32(p + 28, 1.0f);
    p += 32;
    for (i = 0; i < 3; ++i)
    {
        put_u16(p + 0, (unsigned)(i * 4));
        put_f32(p + 8, (float)i * 0.5f);
        p[18] = 127;
        p[21] = p[22] = p[23] = CHARACTER_UNUSED_BONE;
        p[24] = 255;
        p += 28;
    }
    put_u16(p + 0, 0);
    put_u16(p + 2, 1);
    put_u16(p + 4, 2);
    p += 6;
    memcpy(p, "tex/a.t3x", 9);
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

static bool write_hq_index(const char* path, int rows)
{
    size_t size = 8 + (size_t)rows * 48;
    u8* data = (u8*)calloc(1, size);
    u8* p;
    FILE* f;
    if (!data)
        return false;
    p = data;
    memcpy(p, "CHQ1", 4);
    put_u16(p + 4, 1);
    put_u16(p + 6, (unsigned)rows);
    p += 8;
    if (rows > 0)
    {
        put_u32(p, 0x100);
        memcpy(p + 4, "republican_02", 13);
        put_u32(p + 36, 0xAAAAu);
        put_u32(p + 40, 0xBBBBu);
        put_u16(p + 44, 512);
        put_u16(p + 46, CHARACTER_HQ_FLAG_HUMANOID);
        p += 48;
    }
    if (rows > 1)
    {
        put_u32(p, 0x200);
        memcpy(p + 4, "missing_body", 12);
        put_u16(p + 44, 512);
        p += 48;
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

#define ROOT "character_detail_test_out"

static void make_dirs(void)
{
#ifdef _WIN32
    system("mkdir " ROOT " 2>NUL");
    system("mkdir " ROOT "\\characters 2>NUL");
#else
    system("mkdir -p " ROOT "/characters");
#endif
}

static void remove_dirs(void)
{
#ifdef _WIN32
    system("rmdir /s /q " ROOT " 2>NUL");
#else
    system("rm -rf " ROOT);
#endif
}

static void test_manifest_and_load(void)
{
    CharacterPool pool;
    CharacterDetail detail;
    const CharacterHqLink* link;
    int state = 0;
    int steps = 0;
    u32 generation;

    character_set_init(&pool);
    character_detail_init(&detail);
    make_dirs();
    CHECK(write_c3m(ROOT "/characters/republican_02.c3m"));
    CHECK(write_hq_index(ROOT "/characters_hq.idx", 2));
    CHECK(character_detail_load_index(&detail, ROOT "/characters_hq.idx"));
    CHECK(detail.index_loaded);
    CHECK(detail.index.count == 2);
    link = character_detail_link(&detail, 0x100);
    CHECK(link != NULL);
    CHECK(link && strcmp(link->key, "republican_02") == 0);
    CHECK(link && link->appearance_hash == 0xAAAAu);
    CHECK(link && link->outfit_hash == 0xBBBBu);
    CHECK(link && link->max_texture == 512);
    CHECK(link && (link->flags & CHARACTER_HQ_FLAG_HUMANOID) != 0);
    CHECK(character_detail_link(&detail, 0x999) == NULL);

    generation = character_detail_generation(&detail);
    CHECK(character_detail_request(&detail, &pool, ROOT, 0x100,
                                   "republican_02"));
    CHECK(detail.state == CHARACTER_DETAIL_LOADING);
    CHECK(character_detail_generation(&detail) == generation + 1);
    CHECK(detail.bytes_total > 0);
    CHECK(strcmp(detail.hq_key, "hq:republican_02") == 0);

    while (steps < 10000)
    {
        state = character_detail_step(&detail, &pool, 7, 1000 + steps);
        ++steps;
        if (state != 0)
            break;
    }
    CHECK(state == 1);
    CHECK(steps > 2);
    CHECK(character_detail_ready(&detail));
    CHECK(detail.bytes_read == detail.bytes_total);
    CHECK(detail.vertices == 3);
    CHECK(detail.indices == 3);
    CHECK(detail.meshes == 1);
    CHECK(detail.head_height == 100.0f);
    CHECK(detail.slot >= 0);
    CHECK(character_detail_character(&detail) != NULL);
    CHECK(character_detail_character(&detail) &&
          character_detail_character(&detail)->vertex_count == 3);
    CHECK(character_detail_key(&detail) != NULL);
    CHECK(strcmp(character_detail_key(&detail), "hq:republican_02") == 0);
    CHECK(character_set_find(&pool, "hq:republican_02") == detail.slot);
    CHECK(strcmp(character_set_root(&pool, detail.slot), ROOT) == 0);
    CHECK(pool.adopts == 1);

    /* A ready body is not loaded again. */
    CHECK(character_detail_step(&detail, &pool, 7, 2000) == 1);

    CHECK(character_detail_release(&detail, &pool));
    CHECK(detail.state == CHARACTER_DETAIL_IDLE);
    CHECK(!character_detail_ready(&detail));
    CHECK(character_set_find(&pool, "hq:republican_02") < 0);
    CHECK(detail.ready_character == NULL);
    CHECK(pool.removals == 1);

    character_detail_free(&detail, &pool);
    character_set_free(&pool);
    remove_dirs();
}

static void test_failures_and_cancel(void)
{
    CharacterPool pool;
    CharacterDetail detail;
    u32 generation;

    character_set_init(&pool);
    character_detail_init(&detail);
    make_dirs();
    CHECK(write_c3m(ROOT "/characters/republican_02.c3m"));
    CHECK(write_hq_index(ROOT "/characters_hq.idx", 2));
    CHECK(character_detail_load_index(&detail, ROOT "/characters_hq.idx"));

    /* No manifest row. */
    CHECK(!character_detail_request(&detail, &pool, ROOT, 0x999, "world"));
    CHECK(detail.state == CHARACTER_DETAIL_FAILED);
    CHECK(character_detail_error(&detail) != NULL);

    /* Row exists but the asset does not. */
    CHECK(!character_detail_request(&detail, &pool, ROOT, 0x200, "world"));
    CHECK(detail.state == CHARACTER_DETAIL_FAILED);
    CHECK(strstr(character_detail_error(&detail), "missing") != NULL);

    /* Cancel mid-read leaves nothing adopted or allocated. */
    generation = character_detail_generation(&detail);
    CHECK(character_detail_request(&detail, &pool, ROOT, 0x100, "world"));
    CHECK(character_detail_step(&detail, &pool, 5, 1) == 0);
    character_detail_cancel(&detail, &pool);
    CHECK(detail.state == CHARACTER_DETAIL_IDLE);
    CHECK(detail.staging.vertices == NULL);
    CHECK(!detail.stream.active);
    CHECK(character_set_find(&pool, "hq:republican_02") < 0);
    CHECK(character_detail_generation(&detail) > generation);

    /* A corrupt image fails at parse, not at draw. */
    {
        FILE* f = fopen(ROOT "/characters/republican_02.c3m", "wb");
        CHECK(f != NULL);
        if (f)
        {
            fwrite("NOPE-NOT-A-C3M-IMAGE-WITH-ENOUGH-BYTES-TO-OPEN-XXXX", 1, 51, f);
            fclose(f);
        }
    }
    CHECK(character_detail_request(&detail, &pool, ROOT, 0x100, "world"));
    CHECK(character_detail_step(&detail, &pool, 4096, 2) == -1);
    CHECK(detail.state == CHARACTER_DETAIL_FAILED);
    CHECK(character_set_find(&pool, "hq:republican_02") < 0);
    CHECK(detail.ready_character == NULL);

    /* Invalidating a ready variant drops the adopted body. */
    CHECK(write_c3m(ROOT "/characters/republican_02.c3m"));
    CHECK(character_detail_request(&detail, &pool, ROOT, 0x100, "world"));
    CHECK(character_detail_step(&detail, &pool, 4096, 3) == 1);
    CHECK(character_detail_ready(&detail));
    character_detail_invalidate(&detail, &pool, 0x100);
    CHECK(!character_detail_ready(&detail));
    CHECK(character_set_find(&pool, "hq:republican_02") < 0);

    character_detail_free(&detail, &pool);
    character_set_free(&pool);
    remove_dirs();
}

static void test_bad_manifest(void)
{
    CharacterDetail detail;
    FILE* f;
    character_detail_init(&detail);
    make_dirs();
    f = fopen(ROOT "/bad.idx", "wb");
    CHECK(f != NULL);
    if (f)
    {
        fwrite("NOPE", 1, 4, f);
        fclose(f);
    }
    CHECK(!character_detail_load_index(&detail, ROOT "/bad.idx"));
    CHECK(!detail.index_loaded);
    CHECK(!character_detail_load_index(&detail, ROOT "/does-not-exist.idx"));
    character_detail_free(&detail, NULL);
    remove_dirs();
}

int main(void)
{
    test_manifest_and_load();
    test_failures_and_cancel();
    test_bad_manifest();
    printf("test_character_detail: %d checks, %d failures\n", s_checks,
           s_failures);
    return s_failures ? 1 : 0;
}
