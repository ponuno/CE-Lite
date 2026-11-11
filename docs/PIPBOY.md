# Pip-Boy lower screen

Status: implemented for the stage-5 slice, 2026-11-11.

The 3DS lower screen is a permanent, live Pip-Boy device. During normal play
the world keeps simulating on the top screen while the lower screen updates in
real time. Only the inventory and settings screens pause the simulation; they
push an explicit pause reason instead of flipping a boolean. The top-screen
gameplay HUD is documented separately in `docs/TOP-UI.md`; it shares this pause
stack and never duplicates the Pip-Boy content.

## 1. Modes

| Mode | Top screen | Simulation | Lower screen |
|---|---|---|---|
| Live | 3D world | running | live STAT/ITEMS/DATA/MAP |
| Inventory | frozen | paused (`PIPBOY_PAUSE_INVENTORY`) | full-screen ITEMS modal |
| Settings | frozen | paused (`PIPBOY_PAUSE_SETTINGS`) | full-screen SETTINGS modal |

`START` toggles settings. From the inventory it pushes settings on top, so the
pause stack holds both reasons; closing settings returns to the inventory and
closing that returns to the exact live tab that was selected before.

## 2. Layout (320x240)

```text
LVL 1  HP 100/100  AP 50/100  XP 0/100   status strip (20 px)
----------------------------------------
STATS
HP 100/100  [meter]
AP  50/100  [meter]
XP   0/100  [meter]
RAD 12      [meter]          (Vault Boy)
CND 87%     [meter]
----------------------------------------
SPECIAL  S5 P5 E5 C5 I5 A5 L5
EFFECTS  WELL RESTED             SIM
----------------------------------------
        STAT   ITEMS   DATA   MAP      tab strip (22 px)
L/R TABS   START SETTINGS   TOUCH     hint strip (14 px)
```

This is the Pip-Boy 3000 page rather than a desktop panel: a flat green
screen, thin separators, the original Fixedsys face (about 10 px caps) and the
white icon set from `PipboyImages_Small`. `STATS` and `ITEMS` titles use the
same face at 2x. The modal inventory/settings screens keep the status strip
and replace the tab strip with their title/action rows.

The selected tab is bright with a short underline; the unselected tabs are
dim. There are no filled tab boxes. See `docs/UI-ASSETS.md` for the asset
pipeline.

## 3. Module map (`platform/fnvload`)

| File | Responsibility |
|---|---|
| `pipboy.h/.c` | mode machine, input routing, snapshot ownership, notifications, frame composition, metrics |
| `pipboy_state.h/.c` | tabs, modal stack, pause-reason push/pop |
| `pipboy_input.h/.c` | hit testing, focus movement, layout rects, configurable actions |
| `pipboy_theme.h/.c` | palette object (green/amber/blue) |
| `pipboy_text.h/.c` | original Fixedsys alpha atlas, wrapping/clipping |
| `ui_assets.h`, `ui_font_data.c` | generated font metrics + alpha atlases |
| `pipboy_draw.h/.c` | software 2D primitives into the linear BGR8 framebuffer, bars, scanlines, focus brackets |
| `pipboy_assets.h/.c` | original icon atlas plus a few vector utility marks |
| `pipboy_notify.h/.c` | bounded notification queue |
| `pipboy_settings.h/.c` | defaults, versioned persistence, settings screen |
| `pipboy_inventory.h/.c` | inventory provider vtable + placeholder items, sorting/filtering |
| `pipboy_items.h/.c` | ITEMS modal |
| `pipboy_stat.h/.c` | STAT tab |
| `pipboy_data.h/.c` | DATA tab (quests, log, locations, stats) |
| `pipboy_map.h/.c` | MAP tab (world/screen conversion, pan, zoom, markers) |
| `game_pause.h/.c` | explicit pause reason stack |
| `game_state.h/.c` | gameplay -> snapshot adapter, clock, warnings, markers |

`hud.c` is now a compatibility shim: `hud_update()` only feeds the optional
debug overlay, and `hud_init()` is a no-op because `pipboy_init()` must run
after `f3m_gpu_init()`.

## 4. Controls

Live mode keeps gameplay input intact. The UI uses `L`/`R` for tabs, `START`
for settings, and the touchscreen for direct selection. `A/B/X/Y` and the
D-pad remain gameplay controls (door, jump, crouch, run, look).

Modal screens use the configurable UI bindings:

| Action | Default |
|---|---|
| select/confirm | A |
| back/close | B |
| filter | X |
| favorite | Y |
| focus | D-pad |
| previous/next category | L / R |
| settings | START |

Every binding can be changed in `SETTINGS -> INPUT MAP`; duplicate bindings are
swapped so no action becomes unreachable. `START` and `SELECT` are reserved.

Touch targets are large: tabs are 80x26, list rows 21 px high, action buttons
20 px high, and the map has explicit `+`, `-` and center buttons. Pinch gestures
are not used.

## 5. Pause contract

`game_pause.h` exposes:

```c
bool game_is_paused(void);
PipBoyPauseReason game_pause_reason(void);
void game_push_pause(PipBoyPauseReason reason);
void game_pop_pause(PipBoyPauseReason reason);
```

The implementation is a bounded stack. Pushing the same reason twice needs two
pops; popping removes the top-most matching reason and leaves the others in
order. `game.c` and `world_run.c` skip player updates, door interaction,
streaming and timers while paused, but keep rendering the frozen world and the
Pip-Boy. The fixed-step accumulator is reset on resume so a long pause cannot
produce a large gravity step.

## 6. Snapshot and data ownership

