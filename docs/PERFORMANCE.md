# Performance: gameplay subsystem

Date: 2026-11-14. Status: **not measured in game; methodology fixed, numbers
pending.** No FPS claim is made for the script VM, quests or dialogue.

## 1. Why there are no numbers yet

The gameplay pack is not wired into `game.c`, so the VM does not run during a
frame. Measuring it inside a test harness or on the host PC would say nothing
about the New 3DS. The existing renderer/physics measurements in
`docs/OPTIMIZATION-REPORT.md` are for a different build and do not include this
work.

## 2. What can be stated from the code

| Budget | Value | Enforcement |
|---|---|---|
| Instructions per script run | 4,096 | `SCRIPT_VM_MAX_STEPS`; run stops with `SCRIPT_RUN_BUDGET` |
| Value stack | 64 | fixed array in `ScriptVm` |
| Script recursion depth | 8 | `s_depth` in `gameplay.c` |
| Pack size | <= 4 MiB | loader refuses larger |
| Quest count / stages / objectives | 32 / 512 / 256 total | loader refuses more |
| Quest-script cadence | 0.25 s while running | `gameplay_tick` |
| Saved state | stage, 64 stage bits, 32 objective bits, 64 vars per quest | fixed arrays |

The VM allocates nothing per instruction. The pack is read once into one
buffer; stages, objectives and strings point into it. The mutable state is
static. That is deliberate: a quest tick must not create heap churn on the 3DS.

## 3. Measurement plan (next stage)

Measure with the VM wired in, in this order, one A/B at a time:

1. **Idle frame, no quests running** — baseline of the same scene without the
   gameplay module.
2. **One running quest script** (VCG03) — cost of the tick, not of rendering.
3. **All Goodsprings quests running** — worst case for the tick; report
   instructions executed per tick and number of scripts run.
4. **Stage transition spike** — one `SetStage` that enables six references and
   writes variables.
5. **Save/load with quest state** — serialization cost and size.

Record for each: build id, scene/assets, NPC count, emulator settings, average
and p95/p99 frame time, worst frame, VM instructions per frame, scripts
dispatched per frame, and RAM (linear heap before/after). Keep diagnostic
builds (frametrace, forced sync) separate from the baseline.

Do not combine VM, physics and renderer timings into one number, and do not
present Azahar timings as New 3DS hardware results.

## 4. Acceptance threshold

The plan's target is 30 FPS in an ordinary Goodsprings view and 20+ in dense
places. That target was not demonstrated by this work. The gameplay module must
not consume a frame budget that makes it unreachable; if the measured tick cost
is significant, the next lever is the cadence (0.25 s) and per-quest sleeping,
not executing every script every frame.
