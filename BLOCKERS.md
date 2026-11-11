# Blockers and gated work

The fixture/vertical-slice deliverable is **not blocked**.  These items gate the
next, real-data and hardware phases.  They were not guessed through.

## 1. Real Goodsprings scan

Needs a legal local Fallout: New Vegas install (or extracted/loose data):

```powershell
py -3.13 tools/locopt/cli.py scan --game "D:/FNV" --cell Goodsprings `
    --kind area --radius 1 --out build/loc/goodsprings
```

Until then `scan_location` is exercised only by synthetic graphs and its
error path.  The reuse of `tools/assets/esm.py`/`nif.py`/`gamefs.py` follows the
existing `cell_probe.py` contract, but real counts have not been compared on
this machine.

## 2. Hardware `perf_report`

Acceptance requires measured New 3DS telemetry (`hardware-offline`).  The
archived sample is used only to calibrate/validate the cost model (±20%); it is
not a measurement of this build.  `estimated`, `azahar` and `live-dev` snapshots
are never acceptance evidence.

## 3. Runtime pack load

`locopt apply` writes a separate tree and `runtime/world.idx`.  F3M/G5M payload
bytes must come from `tools/converter/ce_convert.py` (or
`tools/assets/convert_cell.py`).  Loading the pack in Azahar and recording the
baseline is hardware-phase work.

## 4. Strip / Hoover Dam stress

The 20+ FPS / 1% low ≥15 / worst <50 ms / 30-minute soak gates require a build
and hardware session.  This run implements the deterministic location core and
the fixture UI, not the dense-Vegas tuning.

## 5. Live AI provider

No API key or provider endpoint is configured.  The path is implemented and
tested with `null`, `static` and mock responses.  A live remote run needs
`LOCOPT_PROVIDER`, `LOCOPT_MODEL`, `LOCOPT_ENDPOINT` and
`LOCOPT_API_KEY_ENV`; keys stay in the environment and never in the browser or
the repository.
