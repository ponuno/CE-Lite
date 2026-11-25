# NPC dialogue: imported conversations, paging and persistence

Status: **implemented to D4 (host-verified)**. Canonical for the dialogue
subsystem. The real-pack/Azahar/hardware columns are tracked separately in
`docs/DIALOGUE-ACCEPTANCE.md`.

Related documents:

- `docs/GAMEPLAY.md` / `docs/formats/G6M.md` — the imported topics, replies and
  scripts this UI drives.
- `docs/SAVE.md` — the `GAMEPLAY` section that stores quest and said-once
  state.
- `docs/NPC.md` — the placed actors a conversation can start on.
- `docs/HANDOFF.md` — build IDs and the current hardware status.

---

## 1. What this is

With a G6M gameplay pack loaded, a conversation is the original one: the
speaker's INFO line, its player topic links, the reply conditions and the
begin/end result scripts all come from the pack. The runtime does not replace
the original replies with handwritten trees. The small archetype tree in
`dialogue.c` exists only as a diagnostic for a build without a pack.

| In scope | Out of scope (tracked) |
|---|---|
| Imported lines, full reply list, paging and scrolling | Voice files, lip-sync (`docs/AUDIO.md`, D7) |
| Conditions, links, continuations, begin/end scripts | HQ speaker asset (D5) |
| Said-once flags and imported quest state in CES1 | Mid-dialogue save continuation |
| Pause reason, world clock stop, result scripts while paused | Original FNV camera curves |
| One-shot dialogue camera with obstacle fallback | Background scene cache (D6) |

---

## 2. Files

| File | Role |
|---|---|
| `dialogue.h` / `dialogue.c` | Conversation state, layout, input, lower-screen renderer |
| `dialogue_camera.h` / `dialogue_camera.c` | Platform-neutral camera pose/transition math |
| `gameplay.h` / `gameplay.c` | Pack, INFO selection, conditions, scripts, quest state, GAMEPLAY payload |
| `save_gameplay.h` / `save_gameplay.c` | CES1 section framing for that payload |
| `game.c` | Area path: talk, pause, camera, save hooks |
| `world_run.c` | World path: talk, pause, camera |
| `tests/test_dialogue.c`, `tests/test_dialogue_camera.c` | Host suites |

---

## 3. Data model

```c
#define DIALOGUE_MAX_NODES 16
#define DIALOGUE_MAX_CHOICES 32
#define DIALOGUE_TEXT_MAX 512

typedef struct DialogueNode {
    char text[DIALOGUE_TEXT_MAX];   /* fallback / appended results */
    const char* external_text;      /* imported line, points into the pack */
    int choice_count;
    const char* choices[DIALOGUE_MAX_CHOICES]; /* pack strings or literals */
    int next[DIALOGUE_MAX_CHOICES];
    DialogueAction action[DIALOGUE_MAX_CHOICES];
} DialogueNode;
```

The imported line and every reply prompt are **not copied**. They point into
the resident pack, so the renderer has no per-line character limit and cannot
lose the tail of a skill check or a condition. `DIALOGUE_TEXT_MAX` only bounds
the fallback tree and caller-appended results such as a trade summary; a
truncating append sets the degraded state instead of silently cutting text.

`DIALOGUE_MAX_CHOICES` is 32 and matches `GMP_DIALOGUE_CHOICES`. The shipped
Goodsprings closure has replies with up to 17 `TCLT` links, which the previous
four-choice UI silently dropped. A pack that exceeds the ceiling raises
`REPLY LIST EXCEEDS RUNTIME LIMIT` in the footer rather than truncating.

`Dialogue` also keeps `selected` (index in the **full** list),
`choice_scroll`, `text_page`, the published visible window and the degraded
status. Selection is never stored in screen-row coordinates.

---

## 4. Layout and reading

```text
+------------------------------------------+
| SPEAKER                       3/17 TALK  |  header
+------------------------------------------+
| speaker line, wrapped; L/R pages it      |  body (7 lines when replies)
| ...                                      |
+------------------------------------------+
| ^ visible reply window over the full list|  100 px, scrolls
| > selected reply                         |
|   reply (wraps if long)                  |
| v                                        |
+------------------------------------------+
| L/R TEXT 2/3                B LEAVE      |  footer
+------------------------------------------+
```

