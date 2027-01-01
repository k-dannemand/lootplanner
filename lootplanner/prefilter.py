"""Cheap item-stat scoring used to prioritize, not replace, full sims."""
from __future__ import annotations

import copy
from pathlib import Path
import re
from typing import Any

from .equipment import SLOT_MAP
from .equip import equip_rejection
from .loot import cards, field

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_ITEMS = ROOT / 'data' / 'cache' / 'gamedata' / 'items.txt'

# Relic-subclasser (klasse-relateret ranged-slot-item): gamedata giver dem
# ingen Pawn-synlige stats, men motoren modellerer effekten — derfor
# simmes de ALTID (samme undtagelse som trinkets, kd 01-01-27).
_RELIC_SUBCLASSES = {'Totem', 'Idol', 'Libram'}

_STAT_NAMES = {
    'strength': 'Strength',
    'agility': 'Agility',
    'intellect': 'Intellect',
    'spelldamage': 'SpellDamage',
    'spellpower': 'SpellDamage',
    'firedamage': 'FireDamage',
    'firespelldamage': 'FireDamage',
    'naturedamage': 'NatureDamage',
    'naturespelldamage': 'NatureDamage',
    'spellpiercing': 'SpellPiercing',
    'spellpenetration': 'SpellPiercing',
    'spirit': 'Spirit',
    'attackpower': 'AttackPower',
    'ap': 'AttackPower',
    'rangedattackpower': 'AttackPower',
    'hitrating': 'HitRating',
    'critrating': 'CritRating',
    'criticalstrikerating': 'CritRating',
    'hasterating': 'HasteRating',
    'armorpenetration': 'ArmorPenetration',
    'expertiserating': 'ExpertiseRating',
    'mhdps': 'MHDps',
    'meleedps': 'MHDps',
    'stamina': 'Stamina',
}


def canonical_stat(name: str) -> str:
    normalized = re.sub(r'[^a-z0-9]', '', name.lower())
    return _STAT_NAMES.get(normalized, normalized)


def _normalized_stats(stats: dict[str, Any]) -> dict[str, float]:
    result: dict[str, float] = {}
    for name, value in stats.items():
        try:
            number = float(value)
        except (TypeError, ValueError):
            continue
        key = canonical_stat(str(name))
        result[key] = result.get(key, 0.0) + number
    return result


def parse_stats_line(line: str | None) -> dict[str, float]:
    """Parse gamedata's ``+12 intellect, +16 spell power`` stat line."""
    result: dict[str, float] = {}
    if not line:
        return result
    for amount, name in re.findall(r'([+-]?\d+(?:\.\d+)?)\s+([^,]+)', line):
        key = canonical_stat(name.strip())
        result[key] = result.get(key, 0.0) + float(amount)
    return result


class GameDataItems:
    """Lazy, shared parser/cache for the pinned wowsims ``items.txt``."""

    def __init__(self, path: str | Path = DEFAULT_ITEMS):
        self.path = Path(path)
        self._stats: dict[int, dict[str, float]] | None = None
        self._metadata: dict[int, dict[str, Any]] | None = None

    def _load(self) -> None:
        if self._stats is not None:
            return
        parsed: dict[int, dict[str, float]] = {}
        metadata: dict[int, dict[str, Any]] = {}
        for item_id, name, lines in cards(self.path.read_text(encoding='utf-8')):
            stats = parse_stats_line(field(lines, 'stats'))
            weapon = field(lines, 'weapon')
            if weapon:
                match = re.search(r'(\d+(?:\.\d+)?)\s+dps\b', weapon, re.IGNORECASE)
                if match:
                    stats['MHDps'] = float(match.group(1))
            parsed[item_id] = stats

            item_line = field(lines, 'item') or ''
            parts = [part.strip() for part in item_line.split(',')]
            classes = field(lines, 'classes') or ''
            level_line = field(lines, 'level') or ''
            ilvl_match = re.search(r'ilvl\s+(\d+)', level_line)
            req_match = re.search(r'requires level (\d+)', level_line, re.IGNORECASE)
            metadata[item_id] = {
                'name': name,
                'quality': parts[0].lower() if parts else '',
                'subclass': parts[-2] if len(parts) >= 3 else '',
                'slot': parts[-1].lower() if len(parts) >= 3 else '',
                'classes': [value.strip().lower() for value in classes.split(',')
                            if value.strip()],
                'set': field(lines, 'set') or '',
                'ilvl': int(ilvl_match.group(1)) if ilvl_match else 0,
                'req_level': int(req_match.group(1)) if req_match else 0,
                'stats_raw': field(lines, 'stats') or '',
                'weapon_raw': weapon or '',
                'binds': field(lines, 'binds') or '',
            }
        self._stats = parsed
        self._metadata = metadata

    @staticmethod
    def _item_id(item: int | str | dict[str, Any]) -> int | None:
        if isinstance(item, dict):
            item_id = item.get('id', item.get('baseItemId'))
        else:
            item_id = item
        return None if item_id is None else int(item_id)

    def metadata_for(self, item: int | str | dict[str, Any]) -> dict[str, Any]:
        """Return subtype, inventory slot and explicit class allowlist."""
        item_id = self._item_id(item)
        if item_id is None:
            return {}
        self._load()
        assert self._metadata is not None
        return dict(self._metadata.get(item_id, {}))

    def stats_for(self, item: int | str | dict[str, Any]) -> dict[str, float]:
        if isinstance(item, dict) and isinstance(item.get('stats'), dict):
            return _normalized_stats(item['stats'])
        item_id = self._item_id(item)
        if item_id is None:
            return {}
        self._load()
        assert self._stats is not None
        return dict(self._stats.get(item_id, {}))


