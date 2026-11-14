# ADR 0001: a versioned gameplay pack and an IR for the original scripts

Date: 2026-11-14. Status: accepted for the Goodsprings slice.

## Context

The gameplay plan (docs/PLAN-gameplay-core.md, G0–G2) needs two things the
current runtime lacks: the game's own quest/dialogue records, and a way to run
the scripts attached to them. The converter already produces render data (F3M,
G5M, C3M, W5M); none of those formats can carry rules, and the runtime has no
script engine.

Constraints that shaped the decision:

1. The repository has no licence of its own, so GPL-3.0 code (NVForever) cannot
   be imported. See `docs/UPSTREAM-GAMEPLAY.md`.
2. FalloutNV.esm ships both the source text (`SCTX`) and the compiled bytes
   (`SCDA`) of its scripts. The compiled form's argument encoding is declared
   per command; no permissively licensed command table exists.
3. The 3DS has little memory and no room for a desktop engine, a bytecode
   verifier or a general-purpose scripting runtime.
4. A missing command must not look like success. The plan forbids silent zero
   returns and rewards granted by stubs.

## Decision

**Compile the shipped script source to a small, versioned stack IR on the PC,
and ship it in a dedicated G6M1 pack beside the render data.**

Details:

- `tools/gameref/script_source.py` parses the authored source (both full
  scripts and the bare fragments attached to quest stages and dialogue lines).
- `tools/gameref/bytecode.py` decodes `SCDA` structurally. `audit.py` compares
  the tree's control flow with the compiled unit for every script in the file;
  a unit that disagrees is not executable.
- `tools/gameref/pack.py` compiles each runnable unit to the IR in
  `platform/fnvload/script_ir.h` and writes `docs/formats/G6M.md`.
- Command names and arities come from one place: `SCRIPT_COMMAND_TABLE` in
  `platform/fnvload/script_host.h`. Python parses that header; there is no
  second table. The pack carries a fingerprint of the table so a stale pack is
  refused instead of calling the wrong commands.
- The runtime executes the IR with a fixed stack, a step budget, bounds-checked
  jumps, and a host command registry. A command with no implementation stops
  the script.

## Consequences

Good:

- No upstream code is copied; every fact is derived from the shipped files and
  is re-checkable by the audit.
- The runtime is small: one `u8` opcode, fixed operands, no allocation per
  instruction, no parser, no compiler.
- Unsupported commands and unresolved identifiers are refused at conversion
  time and listed in the pack report; at run time a world operation that is
  missing stops the script.
- The source/bytecode cross-check catches the "source differs from compiled"
  case the plan warns about (8 units in the shipped file disagree; 203 sources
  do not parse; both are reported and skipped).

Bad, and accepted for now:

- The condition evaluator supports the functions the Goodsprings dialogue
  actually uses (GetIsID, GetItemCount, GetDead, InFaction, GetIsVoiceType,
  InCell, GetStage, GetStageDone, the three objective queries and reputation);
  89% of the imported conditions are evaluable. A reply with an unevaluable
  condition is hidden (fail-closed), not guessed.
- The "said once" flag is read from INFO `DATA` byte 2 bit 0. It is a
  hypothesis from the data; the runtime honours it, but the set is not yet
  persisted in the save file.
- The greeting reply is chosen as the first passing reply in record order. The
  original selector's exact ordering/topic-priority rules are not reproduced;
  the observed conversations still resolve because their conditions are
  mutually exclusive.
- Variables owned by a *reference's* base script (`SomeRef.someVar`) are not
  imported; units that use them are refused. The Goodsprings slice's stage
  scripts only use quest variables, so this does not block it.
- The IR's integer/float coercion rules are a documented hypothesis. The audit
  and the host tests cover the values the slice uses; a broader corpus may
  reveal a different rule.
- The pack must be regenerated whenever `script_host.h` or `script_ir.h`
  changes. That is enforced by the fingerprint, not by hope.

## Alternatives considered

1. **Import NVForever's Rust VM.** Blocked by the licence, and Bevy/Rapier
   dependencies are far too large for the target even if the licence were
   resolved.
2. **Decode and execute `SCDA` directly.** Needs a per-command parameter table
   for every command; no licensed source provides one, and inferring it from
   the corpus is a research project of its own. The structural decoder is kept
   as the *check* on the source-derived tree instead.
3. **Execute the source text at run time.** Requires a parser and compiler in
   the 3DS binary for no benefit; PC-side compilation also makes the refusals
   visible in a report before anything ships.
4. **A general bytecode VM with continuations.** The plan explicitly asks for
   bounded execution and warns against saving continuations that change event
   semantics. A bounded, non-resumable stack machine is the smaller and more
   honest first step.

## Follow-ups

- Persist the dialogue "said once" set and quest state in CES1.
- Show real objectives in the Pip-Boy DATA tab (currently the imported
  objectives only produce a top-screen notification).
- A condition evaluator shared by dialogue, quest markers and AI packages
  (dialogue has one now; markers/AI are not built).
- Wire the remaining `GmpWorld` facts (factions, voice types from the actor
  record, cell/owner state) so more replies pass their conditions.
- Exercise the slice in the emulator and record a parity capture.
