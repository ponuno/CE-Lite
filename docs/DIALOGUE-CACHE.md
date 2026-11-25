# Dialogue background cache: measurement and decision (D6)

Status: **implemented measurements, cache refused**, 2026-11-15. This is a
decision record, not a claim that a cached dialogue scene exists.

## 1. Why this is refused now

`docs/PLAN-dialogue-completion.md` §9 allows a documented refusal when the
backend cannot prove depth/occlusion correctness or when no benefit is
measured. Both conditions apply on this tree:

1. **No depth texture in the backend.** Citro3D's `C3D_FrameBuf` exposes a raw
   `depthBuf` plus `GPU_DEPTHBUF` (`c3d/framebuffer.h`). `C3D_FrameBufTex()`
   attaches a **colour** texture; `C3D_FrameBufDepth()` attaches a raw depth
   buffer. There is no depth-texture attachment or resolve. PICA200 cannot
   sample the depth buffer it is currently rendering into in a later pass.
2. **A colour-only cache cannot satisfy the occlusion rule.** The plan requires
   proof that the NPC does not draw over a foreground object. Caching only the
   colour image and then drawing the speaker crosses that rule: the speaker
   would appear through a wall or a pillar whenever the cached colour did not
   include the nearer geometry. A fullscreen colour quad is explicitly not
   sufficient.
3. **No hardware measurement session.** No Azahar/New 3DS run has shown the
   dialogue scene is GPU-bound enough to pay for a second colour target, its
   transfer, and the invalidation machinery. Without that measurement, adding
   the cache would be a guess with a real memory and frame-spike cost.

The correct first result is therefore the ordinary render path; the rest of D5
(dialogue camera, HQ speaker) is implemented without it.

## 2. What was measured instead

The runtime now emits a `dialogue_perf` event at the end of each conversation:

```text
event=dialogue_perf frames=... avg_ms=... p95_ms=... p99_ms=...
  worst_ms=... open_to_first=... open_to_hq=... total_ms=...
  hq_kb=... hq_tris=... hq_steps=...
```

It covers the dialogue frames only. The surrounding whole-frame CPU/GPU/RAM
numbers remain in `perf_summary` (`perf_report.c`) and the event log's
`event_log_memory("dialogue_end")` snapshot. The four comparison points from
the plan are still required on hardware:

1. normal scene;
2. paused dialogue;
3. dialogue camera;
4. HQ speaker ready.

No numbers are claimed here because no hardware run was made. Azahar results
must be labelled separately from New 3DS.

## 3. If a future backend exposes depth

The cache must not be added until all of these are true:

- colour **and** depth can be reused with a documented 3DS/PICA200 path
  (resolve, copy, or a depth texture), including MSAA and stereo;
- the speaker is excluded from the cached static pass and drawn afterwards
  with its own lighting/skinning;
- a depth test against the restored depth buffer is proven with a foreground
  occluder, not just a colour quad;
- invalidation covers camera/FOV/stereo, geometry/reference changes from
  scripts, lighting, streaming, cell change and display settings;
- the rebuild spike and peak memory are measured against a full redraw;
- the frame-time benefit is reproducible on hardware.

Until then, `docs/DIALOGUE-ACCEPTANCE.md` records D6 as measurements pending
and cache refused.
