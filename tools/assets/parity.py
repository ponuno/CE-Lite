#!/usr/bin/env python3
"""Small CELite parity harness for resolved scene manifests.

It is deliberately not a renderer comparison.  It checks the properties that
made the old rebuild wrong and that a screenshot can hide:

1. **Keyed objects** by stable reference FormID: missing, extra, changed.
2. **Transforms**: every manifest matrix against the accepted engine formula.
3. **Linkage**: one representation per reference, no static copy of a dynamic
   body, no visible object without a ref, no inactive record baked as active.
4. **Sequences**: optional event logs, counted (LOD/full upgrades, interior
   cycles); not claimed as a frame match.

Goldens are never rewritten by this tool.  It writes a report beside the
arguments given on the command line.

Usage::

    py -3.13 -B tools/assets/parity.py \
        --old build/world-corrected-2026-11-14/pilot/resolved-scene.jsonl \
        --new build/world-parity-2026-11-14/pilot/resolved-scene.jsonl \
        --events build/world-parity-2026-11-14/audit/azahar-*.log \
        --out build/world-parity-2026-11-14/audit/parity-report.json
"""

from __future__ import annotations

import argparse
import collections
import glob
import json
import math
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

# Explicit contract formula, kept local so a change to ref_transform does not
# silently change what the harness accepts.
def _axis(i, a):
    s, c = math.sin(a), math.cos(a)
    if i == 0:
        return ((1.0, 0.0, 0.0), (0.0, c, -s), (0.0, s, c))
    if i == 1:
        return ((c, 0.0, s), (0.0, 1.0, 0.0), (-s, 0.0, c))
    return ((c, -s, 0.0), (s, c, 0.0), (0.0, 0.0, 1.0))


def _mul(a, b):
    return tuple(tuple(sum(a[i][k] * b[k][j] for k in range(3))
                       for j in range(3)) for i in range(3))


def engine_rotation(rx, ry, rz):
    """Rx(-x) * Ry(-y) * Rz(-z), column vectors."""
    return _mul(_axis(0, -rx), _mul(_axis(1, -ry), _axis(2, -rz)))


def engine_matrix(record):
    source = record["source"]
    x, y, z = (float(v) for v in source["position"])
    rx, ry, rz = (float(v) for v in source["rotation"])
    scale = float(source.get("scale") or 1.0)
    rot = engine_rotation(rx, ry, rz)
    return [rot[0][0] * scale, rot[0][1] * scale, rot[0][2] * scale, x,
            rot[1][0] * scale, rot[1][1] * scale, rot[1][2] * scale, y,
            rot[2][0] * scale, rot[2][1] * scale, rot[2][2] * scale, z,
            0.0, 0.0, 0.0, 1.0]


def zyx_ccw_matrix(record):
    """The old converter's candidate, for showing the failure it caused."""
    source = record["source"]
    x, y, z = (float(v) for v in source["position"])
    rx, ry, rz = (float(v) for v in source["rotation"])
    scale = float(source.get("scale") or 1.0)
    rot = _mul(_axis(2, rz), _mul(_axis(1, ry), _axis(0, rx)))
    return [rot[0][0] * scale, rot[0][1] * scale, rot[0][2] * scale, x,
            rot[1][0] * scale, rot[1][1] * scale, rot[1][2] * scale, y,
            rot[2][0] * scale, rot[2][1] * scale, rot[2][2] * scale, z,
            0.0, 0.0, 0.0, 1.0]


def _maxdiff(a, b):
    return max(abs(float(x) - float(y)) for x, y in zip(a, b))


def load(path):
    records = {}
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            record = json.loads(line)
            records[record["reference"]] = record
    return records


def check_transforms(records):
    bad = []
    old_bad = []
    for key, record in records.items():
        if "world_matrix" not in record:
            continue
        want = engine_matrix(record)
        got = [float(v) for v in record["world_matrix"]]
        error = _maxdiff(want, got)
        if error > 1e-4:
            bad.append({"reference": key, "error": error})
        old_error = _maxdiff(zyx_ccw_matrix(record), got)
        if old_error <= 1e-4 and error > 1e-4:
            old_bad.append({"reference": key, "old_error": old_error,
                            "accepted_error": error,
                            "rotation": record["source"]["rotation"]})
    return {
        "checked": len(records),
        "failures": len(bad),
        "examples": bad[:12],
        "old_convention_failures": len(old_bad),
        "old_convention_examples": old_bad[:8],
    }


