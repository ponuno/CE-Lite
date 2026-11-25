# Audio

Status: **implemented**, 2026-11-12. OpenDSP-backed, one-shots verified in the
emulator with the DSP disabled; the OpenDSP firmware path is untested on
hardware from this session.

---

## 1. What exists

| Layer | File | Responsibility |
|---|---|---|
| Pure logic | `audio_mix.c` / `audio_mix.h` | WAV header parse, distance attenuation, pan law, voice stealing |
| DSP backend | `audio.c` / `audio.h` | OpenDSP init, clip loading, ndsp channels, streaming, reverb |
| Bank builder | `tools/assets/sound.py` | Extracts the curated WAV set from the BSA archives |
| Tests | `tests/test_audio.c` | 162 checks over the pure layer |

`audio_mix.c` has no libctru dependency, so the host tests cover the parts where
a mistake is silent: a wrong attenuation curve or a wrong pan sign is not a
crash, it is a sound that feels off.

---

## 2. Two playback paths

**One-shots** (gunfire, footsteps, UI) are decoded into linear memory once at
start-up and replayed on an ndsp channel. A shot costs a channel setup, not an
SD read.

**Streams** (music, voice lines) go through OpenDSP's streaming decoders, which
handle WAV, Ogg Vorbis, Opus and MP3 on the DSP. The ARM11 only pumps the ring.

The DSP does the mixing, so the ARM11 cost is one channel setup per sound and
one listener update per frame.

---

## 3. Voice policy

24 voices, one per ndsp channel. `audio_voice_pick` prefers, in order:

1. a free voice;
2. the oldest unpinned voice on the same bus;
3. the oldest unpinned voice overall.

Music and ambience are pinned and never stolen. When every voice is pinned the
sound is dropped rather than cutting the music.

Buses: `SFX`, `UI`, `VOICE`, `AMBIENCE`, `MUSIC`. Each has a gain applied at
play time; the defaults are 1.0, 0.8, 1.0, 0.5, 0.7.

---

## 4. Spatialisation

`audio_attenuation` is a 1/x rolloff normalised so it is exactly 1 at
`AUDIO_NEAR_DIST` (96 units) and exactly 0 at `AUDIO_FAR_DIST` (2400 units). A
plain 1/x never reaches zero, which leaves distant gunfire audible across the
whole cell.

`audio_pan` is a constant-power law: `left^2 + right^2 == 1` at every angle. The
right vector for a yaw that turns towards +Y is `(sin(yaw), -cos(yaw))`, which
matches `player.c`. A source directly behind the listener is centred, not
hard-panned.

---

## 5. Sound bank

`tools/assets/sound.py` writes:

```
sound/<name>_<n>.wav      one file per variant
sound/index.txt           name<TAB>count<TAB>file1,file2,...
```

The runtime reads `index.txt` once in `audio_init` and loads every clip it
names. Variants are picked with an LCG so a repeated shot does not sound
identical every time, and the choice is deterministic for a given run.

```bash
python tools/assets/sound.py \
    --game "D:/.../FalloutNV.exe" --out D:/fnv-sound
```

Copy `D:/fnv-sound/sound` to `sdmc:/3ds/fnv/sound`.

Current bank: 16 files, 979 KB, 9 names.

| Name | Variants | Use |
|---|---:|---|
| `pistol_fire` | 3 | 10mm shot |
| `pistol_dry` | 1 | empty clip |
| `pistol_equip` | 1 | weapon drawn |
| `pistol_unequip` | 1 | weapon holstered |
| `step_dirt` | 4 | footstep on dirt |
| `step_wood` | 3 | footstep on wood |
| `step_metal` | 1 | footstep on metal |
| `ui_popup` | 1 | objective complete |
| `ui_marker` | 1 | map marker |

The game's own WAV is PCM 16-bit mono 48 kHz, which the DSP plays directly. The
bank is not re-encoded: re-encoding would only lose quality.

---

## 6. Wiring

| Event | Sound | Bus |
|---|---|---|
| Weapon fire | `pistol_fire` | SFX |
| Empty clip | `pistol_dry` | SFX |
| Weapon drawn / holstered | `pistol_equip` / `pistol_unequip` | SFX |
| Footstep | `step_dirt` | SFX |
| Objective complete | `ui_popup` | UI |

Footsteps fire once per stride of horizontal travel while grounded: 40 units
walking, 56 units sprinting. The cadence follows the movement instead of a fixed
timer, so it stays in step when the frame rate drops.

