#!/usr/bin/env python3
r"""Build the dialogue voice manifest (VOI1) from the shipped voice archives.

Fallout: New Vegas stores one OGG per response line:

    sound\voice\falloutnv.esm\<voice type>\<quest>_<topic>_<INFO FormID>_<n>.ogg

The topic/quest text in the name is not needed: the INFO FormID and the
1-based response number identify the line, and the ``<voice type>`` directory
is matched against the speaker's VTYP record.  This tool parses the pack, the
VTYP names in the ESM, and the voice BSAs, then writes:

    voice.idx                 # VOI1, read by dialogue_voice.c
    voice/<voice type>/...    # only with --extract

The output is derived from the user's game files.  Never commit it.

    python tools/gameref/voice_index.py \
        --pack build/g0/gameplay.g6m \
        --esm "D:/.../Data/FalloutNV.esm" \
        --data "D:/.../Fallout New Vegas enplczru/Data" \
        --out build/voice --extract
"""

from __future__ import annotations

import argparse
import json
import os
import re
import struct
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "assets"))
import bsa as bsa_mod  # noqa: E402

VOI_MAGIC = b"VOI1"
VOI_VERSION = 1
VOI_HEADER = struct.Struct("<4sHH")
VOI_ROW = struct.Struct("<IHH")

VOICE_RE = re.compile(r"_([0-9a-fA-F]{8})_(\d+)\.ogg$")


def _read_g6m(path: str):
    """Return (responses per INFO, speaker base per INFO, VTYP per base)."""
    data = open(path, "rb").read()
    if len(data) < 40 or data[:4] != b"G6M1":
        raise ValueError(f"{path}: not a G6M1 pack")
    version, _flags, nstr, nform, nunit, nquest, ntopic, _ncmd, _hash = (
        struct.unpack_from("<9I", data, 4))
    if version != 2:
        raise ValueError(f"{path}: unsupported G6M version {version}")
    o = 40
    strings = []
    for _ in range(nstr):
        n, = struct.unpack_from("<H", data, o)
        o += 2
        strings.append(data[o:o + n].decode("latin-1"))
        o += n + 1
    speaker_voice: dict[int, int] = {}
    for _ in range(nform):
        form, _sig, _edid, _name, voice = struct.unpack_from("<I4sIII", data, o)
        o += 20
        if voice:
            speaker_voice[form] = voice
    for _ in range(nunit):
        _uid, _lc, _fl, cs, _label = struct.unpack_from("<IHHII", data, o)
        o += 16 + cs
    for _ in range(nquest):
        _form, _name, _qf, _rsv, _pri, _suid = struct.unpack_from(
            "<IIBBHI", data, o)
        o += 16
        sc, = struct.unpack_from("<H", data, o)
        o += 2
        for _ in range(sc):
            _idx, _sfl, _srsv, _log, _ssu, scc = struct.unpack_from(
                "<HBBIIH", data, o)
            o += 14 + 28 * scc
        oc, = struct.unpack_from("<H", data, o)
        o += 2
        for _ in range(oc):
            _idx, _txt, tc = struct.unpack_from("<IIH", data, o)
            o += 10 + 4 * tc
            cc, = struct.unpack_from("<H", data, o)
            o += 2 + 28 * cc
    infos: dict[int, tuple[int, int]] = {}
    for _ in range(ntopic):
        _form, _prompt, _pri, _ty, _fl, ic = struct.unpack_from(
            "<IIfBBH", data, o)
        o += 16
        for _ in range(ic):
            form, _topic, speaker, _quest, _once, _rsv, rc = (
                struct.unpack_from("<IIIIBBH", data, o))
            o += 20
            o += 4 * rc
            cc, = struct.unpack_from("<H", data, o)
            o += 2 + 28 * cc
            lc, = struct.unpack_from("<H", data, o)
            o += 2 + 4 * lc
            nc, = struct.unpack_from("<H", data, o)
            o += 2 + 4 * nc + 8
            infos[form] = (rc, speaker)
    if o != len(data):
        raise ValueError(f"{path}: dialogue parse ended at {o}, "
                         f"file is {len(data)}")
    return infos, speaker_voice


def _read_vtyp_names(esm_path: str) -> dict[int, str]:
    """Scan the ESM for VTYP record headers and their EDID.

    The generic ESM index skips voice-type records, but the record layout is
    simple: header[24] + EDID subrecord.  A false positive (a VTYP subrecord
    inside an NPC) has a size that does not fit a small EDID record and is
    rejected by the bounds check.
    """
    data = open(esm_path, "rb").read()
    needle = b"VTYP"
    names: dict[int, str] = {}
    pos = 0
    while True:
        i = data.find(needle, pos)
        if i < 0:
            break
        pos = i + 4
        if i + 24 > len(data):
            break
        size, _flags, form = struct.unpack_from("<III", data, i + 4)
        if not (0 < size < 4096 and form):
            continue
        payload = data[i + 24:i + 24 + size]
        if len(payload) < 6 or payload[:4] != b"EDID":
            continue
        length, = struct.unpack_from("<H", payload, 4)
        if length == 0 or 6 + length > len(payload):
            continue
        name = payload[6:6 + length].split(b"\0")[0].decode("latin-1")
        if name:
            names[form] = name
    return names


