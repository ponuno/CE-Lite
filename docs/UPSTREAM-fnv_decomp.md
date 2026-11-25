# Upstream reference: fnv_decomp

Status: **reference only**, 2026-11-13. Nothing from upstream is compiled into
this project.

`github.com/momusdigital/fnv_decomp` is a reconstruction of the Fallout: New
Vegas executable (PC 1.4.0.525). It is useful to us as a *description of
behaviour*: which bit means what, which comparison operator is which, how a
leveled list picks an entry. It is not a source of code.

This document records what we took, how we verified it, and what we deliberately
left alone.

---

## 1. Pinned commit

```
91e1b6e8d8bb0f9a33e8cf88e77268757449e0a6      2026-11-07
```

Every fact below was read at that commit. Upstream is a work in progress and
its comments are not authoritative even where the code matches the original, so
each claim here is either re-derived from the shipped data or marked as
unverified.

## 2. Licence, and what it means for us

Upstream `LICENSE`, in full:

> No licence is granted.
>
> This repository reconstructs source code for FNV (PC, version 1.4.0.525). The
> program it reconstructs is the copyrighted work of its owners, and nothing in
> this repository grants any rights in it. The contributors do not grant a
> licence to their own contributions either. You may view this repository and
> fork it on GitHub as GitHub's Terms of Service allow.

So: no right to copy the code, and no right to copy the contributors'
expression either. Reading it to learn a fact is not the same as copying it, but
the line between "a fact" and "their expression of it" has to be drawn
conservatively.

What we do:

- **No upstream source file is copied into this repository.** Not even a
  fragment, not even as a comment.
- We re-express **facts**: numeric identifiers, bit positions, the shape of a
  rule. A table of `0 health`, `1 aggression` is a fact about the game's data,
  not upstream's authorship.
- Every table records where the fact came from, so a reader can check it
  against the game rather than against us.
- Where a fact is only upstream's *reading* of the binary and we could not
  confirm it from the shipped data, it is marked unverified and is not used to
  decide behaviour.

If this project is ever distributed, the tables in `tools/gameref/` should be
re-checked against the ESM alone. They are written so that this is possible:
each row carries its evidence.

## 3. Two sources, and which one wins

Every claim in `tools/gameref/` comes from one of two places:

| Source | What it gives | Trust |
|---|---|---|
| The shipped `FalloutNV.esm` | Which function codes exist, how often, with what parameter shapes, which operators and flags are used | Primary. It is the data the game actually runs. |
| Upstream source | The meaning of a code, the layout of a record, the order of a rule | Secondary. A hypothesis to test against the data. |

The rule we followed: **a function code is only marked supported when the data
pins its meaning down.** A name in a table is not evidence. `ctda_probe.py`
walks the ESM and reports, for each function code, how many conditions use it,
what its parameters resolve to, and which comparison values and operators appear.
A code whose parameters are always a `FACT` and whose value is `1` with `==` is
`in_faction`; a code with no parameters and values from 10 to 50 is not
identified, and stays unsupported.

This is why the supported set is small. It is also why it can be trusted.

## 4. Actor values

`tools/gameref/actor_values.py` — 77 values, indices 0..76.

Two upstream files were joined: the index enum in `include/ActorValue.h` and the
`RegisterActorValue` table in `src/fallout_shared/actorvalue.cpp`. They agree on
all 77 rows, which is the check that makes the table usable.

Two corrections, both upstream typos:

| Upstream | Ours | Why |
|---|---|---|
| `SleepDeprevation` | `sleep_deprivation` | Spelling. The display name is unchanged. |
| `Guns` (index 41) | identifier `small_guns`, display `Guns` | The identifier collides with nothing but reads as a category; the game's own display name is `Guns`, so that is what `display` holds. |

**Sections are stored, not derived.** A range check would be wrong: the nine
resistances live at 18–20 (inside the derived-attribute band) and at 52 and
58–61 and 76 (inside the int-value band). `in_section("resistance")` returns
`[18, 19, 20, 52, 58, 59, 60, 61, 76]`.

