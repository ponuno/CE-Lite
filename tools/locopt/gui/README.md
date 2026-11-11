# locopt GUI

Local, offline dashboard for the location optimizer.  FastAPI + uvicorn backend,
vanilla JS/CSS frontend, no Node/npm, no CDN.

```powershell
py -3.13 tools/locopt/gui.py --fixture --open
py -3.13 tools/locopt/gui.py --session build/loc/goodsprings --open
```

The server binds to `127.0.0.1` only.  `--port 0` picks a free port.  The
dashboard URL and session path are printed on startup.

## Screens

| Tab | Content |
|---|---|
| Overview | Simplification summary, operation breakdown, cut table with filters, budget bars, cell map, hotspots, protected refs |
| Candidates | Candidate cards, 2–4 comparison, before/after/diff viewer with slider and modes |
| Profiling | Frame-time chart, 1% low, worst, GPU/CPU breakdown, memory, streaming stalls, import and history |
| Agent | Timeline (scan → profile → candidates → decision → validate → apply), provider/model/confidence, hashes, approve/reject/request review |
| Validation | Hard/soft checks, failed checks, protected refs, recipe sign-off |
| Runtime | Build/baseline IDs, hardware vs estimate, apply/verify/rollback, log import |
| Recipe | Recipe JSON, build command, export links |

Keyboard: `R` refresh, `C` candidates, `P` profiling, `A` agent, `1` overview,
`Esc` close modal.

## API

```text
GET  /api/state
GET  /api/health
GET  /api/jobs
GET  /api/jobs/{id}
POST /api/jobs/{id}/cancel
POST /api/scan
POST /api/profile
POST /api/candidates
POST /api/evaluate
POST /api/validate
POST /api/apply
POST /api/verify
POST /api/rollback
POST /api/candidates/{id}/select
GET  /api/candidates/{id}
GET  /api/profiling/latest
GET  /api/profiling/history
GET  /api/profiling/snapshot/{sha256}
POST /api/profiling/import
POST /api/agent/plan
POST /api/agent/decision
GET  /api/agent/history
POST /api/recipe/approve
POST /api/recipe/reject
GET  /api/summary
GET  /api/summary/export?format=json|md
GET  /api/artifacts/{path}
GET  /api/events                 (SSE)
```

Every mutating request needs `X-Locopt-Token`, returned by `GET /api/state`
under `server.csrf_token` (or `?token=` for local tooling).  Artifact paths are
resolved under the session root with traversal checks.

## Security

- localhost only;
- CSRF token per process;
- API keys from environment variables only (`LOCOPT_API_KEY_ENV` names the
  variable); a browser payload containing `api_key` is rejected;
- remote providers receive metrics and relative IDs only; views/renders are
  stripped unless `allow_renders` is explicitly enabled for a local provider;
- no partial apply: provider failure leaves `needs_review`, and apply/verify are
  separate deterministic jobs;
- no absolute paths in recipes or provider requests.

## Fixture

`--fixture` builds `build/locopt-fixture` if it does not exist.  It contains a
synthetic Goodsprings 3x3 location, a 37-cut summary, mock AI comments (one
flagged inconsistent), renders, hardware + estimated profiling snapshots,
validation and an applied pack.  No game data is needed.

Tests: `py -3.13 -B -m unittest discover -s tools/locopt/gui/tests`.
