/* Runtime item catalog.  See item.h for the contract. */

#include <ctype.h>
#include <stdio.h>
#include <string.h>

#include "item.h"

static ItemDef s_items[ITEM_MAX];
static int s_item_count;
static bool s_initialized;

static void copy_string(char* dst, size_t size, const char* src)
{
    if (!dst || size == 0)
        return;
    if (!src)
        src = "";
    snprintf(dst, size, "%s", src);
}

static bool equal_ignore_case(const char* a, const char* b)
{
    if (!a || !b)
        return false;
    while (*a && *b)
    {
        if (tolower((unsigned char)*a) != tolower((unsigned char)*b))
            return false;
        ++a;
        ++b;
    }
    return *a == 0 && *b == 0;
}

const char* item_category_name(u32 category)
{
    switch (category)
    {
    case ITEM_WEAPON:    return "WEAPONS";
    case ITEM_AMMO:      return "AMMO";
    case ITEM_AID:       return "AID";
    case ITEM_APPAREL:   return "APPAREL";
    case ITEM_BOOK:      return "BOOKS";
    case ITEM_KEY:       return "KEYS";
    case ITEM_CONTAINER: return "CONTAINERS";
    default:             return "MISC";
    }
}

u32 item_category_for_signature(const char* signature)
{
    if (!signature)
        return ITEM_MISC;
    if (equal_ignore_case(signature, "WEAP"))
        return ITEM_WEAPON;
    if (equal_ignore_case(signature, "AMMO"))
        return ITEM_AMMO;
    if (equal_ignore_case(signature, "ALCH") ||
        equal_ignore_case(signature, "INGR"))
        return ITEM_AID;
    if (equal_ignore_case(signature, "ARMO") ||
        equal_ignore_case(signature, "CLOT"))
        return ITEM_APPAREL;
    if (equal_ignore_case(signature, "BOOK") ||
        equal_ignore_case(signature, "NOTE"))
        return ITEM_BOOK;
    if (equal_ignore_case(signature, "KEYM"))
        return ITEM_KEY;
    if (equal_ignore_case(signature, "CONT"))
        return ITEM_CONTAINER;
    return ITEM_MISC;
}

bool item_is_weapon(const ItemDef* def)
{
    return def && def->category == ITEM_WEAPON;
}

bool item_is_ammo(const ItemDef* def)
{
    return def && def->category == ITEM_AMMO;
}

static void add(const ItemDef* def)
{
    if (!def || def->base_form_id == 0 || s_item_count >= ITEM_MAX)
        return;
    s_items[s_item_count++] = *def;
}

/* A readable fallback name.  Keeping it category based is more useful than
 * printing a raw FormID in the Pip-Boy list. */
static const char* fallback_stem(u32 category)
{
    switch (category)
    {
    case ITEM_WEAPON:    return "SALVAGED WEAPON";
    case ITEM_AMMO:      return "SALVAGED AMMO";
    case ITEM_AID:       return "SALVAGED CHEM";
    case ITEM_APPAREL:   return "SALVAGED CLOTHING";
    case ITEM_BOOK:      return "SALVAGED BOOK";
    case ITEM_KEY:       return "SALVAGED KEY";
    case ITEM_CONTAINER: return "CONTAINER";
    default:             return "SALVAGED JUNK";
    }
}

static u32 infer_category(u32 material, float mass)
{
    /* The converter's material classes are the only hint a v3/v4 body
     * carries.  Keep the mapping conservative: only light metal/plastic and
     * organic/cloth pickups are classified, everything else is misc. */
    switch (material)
    {
    case 4:  /* glass */
    case 7:  /* organic */
        return ITEM_AID;
    case 6:  /* fabric */
        return ITEM_APPAREL;
    case 3:  /* plastic */
        return mass > 0.0f && mass < 12.0f ? ITEM_MISC : ITEM_MISC;
    default:
        return ITEM_MISC;
    }
}