The table is a catalog, not a set of constants to hardcode. A character's health
or a modded weapon's damage must be read from the user's build; the table only
says which index means what.

## 5. Conditions

`tools/gameref/conditions.py` — the `CTDA` record, the operator table, the
AND/OR state machine, and a small set of evaluators.

### 5.1 Record layout

28 bytes:

| Offset | Type | Field |
|---|---|---|
| `+0x00` | `u8` | flags: comparison operator in bits 5..7, plus the bits below |
| `+0x01` | `u8[3]` | padding |
| `+0x04` | `f32` | comparison value, or the FormID of a global when `USE_GLOBAL` |
| `+0x08` | `u16` | function code |
| `+0x0A` | `u8[2]` | padding |
| `+0x0C` | `u32` | parameter 1 |
| `+0x10` | `u32` | parameter 2 |
| `+0x14` | `i32` | run-on type |
| `+0x18` | `u32` | run-on reference FormID |

Flag bits: `0x01` OR, `0x02` run-on-target, `0x04` use-global, `0x08`
run-on-reference.

### 5.2 Operators

Six codes, and the mapping is not the obvious one:

| Code | Operator |
|---|---|
| 0 | `==` |
| 1 | `!=` |
| 2 | `>` |
| 3 | `>=` |
| 4 | `<` |
| 5 | `<=` |

Read from the game's comparison helper, which rejects on the *negation* of each
case. A code outside 0..5 is a data error: the helper falls through and returns
true, silently satisfying the condition. We raise instead.

### 5.3 Combining

Conditions are ANDed, except that a condition with the OR flag opens a group.
The group takes in every following condition that also has the flag, plus the
first one that does not — that last condition closes the group and is ORed into
it, not ANDed after it.

```
A(OR) B(OR) C   ->   A or B or C
A B(OR) C       ->   A and (B or C)
```

The flag means "or with what follows", not "or with what precedes". An empty
list is true.

### 5.4 Three-valued result

`Verdict.TRUE`, `Verdict.FALSE`, `Verdict.UNSUPPORTED`.

The game collapses "no evaluator" to *false*. That is the wrong default for us:
a false condition hides a dialogue option or a quest stage, and the player
cannot tell it apart from a genuine "no". Propagating `UNSUPPORTED` lets the
caller choose — fail-open when showing an option, fail-closed when granting a
reward — and makes the gap visible in a report instead of silent.

`Verdict.__bool__` raises, so a caller cannot accidentally write
`if verdict:` and treat unsupported as false.

**Where we deliberately differ from the engine.** The engine has its own
`unknown` flag, set by two specific function codes, and it treats a group that
holds both a definitely-false and an unknown member as FALSE. Our `UNSUPPORTED`
is much broader — it means "this build has no evaluator" — so that rule does not
carry over. We use the sound three-valued rule instead:

| Group members | Engine | Ours |
|---|---|---|
| true, anything | TRUE | TRUE |
| false, false | FALSE | FALSE |
| unknown, unknown | unknown | UNSUPPORTED |
| unknown, false | **FALSE** | **UNSUPPORTED** |

The grouping is the engine's; the combination is ours. Reporting FALSE for
`unknown or false` would hide an option the game might show, which is the exact
failure mode this module exists to avoid.

### 5.5 Function codes: what the data supports

From `ctda_probe.py` over `FalloutNV.esm`: **67,880** `CTDA` subrecords, 125
malformed, **143** distinct function codes.

Operators: `==` 84.6%, `!=` 4.6%, `>=` 4.9%, `<` 3.5%, `>` 1.2%, `<=` 1.2%.
Flags: OR 4.2%, use-global 0.1%, run-on-target 0%, run-on-reference 0%.
Run-on: self 62,811; target 2,941; reference 1,927; combat-target 66;
linked-reference 130.
Owners: `INFO` 59,664; `PACK` 2,968; `IDLE` 1,698; `QUST` 1,500; `CPTH` 593;
`TERM` 405; `ALCH` 341; `PERK` 260; `MESG` 259; `SPEL` 84; `ENCH` 82; `RCPE` 26.

