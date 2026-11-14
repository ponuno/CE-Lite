# Upstream gameplay: what is reused, what is only read

Status: **decision record**, 2026-11-14. Companion to
`docs/PLAN-gameplay-core.md` §2 and `docs/UPSTREAM-fnv_decomp.md`.

This document exists so that the next person does not have to guess why a
particular piece of the gameplay stack was written here instead of imported.
It records the licence position first, because that decides everything else.

## 1. Licence gate (the blocker that shapes the decision)

| Project | Stated terms | Can we copy code? | What we did |
|---|---|---|---|
| CELite (this repository) | **No `LICENSE` file at the repository root.** | n/a | Not changed. Adding or changing a project licence is not an implementation decision. |
| NVForever (`LootJunkieAzza/NVForever@eab6a93b88e7fd2f476eb5e37ec54679fd107780`) | GPL-3.0-or-later for code, schemas and docs | **No, not without a compatibility decision and a licence for this repository.** | Read the plan's description of it; did not copy code, data files or docs into this repository. |
| fnv_decomp (`momusdigital/fnv_decomp@91e1b6e8d8bb0f9a33e8cf88e77268757449e0a6`) | "No licence is granted." | No. | Used only as prior art; every fact used here is re-derived from the shipped files. See `docs/UPSTREAM-fnv_decomp.md`. |
| xEdit | MPL-2.0 (per its distribution) | Possible, with file-level obligations, but it is a Delphi desktop application | Not used. Record layouts below were read from `FalloutNV.esm` and checked against the compiled scripts. |
| xNVSE | Open source, but a Windows DLL that patches the retail executable | No (not portable to the 3DS runtime) | Not used. Command *names* come from the game's own source text, not from xNVSE. |
| OpenMW | GPL-3.0 | Same blocker as NVForever; and it is a Morrowind engine, not FNV-compatible data | Not used. |

**Consequence.** The GPL route cannot be taken while this repository has no
licence of its own: importing GPL-3.0 code would impose GPL-3.0 on the whole
binary, and nobody has agreed to that. Everything in this delivery is therefore
an independent implementation driven by the user's own game files. That is not a
preference for "writing it ourselves"; it is the only path that is currently
licit.

If the project later adopts a licence compatible with GPL-3.0, NVForever's
`crates/fnv-script` and `crates/fnv-world` become worth a fresh evaluation. At
that point this document must gain a row with the commit, the files actually
taken and the obligations that follow. Do not quietly copy in the meantime.

## 2. What we did instead: derive the format from the shipped data

The game ships both the source text and the compiled bytes of its scripts
(`SCTX` and `SCDA`), which makes the format self-documenting: every claim about
the bytecode can be checked against the compiler's own output for the same
script. The audit that does this is `tools/gameref/audit.py`; its current result
on `FalloutNV.esm` is in `docs/SCRIPT-COVERAGE.json`.

Facts established this way (all re-runnable with the tools in this repository):

