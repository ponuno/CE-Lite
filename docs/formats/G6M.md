# G6M1 gameplay pack

Status: canonical contract for version 2.

- Producer: `tools/gameref/pack.py`.
- Runtime reader: `platform/fnvload/gameplay.c`.
- Purpose: the rules the renderer does not store — quests, their stages and
  objectives, the dialogue topics the Goodsprings cast speaks, the stage/quest
  and dialogue-result scripts compiled to the runtime IR, and the forms and
  strings those scripts name.
- Endianness: little-endian.
- Alignment: none; fields are written and read sequentially with no padding.
- Variability: length-prefixed strings and code, variable-length stage,
  objective, topic and reply lists.
- Compatibility: the header carries the IR version and a fingerprint of the
  script command table. A reader refuses a pack built against a different table
  or IR. Regenerate the pack after changing `script_host.h` or `script_ir.h`.

---

## 1. File header

| Type | Field | Notes |
|---|---|---|
| `char[4]` | magic | `G6M1` |
| `u32` | version | 1 |
| `u32` | flags | 0; reserved, must be 0 |
| `u32` | string_count | <= 4096 |
| `u32` | form_count | <= 2048 |
| `u32` | unit_count | <= 512 |
| `u32` | quest_count | <= 32 |
| `u32` | topic_count | <= 512; dialogue topics in §8 |
| `u32` | command_count | must equal the runtime's table size |
| `u32` | command_hash | FNV-1a over names and arities, see §2 |

Header size: 40 bytes.

## 2. Command fingerprint

The pack stores command *ordinals* from `SCRIPT_COMMAND_TABLE`
(`platform/fnvload/script_host.h`), not names. The fingerprint is FNV-1a
(32-bit, offset basis 2166136261, prime 16777619) over, for each entry in table
order:

1. every byte of the lower-cased command name,
2. the minimum argument count as one byte,
3. the maximum argument count as one byte.

`script_command_hash()` in `script_host.c` and `commands.registry_hash()` in
`tools/gameref/commands.py` are the two implementations. A change to either the
order, the names or the arities invalidates every existing pack — deliberately,
because the alternative is calling the wrong command.

## 3. Strings

`string_count` records:

| Type | Field | Notes |
|---|---|---|
| `u16` | length | bytes, excluding the terminator |
| `char[length]` | data | latin-1 |
| `u8` | 0 | NUL terminator for the C reader |

Indices are 0-based. Empty strings are legal (`length = 0`). The runtime points
into the loaded buffer, so the file must stay resident while it is loaded.

## 4. Forms

`form_count` records:

| Type | Field | Notes |
|---|---|---|
| `u32` | form_id | ESM FormID (base game load order) |
| `char[4]` | signature | e.g. `QUST`, `MISC`, `REFR`; zero-padded |
| `u32` | edid_string | string index |
| `u32` | name_string | display name, or an empty string |
| `u32` | voice_type | `VTCK` of an actor base, or 0 |

The table is diagnostic except for `voice_type`: scripts carry raw FormIDs, but
`GetIsVoiceType` (condition function 427) needs the voice type of the speaker's
base form, and the pack carries it here. Every conversation speaker's base form
is included, plus the player base.

## 5. Script units

`unit_count` records:

| Type | Field | Notes |
|---|---|---|
| `u32` | uid | unique within the pack |
| `u16` | local_count | size of the variable array the unit runs on |
| `u16` | flags | bit 0: runnable. Other bits reserved |
| `u32` | code_size | bytes that follow |
| `u32` | label_string | diagnostic label, e.g. `VMS16b:stage70` |
| `u8[code_size]` | code | IR, see §6 |

A unit with `runnable = 0` is stored so the report can say why it was refused;
the runtime will not execute it. The converter marks a unit non-runnable when
its source is missing/unparsable, it disagrees with the compiled bytes, it calls
a command the runtime does not implement, or an identifier does not resolve.

`local_count` is the quest script's variable count. Quest fragments share that
table with the quest script; the runtime keeps one `ScriptValue` array per
quest.

## 6. IR

One instruction is one `u8` opcode followed by a fixed operand list.

| Opcode | Value | Operands | Meaning |
|---|---:|---|---|
| `HALT` | 0 | — | end of unit |
| `PUSH_INT` | 1 | `i32` | push integer |
| `PUSH_FLOAT` | 2 | `f32` | push float |
| `PUSH_STRING` | 3 | `u32` string | push string index |
| `PUSH_FORM` | 4 | `u32` form | push reference |
| `PUSH_SELF` | 5 | — | push the unit's owner (quest) |
| `LOAD` | 6 | `u16` variable | push a local |
| `LOAD_MEMBER` | 7 | `u32` form, `u16` variable | push `Quest.var` |
| `CALL` | 8 | `u16` command, `u8` argc, `u8` flags | run a command |
| `BINARY` | 9 | `u8` operator | pop two, push one |
| `UNARY` | 10 | `u8` operator | pop one, push one |
| `STORE` | 11 | `u16` variable | pop into a local |
| `STORE_MEMBER` | 12 | `u32` form, `u16` variable | pop into `Quest.var` |
| `POP` | 13 | — | discard one value |
| `JUMP_IF_ZERO` | 14 | `i32` target | jump when the popped value is false |
| `JUMP` | 15 | `i32` target | unconditional jump |
| `RETURN` | 16 | `u8` has_value | return, optionally with the popped value |

