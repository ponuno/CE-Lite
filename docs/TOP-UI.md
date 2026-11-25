# Top-screen gameplay HUD

Status: **implemented for the stage-5 playable slice**, 2026-11-11.

The 3DS top screen is 400×240 logical pixels. It stays focused on the 3D world
and shows only active-gameplay information. Detailed inventory, stats, quests
and map content remain on the lower-screen Pip-Boy.

The HUD is wired into `platform/fnvload/game.c` (the playable stage-5 path)
and `platform/fnvload/world_run.c` (the M5 free-fly/world-game viewer).
`nocrosshair.txt` now hides only the crosshair; status, prompt and warnings
remain available.

---

## 1. Layer order

Rendered after the 3D pass, inside the same `C3D_FrameBegin`/`C3D_FrameEnd`:

1. optional world markers;
2. crosshair;
3. interaction prompt;
4. compact status;
5. damage and combat feedback;
6. notifications;
7. dialogue overlay;
8. fade/loading overlay;
9. debug overlay when enabled.

A modal dialogue hides the crosshair and prompt. A paused inventory/settings
screen replaces the live HUD with a dimmed world and a `PAUSED` label.

## 2. Elements

### Crosshair

The state is derived from the existing door ray (`interact_find_door`), not a
second world query. States: neutral, interactable, door, actor/NPC, hostile,
item/container, terminal, locked/unavailable. `top_ui_crosshair.c` applies a
6-frame debounce so a ray crossing two nearby objects does not flicker.

### Interaction prompt

Built from the `TopInteraction` descriptor and drawn as a single centred line
with a drop shadow, like the vanilla prompt:

```text
[A] OPEN DOOR
[A] TALK SUNSET SARSPARILLA
[A] TAKE 10MM PISTOL
[A] ACTIVATE TERMINAL
LOCKED
```

`kind`, `label`, `action`, `available` and `locked` come from the interaction
ray. `top_ui_prompt.c` only chooses the on-screen wording; it has no door logic.

### Compact status

The status follows the New Vegas HUD rather than a pair of panels:

- bottom-left: `HP` and a thin bracketed meter; bottom-right: the mirrored
  `AP` meter;
- bottom-centre: the original scrolling compass strip (`compass_cropped.dds`)
  with the centre marker above it;
- bottom-right above AP: weapon name, large current ammo, reserve and a bullet
  icon;
- left side: a short `DISCOVERED <location>` banner when the location changes;
- top-centre: `HIDDEN` + the stealth eye while crouched;
- radiation/effects sit above the HP meter; critical health blinks
  `CRITICAL`. Per-frame clock/location text is deliberately absent: the
  vanilla HUD only announces discoveries.

All text is the original Monofonto Large bitmap face; icons are the original
white HUD sprites tinted amber. See `docs/UI-ASSETS.md`.

### Damage feedback

`top_ui_feedback.c` keeps a bounded (8) list of `TopDamageEvent`s. Each event
is drawn as a short screen-edge line and square toward the source; the angle is
`world_angle - camera_yaw`, wrapped to `[-pi, pi]`. Critical damage is red,
radiation is amber. Events expire after 45 frames.

### Notifications

A bounded (8) queue separate from the Pip-Boy list. Notifications expire by
frame count, are right-aligned below the ammo panel (away from the crosshair)
and never block gameplay. Push events with:

```c
top_ui_notify("DOOR LOCKED", color, 90);
```

Current sources: location discovery, interior/wasteland transition, locked
door, low health, out of ammo, radiation warning, weapon condition low.

### Dialogue overlay

`top_ui_dialogue.c` shows a speaker name, up to two wrapped lines, up to four
response choices, a visible focus highlight and `A SELECT / B BACK`. Opening a
dialogue pushes `PIPBOY_PAUSE_DIALOGUE` (alias `GAME_PAUSE_DIALOGUE`); closing
pops it. `pause_world=false` is supported for future ambient dialogue.

The demo conversation is opt-in:

```text
sdmc:/3ds/fnv/dialogue.txt
```