---

## 7. OpenDSP

Vendored at `third_party/opendsp` (BSD 2-Clause, upstream commit `f115ee7`).
`opendspInit()` replaces `ndspInit()`; the library carries its own DSP firmware,
so no `dspfirm.cdc` dump is needed.

Features used:

| Feature | Where |
|---|---|
| 24 voices | `AUDIO_CHANNELS` |
| PCM8/PCM16 | `voice_start` picks the ndsp format from the WAV header |
| Linear interpolation | `ndspChnSetInterp` |
| Reverb on aux bus 0 | `audio_set_space` |
| Streaming decoders | `audio_music`, `audio_voice` |
| `opendspGetStats` | `audio_stats`, logged every 60 frames |

Features available but not yet wired: delay, per-voice filters, capture, sleep
and wake, MSU-1, AAC.

### 7.1 Emulator limitation

Azahar has no DSP firmware (`LLE\DSP=false`, and `ndspInit` fails with
`0xD880A7FA`). `opendspInit` loads its own image and reports success, but
`opendspGetCapabilities` comes back without `OPENDSP_CAP_FIRMWARE`, and the next
DSP command blocks the emulated CPU.

Two guards handle this:

- `audio_init` checks `OPENDSP_CAP_FIRMWARE` after the caps query. When it is
  absent it calls `opendspExit()` and returns false, so the frame loop never
  issues another DSP command.
- `fnv/audio.txt` containing `off` skips the subsystem entirely. Emulator runs
  use it; the console build leaves the file absent.

The one-shot path is therefore **not verified in the emulator**. It needs a run
on hardware.

---

## 8. Limits

| Limit | Value | Where |
|---|---:|---|
| Voices | 24 | `AUDIO_MAX_VOICES` |
| Clips | 96 | `AUDIO_MAX_CLIPS` |
| Bank names | 32 | `AUDIO_BANK_NAMES` |
| Variants per name | 8 | `AUDIO_BANK_VARIANTS` |
| Stream channels | 2 | `AUDIO_STREAM_CHANNELS` |
| Near / far distance | 96 / 2400 units | `AUDIO_NEAR_DIST`, `AUDIO_FAR_DIST` |

Out of scope: `.xwm` (unsupported by OpenDSP, needs an offline conversion),
facial animation, lip sync, occlusion, and Doppler.

## 8.1 Dialogue voice (D7)

The voice files are OGG inside `Fallout - Voices1.bsa`; the archive also ships
a `.lip` file per line. The names end in `_<INFO FormID>_<response>.ogg`, so a
manifest can be built without re-reading the ESM dialogue:

```powershell
python tools/gameref/voice_index.py `
    --pack build/g0/gameplay.g6m `
    --esm "D:/.../Data/FalloutNV.esm" `
    --data "D:/.../Data" `
    --out build/voice --extract
```

`voice_index.py` parses the VTYP names, keeps only lines whose speaker voice
type matches the directory, and writes `voice.idx` (`VOI1`) plus
`voice/<plugin>/<voice type>/*.ogg`. The runtime reads the manifest once and
uses `audio_voice()` (OpenDSP streaming). `dialogue.c` calls the voice hook when
a new response line becomes visible and stops it when the line is dismissed,
the choice list appears, or the conversation closes.

Failure policy: a missing manifest, a missing OGG, an unavailable OpenDSP
decoder or a playback error makes the line **silent**; text, paging and
choices are unaffected. The same line is not restarted every frame.

Not implemented: lip-sync parity. The `.lip` files are FaceGen phoneme/morph
tracks; C3M carries no morph targets, the shared `headhuman.nif` is not the
FaceGen head, and the extracted Goodsprings skeletons have no jaw bone. A
volume-driven mouth would therefore be a visible fake; it is not claimed.
`voice_index.py` does not extract `.lip` files.


---

## 9. Tests

```bash
make -C platform/fnvload/tests run
```

`test_audio` covers:

- WAV parse: PCM 8/16 accepted, IMA ADPCM and 24-bit rejected, non-RIFF
  rejected, truncated header rejected, an over-long data chunk clamped rather
  than trusted;
- attenuation: 1 at near, 0 at far, monotonic between, degenerate range;
- pan: centre, left, right, a 90-degree turn, constant power at every angle, a
  source on top of the listener;
- voice pick: free first, then oldest on the bus, then oldest overall, pinned
  never stolen, nothing to take;
- voice finished: length, looping, unknown length, free voice.