Supported — **43,865 of 67,880 conditions, 64.6%**:

| Code | Identifier | Uses | Evidence |
|---|---|---|---|
| 72 | `is_base_form` | 18,675 | `param1` resolves to `NPC_`/`CREA`/`TACT`; compared to `1` with `==` in 18,443 |
| 427 | `is_voice_type` | 16,981 | `param1` always resolves to `VTYP`; returns 0 or 1 |
| 71 | `in_faction` | 3,535 | `param1` always resolves to `FACT`; compared to `1` with `==` in 3,451 |
| 74 | `global_value` | 2,844 | `param1` always resolves to `GLOB`; values and operators vary, which is what reading a global looks like |
| 47 | `item_count` | 1,035 | `param1` resolves to `MISC`/`ALCH`/`KEYM`/`WEAP`; every operator, values 0..100 |
| 67 | `in_cell` | 795 | `param1` always resolves to `CELL`; compared to `1` with `==` in 588 |

Documented but **not** supported, with the reason:

| Code | Uses | Why not |
|---|---|---|
| 14 | 1,555 | `param1` is a small actor-value index (29, 32, 37, 40, 43). Which of the several actor-value reads it is — current, base, permanent — is not decidable from the data |
| 53 | 830 | `param1` and `param2` resolve to `ACHR`/`ACRE`/`REFR`, but the comparison values are 0..3, so this is not a distance |
| 58 | 1,014 | `param1` resolves to `QUST`, `param2` is always 0. `GetStage`, `GetQuestRunning` and `GetQuestCompleted` all have this shape |
| 79 | 9,444 | `param1` resolves to `QUST`, `param2` is 1..94, but the comparison values reach 3, which a 0/1 stage-done check cannot |
| 420 | 1,050 | `param1` resolves to `QUST`, `param2` is 10..200 in steps of 10, compared to 0 or 1 |
| 421 | 792 | Same shape as 420 with a different frequency profile |
| 575 | 1,598 | `param1` resolves to `REPU`, `param2` is 0..3 |
| 77 | 546 | No parameters, values 10..50 with `>` and `>=`. Several parameterless functions fit |

The remaining 135 codes are below the frequency floor the probe reports and are
not identified at all.

`coverage()` reports this split for a condition list, so the converter can say
what it is dropping instead of dropping it silently.

### 5.6 What is not ported

`TESConditionItem::ContainsTrait()` is not ported. It reaches the script command
table, `Actor`, quest/global/reference objects and the combat target — it is an
entry point into the engine, not a comparison. The pure part is the comparison
and the grouping, and that is what `conditions.py` holds.

## 6. Leveled lists

`tools/gameref/leveled.py` — which entry a list yields at a given level.

### 6.1 Rules

Three `LVLF` bits:

| Bit | Name | Effect |
|---|---|---|
| `0x01` | `CALC_ALL_BELOW` | pick among all entries at or below the level, not just the highest band |
| `0x02` | `CALC_FOR_EACH_IN_COUNT` | roll once per unit of count instead of rolling once and multiplying |
| `0x04` | `USE_ALL` | give every entry, after one chance-none roll |

`LVLD` is the chance-none percentage: the list yields nothing that often.

The band rule, which is the part that is easy to get wrong: entries are stored
sorted by level. Walk them in order and stop at the first entry above the level.
The band is the highest level at or below the level — unless `CALC_ALL_BELOW` is
set, in which case the floor drops to `level - max_level_difference` and the
band is everything from the floor up to the level. One entry is picked uniformly
from the band.

Two quirks that are faithful to the engine and look like bugs:

- **A band is still chosen when no entry meets the floor.** The engine sets the
  band pointer before checking the floor, so a list whose entries are all below
  the floor picks from its lowest band rather than yielding nothing.
- **A level-0 entry never opens a band.** The running "last level" starts at 0
  and the test is strictly greater, so a level-0 entry is skipped.

