"""Item-set awareness: piece counters and the 'bonus not simulated' flag.

wowsims/forever only registers set bonuses for raid/PvP/ZG/AQ sets (the
``SIMULATED_SETS`` names below, extracted from sim/{druid,shaman,warlock}/
item_sets.go in the forever repo). The 25/12-26 re-extraction (kd GitHub-tjek): dungeon-saettene ER
registeret i motorens faelles fil (sim/common/forever/items_sets.go) — den
oprindelige 23/12-udtraekning laeste KUN per-klasse-filerne og fejlede dermed
samtlig pool-saet. Bonuserne har vaeret regnet med i alle sims hele tiden;
vaerdi-markeringen ('understated') paa disse saet var falsk positive.
item_sets_auto_gen.go er SKALLER (96 navngivne saet, tomme bonus-maps,
'TODO: Manual implementation') — de taeler IKKE som simulerede; kun de
strukturerede filer (items_sets.go, shared, per-klasse) har reelle bonuser.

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
    "Battlegear of Eternal Justice",
    "Battlegear of Heroism",
    "Battlegear of Valor",
    "Beastmaster Armor",
    "Beaststalker Armor",
    "Blessed Plate",
    "Bloodmail Regalia",
    "Bonescythe Armor",
    "Cadaverous Garb",
    "Chain of the Scarlet Crusade",
    "Champion's Dreadgear",
    "Champion's Refuge",
    "Champion's Threads",
    "Champion's Wildhide",
    "Confessor's Raiment",
    "Cryptstalker Armor",
    "Darkmantle Armor",
    "Deathbone Guardian",
    "Deathmist Raiment",
    "Defias Enforcer's Garb",
    "Defias Leather",
    "Demonheart Raiment",
    "Demoniac's Threads",
    "Doomcaller's Attire",
    "Dreadmist Raiment",
    "Feralheart Raiment",
    "Field Marshal's Refuge",
    "Field Marshal's Threads",
    "Field Marshal's Wildhide",
    "Finery of Infinite Wisdom",
    "Garments of the Oracle",
    "Gift of the Gathering Storm",
    "Grovekeeper Eclipse",
    "Grovekeeper Ferocity",
    "Grovekeeper Rage",
    "Haruspex's Garb",
    "Imperial Plate",
    "Implements of Unspoken Names",
    "Justice Armor",
    "Justice Battlegear",
    "Justice Battleplate",
    "Krol'dok Battlegear",
    "Lieutenant Commander's Dreadgear",
    "Lieutenant Commander's Refuge",
    "Lieutenant Commander's Threads",
    "Lieutenant Commander's Wildhide",
    "Lightforge Armor",
    "Magister's Regalia",
    "Necropile Raiment",
    "Partners in Crime",
    "Plagueheart Raiment",
    "Raiments of Conviction",
    "Redemption Armor",
    "Rotmender's Raiment",
    "Shadowcraft Armor",
    "Sorcerer's Regalia",
    "Soulforge Armor",
    "Spider's Kiss",
    "Stormcaller's Garb",
    "Striker's Garb",
    "Symbols of Unending Life",
    "Teachings of the Furbolgs",
    "The Earthshatterer",
    "The Elements",
    "The Five Thunders",
    "The Gladiator",
    "The Spiritcaller",
    "The Spiritcaller's Rage",
    "The Spiritcaller's Storm",
    "Trappings of the Unseen Path",
    "Vestments of Conviction",
    "Vestments of Faith",
    "Vestments of the Devout",
    "Vestments of the Virtuous",
    "Violet Sorcerer's Vestments",
    "Warlord's Refuge",
    "Warlord's Threads",
    "Warlord's Wildhide",
    "Wildheart Raiment",
    "Wildstalker Armor",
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
