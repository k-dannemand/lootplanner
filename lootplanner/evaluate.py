"""Candidate-item request construction and simulated DPS deltas."""
from __future__ import annotations

import copy
import json
import re
from pathlib import Path
from typing import Any

from . import cache as cache_module
from .equipment import SLOT_MAP, SUFFIX_IDS
from .sim import SimEngine

SLOT_ALIASES = {'Finger': 10, 'Ring': 10, 'Trinket': 12,
                # Relics (totem/idol/libram) og thrown sidder i
                # ranged-slotten (16) — wowsims ItemSlot har ingen separat
                # relic-slot, og WoW selv placerer relics i ranged-slotten.
                'Relic': 16, 'relic': 16, 'Thrown': 16, 'thrown': 16,
                'Ranged': 16}


def _load_preset(player_state: dict[str, Any]) -> dict[str, Any]:
    source = player_state.get('preset', player_state.get('settings'))
    if source is None:
        config = player_state.get('config', {})
        source = config.get('preset_path', config.get('preset_file'))
    if source is None:
        raise ValueError('Player state has no preset/settings or config.preset_path')
    if isinstance(source, (str, Path)):
        return json.loads(Path(source).read_text())
    return copy.deepcopy(source)


def build_request(
    player_state: dict[str, Any],
    equipment: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Build the same IndividualSimRequest structure as pawnscale_job.py."""
    settings = _load_preset(player_state)
    player = settings['player']
    config = player_state.get('config', {})
    player['race'] = player_state['race']
    player['name'] = re.sub(r'\s+', '', config.get('name', player.get('name', 'Player')))
    talents = player_state.get('talents', player_state.get('talentsString'))
    if talents is None:
        raise ValueError('Player state has no talents/talentsString')
    player['talentsString'] = talents
    professions = player_state.get('professions') or []
    for index, profession in enumerate(professions[:2], start=1):
        player[f'profession{index}'] = profession
    player['equipment'] = {
        'items': copy.deepcopy(player_state['equipment'] if equipment is None else equipment),
    }
    bonus_stats = player.get('bonusStats')
    if bonus_stats:
        for kind in ('stats', 'pseudoStats'):
            if kind in bonus_stats:
                bonus_stats[kind] = [0.0] * len(bonus_stats[kind])
    return {
        'simOptions': {
            'iterations': int(player_state.get('iterations', 15000)),
            'randomSeed': 777,
            'useLabeledRands': True,
        },
        'raid': {
            'parties': [{
                'players': [player],
                'buffs': settings.get('partyBuffs') or {},
            }],
            'buffs': settings.get('raidBuffs') or {},
            'debuffs': settings.get('debuffs') or {},
        },
        'encounter': settings['encounter'],
        'type': 'SimTypeIndividual',
    }


def _canonical_stat(name: str) -> str:
    normalized = re.sub(r'[^a-z0-9]', '', name.lower())
    aliases = {
        'ap': 'attackpower',
        'attackpower': 'attackpower',
        'spellpower': 'spelldamage',
        'spelldamage': 'spelldamage',
        'naturespelldamage': 'naturedamage',
        'firespelldamage': 'firedamage',
        'spellpenetration': 'spellpiercing',
        'mhdps': 'mhdps',
        'meleedps': 'mhdps',
    }
    return aliases.get(normalized, normalized)


def _stats_for_slot(player_state: dict[str, Any], slot: int) -> dict[str, Any]:
    item = player_state['equipment'][slot]
    if isinstance(item.get('stats'), dict):
        return item['stats']
    item_stats = player_state.get('item_stats') or {}
    slot_name = next(name for name, index in SLOT_MAP.items() if index == slot)
    for key in (slot, str(slot), slot_name, item.get('id'), str(item.get('id'))):
        if key in item_stats:
            return item_stats[key]
    for entry in player_state.get('armory_equipment') or []:
        if SLOT_MAP.get(entry.get('slot')) == slot:
            return (entry.get('item') or {}).get('stats') or {}
    return {}


def pawn_score(player_state: dict[str, Any], slot: int) -> float:
    """Score an equipped item using the caller's Pawn/EP stat weights."""
    weights = player_state.get('weights', player_state.get('pawn_weights')) or {}
    canonical_weights = {_canonical_stat(name): float(value)
                         for name, value in weights.items()}
    return sum(
        float(value) * canonical_weights.get(_canonical_stat(name), 0.0)
        for name, value in _stats_for_slot(player_state, slot).items()
    )


def replacement_slot(player_state: dict[str, Any], candidate: dict[str, Any]) -> int:
    """Resolve a candidate slot; paired slots replace the Pawn-weakest item.

    Ring/trinket choice is an approximation: Pawn scores do not capture procs,
    caps or set interactions. The candidate's full-sim delta is still exact for
    the slot selected here, but the other slot is not also simmed.
    """
    slot = candidate.get('_slot', candidate.get('slot'))
    if not isinstance(slot, int):
        slot = SLOT_ALIASES.get(slot, SLOT_MAP.get(slot))
    if slot is None:
        raise ValueError(f'Unknown candidate item slot: {candidate.get("slot")!r}')
    if slot in (10, 11):
        return min((10, 11), key=lambda index: pawn_score(player_state, index))
    if slot in (12, 13):
        return min((12, 13), key=lambda index: pawn_score(player_state, index))
    return slot


def _candidate_spec(
    current: dict[str, Any], candidate: dict[str, Any],
) -> dict[str, Any]:
    item_id = candidate.get('id', candidate.get('baseItemId'))
    if item_id is None:
        raise ValueError('Candidate item has no id/baseItemId')
    spec: dict[str, Any] = {'id': int(item_id)}
    suffix = candidate.get('randomSuffix', candidate.get('suffix', 0))
    if isinstance(suffix, str):
        try:
            suffix = SUFFIX_IDS[suffix]
        except KeyError as exc:
            raise ValueError(f'Unknown random suffix: {suffix!r}') from exc
    if suffix:
        spec['randomSuffix'] = int(suffix)
    if current.get('enchant'):
        spec['enchant'] = int(current['enchant'])
    return spec


def evaluate_item(
    player_state: dict[str, Any],
    baseline_dps: float,
    candidate: dict[str, Any],
    sim_engine: Any = None,
    result_cache: Any = None,
) -> float:
    """Return ``DPS(candidate) - baseline_dps`` for one candidate item."""
    slot = replacement_slot(player_state, candidate)
    equipment = copy.deepcopy(player_state['equipment'])
    equipment[slot] = _candidate_spec(equipment[slot], candidate)
    # Hånd-paritetsregel (25/12-26): et two-hand våben optager begge hænder —
    # en siddende offhand skal afmonteres i requestet, ellers simmer motoren
    # den ulovlige 2H+offhand-kombination (caster: staff+frill, enh: 2H+skjold).
    if str(candidate.get('slot', '')).strip().lower() == 'two-hand' \
            and len(equipment) > 15 and equipment[15]:
        equipment[15] = {}
    request = build_request(player_state, equipment)

    cache_candidate = copy.deepcopy(candidate)
    cache_candidate['_slot'] = slot
    cache_candidate['id'] = int(candidate.get('id', candidate.get('baseItemId')))
    cache_candidate['randomSuffix'] = equipment[slot].get('randomSuffix', 0)
    key = cache_module.key_for(player_state, cache_candidate) if result_cache else None
    if result_cache:
        cached = result_cache.get(key)
        if cached is not None:
            return float(cached['dps']) - baseline_dps

    engine = sim_engine if sim_engine is not None else SimEngine()
    dps = engine.run(request)
    if result_cache:
        result_cache.put(key, dps, iterations=request['simOptions']['iterations'])
    return dps - baseline_dps