`CALL` flags: bit 0 means a receiver value was pushed before the arguments; it
is popped as `recv`. Without it the command runs on the unit's owner.

Jump targets are absolute byte offsets into `code`. The VM bounds-checks every
target.

Operators (`BINARY`/`UNARY`): 0 `+`, 1 `-`, 2 `*`, 3 `/`, 4 `%`, 5 `==`,
6 `!=`, 7 `>`, 8 `>=`, 9 `<`, 10 `<=`, 11 `&&`, 12 `||`, 13 unary `-`.

Numeric rules: integer operands stay integer for `+ - * / %`; any float operand
promotes the result to float. Integer division truncates toward zero. Division
by zero is an error, not zero. These rules match the values the shipped
Goodsprings scripts use; they are a documented hypothesis for the general case,
not a claim about every FNV expression.

## 7. Quests

`quest_count` records:

| Type | Field | Notes |
|---|---|---|
| `u32` | form_id | QUST FormID |
| `u32` | name_string | display title |
| `u8` | flags | QUST DATA byte 0 |
| `u8` | reserved | 0 |
| `u16` | priority | QUST DATA byte 1 |
| `u32` | script_uid | quest GameMode script, or `0xFFFFFFFF` |
| `u16` | stage_count | |
| ... | stages | §7.1 |
| `u16` | objective_count | |
| ... | objectives | §7.2 |

### 7.1 Stage

| Type | Field | Notes |
|---|---|---|
| `u16` | index | stage number |
| `u8` | flags | 0 normal, 1 complete quest, 2 fail quest |
| `u8` | reserved | 0 |
| `u32` | log_string | stage log text |
| `u32` | script_uid | stage result script, or `0xFFFFFFFF` |
| `u16` | condition_count | |
| `u8[28*count]` | conditions | raw `CTDA`, same layout as the ESM |

The runtime bounds stages at 512 across the whole pack and 64 per quest for the
"done" bitmask.

### 7.2 Objective

| Type | Field | Notes |
|---|---|---|
| `u32` | index | objective number (10, 20, ...) |
| `u32` | text_string | objective text |
| `u16` | target_count | <= 8 |
| `u32[count]` | targets | target reference FormIDs |
| `u16` | condition_count | |
| `u8[28*count]` | conditions | raw `CTDA` |

Objectives are addressed by their game index, not by position; the runtime maps
the index to a bit for the displayed/completed/failed masks.

## 8. Dialogue

`topic_count` topic records, written in selection order. A topic is a line the
player can choose (its `prompt`) or an internal transition topic; a reply
(`INFO`) is one thing the speaker says, with its conditions and links.

### 8.1 Topic

| Type | Field | Notes |
|---|---|---|
| `u32` | form_id | DIAL FormID |
| `u32` | prompt_string | `FULL`, or the EDID when the record has no prompt |
| `f32` | priority | DIAL `PNAM` |
| `u8` | type | DIAL `DATA` byte 0 |
| `u8` | flags | DIAL `DATA` byte 1 |
| `u16` | info_count | replies in this topic |
| ... | replies | §8.2 |

### 8.2 Reply

| Type | Field | Notes |
|---|---|---|
| `u32` | form_id | INFO FormID |
| `u32` | topic | parent DIAL FormID |
| `u32` | speaker | base form the reply belongs to; 0 = any |
| `u32` | quest | owning quest, for the fragment variable table |
| `u8` | once | "say once" (INFO `DATA` byte 2, bit 0) |
| `u8` | flags | reserved, 0 |
| `u16` | response_count | lines in this reply |
| `u32[response_count]` | responses | string indices, in order |
| `u16` | condition_count | |
| `u8[28*count]` | conditions | raw `CTDA` |
| `u16` | link_count | player topic choices (`TCLT`) |
| `u32[link_count]` | links | topic FormIDs |
| `u16` | next_count | continuation lines (`TCFU`) |
| `u32[next_count]` | next | reply FormIDs |
| `u32` | begin_uid | result script run when the reply starts, or `0xFFFFFFFF` |
| `u32` | end_uid | result script run when its last line is dismissed |

The runtime plays the responses in order. When the last one is dismissed it
runs `end_uid`, then follows the first `next` reply whose conditions hold;
otherwise it offers the `links` whose topic has a passing reply. A reply whose
conditions cannot be evaluated (unknown function) is not offered.

## 9. Error handling

`gameplay_load()` returns false and leaves a message in `gameplay_error()` when:

- the file is missing, smaller than the header, or larger than 4 MiB;
- the magic is not `G6M1`, the version is not 1, or the header is truncated;
- the command count or fingerprint differs from the runtime's table;
- a count exceeds a runtime limit (see `gameplay.h`);
- a string is not NUL-terminated, or a string/form/unit index is out of range;
- a stage, objective, condition block or code block is truncated.

The loader never keeps a partially parsed pack: on any failure the buffer is
freed and `gameplay_loaded()` stays false. A command that the world cannot
satisfy at run time stops the script with `SCRIPT_RUN_UNSUPPORTED`; it does not
return zero or false.

## 10. Version history

| Version | Change |
|---|---|
| 1 | Quests, stages, objectives, scripts, forms, strings. `topic_count` reserved. |
| 2 | Dialogue: topics, replies, responses, conditions, `TCLT`/`TCFU` links, result scripts; form record gained `voice_type`. |