- The body wraps with `pipboy_text_wrap()` and draws one page of
  `pipboy_text_line_height(1)` lines. Long words are split between glyphs; an
  explicit `\n` is a hard break.
- Replies are laid out as wrapped rows with variable height. The window starts
  at `choice_scroll`; moving the selection scrolls it until the selected row is
  fully visible. `^`/`v` say there are replies above/below, and the header says
  `selected+1/count`.
- Reading and confirming are separate: **L/R** page the speaker's line and
  never confirm. **A** confirms the highlighted reply (or advances a line when
  there are no replies). **B** leaves.
- The selection resets when the INFO changes, so a stale index can never choose
  a reply from the previous list. `A` chooses exactly the visible highlighted
  index.
- Consecutive response lines play in order. The reply list appears only after
  the last line is dismissed; the end script then runs once
  (`end_script_ran` guard). A second A cannot run it twice.

Not every glyph is available in the Fixedsys atlas: characters outside
32..126 render as `?`. No non-Latin parity is claimed until the font assets are
extended.

---

## 5. Errors and honesty

`gameplay_dialogue_error()` reports the last failed begin/end script
(`SCRIPT <label> FAILED`) or a rejected command. `dialogue_note_error()`
publishes it in the warning colour in the footer. The original NPC line stays
readable; the UI never claims that a result script ran when it did not. A
choice that disappeared between layout and confirmation
(`gameplay_dialogue_choose()` returns false) shows `REPLY IS NO LONGER
AVAILABLE` and rebuilds the node instead of selecting another reply.

When the pack has no greeting for the speaker, `dialogue_open()` returns false
and the caller logs `dialogue_open` failure; no fallback conversation is
fabricated.

---

## 6. Said-once semantics

An INFO with `once` is marked as said when `play_info()` starts its first line.
That matches "the line was spoken"; cancelling with B after playback does not
un-say it. The set is stored by **INFO FormID**, not by pack array index, so a
save remains meaningful if the pack is rebuilt with the same fingerprint (the
fingerprint check rejects any other pack).

---

## 7. Pause and lifecycle

A conversation uses `game_push_pause(PIPBOY_PAUSE_DIALOGUE)` through the shared
reason stack. Leaving releases only that reason; an inventory or Pip-Boy pause
underneath stays. The world clock and periodic quest scripts are gated by
`if (!paused) gameplay_tick(dt)` in both `game.c` and `world_run.c`, so time,
AI, physics and combat timers stop.

Result scripts are **not** run by that tick. They run synchronously from the
confirmed reply (`play_info` begin, `gameplay_dialogue_advance` end), so they
apply their consequences while the environment is frozen.

Exit paths handled in both game modes:

| Path | Behaviour |
|---|---|
| B / `DIALOGUE_ACTION_END` | `dialogue_close()` then pop the dialogue reason |
| End of the reply chain | `gameplay_dialogue_advance()` returns false, close |
| Scripted end / unavailable choice | honest message, close only when the pack ends it |
| Speaker dies or leaves the resident set | `dialogue_interrupt`, close and pop |
| Menu/load command | close and pop before loading |
| Player death | the death reason owns the pause; dialogue is closed by its caller path |

On every pause transition both loops reset `last`/`accum` and drop `down`/`held`
for one frame, so leaving a conversation cannot fire an A shot, re-activate the
speaker or advance the world clock by the paused duration.

**Saving inside a conversation is refused explicitly** (`SAVE UNAVAILABLE
DURING A CONVERSATION`). The complete result is saved after leaving. A
mid-dialogue save would need a continuation/script-phase section; it is not
faked by calling `dialogue_begin()` again. See `docs/SAVE.md` §10.

---

## 8. Dialogue camera

`dialogue_camera.c` computes the pose only; it never moves the player capsule
or edits the saved transform.

1. Target = speaker feet + `clamp(height * 0.88, 24, 160)` units (the same
   bounds-derived fallback works for creatures, sitting actors and actors
   without a human head bone).
2. Desired eye = the player's eye + 18 units to the right, 10 units back.
3. Yaw/pitch point at the target, pitch clamped to ±1.2 rad.
4. The pose blends over 0.35 s with smoothstep. After that the target is fixed:
   head animation or a speaker turning does not move the camera.
