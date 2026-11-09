#!/usr/bin/env python3
"""Source guards needed after the 2026-11-09 fnv_decomp import to finish stage 3.

These are the changes that the upstream rename pass dropped or that a fresh import does not have yet.
Each replacement is idempotent; the allocator ABI fix lives in vslot_this.py and must run too.

Usage: python stage3_guards.py --decomp /path/to/fnv_decomp [--check]
"""
import argparse
import os
import sys

CHANGES = [
    (
        'src/fallout_shared/facegen/bsfacegenmanager.cpp',
        '''            else
            {
                apCopyToCoord[etype][esymm].SetDimensions(0, 0);
            }''',
        '''            else
            {
#if defined(__clang__)
                /* GetFaceGenCoordinates() returns a zeroed default block while the manager unit does not compile.
                 * SetDimensions(0, 0) on a freshly constructed FaceGenMatrix takes the VC9 vector shrink path and
                 * crashes on the decompiled layout; there is nothing to copy, so leave the destination as is. */
#else
                apCopyToCoord[etype][esymm].SetDimensions(0, 0);
#endif
            }''',
    ),
    (
        'src/fallout_shared/tesrace.cpp',
        '''    CopyCoords(GetDefaultCoords(), GetMeanFaceCoord(SEX_SEX_MALE), 0, 0);
    ResetCoords(GetMeanFaceCoord(SEX_SEX_MALE));
    CopyCoords(GetDefaultCoords(), GetMeanFaceCoord(SEX_SEX_FEMALE), 0, 0);
    ResetCoords(GetMeanFaceCoord(SEX_SEX_FEMALE));''',
        '''#if defined(__clang__)
    /* The FaceGen manager unit does not compile, so GetDefaultCoords() returns a zeroed block instead of
     * the manager's initialised FaceGenMatrix arrays. Copying that into a fresh VC9 vector takes resize(0)
     * down the shrink path over garbage and crashes; the coordinate data is not needed to load form records.
     * Skip the whole facegen reset until the manager unit builds. */
#else
    CopyCoords(GetDefaultCoords(), GetMeanFaceCoord(SEX_SEX_MALE), 0, 0);
    ResetCoords(GetMeanFaceCoord(SEX_SEX_MALE));
    CopyCoords(GetDefaultCoords(), GetMeanFaceCoord(SEX_SEX_FEMALE), 0, 0);
    ResetCoords(GetMeanFaceCoord(SEX_SEX_FEMALE));
#endif''',
    ),
    (
        'src/fallout_shared/tesdatahandler.cpp',
        '''    CheckTopicsForQuest(0);
    SortTopicList(1, (int)((::PlayerCharacter*)g_thePlayer)->GetSelfOffset6A8());''',
        '''    CheckTopicsForQuest(0);
    /* g_thePlayer is created after LoadDataFiles. Calling the folded +0x6a8 getter on null returns 0x6a8
     * and SortTopicList dereferences it; SortTopicList's own null path uses the handler list instead. */
    if (g_thePlayer) SortTopicList(1, (int)((::PlayerCharacter*)g_thePlayer)->GetSelfOffset6A8());''',
    ),
    (
        'src/fallout_shared/tesdatahandler.cpp',
        '''    DAT_011c3f30 = 0;
    ((::PlayerCharacter*)g_thePlayer)->GetCharacterProgressionInfo()->CharacterProgression_InitializeData();''',
        '''    DAT_011c3f30 = 0;
    /* g_thePlayer is created after LoadDataFiles; GetCharacterProgressionInfo has no player to read and
     * the chained InitializeData call ran on a bogus pointer (trap at 0x008d50e0). */
    if (g_thePlayer)
        ((::PlayerCharacter*)g_thePlayer)->GetCharacterProgressionInfo()->CharacterProgression_InitializeData();''',
    ),
]


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--decomp', required=True)
    ap.add_argument('--check', action='store_true')
    a = ap.parse_args()
    total = 0
    for rel, old, new in CHANGES:
        p = os.path.join(a.decomp, rel)
        if not os.path.isfile(p):
            print('missing %s' % p, file=sys.stderr)
            continue
        s = open(p, encoding='latin1').read()
        if new in s:
            continue
        if old not in s:
            print('%s: anchor not found (already different?)' % rel, file=sys.stderr)
            continue
        if not a.check:
            open(p, 'w', encoding='latin1').write(s.replace(old, new, 1))
        total += 1
        print('%s: patched%s' % (rel, ' (check only)' if a.check else ''))
    if not total:
        print('nothing to do')
    return 0


if __name__ == '__main__':
    sys.exit(main())