When this file exists, `game.c` opens a two-node test dialogue at start-up.
D-pad up/down moves the focus, A confirms, B closes.

### Frame-rate readout

`top_ui_fps.c` draws a single small number in the top-left corner (`6, 4`,
scale 1) with a black drop shadow and no panel. It is a diagnostic overlay, not
a vanilla HUD element, so it is always on and never enters the notification
queue.

The value is an exponential moving average of the real frame delta, fed from
`top_ui_update(dt, frame)`:

```text
s_fps += (1/dt - s_fps) * 0.1
```

Weight `0.1` settles in about a third of a second at 30 fps: fast enough to
show a real drop, slow enough not to flicker between adjacent integers. Two
inputs are ignored so the readout stays honest:

- `dt <= 0` — a paused frame, which would otherwise drag the average to zero;
- `dt > 0.5 s` — a load hitch, which would otherwise pin the readout at 2 for a
  second after every cell transition.

`top_ui_fps_value()` returns the rounded integer that is actually drawn, and 0
before the first sample, so nothing appears during the loading screens. The
crouch indicator in `top_ui_status.c` starts at `TOP_UI_FPS_X + TOP_UI_FPS_W`
so it never draws underneath the number.

### World markers

`top_ui_markers.c` projects up to 24 markers with the active camera (55° vertical
FOV, 400×240 aspect). Markers behind the camera or past 6000 units are skipped;
off-screen markers are clamped to a safe-rectangle edge and drawn as arrows.
`game.c` rebuilds door markers when a scene loads. `occlusion_test` is reserved:
stage 5 has no depth readback, so those markers are drawn at reduced alpha.

## 3. Theme

`TopUiTheme` is the only place that knows HUD colours:

```c
typedef struct TopUiTheme {
    u32 primary;
    u32 primary_bright;
    u32 secondary;
    u32 warning;
    u32 critical;
    u32 hostile;
    u32 friendly;
    u32 panel;
    u8  panel_alpha;
    u32 text_dim;
} TopUiTheme;
```

New Vegas keeps the HUD amber even when the Pip-Boy screen is green, so the
default HUD palette is the amber one and `top_ui_theme_apply_pipboy()` no
longer copies the lower-screen palette. An explicit `top_ui_theme_set()` still
overrides it. The theme also has a versioned text serialization (`TOPUI 1`)
used by tests and future per-screen settings.

## 4. Pause and input

The top UI has no pause boolean. It calls the shared stack in `game_pause.h`:

| State | World | Top screen | Bottom screen |
|---|---|---|---|
| Live | running | gameplay HUD | live Pip-Boy |
| Inventory | paused | dimmed frozen world + `PAUSED` | inventory |
| Settings | paused | dimmed frozen world + `PAUSED` | settings |
| Dialogue | paused by default | dialogue overlay | live/data/dialogue |
| Transition | loading | `LOADING` bar | previous frame |

Live mode leaves gameplay input with `player_update`; A still activates the
current door. Dialogue consumes D-pad/A/B and the same key press is blocked from
the Pip-Boy and from gameplay. The key that closes a modal (B) is zeroed for the
rest of that frame, so it cannot leak into a jump or door activation.

## 5. Rendering

The HUD uses the existing F3M shader with an orthographic projection and a
constant TEV colour. It does **not** create a citro2d screen target: the
stage-5 world does not have that VRAM budget.

- `f3m_ui_begin()` sets `Mtx_OrthoTilt` (the same quarter-turn as
  `Mtx_PerspTilt`, so the logical 400×240 axes line up with the world's
  physical axes), identity model-view, no depth, no cull, alpha blending, fog
  off and TEV stage 0 = constant colour.
- `f3m_ui_quad()`/`f3m_ui_tri()` append compact 28-byte vertices (position, UV,
  packed normal, packed tangent) to a linear-memory batch.
- The batch holds 1024 elements and up to 96 colour runs. Each run becomes one
  `C3D_DrawArrays` call, so the vertex buffer is never overwritten while the
  GPU may still read it.
