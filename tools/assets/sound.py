#!/usr/bin/env python3
"""Extract the curated sound set from the Fallout: New Vegas archives.

The runtime plays WAV through OpenDSP, so the bank is a directory of WAV files
plus a text index.  Nothing is re-encoded: the game's own PCM WAV is already
what the DSP wants, and re-encoding would only lose quality.

Layout written under ``--out``::

    sound/<name>_<n>.wav      one file per variant
    sound/index.txt           name<TAB>count<TAB>file1,file2,...

The index is read once at start-up by ``audio_bank_load``.  A missing source
path is a warning, not an error: the archives differ between editions and a
partial bank still plays.

Usage::

    python sound.py --game "D:/.../FalloutNV.exe" --out D:/fnv-sound
    python sound.py --game ... --out ... --list
"""

from __future__ import annotations

import argparse
import os
import sys

import bsa as bsa_mod
import gamefs

# Logical name -> archive paths, in preference order.  The first entry that
# exists wins; the rest are alternates for editions that ship a different set.
BANK: dict[str, list[str]] = {
    # 10mm pistol: the weapon the slice starts with.
    "pistol_fire": [
        r"sound\fx\wpn\pistol_10mm\fire3d_dist\wpn_10mmpistolfire_3d_dist_01.wav",
        r"sound\fx\wpn\pistol_10mm\fire3d_dist\wpn_10mmpistolfire_3d_dist_02.wav",
        r"sound\fx\wpn\pistol_10mm\fire3d_dist\wpn_10mmpistolfire_3d_dist_03.wav",
    ],
    "pistol_dry": [
        r"sound\fx\wpn\pistol_10mm\wpn_pistol10mm_firedry.wav",
    ],
    "pistol_equip": [
        r"sound\fx\wpn\pistol_10mm\wpn_pistol10mm_equip.wav",
    ],
    "pistol_unequip": [
        r"sound\fx\wpn\pistol_10mm\wpn_pistol10mm_unequip.wav",
    ],
    # Footsteps, one set per surface.  The collision material picks the set.
    "step_dirt": [
        r"sound\fx\fst\dirt\walk\left\fst_dirt_walk_01.wav",
        r"sound\fx\fst\dirt\walk\left\fst_dirt_walk_02.wav",
        r"sound\fx\fst\dirt\walk\left\fst_dirt_walk_03.wav",
        r"sound\fx\fst\dirt\walk\left\fst_dirt_walk_04.wav",
    ],
    "step_wood": [
        r"sound\fx\fst\wood\run\left\fst_wood_run_01.wav",
        r"sound\fx\fst\wood\run\left\fst_wood_run_02.wav",
        r"sound\fx\fst\wood\run\left\fst_wood_run_03.wav",
    ],
    "step_metal": [
        r"sound\fx\fst\metal_solid\walk\right\fst_metal_solid_walk_04.wav",
    ],
    # UI.
    "ui_popup": [
        r"sound\fx\ui\popup\ui_popup_messagewindow.wav",
    ],
    "ui_marker": [
        r"sound\fx\ui\popup\ui_popupmapmarkeradded.wav",
    ],
}

# Variants are the entries of one logical name that all get extracted, so a
# repeated sound does not sound identical every time.
VARIANTS = {
    "pistol_fire": 3,
    "step_dirt": 4,
    "step_wood": 3,
    "step_metal": 1,
}


def _open_archives(game: str) -> gamefs.GameFiles:
    # Accept either the game folder or the executable inside it.
    if os.path.isfile(game):
        game = os.path.dirname(game)
    return gamefs.GameFiles(game, quiet=True)


def _read(files: gamefs.GameFiles, inner: str) -> bytes | None:
    try:
        data, _archive = files.read(inner)
        return data
    except (FileNotFoundError, KeyError, OSError):
        return None


def build(game: str, out_dir: str, list_only: bool = False) -> int:
    files = _open_archives(game)
    sound_dir = os.path.join(out_dir, "sound")
    if not list_only:
        os.makedirs(sound_dir, exist_ok=True)

    index_lines: list[str] = []
    written = 0
    missing = 0

    for name, paths in BANK.items():
        want = VARIANTS.get(name, 1)
        got: list[str] = []
        for inner in paths:
            if len(got) >= want:
                break
            data = _read(files, inner)
            if data is None:
                continue
            base = os.path.basename(inner.replace("\\", "/"))
            target = f"{name}_{len(got)}.wav"
            if list_only:
                print(f"{name}\t{inner}\t{len(data)}")
            else:
                with open(os.path.join(sound_dir, target), "wb") as fh:
                    fh.write(data)
                written += 1
            got.append(target)
        if not got:
            missing += 1
            print(f"warning: no source for {name}", file=sys.stderr)
            continue
        index_lines.append(f"{name}\t{len(got)}\t{','.join(got)}")

    if not list_only:
        with open(os.path.join(sound_dir, "index.txt"), "w",
                  encoding="utf-8", newline="\n") as fh:
            fh.write("\n".join(index_lines))
            fh.write("\n")
        total = sum(
            os.path.getsize(os.path.join(sound_dir, f))
            for f in os.listdir(sound_dir) if f.endswith(".wav")
        )
        print(f"sound bank: {written} files, {total} bytes, "
              f"{len(index_lines)} names, {missing} missing")
    return 0 if missing == 0 else 1


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--game", required=True,
                    help="FalloutNV.exe or the game folder")
    ap.add_argument("--out", required=True, help="output directory")
    ap.add_argument("--list", action="store_true",
                    help="print the resolved sources without writing")
    args = ap.parse_args(argv)
    return build(args.game, args.out, args.list)


if __name__ == "__main__":
    sys.exit(main())