static void add_weapon(u32 base_id, const char* name, const char* ammo,
                       u32 ammo_id, float damage, float fire_delay,
                       int magazine, int pellets, float spread, float range,
                       u32 flags, float weight, u32 value,
                       const char* description)
{
    ItemDef d;
    memset(&d, 0, sizeof d);
    d.base_form_id = base_id;
    d.category = ITEM_WEAPON;
    d.flags = ITEM_FLAG_EQUIPPABLE | flags;
    d.value = value;
    d.weight = weight;
    d.condition = 100.0f;
    d.damage = damage;
    d.fire_delay = fire_delay;
    d.spread = spread;
    d.range = range;
    d.magazine = magazine;
    d.pellets = pellets;
    d.ammo_base_form_id = ammo_id;
    d.pickup_count = 1;
    copy_string(d.name, sizeof d.name, name);
    copy_string(d.ammo_type, sizeof d.ammo_type, ammo);
    copy_string(d.description, sizeof d.description, description);
    add(&d);
}

static void add_ammo(u32 base_id, const char* name, const char* ammo_type,
                     int box_count, u32 value)
{
    ItemDef d;
    memset(&d, 0, sizeof d);
    d.base_form_id = base_id;
    d.category = ITEM_AMMO;
    d.value = value;
    d.pickup_count = box_count;
    d.ammo_base_form_id = base_id;
    copy_string(d.name, sizeof d.name, name);
    copy_string(d.ammo_type, sizeof d.ammo_type, ammo_type);
    copy_string(d.description, sizeof d.description,
                "AMMUNITION. HOLD Y OR D-PAD DOWN TO RELOAD.");
    add(&d);
}

static void add_aid(u32 base_id, const char* name, int effect, float weight,
                    u32 value, const char* description)
{
    ItemDef d;
    memset(&d, 0, sizeof d);
    d.base_form_id = base_id;
    d.category = ITEM_AID;
    d.flags = ITEM_FLAG_CONSUMABLE;
    d.value = value;
    d.weight = weight;
    d.effect_amount = effect;
    d.pickup_count = 1;
    copy_string(d.name, sizeof d.name, name);
    copy_string(d.ammo_type, sizeof d.ammo_type, "-");
    copy_string(d.description, sizeof d.description, description);
    add(&d);
}

static void add_apparel(u32 base_id, const char* name, int rating,
                        float weight, u32 value, const char* description)
{
    ItemDef d;
    memset(&d, 0, sizeof d);
    d.base_form_id = base_id;
    d.category = ITEM_APPAREL;
    d.flags = ITEM_FLAG_EQUIPPABLE;
    d.value = value;
    d.weight = weight;
    d.damage = (float)rating;
    d.condition = 100.0f;
    d.pickup_count = 1;
    copy_string(d.name, sizeof d.name, name);
    copy_string(d.ammo_type, sizeof d.ammo_type, "-");
    copy_string(d.description, sizeof d.description, description);
    add(&d);
}

void item_registry_clear(void)
{
    memset(s_items, 0, sizeof s_items);
    s_item_count = 0;
    s_initialized = false;
}

