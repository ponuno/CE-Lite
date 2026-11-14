"""Reference data and pure rules taken from the shipped game, not from guesses.

This package exists because the converter and the runtime keep re-deriving facts
that the game already states: which number means "Speech", which comparison
operator a ``CTDA`` byte encodes, how a leveled list picks an entry.  Every one
of those was previously a comment or a magic constant in our own code.

Scope, deliberately narrow:

* ``actor_values`` -- the 77 actor values: index, identifier, display name,
  section and index band.
* ``conditions``   -- the ``CTDA`` record layout, the comparison operators, the
  flag bits, and a three-valued evaluator (true / false / unsupported) over a
  caller-supplied snapshot.
* ``leveled``      -- the leveled-list selection rules, with an injected RNG.
* ``ctda_probe``   -- evidence: which condition functions the shipped ESM
  actually uses, and how often.

Nothing here touches the renderer, the streaming path or the application.  The
modules are pure Python with no numpy and no game files at import time.

## Where the facts come from

Two independent sources, and they are recorded separately on purpose:

1. **The game's own data.**  ``ctda_probe.py`` reads ``FalloutNV.esm`` and
   reports what is actually in it.  A function code that appears 18,675 times
   with an ``NPC_`` parameter is evidence; a name someone remembered is not.
2. **The fnv_decomp reconstruction** (``github.com/momusdigital/fnv_decomp``,
   commit ``91e1b6e8d8bb0f9a33e8cf88e77268757449e0a6``).  Used to confirm record
   layouts and control flow.  See ``docs/UPSTREAM-fnv_decomp.md``.

## Licence

fnv_decomp states "No licence is granted" and reconstructs a copyrighted
program.  **No source from it is copied into this repository.**  What is here is
written from the observable behaviour and from the file format: numeric
identifiers, bit positions, and the shape of the rules.  Those are facts about a
data format, and each table below says which source confirms it.  Do not paste
upstream code into this package; if a rule cannot be expressed without copying,
it does not belong here.

## What is not here

Anything that needs the engine: the script VM, ``Actor``, quests, the dialogue
manager, AI packages, the inventory and save managers, the renderer.  Those are
listed with a verdict in ``docs/UPSTREAM-fnv_decomp.md`` so the decision is
recorded rather than rediscovered.
"""
