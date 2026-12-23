"""Item-set awareness: piece counters and the 'bonus not simulated' flag.

wowsims/forever only registers set bonuses for raid/PvP/ZG/AQ sets (the
``SIMULATED_SETS`` names below, extracted from sim/{druid,shaman,warlock}/
item_sets.go in the forever repo). Dungeon sets — Wildheart Raiment,
Feralheart Raiment, The Elements, Dreadmist Raiment and the rest of the
pool — have NO bonuses in the sim engine: their pieces sim as plain stats.

The planner therefore bakes a per-player annotation into every set item:

* ``set`` — the set name, from the pinned gamedata snapshot
* ``set_equipped`` — how many pieces of that set the player wears right now
* ``set_bonus_pending`` — equipping this candidate would cross a bonus
  threshold on an unregistered set, so the shown +DPS understates the item

For registered sets the flag stays False: the sim counts equipped pieces
itself and the bonus is already inside the simulated delta.
"""
from __future__ import annotations

from typing import Any

# Classic dungeon-set bonus thresholds. None of the pool's sets are
# sim-registered, so the exact thresholds do not change any simulated number;
# if Forever data later publishes per-set thresholds, swap this tuple out.
BONUS_THRESHOLDS = (2, 4, 6, 8)

# Sets whose bonuses wowsims/forever actually simulates (verified
# 2026-12-23 against sim/{druid,shaman,warlock}/item_sets.go). Their pieces
# never get the understated-flag: the full sim already includes the bonus.
SIMULATED_SETS = {
    "Champion's Dreadgear", "Champion's Refuge", "Champion's Threads",
    "Champion's Wildhide", 'Demonheart Raiment', "Demoniac's Threads",
    "Doomcaller's Attire", "Field Marshal's Refuge",
    "Field Marshal's Threads", "Field Marshal's Wildhide",
    'Gift of the Gathering Storm', 'Grovekeeper Eclipse',
    'Grovekeeper Ferocity', 'Grovekeeper Rage', "Haruspex's Garb",
    'Implements of Unspoken Names', "Lieutenant Commander's Dreadgear",
    "Lieutenant Commander's Refuge", "Lieutenant Commander's Threads",
    "Lieutenant Commander's Wildhide", 'Plagueheart Raiment',
    "Stormcaller's Garb", 'Symbols of Unending Life', 'The Earthshatterer',
    'The Spiritcaller', "The Spiritcaller's Rage",
    "The Spiritcaller's Storm", "Warlord's Refuge", "Warlord's Threads",
    "Warlord's Wildhide",
}


def equipped_set_counts(
    armory_equipment: list[dict[str, Any]] | None,
    items: Any,
) -> dict[str, int]:
    """Count worn set pieces: set name -> pieces currently equipped."""
    counts: dict[str, int] = {}
    for entry in armory_equipment or []:
        item = entry.get('item') or {}
        base = item.get('baseItemId')
        if not base:
            continue
        set_name = items.metadata_for(int(base)).get('set')
        if set_name:
            counts[set_name] = counts.get(set_name, 0) + 1
    return counts


def set_annotation(
    candidate_id: int,
    equipped_counts: dict[str, int],
    items: Any,
) -> dict[str, Any] | None:
    """Return the set annotation for a candidate, or None for non-set items."""
    set_name = items.metadata_for(candidate_id).get('set')
    if not set_name:
        return None
    worn = equipped_counts.get(set_name, 0)
    pending = (set_name not in SIMULATED_SETS
               and (worn + 1) in BONUS_THRESHOLDS)
    return {
        'set': set_name,
        'set_equipped': worn,
        'set_bonus_pending': pending,
    }
