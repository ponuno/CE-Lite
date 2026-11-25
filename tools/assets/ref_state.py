"""Initial enable state of placed references.

Fallout's REFR record header has a "Initially Disabled" bit (0x800) and may
carry an ``XESP`` subrecord naming an enable parent.  The runtime used to
ignore both: every reference with a model was rendered and collided, so
objects the game starts hidden appeared in the world.

This module resolves a *supported initial state* with a bounded, cycle-safe
walk.  It is deliberately conservative:

* a resolved disabled reference is excluded from every runtime layer
  (visuals, collision, doors, pickups) because ``convert_world`` filters the
  per-cell reference list once, before any of those layers are built;
* a reference whose state cannot be resolved (missing parent, cycle, depth
  limit) is reported as ``unsupported`` and kept as a logical record.  A
  missing parent falls back conservatively; a cycle or over-long chain is
  conservatively disabled.  Unsupported records never silently become active
  geometry, and a supported object is never silently deleted.

Scripted state (a quest script enabling/disabling a parent at runtime) is out
of scope; the report names those references so a later runtime resolver can
take over instead of guessing here.
"""

from __future__ import annotations

from dataclasses import dataclass, field

DELETED = 0x20
INITIALLY_DISABLED = 0x800
XESP_OPPOSITE = 0x1
MAX_PARENT_DEPTH = 32

ENABLED = "enabled"
DISABLED_INITIAL = "initially_disabled"
DISABLED_PARENT = "parent_disabled"
DISABLED_DELETED = "deleted"
UNSUPPORTED_MISSING = "unsupported_missing_parent"
UNSUPPORTED_CYCLE = "unsupported_cycle"
UNSUPPORTED_DEPTH = "unsupported_depth"


@dataclass(frozen=True)
class RefState:
    enabled: bool
    reason: str
    depth: int = 0
    parent: int | None = None
    own_disabled_ignored: bool = False

    @property
    def supported(self) -> bool:
        return not self.reason.startswith("unsupported_")

    @property
    def unsupported(self) -> bool:
        return self.reason.startswith("unsupported_")


@dataclass
class StateReport:
    active: list = field(default_factory=list)
    disabled: list = field(default_factory=list)
    unsupported: list = field(default_factory=list)

    @property
    def counts(self) -> dict[str, int]:
        out: dict[str, int] = {}
        for entry in self.disabled + self.unsupported:
            out[entry["reason"]] = out.get(entry["reason"], 0) + 1
        return out


def _ref_map(esm):
    return getattr(esm, "refs_by_id", {}) or {}


def resolve_ref(esm, ref, _seen=None, _depth=0) -> RefState:
    """Resolve the supported initial state without unbounded recursion.

    Policy (version 2), documented from the record semantics and the observed
    engine rule:

    * ``deleted`` (0x20) is never visible;
    * without an enable parent, the reference's own Initially Disabled bit
      (0x800) decides;
    * with a parent the own bit does **not** decide; the parent's state does,
      XOR the XESP opposite-state bit.  A reference can therefore be disabled
      by its own bit and the child of an enabled parent still be active;
    * a missing parent falls back to ``not opposite and not own-disabled`` and
      is reported ``unsupported_missing_parent``; a cycle or an over-long chain
      is conservatively disabled and reported;
    * scripted enable/disable remains outside this pass.
    """
    if ref is None:
        return RefState(False, UNSUPPORTED_MISSING, _depth)
    parent_id = getattr(ref, "enable_parent", None)
    flags = int(getattr(ref, "flags", 0) or 0)
    if flags & DELETED:
        return RefState(False, DISABLED_DELETED, 0)
    own_disabled = bool(flags & INITIALLY_DISABLED)
    if not parent_id:
        return RefState(not own_disabled,
                        DISABLED_INITIAL if own_disabled else ENABLED, 0)
    if _depth >= MAX_PARENT_DEPTH:
        return RefState(False, UNSUPPORTED_DEPTH, _depth, parent_id,
                        own_disabled)
    seen = set() if _seen is None else _seen
    if parent_id in seen:
        return RefState(False, UNSUPPORTED_CYCLE, _depth + 1, parent_id,
                        own_disabled)
    seen = set(seen)
    seen.add(parent_id)
    parent = _ref_map(esm).get(parent_id)
    if parent is None:
        opposite = bool(int(getattr(ref, "enable_parent_flags", 0) or 0)
                        & XESP_OPPOSITE)
        # Conservative fallback: a parent we cannot read does not prove the
        # object active.  This matches the observed engine rule for a missing
        # parent while keeping the reason explicit.
        enabled = (not opposite) and (not own_disabled)
        return RefState(enabled, UNSUPPORTED_MISSING, _depth + 1, parent_id,
                        own_disabled)
    parent_state = resolve_ref(esm, parent, seen, _depth + 1)
    enabled = parent_state.enabled
    if int(getattr(ref, "enable_parent_flags", 0) or 0) & XESP_OPPOSITE:
        enabled = not enabled
    if not parent_state.supported:
        return RefState(enabled, parent_state.reason,
                        parent_state.depth + 1, parent_id, own_disabled)
    return RefState(enabled, ENABLED if enabled else DISABLED_PARENT,
                    parent_state.depth + 1, parent_id, own_disabled)


def _entry(ref, cell_id: int, state: RefState) -> dict:
    return {
        "ref_id": f"0x{ref.form_id:08X}",
        "base_id": f"0x{ref.base_id:08X}",
        "cell": f"0x{cell_id:08X}",
        "position": [round(ref.x, 2), round(ref.y, 2), round(ref.z, 2)],
        "reason": state.reason,
        "enable_parent": (f"0x{state.parent:08X}"
                          if state.parent is not None else None),
        "depth": state.depth,
        "own_disabled_ignored": bool(state.own_disabled_ignored and
                                     state.parent is not None),
    }


def filter_refs(esm, refs, cell_id: int = 0) -> tuple[list, StateReport]:
    """Split ``refs`` into active and excluded, with a per-reference report."""
    report = StateReport()
    active = []
    for ref in refs:
        state = resolve_ref(esm, ref)
        if state.unsupported:
            report.unsupported.append(_entry(ref, cell_id, state))
        if state.enabled:
            active.append(ref)
        else:
            # Disabled and unresolved-disabled records keep their identity for
            # a later runtime Enable, but they do not enter visuals/collision.
            report.disabled.append(_entry(ref, cell_id, state))
    report.active = active
    return active, report


def filter_cells(esm, refs_by_cell: dict[int, list]) -> tuple[dict[int, list], StateReport]:
    """Apply :func:`filter_refs` to every cell in one pass."""
    combined = StateReport()
    active_by_cell: dict[int, list] = {}
    for cell_id, refs in refs_by_cell.items():
        active, report = filter_refs(esm, refs, cell_id)
        active_by_cell[cell_id] = active
        combined.active.extend(report.active)
        combined.disabled.extend(report.disabled)
        combined.unsupported.extend(report.unsupported)
    return active_by_cell, combined