void item_registry_init(void)
{
    if (s_initialized)
        return;
    s_initialized = true;
    s_item_count = 0;

    /* AMMO first: weapons point at these IDs. */
    add_ammo(0x00004241u, "10MM ROUND", "10MM", 12, 1);
    add_ammo(0x00008ED03u, "9MM ROUND", "9MM", 12, 1);
    add_ammo(0x00008ED02u, "357 MAGNUM", ".357", 6, 2);
    add_ammo(0x0002937Eu, "44 MAGNUM", ".44", 6, 3);
    add_ammo(0x00004240u, "5.56MM ROUND", "5.56MM", 12, 2);
    add_ammo(0x000E86F2u, "20 GAUGE SHELL", "20 GA", 6, 2);
    add_ammo(0x0006B53Du, "5MM ROUND", "5MM", 12, 1);
    add_ammo(0x0006B53Cu, "308 ROUND", ".308", 6, 2);

    add_weapon(0x0000434Fu, "10MM PISTOL", "10MM", 0x00004241u,
               18.0f, 0.22f, 12, 1, 0.018f, 12000.0f, 0, 3.5f, 150,
               "A RELIABLE SIDEARM. WELL WORN BUT DEPENDABLE.");
    add_weapon(0x00004321u, "10MM SMG", "10MM", 0x00004241u,
               14.0f, 0.09f, 30, 1, 0.035f, 9000.0f, ITEM_FLAG_AUTOMATIC,
               5.0f, 350, "FULL-AUTO 10MM SUBMACHINE GUN.");
    add_weapon(0x000E3778u, "9MM PISTOL", "9MM", 0x00008ED03u,
               16.0f, 0.20f, 13, 1, 0.020f, 11000.0f, 0, 3.0f, 100,
               "A COMMON WASTELAND SIDEARM.");
    add_weapon(0x0008F217u, "9MM SMG", "9MM", 0x00008ED03u,
               12.0f, 0.08f, 30, 1, 0.040f, 8500.0f, ITEM_FLAG_AUTOMATIC,
               5.5f, 300, "A FAST-FIRING 9MM SUBMACHINE GUN.");
    add_weapon(0x0008F216u, "357 REVOLVER", ".357", 0x00008ED02u,
               26.0f, 0.45f, 6, 1, 0.010f, 14000.0f, 0, 2.5f, 250,
               "A HEAVY REVOLVER WITH A SATISFYING CRACK.");
    add_weapon(0x0008F215u, "44 REVOLVER", ".44", 0x0002937Eu,
               36.0f, 0.55f, 6, 1, 0.012f, 15000.0f, 0, 3.0f, 400,
               "A HAND CANNON CHAMBERED IN .44 MAGNUM.");
    add_weapon(0x0007EA24u, "VARMINT RIFLE", "5.56MM", 0x00004240u,
               24.0f, 0.55f, 5, 1, 0.006f, 20000.0f, ITEM_FLAG_TWO_HANDED,
               5.0f, 200, "A SCOPED RIFLE FOR LONG-RANGE WORK.");
    add_weapon(0x000E9C3Bu, "SERVICE RIFLE", "5.56MM", 0x00004240u,
               22.0f, 0.18f, 20, 1, 0.020f, 16000.0f,
               ITEM_FLAG_TWO_HANDED | ITEM_FLAG_AUTOMATIC, 5.5f, 500,
               "THE STANDARD-ISSUE NCR RIFLE.");
    add_weapon(0x000CD53Au, "CARAVAN SHOTGUN", "20 GA", 0x000E86F2u,
               50.0f, 0.75f, 2, 6, 0.055f, 5000.0f,
               ITEM_FLAG_TWO_HANDED, 4.0f, 250,
               "A SAWED-OFF SHOTGUN. DEVASTATING UP CLOSE.");
    add_weapon(0x00004326u, "COMBAT KNIFE", "-", 0,
               18.0f, 0.42f, 0, 1, 0.0f, 96.0f, ITEM_FLAG_MELEE,
               1.0f, 50, "A BALANCED BLADE. QUIET AND FAST.");
    add_weapon(0x000CE569u, "MACHETE", "-", 0,
               22.0f, 0.55f, 0, 1, 0.0f, 104.0f, ITEM_FLAG_MELEE,
               2.0f, 75, "A HEAVY WASTELAND BLADE.");
    add_weapon(0x0000421Cu, "BASEBALL BAT", "-", 0,
               16.0f, 0.60f, 0, 1, 0.0f, 112.0f, ITEM_FLAG_MELEE,
               2.5f, 30, "A SOLID WOODEN BAT.");

    add_aid(0x00015169u, "STIMPAK", 25, 0.1f, 25,
            "RESTORES 25 HEALTH.");
    add_aid(0x00015168u, "RAD-X", 25, 0.1f, 20,
            "INCREASES RADIATION RESISTANCE.");
    add_aid(0x00015167u, "RAD-AWAY", 50, 0.2f, 35,
            "REMOVES RADIATION FROM THE BODY.");
    add_aid(0x0001519Eu, "NUKA-COLA", 10, 0.5f, 20,
            "RESTORES 10 HEALTH AND A LITTLE SPIRIT.");
    add_apparel(0x00020423u, "LEATHER ARMOR", 12, 8.0f, 200,
                "PATCHED HIDE ARMOR WITH METAL PLATES.");
}