| Fact | Evidence |
|---|---|
| An ESM group header is 24 bytes and its size field includes the header; a record's size does not. | `tools/gameref/esm.py`; one byte off desynchronises the whole file. |
| A script header (`SCHR`) is 20 bytes: `u32 unknown, u32 ref_count, u32 compiled_size, u32 variable_count+1, u16 type, u16 flags`. | `SCRO`, `SCDA` and `SLSD` counts in the same record agree. |
| `SCRO` is the reference table a script's `0x72` operands index (1-based). | `SetObjectiveDisplayed VMS16b 10 1` → `72 01 00` when `SCRO[0]` is `VMS16b`. |
| `SCDA` is a stream of `u16 opcode, u16 payload_length, payload`, except `0x001C` which is `u16 opcode, u16 reference_index`. | Parsing the corpus with the exception succeeds; without it, 99% of units desynchronise. |
| Control opcodes: `0x0010` begin, `0x0011` end, `0x0015` set, `0x0016` if, `0x0017` else, `0x0018` elseif, `0x0019` endif, `0x001D` return, `0x001E` end-of-script. | Counts match the source keywords in 10,147 of 10,844 script units; the 8 exceptions are listed by the audit. |
| An `if` payload is `u16 line, u16 expression_length, expression`, and expressions are postfix tokens separated by `0x20`, with refs (`0x72`), vars (`0x73`), calls (`0x58` + a full command instruction) and ASCII literals/operators. | `if doOnce == 0` → `20 73 02 00 20 30 20 3d 3d`; `if Player.GetItemCount X >= 5` → ref + call + `5` + `>=`. |
| Command arguments are declared per command: `SetAV` writes a raw actor-value index, `AddItem` typed values (`0x72` ref, `0x6e` int, `0x73` var, `0x7a` double), strings appear as raw text. | `SetAV Variable07 1` → `02 00 44 00 6e 01…`; `AddItem` → `02 00 72 … 6e …`. |
| An `INFO` record's replies are `TRDT` + `NAM1` repeated; the reply links are `TCLT`; the speaker is `ANAM`; there are two script slots separated by an empty `NEXT`. | 2,827 INFO records have only the first slot, 4,544 only the second, 990 both (counts from the shipped file). |
| `TCFU` is a link to the **next reply**, not to a topic. | Sunny's 0x10B3DA (greeting) → `TCFU` 0x15D97F → 0x15F507 → `TCLT` "Couldn't hurt."; without it the campfire chain looks unreachable. |
| The dialogue conditions that matter are `72` GetIsID, `47` GetItemCount, `46` GetDead, `71` InFaction, `427` GetIsVoiceType, `67` InCell, `58` GetStage, `59` GetStageDone, `79` GetObjectiveCompleted, `420` GetObjectiveFailed, `421` GetObjectiveDisplayed, `575` GetReputation. | Each was checked against a reply whose text makes the meaning unambiguous; see `docs/GAMEPLAY-MATRIX.md`. |
| A quest stage is `INDX` + `QSDT` + optional fragment (`SCHR/SCDA/SCTX/SCRO`) + `CTDA`; an objective is `QOBJ` + `NNAM` + `QSTA` + `CTDA`. | `VCG03` decodes to 2 stages and 4 objectives with the texts the game shows. |

The one thing that is **not** established from data is a complete
command-name-to-opcode-to-arity table. The audit learns which commands exist
from the scripts' own source text (`call` nodes) and checks the number of
control constructs against the bytecode; it does not pretend to know the
semantics of a command it has not implemented. Unsupported commands become a
structured failure in the runtime, not a silent zero.

## 3. What the runtime executes

The runtime executes a **source-derived tree**, not the compiled bytes.
Reasons, in order:

1. The source is present for every `SCPT` record (2,576 of 2,576) and for the
   large majority of quest/response fragments, so nothing is invented.
2. The compiled form's argument encoding is declared per command; decoding it
   needs an arity/parameter table that no permissively licensed source
   provides. Reading the source needs the same information only to *split*
   arguments, which `tools/gameref/commands.py` supplies for the commands we
   execute, and which the parser can fall back on structurally for the rest.
3. The compiled bytes are still used as the check: a unit whose source tree and
   bytecode disagree is marked `mismatch` and is **not** executed. That is
   exactly the case the plan warns about ("source may differ from compiled
   bytes"), and it is detected rather than assumed away.

Limits, stated rather than hidden:

* A unit with bytecode but no source (1 in the shipped file) is not executed.
* A unit whose source does not parse (288 of 10,844) is not executed.
* A unit whose control flow disagrees with its bytecode (8) is not executed.
* `while` has no confirmed opcode in this corpus; a unit using one is not
  executed until the mapping is verified.
* Execution is only claimed for the commands in `tools/gameref/commands.py`
  `HOST_COMMANDS`, and only after the C registry implements them. The audit
  reports every other command as "used but not registered".
* Dialogue is the shipped `DIAL`/`INFO` data: prompts, responses, links and
  conditions. Replies with a condition function the runtime cannot evaluate are
  hidden, not guessed (89% of the selected conditions are evaluable as of this
  writing).

## 4. Obligations

No upstream code, schema or documentation was copied, so no attribution or
source-offer obligation is triggered. If that changes:

* add the pinned commit, the exact files, the licence text and the reciprocal
  obligations to this document *before* committing the code;
* keep the upstream notice in the tree, not just in a commit message;
* do not relicense this repository as a side effect of importing GPL code.

Data extracted from the user's game (FormIDs, quest stages, dialogue) is not
committed. The committed coverage report contains only counts and identifiers of
script *commands*, which are the game's API surface, not its content.
