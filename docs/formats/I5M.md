# I5M1 item catalog format

Status: canonical contract for version 1.

- Producer/reader: `tools/assets/item_index.py`.
- Runtime reader: `platform/fnvload/item_catalog.c`.
- Purpose: the name, value, weight and category of every item base object the
  converted cells reference, written once per world.
- Endianness: little-endian.
- Alignment: none.
- Strings: one fixed 24-byte ASCII name per entry.

---

## 1. Why a separate file

A G5M sidecar stores an item *reference*: a base FormID and a count. That is
all the runtime needs to move a stack between a crate and the player. It does
not store the name, value or weight, and the runtime's hand-written item table
only knows a couple of dozen entries. Without a catalog every crate in
Goodsprings would read `MISC ITEM` in the Pip-Boy.

The catalog is written once per world instead of once per stack, so a crate
holding twenty caps costs eight bytes in the cell and nothing extra here.

---

## 2. File header

| Type | Field | Notes |
|---|---|---|
| `char[4]` | magic | `I5M1` |
| `u32` | version | 1 |
| `u32` | count | current reader limit: 4096 |

Then `count` entry records.

---

## 3. Entry record

`ITEM_ENTRY`, `<IifI24s`, 40 bytes.

| Type | Field | Notes |
|---|---|---|
| `u32` | base_form_id | the item base object; unique within the file |
| `i32` | value | caps per unit, from the base object's `DATA` |
| `f32` | weight | pounds per unit, from the base object's `DATA` |
| `u32` | flags | `ITEM_INDEX_*` bits, see 3.1 |
| `char[24]` | name | NUL-padded ASCII, upper case |

Names are upper-cased by the converter because the HUD font is upper-case
only; doing it at build time keeps the runtime from carrying a case-folding
table. Non-printable characters are replaced with a space and runs of spaces
are collapsed.

### 3.1 Item flags

| Bit | Name | Meaning |
|---:|---|---|
| 0x1 | `ITEM_INDEX_WEAPON` | weapon; the runtime may attach combat stats |
| 0x2 | `ITEM_INDEX_AID` | aid, food, drink or chem; consumable |
| 0x4 | `ITEM_INDEX_APPAREL` | armor or clothing; equippable |
| 0x8 | `ITEM_INDEX_AMMO` | ammunition |

Flags are append-only and must stay in sync with
`platform/fnvload/item_catalog.h`.

---

## 4. Runtime behaviour

`item_catalog_apply()` registers every row into the runtime item table. A base
FormID that already has a hand-written definition keeps it: the hand-written
entry carries combat stats the catalog does not, and the catalog only fills in
the display name, value and weight.

The catalog is optional. A world without `items.idx` loads with the built-in
table and shows `MISC ITEM` for anything it does not know.

---

## 5. Error handling

| Condition | Required behavior |
|---|---|
| Not `I5M1` | reject: "not an I5M1 file" |
| Version not 1 | reject and name the version |
| `count > 4096` | reject |
| Truncated header or entries | reject and report the offset |
| Duplicate `base_form_id` | last row wins |
| `base_form_id == 0` | skip the row |

A rejected catalog must not fail the world load: the runtime logs the error and
continues with the built-in table.

---

## 6. Compatibility rules

- Writers always emit version 1.
- Adding a field requires a version bump.
- Flag bits are append-only.
- `name` is display text only; the runtime must never parse it.
