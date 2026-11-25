#include "cell_tier.h"

void cell_tier_policy_default(CellTierPolicy* policy)
{
    if (!policy) return;
    policy->full_radius = 1;
    policy->mid_radius = 2;
}

CellTier cell_tier_for(const CellTierPolicy* policy, int gx, int gy,
                       int cgx, int cgy, int slack)
{
    if (!policy) return CELL_TIER_NONE;
    int dx = gx - cgx;
    int dy = gy - cgy;
    if (dx < 0) dx = -dx;
    if (dy < 0) dy = -dy;
    if (slack < 0) slack = 0;
    if (dx + dy <= policy->full_radius + slack) return CELL_TIER_FULL;
    int far = dx > dy ? dx : dy;
    if (far <= policy->mid_radius + slack) return CELL_TIER_MID;
    return CELL_TIER_NONE;
}