- Text reuses `pipboy_font_data.h` (3×5 glyphs) drawn as horizontal runs.
- Nothing allocates per frame. The only allocation is the 172 KiB batch in
  `f3m_gpu_init()`; it is freed in `f3m_gpu_shutdown()`.

## 6. Module map (`platform/fnvload`)

| File | Responsibility |
|---|---|
| `top_ui.h/.c` | snapshot ownership, HUD state, frame composition, metrics |
| `top_ui_types.h` | interaction, damage, marker, snapshot and metric types |
| `top_ui_theme.h/.c` | palette, Pip-Boy derivation, serialization |
| `top_ui_draw.h/.c` | 2D primitives into the F3M UI batch |
| `top_ui_text.h/.c` | bitmap text, wrapping and clipping |
| `top_ui_crosshair.h/.c` | crosshair states and debounce |
| `top_ui_prompt.h/.c` | interaction prompt text |
| `top_ui_feedback.h/.c` | notification queue, damage events and drawing |
| `top_ui_status.h/.c` | compact HP/AP/ammo/radiation/effect status |
| `top_ui_markers.h/.c` | marker projection, clamping and drawing |
| `top_ui_dialogue.h/.c` | dialogue state, pause integration and overlay |
| `top_ui_fps.h/.c` | smoothed frame-rate readout in the top-left corner |
| `top_ui_assets.h/.c` | procedural icons (atlas fallback) |
| `top_ui_assets.manifest` | converted-atlas slot contract and source names |

## 7. Metrics and debug switches

Every 300 frames `game.c` logs:

```text
topui: overlay 0 update 8 us draw 412 us quads 318 glyphs 146 markers 5/12 notify 1 alloc 0
```

`top_ui_metrics()` exposes the same values. The Pip-Boy `DEBUG HUD` setting also
enables the top-screen debug panel.

| Switch | Effect |
|---|---|
| `sdmc:/3ds/fnv/dialogue.txt` | open the two-node demo dialogue at start-up |
| `sdmc:/3ds/fnv/damage.txt` | inject damage/radiation events every 180 frames |
| Pip-Boy `DEBUG HUD` | top-left UI timing, quad, glyph, marker and overlay counters |

## 8. Tests

```bash
make -C platform/fnvload/tests run
```

Results: **154 Pip-Boy checks + 155 top-UI checks, 0 failed**.

Top-UI coverage:

- crosshair state mapping and debounce;
- prompt generation for door/actor/item/terminal/locked/unavailable;
- damage direction conversion and expiry;
- notification ordering, bounded capacity and expiry;
- text wrapping, hard-breaking and clipping widths;
- marker projection, distance limit, off-screen detection and edge clamping;
- marker count limit;
- dialogue focus, confirm/close and pause push/pop;
- non-pausing dialogue;
- theme serialization round-trip and malformed input rejection;
- snapshot string/interaction copying into UI-owned storage;
- status colour thresholds;
- fade clamp, draw paths, metrics and warning throttling;
- frame-rate averaging: first sample, convergence, paused/hitch rejection,
  and the two glyphs the readout adds to the draw batch.

All top-UI modules and `game.c` were also compiled with devkitARM 15.2.0
(`-Wall -Wextra`) without warnings.

## 9. Known limitations

- The converted original UI atlas is not emitted by the conversion pipeline yet.
  The renderer uses procedural fallbacks described by `top_ui_assets.manifest`;
  replacing them only touches `top_ui_assets.c`.
- Player gunplay, item pickup and the runtime inventory now drive the status
  and hit marker (`docs/CHARACTER-CONTROLS.md`). Actor combat AI and quest
  logic remain outside this slice; the demo dialogue stays an opt-in hook.
- `occlusion_test` is stored but not evaluated; there is no depth readback in
  stage 5.
- The 30-minute Goodsprings hardware soak and the New 3DS/Old 3DS frame-time
  comparison still need to be run on hardware; the host tests and devkitARM
  compile are the checks performed here.