def _voice_archives(data_dir: str) -> list[str]:
    out = []
    for name in sorted(os.listdir(data_dir)):
        lower = name.lower()
        if lower.endswith(".bsa") and "voices" in lower:
            out.append(os.path.join(data_dir, name))
    return out


def _voice_type_of(path: str) -> str:
    parts = path.replace("\\", "/").split("/")
    # sound/voice/<plugin>/<voice type>/<file>
    return parts[3].lower() if len(parts) >= 5 else ""


def _strip_voice_prefix(path: str) -> str:
    normal = path.replace("\\", "/")
    marker = "/voice/"
    index = normal.lower().find(marker)
    if index >= 0:
        return normal[index + len(marker):]
    return normal


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Build the dialogue voice manifest.")
    ap.add_argument("--pack", required=True, help="gameplay.g6m")
    ap.add_argument("--esm", default=None,
                    help="FalloutNV.esm (enables VTYP voice-type matching)")
    ap.add_argument("--data", required=True,
                    help="Data directory containing the voice BSAs")
    ap.add_argument("--out", required=True,
                    help="output directory for voice.idx and extracted files")
    ap.add_argument("--extract", action="store_true",
                    help="extract the matched OGG files under <out>/voice/")
    ap.add_argument("--limit", type=int, default=0,
                    help="only inspect this many archive entries (diagnostics)")
    ap.add_argument("--max-extract", type=int, default=0,
                    help="only extract this many files (diagnostics)")
    args = ap.parse_args(argv)

    infos, speaker_voice = _read_g6m(args.pack)
    vtyp = _read_vtyp_names(args.esm) if args.esm else {}
    if args.esm and not vtyp:
        print("warning: no VTYP names parsed; voice types will not be matched",
              file=sys.stderr)
    archives = _voice_archives(args.data)
    if not archives:
        print(f"error: no voice BSA under {args.data}", file=sys.stderr)
        return 1

    rows = []
    seen = set()
    duplicates = 0
    wrong_voice = 0
    unresolved = 0
    scanned = 0
    for archive_path in archives:
        archive = bsa_mod.Bsa(archive_path)
        for entry in archive.entries:
            scanned += 1
            if args.limit and scanned > args.limit:
                break
            if not entry.path.lower().endswith(".ogg"):
                continue
            match = VOICE_RE.search(entry.path)
            if not match:
                continue
            form = int(match.group(1), 16)
            response = int(match.group(2))
            info = infos.get(form)
            if info is None or response < 1 or response > info[0]:
                continue
            if info[1] == 0:
                continue            # player/any-speaker line: no NPC voice
            expected = ""
            if args.esm:
                vtck = speaker_voice.get(info[1])
                expected = vtyp.get(vtck, "").lower() if vtck else ""
                if not expected:
                    unresolved += 1
                    continue
            if expected and _voice_type_of(entry.path) != expected:
                wrong_voice += 1
                continue
            key = (form, response - 1)
            if key in seen:
                duplicates += 1
                continue
            seen.add(key)
            rows.append((form, response - 1, _strip_voice_prefix(entry.path),
                         archive, entry))
        if args.limit and scanned > args.limit:
            break

    os.makedirs(args.out, exist_ok=True)
    manifest = os.path.join(args.out, "voice.idx")
    with open(manifest, "wb") as f:
        f.write(VOI_HEADER.pack(VOI_MAGIC, VOI_VERSION, len(rows)))
        for form, response, path, _archive, _entry in rows:
            raw = path.encode("utf-8")
            if len(raw) > 0xFFFF:
                continue
            f.write(VOI_ROW.pack(form, response, len(raw)))
            f.write(raw)

    extracted = 0
    if args.extract:
        for form, response, path, archive, entry in rows:
            if args.max_extract and extracted >= args.max_extract:
                break
            dest = os.path.join(args.out, "voice", *path.split("/"))
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            with open(dest, "wb") as f:
                f.write(archive.read(entry))
            extracted += 1

    report = {
        "pack": os.path.basename(args.pack),
        "esm": os.path.basename(args.esm) if args.esm else None,
        "data": args.data,
        "archives": [os.path.basename(a) for a in archives],
        "infos_in_pack": len(infos),
        "vtyp_names": len(vtyp),
        "rows": len(rows),
        "duplicates": duplicates,
        "wrong_voice_type": wrong_voice,
        "unresolved_voice_type": unresolved,
        "extracted": extracted,
        "manifest": manifest,
    }
    with open(os.path.join(args.out, "voice.json"), "w",
              encoding="utf-8") as f:
        json.dump(report, f, indent=2)
    print(f"voice: {len(rows)} responses, {duplicates} duplicates, "
          f"{wrong_voice} wrong voice type, {unresolved} unresolved, "
          f"{extracted} extracted -> {manifest}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
