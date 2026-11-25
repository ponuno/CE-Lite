/* Host unit tests for the platform-neutral loot module.
 *
 *   make -C platform/fnvload/tests run
 */
#include <stdio.h>
#include <string.h>

#include "loot.h"
#include "pipboy_types.h"

static int s_failures;
static int s_checks;

#define CHECK(cond) do { \
    ++s_checks; \
    if (!(cond)) { \
        ++s_failures; \
        printf("FAIL %s:%d: %s\n", __FILE__, __LINE__, #cond); \
    } \
} while (0)

static void test_create(void)
{
    LootContainer* c;
    loot_init();
    CHECK(loot_count() == 0);
    c = loot_create(0x0010A001u, 0x0010A000u, LOOT_FLAG_CORPSE);
    CHECK(c != NULL);
    CHECK(loot_count() == 1);
    CHECK(c->form_id == 0x0010A001u);
    CHECK(c->base_form_id == 0x0010A000u);
    CHECK((c->flags & LOOT_FLAG_CORPSE) != 0);
    /* A corpse rolls 1..3 stacks. */
    CHECK(c->count >= 1 && c->count <= 3);
    CHECK(c->caps >= 0 && c->caps < 24);
    CHECK(!loot_empty(c));
}

static void test_deterministic(void)
{
    LootContainer* a;
    LootContainer* b;
    LootItem first[LOOT_MAX_ITEMS];
    int first_count, first_caps;
    int i;

    loot_init();
    a = loot_create(0x0010B001u, 0x0010B000u, 0);
    CHECK(a != NULL);
    first_count = a->count;
    first_caps = a->caps;
    for (i = 0; i < a->count; ++i)
        first[i] = a->items[i];

    /* The same FormID must produce the same contents on a fresh pool. */
    loot_init();
    b = loot_create(0x0010B001u, 0x0010B000u, 0);
    CHECK(b != NULL);
    CHECK(b->count == first_count);
    CHECK(b->caps == first_caps);
    for (i = 0; i < b->count && i < first_count; ++i)
    {
        CHECK(b->items[i].base_form_id == first[i].base_form_id);
        CHECK(b->items[i].count == first[i].count);
    }
}

static void test_find_does_not_reroll(void)
{
    LootContainer* a;
    LootContainer* b;
    int count, caps;

    loot_init();
    a = loot_create(0x0010C001u, 0x0010C000u, 0);
    CHECK(a != NULL);
    count = a->count;
    caps = a->caps;
    /* Taking an item must survive a second loot_create() for the same ID. */
    loot_take(a, 0);
    b = loot_create(0x0010C001u, 0x0010C000u, 0);
    CHECK(b == a);
    CHECK(b->count == count - 1);
    CHECK(b->caps == caps);
    CHECK(loot_count() == 1);
}

static void test_take(void)
{
    LootContainer* c;
    int before, taken;

    loot_init();
    c = loot_create(0x0010D001u, 0x0010D000u, 0);
    CHECK(c != NULL);
    before = c->count;
    taken = loot_take(c, 0);
    CHECK(taken > 0);
    CHECK(c->count == before - 1);
    /* The list stays dense and out-of-range indices are refused. */
    CHECK(loot_take(c, -1) == 0);
    CHECK(loot_take(c, c->count) == 0);
}

static void test_take_caps(void)
{
    LootContainer* c;
    int caps;

    loot_init();
    c = loot_create(0x0010E001u, 0x0010E000u, 0);
    CHECK(c != NULL);
    caps = c->caps;
    CHECK(loot_take_caps(c) == caps);
    CHECK(c->caps == 0);
    CHECK(loot_take_caps(c) == 0);
}

static void test_empty(void)
{
    LootContainer* c;

    loot_init();
    c = loot_create(0x0010F001u, 0x0010F000u, 0);
    CHECK(c != NULL);
    while (c->count > 0)
        loot_take(c, 0);
    loot_take_caps(c);
    CHECK(loot_empty(c));
    CHECK((c->flags & LOOT_FLAG_EMPTY) != 0);
    CHECK(loot_empty(NULL));
}

static void test_mark_empty(void)
{
    LootContainer* c;

    loot_init();
    c = loot_create(0x00110001u, 0x00110000u, 0);
    CHECK(c != NULL);
    loot_mark_empty(0x00110001u);
    CHECK(loot_empty(c));
    /* An unknown ID is a no-op, not a crash. */
    loot_mark_empty(0xDEADBEEFu);
}

static void test_pool_cap(void)
{
    int i;
    loot_init();
    for (i = 0; i < LOOT_MAX_CONTAINERS; ++i)
        CHECK(loot_create(0x00200000u + (u32)i, 0x00200000u, 0) != NULL);
    CHECK(loot_count() == LOOT_MAX_CONTAINERS);
    /* A new ID past the cap is refused; an existing one still resolves. */
    CHECK(loot_create(0x00300000u, 0x00300000u, 0) == NULL);
    CHECK(loot_create(0x00200000u, 0x00200000u, 0) != NULL);
}

static void test_bad_args(void)
{
    loot_init();
    CHECK(loot_create(0, 0, 0) == NULL);
    CHECK(loot_find(0) == NULL);
    CHECK(loot_at(-1) == NULL);
    CHECK(loot_at(0) == NULL);
    CHECK(loot_take(NULL, 0) == 0);
    CHECK(loot_take_caps(NULL) == 0);
}

int main(void)
{
    test_create();
    test_deterministic();
    test_find_does_not_reroll();
    test_take();
    test_take_caps();
    test_empty();
    test_mark_empty();
    test_pool_cap();
    test_bad_args();
    printf("%d checks, %d failed\n", s_checks, s_failures);
    return s_failures == 0 ? 0 : 1;
}