`PipBoySnapshot` carries the fields from the implementation prompt plus the
extended values used by the richer screens (weapon/ammo names, SPECIAL, world
position/yaw, cell grid, map markers). `pipboy_set_snapshot()` copies strings,
effects and markers into UI-owned storage, so a world transition can free the
gameplay data immediately after the call.

`game_state.c` builds the snapshot. The stage-5 slice now has a runtime item
catalog, combat state and inventory provider (`item.c`, `combat.c`,
`inventory_runtime.c`; see `docs/CHARACTER-CONTROLS.md`). Ammo, weapon name,
weapon condition, location and position are real gameplay values. HP/AP/XP and
SPECIAL are still simplified: the clock advances, position/location/cell
update, distance and door counters grow, and warnings are threshold-driven.

The inventory is accessed only through `PipBoyInventoryOps`:

```c
int (*count)(int category);
const PipBoyItem* (*get)(int category, int index);
bool (*equip)(u32 id);
bool (*drop)(u32 id);
bool (*toggle_favorite)(u32 id);
```

`pipboy_inventory_placeholder()` supplies a small demo set until the gameplay
inventory exists. The UI labels it `DEMO` and never reaches into `player.c`.

## 7. Settings persistence

File: `sdmc:/3ds/fnv/pipboy.cfg` (separate from save games).

```text
PIPBOY 1
theme=0
scanlines=1
flicker=1
debug=0
master=80
music=70
effects=80
sensitivity=1.00
invert_y=0
default_tab=0
map_zoom=5
bind_select=1
bind_back=2
...
```

The header version is strict. Unknown keys are ignored, out-of-range values are
clamped, and a malformed header or duplicate/zero input bindings fall back to
defaults. Writes go to `pipboy.cfg.tmp` and are renamed into place. The file is
written on settings close/reset, never per frame.

Settings include master/music/effects volume placeholders, look sensitivity,
invert Y, theme, scanlines, flicker, debug HUD, default tab, map zoom and the
input map. Sensitivity and invert Y are applied to `player_update()`.

## 8. Rendering and performance

- The lower screen is rasterised directly into the linear BGR8 bottom
  framebuffer. citro2d's `C2D_CreateScreenTarget()` would allocate a 240x320
  RGBA8 colour buffer plus a depth buffer in VRAM (~450 KiB); the stage-5
  world does not have that much VRAM left. The software path costs no VRAM and
  no GPU time.
- The framebuffer is stored rotated: logical `(x,y)` maps to
  `fb[(x * 240 + (239 - y)) * 3]` with bytes B,G,R. Alpha < 255 blends with
  the destination (scanlines, flicker).
- The font is the original Fixedsys alpha atlas, blitted as one mask per
  glyph.  It needs no VRAM on the lower screen and no per-frame allocation.
- Icons, frames, bars, scanlines and focus brackets are solid rectangles; the
  whole screen is one clear plus a few thousand small fills.
- The top screen freezes while a modal is open (simulation is paused); the UI
  does not touch the 3D render target.
- Scanlines and flicker can be disabled in settings; the interface remains
  fully usable with all effects off.
- The notification queue is bounded at 8; the inventory view is bounded at 64.

Metrics are logged every 300 frames:

```text
pipboy: tab 0 mode 0 paused 0 update 41 us draw 612 us glyphs 214 rects 487 notify 1
```

`pipboy_metrics()` exposes the same values for the debug overlay.

## 9. Debug switches

| Switch | Effect |
|---|---|
| `pipboy.cfg` | persisted settings |
| `SETTINGS -> DEBUG HUD` | overlay with position, cell, resident cells, FPS, linear free and UI timings |
| `SETTINGS -> SCANLINES` | scanline overlay |
| `SETTINGS -> FLICKER` | occasional dim frame and noise dots |

The old `L` debug toggle was replaced by `L/R` tab switching; the debug overlay
is now a persisted setting.

## 10. Tests

Host unit tests cover the platform-neutral logic:

```bash
make -C platform/fnvload/tests run
```

Current result: **152 checks, 0 failed**. Coverage:

- hit testing and tab/action rects;
- focus movement, grid movement and scroll-into-view;
- tab switching and wrapping;
- modal push/pop, duplicate opens and live-tab restore;
- nested pause reasons, duplicate pushes and no-op pops;
- settings round-trip, malformed header, clamping and binding repair;
- notification ordering and expiration;
- inventory filtering/sorting through the provider vtable;
- map world/screen conversion, pan and zoom clamps;
- snapshot building, markers and clock advancement;
- software framebuffer mapping, BGR byte order, clipping and alpha blending.

The target modules were also compiled with devkitARM 15.2.0
(`-Wall -Wextra`) without warnings. A full `fnvload` link still requires the
external `obj/`, `inputs/`, `fnv_data.o`, EXE and `units.json`.

## 11. Known limitations

- HP/AP/XP/SPECIAL and the item/quest data are placeholders until gameplay
  systems provide real values; they are clearly marked `SIM`/`DEMO`.
- DATA quest detail is an in-place panel, not a separate modal, so the first
  release keeps the "only inventory and settings pause" rule.
- The map shows the current scene's doors and nearby world cells; discovered
  locations are tracked per cell, not from the ESM map markers.
- The top screen freezes while a modal is open; the top-screen HUD pass
  (`docs/TOP-UI.md`) now dims it and shows `PAUSED`, so the freeze reads as a
  deliberate modal state.
- The bottom framebuffer is single-buffered (the console HUD was too), so a
  fast redraw can show a faint tearing seam. The UI is redrawn right after
  VBlank, which keeps it small in practice.
- Audio settings are persisted but there is no audio system yet.
- The 30-minute hardware soak and the Azahar/New 3DS measurements still need to
  be run; the host tests and devkitARM compile are the checks performed here.