static int find_index(u32 base_form_id)
{
    int i;
    if (base_form_id == 0)
        return -1;
    for (i = 0; i < s_item_count; ++i)
        if (s_items[i].base_form_id == base_form_id)
            return i;
    return -1;
}

const ItemDef* item_registry_register(const ItemDef* def)
{
    int index;
    if (!def || def->base_form_id == 0)
        return NULL;
    item_registry_init();
    index = find_index(def->base_form_id);
    if (index >= 0)
    {
        s_items[index] = *def;
        s_items[index].name[ITEM_NAME_MAX - 1] = 0;
        s_items[index].ammo_type[ITEM_AMMO_MAX - 1] = 0;
        s_items[index].description[ITEM_DESCRIPTION_MAX - 1] = 0;
        return &s_items[index];
    }
    if (s_item_count >= ITEM_MAX)
        return NULL;
    s_items[s_item_count] = *def;
    s_items[s_item_count].name[ITEM_NAME_MAX - 1] = 0;
    s_items[s_item_count].ammo_type[ITEM_AMMO_MAX - 1] = 0;
    s_items[s_item_count].description[ITEM_DESCRIPTION_MAX - 1] = 0;
    return &s_items[s_item_count++];
}

const ItemDef* item_registry_register_fallback(u32 base_form_id, u32 form_id,
                                               u32 material, float mass)
{
    ItemDef d;
    u32 category;
    if (base_form_id == 0)
        base_form_id = form_id;
    if (base_form_id == 0)
        return NULL;
    item_registry_init();
    if (find_index(base_form_id) >= 0)
        return item_registry_find(base_form_id);

    category = infer_category(material, mass);
    memset(&d, 0, sizeof d);
    d.base_form_id = base_form_id;
    d.category = category;
    d.value = 1;
    d.weight = mass > 0.0f ? mass : 0.1f;
    d.pickup_count = 1;
    d.condition = category == ITEM_APPAREL ? 100.0f : -1.0f;
    if (category == ITEM_WEAPON)
    {
        d.flags = ITEM_FLAG_EQUIPPABLE | ITEM_FLAG_MELEE;
        d.damage = 8.0f;
        d.fire_delay = 0.5f;
        d.range = 96.0f;
    }
    else if (category == ITEM_AID)
    {
        d.flags = ITEM_FLAG_CONSUMABLE;
        d.effect_amount = 10;
    }
    else if (category == ITEM_APPAREL)
    {
        d.flags = ITEM_FLAG_EQUIPPABLE;
        d.damage = 5.0f;
    }
    copy_string(d.name, sizeof d.name, fallback_stem(category));
    copy_string(d.ammo_type, sizeof d.ammo_type, "-");
    copy_string(d.description, sizeof d.description,
                "A WORN OBJECT RECOVERED FROM THE WASTELAND.");
    return item_registry_register(&d);
}

int item_registry_count(void)
{
    item_registry_init();
    return s_item_count;
}

const ItemDef* item_registry_at(int index)
{
    item_registry_init();
    if (index < 0 || index >= s_item_count)
        return NULL;
    return &s_items[index];
}

const ItemDef* item_registry_find(u32 base_form_id)
{
    int index;
    item_registry_init();
    index = find_index(base_form_id);
    return index >= 0 ? &s_items[index] : NULL;
}