`max_level_difference` is a **game setting**, not per-list data: the engine reads
it from a global that differs for creatures and characters. It is a parameter
here for that reason.

### 6.2 What changed in the converter

`tools/assets/item_objects.py:resolve_stack()` used to do
`entries[seed % len(entries)]` and ignore the level entirely, so a level-1 crate
could yield a level-40 item. It now calls `leveled.populate()` with
`random.Random(seed)`.

Measured over the shipped ESM: 2,738 `LVLI` records, 13,319 entries, of which
982 are above level 1. 12 lists have their lowest band above level 1 — vendor
"rare" lists and high-level loot — and those correctly yield nothing at the
assumed level. Over 26,920 (list, seed) samples, 32.7% of picks change.

At the container level, 5,447 `CONT`/`NPC_`/`CREA` records carry a `CNTO`:

| | Old rule | New rule |
|---|---|---|
| Resolve to at least one stack | 4,985 | 4,998 |
| Resolve to nothing | 462 | 449 |
| Inventories that differ | — | 3,503 (64.3%) |

The new rule empties slightly *fewer* containers, not more: the level band
removes wrong items, and the chance-none roll is now a real RNG rather than
`seed % 100`, which correlated across adjacent FormIDs.

Two limits, stated rather than hidden:

- **The level is assumed, not known.** The game rolls at the player's level when
  the container is opened; a converted cell cannot know it. `DEFAULT_LEVEL = 1`
  is the level a new character starts at.
- **`CALC_FOR_EACH_IN_COUNT` rolls once, not once per unit.** The `CNTO` count
  is applied after expansion, so the per-unit roll has nothing to iterate over.
  Fixing this means passing the count into `resolve_stack()` and accepting up to
  `MAX_STACK` rolls per container.

## 7. Dependency classification

What we can take, what needs an adapter, and what we should not take at all.
"Pure" means: explicit inputs, a result, no engine state.

| Upstream area | Class | Note |
|---|---|---|
| Actor-value catalog | **pure** | A table of identifiers. Done. |
| `CTDA` comparison core | **pure** | Comparison, flags, grouping. Done. |
| Leveled-list selection | **pure** | RNG is injected. Done. |
| Weapon/armour/effect parameters | needs adapter | The record fields are data; the formulas take an `Actor`. |
| Combat formulas | needs adapter | `TESObjectWEAP::GetDamageForActor()` is not arithmetic: its interface already assumes an actor and extra game data. Port as explicit inputs → result. |
| `Actor` / `PlayerCharacter` | do not port | The whole engine hangs off it. |
| Script VM | do not port | `TESConditionItem` calls into the command table; that is the boundary. |
| Quest engine | do not port | |
| Conversation / dialogue manager | do not port | |
| AI packages, combat AI, navigation | do not port | |
| Inventory / save managers | do not port | |
| Renderer, streaming, memory managers | do not port | D3D9/Gamebryo. We have our own. |

The test for "needs adapter" is whether the function's signature mentions an
engine object. If it does, the port is a rewrite with explicit parameters, not a
copy.

## 8. Files

| File | Contents |
|---|---|
| `tools/gameref/__init__.py` | Scope, sources, licence constraint |
| `tools/gameref/actor_values.py` | 77-row actor-value table |
| `tools/gameref/conditions.py` | `CTDA`, operators, grouping, evaluators, `Verdict` |
| `tools/gameref/leveled.py` | Leveled-list selection |
| `tools/gameref/ctda_probe.py` | Walks the ESM and reports condition statistics |
| `tools/gameref/test_actor_values.py` | 16 tests |
| `tools/gameref/test_conditions.py` | 49 tests |
| `tools/gameref/test_leveled.py` | 45 tests |

Run them with:

```bash
py -3 tools/gameref/test_actor_values.py
py -3 tools/gameref/test_conditions.py
py -3 tools/gameref/test_leveled.py
```

`ctda_probe.py` needs the ESM; `FNV_ESM` overrides the default path.