5. `game.c`/`world_run.c` ray-check the orbit and the eye→head line against
   static shapes and terrain once, plus a near-plane distance check. A hit, a
   missing speaker or a teleport calls `dialogue_camera_set_blocked()`: the
   normal camera is used and the conversation continues.
6. Leaving the conversation restores the normal pose immediately; there is no
   camera state to restore over a new cell.

Area and world both use it. A cell change or a scripted teleport that happens
while the conversation is open invalidates the shot (speaker lookup fails) and
falls back; it never draws the old camera through the new cell.

---

## 9. Dialogue-tier body (D5)

The world tier and the dialogue tier share the C3M key and the same cached
character pool. `character_detail.c` reads `<root>/characters_hq.idx` (CHQ1,
`docs/formats/CHQ.md`), loads the variant in `hqbudget.txt`-sized chunks, and
adopts it under `hq:<key>` only when the whole file parsed and validated. The
same `Character` is then used by the normal pose/draw path, so there is no
second gameplay actor, collider, inventory or AI.

- One HQ body is resident, pinned for the conversation; leaving the
  conversation removes it and releases its textures.
- Missing/corrupt/OOM/cancel/close all fall back to the world body; the
  conversation keeps running. A late completion cannot apply because the
  load is synchronous per frame and `generation` changes on release.
- Textures are resolved from the entry's own root, so the HQ variant can use
  512px files while the world uses 128px.
- The camera re-binds its head anchor when the HQ body becomes ready.
- The manifest carries appearance/outfit hashes. NPC outfit editing is not
  implemented, so runtime outfit invalidation is an API
  (`character_detail_invalidate`) waiting for that feature; it is not claimed.

`tools/assets/character_hq.py` builds the assets from the user's ESM/BSA. The
2026-11-15 run produced 8 Goodsprings human bodies (78,126 triangles, 4.12 MB
including 512px textures) in `build/hq-characters`; it is derived data and is
not committed.

## 10. Measurement and cache (D6)

`dialogue_metrics.c` records first-line, HQ-ready and dialogue frame times
(avg/p95/p99/worst) and the runtime logs a `dialogue_perf` event plus an
`event_log_memory("dialogue_end")` snapshot at the end of a conversation.
Hardware numbers are still pending.

The background cache is **refused** for this delivery: Citro3D exposes a raw
depth renderbuffer, not a depth texture, and `C3D_FrameBufTex()` attaches only
colour. A colour-only cache cannot prove that the speaker is occluded by
foreground geometry. The full reasoning and the conditions for revisiting it
are in `docs/DIALOGUE-CACHE.md`.

## 11. Voice (D7)

`dialogue_voice.c` maps the current INFO/response to a VOI1 manifest generated
by `tools/gameref/voice_index.py`. The platform backend streams the OGG through
OpenDSP; a new line stops the previous voice, the choice list is silent, and a
missing file/decoder/error only removes audio. The text path never depends on
the voice.

Lip-sync parity is not implemented: `.lip` files are FaceGen phoneme tracks,
C3M has no morph targets or jaw bone, and the shared head is not the FaceGen
head. No fake mouth movement is presented.

## 12. Verification


Host (`make -C platform/fnvload/tests all`):

| Suite | Checks |
|---|---:|
| `test_dialogue` (synthetic fixture + optional real pack) | 106 |
| `test_dialogue_camera` | 40 |
| `test_character_detail` | 72 |
| `test_dialogue_metrics` | 24 |
| `test_dialogue_voice` | 32 |
| `test_gameplay` (synthetic + optional real pack) | 130 |
| `test_save` (including GAMEPLAY framing/hook rejection) | 274 |

The synthetic dialogue fixture is a real G6M v2 file with three response lines,
a 691-character line and 17 player links. It verifies full text (tail marker is
present), paging, ordered response lines, scrolling to reply 17, and that A
selects that reply. The real-pack test requires the Doc Mitchell answer and the
VCG02 start; it no longer skips when the answer is absent.

Not verified: Azahar and New 3DS rendering, obstacle geometry in a real
interior, and hardware frame cost of the camera. Those are pending in
`docs/DIALOGUE-ACCEPTANCE.md`, not claimed here.
