/* Cell streaming tiers for exterior F3M2 areas.
 *
 * An area file carries one entry per exterior cell plus a terrain 'lod'
 * entry.  Keeping every cell resident is impossible, so the runtime keeps
 * three tiers around the camera:
 *
 *   FULL  Manhattan radius 1 (5 cells).  Complete geometry, collision, doors,
 *         items and actors: the playable bubble.
 *   MID   Chebyshev radius 2 outside FULL (up to 20 cells).  Authored
 *         ``_lod.nif`` geometry with small decor dropped.  No collision, no
 *         gameplay, no terrain.
 *   LOD   the baked terrain carpet, always resident.
 *
 * Manhattan for FULL and Chebyshev for MID is deliberate.  A Manhattan ring
 * leaves the four diagonal cells empty, and a diagonal neighbour is only one
 * cell away: standing on a cell corner the world visibly ends.  The MID ring
 * fills exactly those holes, so it costs four cells at the centre of the map
 * and never duplicates a FULL cell.
 *
 * ``slack`` widens the tier a cell is *kept* in, so a diagonal step does not
 * unload and reload three cells.  A MID cell never survives into FULL: the
 * full entry wins and the mid entry is dropped, otherwise both would draw the
 * same building and z-fight.
 *
 * The module is platform-neutral so the ring arithmetic is unit tested on the
 * host.
 */
#ifndef FNVLOAD_CELL_TIER_H
#define FNVLOAD_CELL_TIER_H

#include <stdbool.h>

#ifdef __cplusplus
extern "C" {
#endif

typedef enum
{
    CELL_TIER_NONE = 0,
    CELL_TIER_FULL,
    CELL_TIER_MID,
    CELL_TIER_LOD
} CellTier;

typedef struct
{
    /* Manhattan radius of the full-geometry bubble. */
    int full_radius;
    /* Chebyshev radius of the simplified ring around it. */
    int mid_radius;
} CellTierPolicy;

/* full_radius 1, mid_radius 2. */
void cell_tier_policy_default(CellTierPolicy* policy);

/* Tier a cell at grid (gx, gy) belongs to when the camera is in (cgx, cgy).
 * ``slack`` >= 0 widens both radii; pass 0 for the load decision and 1 for
 * the unload decision. */
CellTier cell_tier_for(const CellTierPolicy* policy, int gx, int gy,
                       int cgx, int cgy, int slack);

#ifdef __cplusplus
}
#endif

#endif