def _candidate_slot(candidate: dict[str, Any]) -> int:
    slot = candidate.get('_slot', candidate.get('slot'))
    if isinstance(slot, int):
        return slot
    normalized = str(slot).strip().lower()
    aliases = {
        'finger': 10, 'ring': 10, 'trinket': 12,
        'one-hand': 14, 'two-hand': 14, 'shield': 15,
        'held in off hand': 15, 'thrown': 16, 'relic': 16,
    }
    names = {name.lower(): index for name, index in SLOT_MAP.items()}
    try:
        if normalized in aliases:
            return aliases[normalized]
        return names[normalized]
    except KeyError as exc:
        raise ValueError(f'Unknown candidate item slot: {slot!r}') from exc


def _score(stats: dict[str, Any], weights: dict[str, Any]) -> float:
    normalized_weights = {canonical_stat(str(name)): float(value)
                          for name, value in weights.items()}
    return sum(float(value) * normalized_weights.get(canonical_stat(str(name)), 0.0)
               for name, value in stats.items())


def _equipped_stats(
    player_state: dict[str, Any], slot: int, items: GameDataItems,
) -> dict[str, float]:
    equipped = player_state['equipment'][slot]
    armory_stats: dict[str, Any] | None = None
    for entry in player_state.get('armory_equipment') or []:
        if SLOT_MAP.get(entry.get('slot')) == slot:
            armory_stats = (entry.get('item') or {}).get('stats')
            break
    # Armory stats include random suffixes and therefore take precedence. A
    # missing/empty armory stat block falls back to the same gamedata source as
    # candidates. Weapon DPS is not an armory stat and is always supplemented.
    stats = (_normalized_stats(armory_stats) if armory_stats
             else items.stats_for(equipped))
    game_stats = items.stats_for(equipped)
    if 'MHDps' in game_stats and 'MHDps' not in stats:
        stats['MHDps'] = game_stats['MHDps']
    return stats


def pawn_delta(
    player_state: dict[str, Any], candidate: dict[str, Any], items: GameDataItems,
) -> float:
    """Estimate candidate DPS gain from per-point DPS weights.

    Rings/trinkets are compared to the weaker equipped member of their pair.
    Procs, caps and set interactions deliberately remain the full sim's job.
    """
    slot = _candidate_slot(candidate)
    compared_slots = ((10, 11) if slot in (10, 11)
                      else (12, 13) if slot in (12, 13) else (slot,))
    weights = player_state.get('dps_per_point', player_state.get('weights')) or {}
    candidate_score = _score(items.stats_for(candidate), weights)
    equipped_score = min(
        _score(_equipped_stats(player_state, index, items), weights)
        for index in compared_slots
    )
    return candidate_score - equipped_score


def prefilter_item(
    player_state: dict[str, Any], candidate: dict[str, Any],
    items: GameDataItems, min_gain_threshold: float = 5,
) -> dict[str, Any] | None:
    """Return a display-ready candidate, or reject an unequippable item.

    Equip validity is checked before Pawn scoring so an invalid row can never
    enter the sim queue, score aggregation or cache lookup.
    """
    config = player_state.get('config') or {}
    class_name = config.get('class_name', config.get('class'))
    if class_name and equip_rejection(class_name, items.metadata_for(candidate)):
        return None
    # Hånd-paritetsregel (kds fund 25/12-26): en offhand-kandidat er ulovlig,
    # når main-hand holder et two-hand våben — 2H optager begge hænder, og
    # motoren ellers simmer kombinationer, spillet aldrig tillader (fx Book of
    # the Dead på en 2H-shaman med falsk +23 DPS).
    if _candidate_slot(candidate) == 15:
        equipment = player_state.get('equipment') or []
        main_spec = equipment[14] if len(equipment) > 14 else None
        if isinstance(main_spec, dict) and main_spec.get('id'):
            main_meta = items.metadata_for(main_spec.get('id')) or {}
            if str(main_meta.get('slot', '')).strip().lower() == 'two-hand':
                return None  # 2H i main hand: offhand kan aldrig sidde samtidig
    result = copy.deepcopy(candidate)
    result['_slot'] = _candidate_slot(candidate)
    # BoE-flag (kds AH-ønske 25/12-26): 'binds when equipped' = køb/salg på
    # AH. Badget er lokale gamedata og kan aldrig knække — priser er et
    # separat lag ovenpå (scripts/ah_sync.py + www/ah_prices.json).
    meta = items.metadata_for(candidate) or {}
    result['boe'] = str(meta.get('binds', '')).strip().lower() == 'binds when equipped'
    result['pawn_delta'] = pawn_delta(player_state, candidate, items)
    # Trinkets (slot 12/13) simmes ALTID (kd 26/12-26: 'har aldrig set et
    # trinket-upgrade-forslag'): trinketvaerdien bor i PROC-effekter, som
    # Pawn-estimatet per definition ikke kan se — saa taerskel-gaettede
    # sorterede netop de vaerdifulde fra. Ringes har rene stats, saa de
    # beholdet taersklen.
    # Relics (totem/idol/libram, slot 16) har samme problem KLASSE-GENERISK
    # (kd 01-01-27): gamedata giver relics ZERO stats, saa Pawn-estimatet er
    # altid 0 — men motoren modellerer effekten (verificeret: Totem of the
    # Storm +0,67 / Burning Totem +2,36 / Totem of Rage equipped = 0,00).
    # Uden undtagelsen staar shamans/druids/paladins relics som +0,0-lignende
    # estimates og simmes aldrig.
    result['worth_simming'] = (
        result['pawn_delta'] >= min_gain_threshold
        or _candidate_slot(candidate) in (12, 13)
        or str(meta.get('subclass', '')).strip() in _RELIC_SUBCLASSES)
    result.setdefault('simmed', False)
    result.setdefault('delta', None)
    return result