def compare_keyed(old, new):
    missing = sorted(set(old) - set(new))
    extra = sorted(set(new) - set(old))
    changed = []
    for key in sorted(set(old) & set(new)):
        a, b = old[key], new[key]
        fields = []
        for name in ("state", "state_supported", "representation",
                     "representation_reason", "model", "physics"):
            if a.get(name) != b.get(name):
                fields.append(name)
        if a.get("source") != b.get("source"):
            fields.append("source")
        if a.get("world_matrix") != b.get("world_matrix"):
            fields.append("world_matrix")
        if fields:
            changed.append({"reference": key, "fields": fields,
                            "old": {name: a.get(name) for name in fields},
                            "new": {name: b.get(name) for name in fields}})
    return {"missing": missing, "extra": extra, "changed": changed,
            "counts": {"old": len(old), "new": len(new),
                       "missing": len(missing), "extra": len(extra),
                       "changed": len(changed)}}


def check_linkage(records):
    seen = collections.Counter()
    problems = []
    for key, record in records.items():
        seen[key] += 1
        rep = record.get("representation")
        phys = record.get("physics")
        active = record.get("state_supported") and record.get("state") not in (
            "initially_disabled", "parent_disabled", "deleted")
        if rep == "inactive" and phys not in (None, "none"):
            problems.append({"reference": key, "reason":
                             "inactive record has a runtime physics shape"})
        if rep == "dynamic_candidate" and phys != "body":
            problems.append({"reference": key, "reason":
                             "dynamic candidate is not a body"})
        if rep in ("static", "item", "container", "door", "static_door",
                   "primitive_collision") and phys not in ("static_shape",):
            problems.append({"reference": key, "reason":
                             f"{rep} has physics={phys!r}"})
        if active and rep is None:
            problems.append({"reference": key, "reason": "active without "
                             "representation"})
    duplicates = [k for k, n in seen.items() if n > 1]
    return {"duplicates": duplicates, "problems": problems[:40],
            "problem_count": len(problems)}


def check_events(paths):
    counts = collections.Counter()
    sequences = []
    for pattern in paths:
        for path in glob.glob(pattern):
            try:
                with open(path, encoding="utf-8", errors="replace") as f:
                    for line in f:
                        for token in ("stream_upgrade_begin",
                                      "stream_upgrade_done",
                                      "stream_unload", "stream_evict",
                                      "entered interior", "left interior"):
                            if token in line:
                                counts[token] += 1
                                if len(sequences) < 30:
                                    sequences.append(
                                        {"file": os.path.basename(path),
                                         "event": token,
                                         "line": line.strip()[:240]})
            except OSError:
                continue
    return {"files": sum(len(glob.glob(p)) for p in paths),
            "counts": dict(counts), "examples": sequences}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--old", default=None,
                    help="resolved-scene.jsonl from the previous build")
    ap.add_argument("--new", required=True,
                    help="resolved-scene.jsonl from this build")
    ap.add_argument("--events", action="append", default=[],
                    help="glob of event logs (may repeat)")
    ap.add_argument("--out", required=True)
    args = ap.parse_args(argv)

    new = load(args.new)
    old = load(args.old) if args.old else {}
    report = {
        "schema": "ce-lite-parity/1",
        "new_manifest": args.new,
        "old_manifest": args.old,
        "accepted_transform": "Rx(-x) * Ry(-y) * Rz(-z), root replaced",
        "transforms": check_transforms(new),
        "keyed": compare_keyed(old, new) if old else None,
        "linkage": check_linkage(new),
        "events": check_events(args.events) if args.events else None,
    }
    if old:
        report["old_transforms"] = check_transforms(old)
    report["status"] = (
        "failed" if report["transforms"]["failures"] or
        report["linkage"]["duplicates"] or
        report["linkage"]["problem_count"] else "passed")
    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    tmp = args.out + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        json.dump(report, f, indent=1, sort_keys=True)
    os.replace(tmp, args.out)

    print(f"parity: {report['status']}; "
          f"{report['transforms']['checked']} transforms, "
          f"{report['transforms']['failures']} failures, "
          f"{report['transforms']['old_convention_failures']} old-convention")
    if report["keyed"]:
        c = report["keyed"]["counts"]
        print(f"keyed: {c['old']}->{c['new']}, missing {c['missing']}, "
              f"extra {c['extra']}, changed {c['changed']}")
    print(f"linkage: {report['linkage']['problem_count']} problems, "
          f"{len(report['linkage']['duplicates'])} duplicates")
    if report["events"]:
        print(f"events: {report['events']['counts']}")
    print(f"-> {args.out}")
    return 0 if report["status"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
