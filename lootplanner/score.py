"""Pure per-player and per-dungeon upgrade aggregation."""
from __future__ import annotations

from collections import defaultdict
import re
from typing import Any, Iterable


def _slot_group(slot: Any, class_name: str | None = None) -> str:
    normalized = re.sub(r'\s+', ' ', str(slot).strip().lower())
    if normalized.startswith('finger') or normalized == 'ring':
        return 'finger'
    if normalized.startswith('trinket'):
        return 'trinket'
    if normalized in {'ranged', 'relic', 'thrown'}:
        # ItemSlot 16 is independent of the melee weapon configuration.
        return 'ranged'
    main_hand = normalized in {'main hand', 'one-hand', 'two-hand'}
    off_hand = normalized in {'off hand', 'held in off hand', 'shield'}
    if main_hand or off_hand:
        if (class_name or '').strip().lower() == 'shaman':
            # Enhancement is the group's sole dual wielder. Its valid candidates
            # have no two-handers (equip.py rejects those), so MH and OH are two
            # independent choices rather than mutually exclusive alternatives.
            return 'weapon-main' if main_hand else 'weapon-off'
        # Warlock/Druid cannot dual wield: every 1H/2H/off-hand/shield row is an
        # alternative within one hand configuration and only the best may count.
        return 'weapon'
    return normalized


def _effective_delta(row: dict[str, Any]) -> float:
    delta = row.get('delta') if row.get('simmed', True) else row.get('pawn_delta')
    if delta is None:
        delta = row.get('delta', row.get('pawn_delta'))
    if delta is None:
        raise ValueError('A scored item needs delta or pawn_delta')
    return float(delta)


def _public_item(row: dict[str, Any]) -> dict[str, Any]:
    source = row.get('item') or {}
    item_id = int(row.get('id', source.get('id', source.get('baseItemId'))))
    public = {
        'id': item_id,
        'name': row.get('name', source.get('name', f'Item {item_id}')),
        'slot': row.get('slot', source.get('slot')),
        'boss': row.get('boss', ''),
        'delta': _effective_delta(row),
        'simmed': bool(row.get('simmed', True)),
        'pawn_delta': (None if row.get('pawn_delta') is None
                       else float(row['pawn_delta'])),
        'suffix': row.get('suffix', source.get('suffix', 0)) or 0,
    }
    if row.get('set'):
        public['set'] = row['set']
        public['set_equipped'] = int(row.get('set_equipped', 0))
        public['set_bonus_pending'] = bool(row.get('set_bonus_pending', False))
    if row.get('boe'):
        public['boe'] = True
    return public


def score_results(
    rows: Iterable[dict[str, Any]],
    badge_threshold: float = 15,
    player_classes: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Return group-ranked dungeons and independently ranked player views.

    The best effective delta per player/dungeon/equip group contributes only
    when positive. Full sim deltas win over their Pawn estimate; unsimmed rows
    use ``pawn_delta``. Duplicate drops of the same item/suffix/slot are counted
    only once. Negative best rows remain in ``items`` as downgrade information.
    """
    grouped: dict[tuple[str, str, str], dict[tuple[str, int, str], dict[str, Any]]] = {}
    metadata: dict[tuple[str, str], dict[str, Any]] = {}
    for original in rows:
        row = dict(original)
        player = str(row['player'])
        dungeon = str(row['dungeon'])
        class_name = (player_classes or {}).get(player)
        slot_group = _slot_group(
            row.get('slot', (row.get('item') or {}).get('slot')), class_name,
        )
        source = row.get('item') or {}
        item_id = int(row.get('id', source.get('id', source.get('baseItemId'))))
        suffix = row.get('suffix', source.get('suffix', 0)) or 0
        item_key = (slot_group, item_id, str(suffix))
        metadata[(player, dungeon)] = {
            'map_id': int(row.get('map_id', 0)),
            'raid': bool(row.get('raid')),
            'players': int(row.get('players') or 0),
        }
        group_key = (player, dungeon, slot_group)
        entry = grouped.setdefault(group_key, {})
        # First deduplicate repeated boss rows for the same drop, then choose
        # the best distinct drop for the slot.
        previous = entry.get(item_key)
        if previous is None or _effective_delta(row) > _effective_delta(previous):
            entry[item_key] = row

    dungeons: dict[str, dict[str, Any]] = {}
    player_views: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for (player, dungeon, _slot), candidates in grouped.items():
        dungeon_key = (player, dungeon)
        best = max(candidates.values(), key=lambda row: (
            _effective_delta(row),
            -int(row.get('id', (row.get('item') or {}).get('id', 0))),
        ))
        bucket = dungeons.setdefault(dungeon, {
            'dungeon': dungeon,
            'map_id': metadata[dungeon_key]['map_id'],
            **({'raid': True, '_raid_players': metadata[dungeon_key]['players']}
               if metadata[dungeon_key]['raid'] else {}),
            '_players': {},
        })
        player_bucket = bucket['_players'].setdefault(player, {
            'slug': player, 'gain': 0.0, 'items': [],
        })
        best_delta = _effective_delta(best)
        player_bucket['gain'] += max(0.0, best_delta)
        player_bucket['items'].append(_public_item(best))

    ranked_dungeons = []
    for dungeon, bucket in dungeons.items():
        players = []
        for player, value in bucket['_players'].items():
            value['items'].sort(key=lambda item: (-item['delta'], item['id']))
            players.append(value)
            player_views[player].append({
                'dungeon': dungeon,
                'map_id': bucket['map_id'],
                'gain': value['gain'],
                'items': value['items'],
            })
        players.sort(key=lambda value: value['slug'])
        gains = [value['gain'] for value in players]
        ranked_dungeons.append({
            'dungeon': dungeon,
            'map_id': bucket['map_id'],
            **({'raid': True, 'raid_players': bucket['_raid_players']}
               if bucket.get('raid') else {}),
            'group_gain': sum(gains),
            'badges': {
                'count': sum(gain >= badge_threshold for gain in gains),
                'threshold': badge_threshold,
            },
            'players': players,
        })
    ranked_dungeons.sort(key=lambda value: (-value['group_gain'], value['dungeon']))
    for values in player_views.values():
        values.sort(key=lambda value: (-value['gain'], value['dungeon']))
    return {'dungeons': ranked_dungeons, 'players': dict(player_views)}
