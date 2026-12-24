"""Set-piece catalogue for the Set drops tab (#8).

``score.score_results`` compresses the loot pool to the best item per
(player, dungeon, slot group) before anything reaches planner.json, so set
pieces that lose their slot vanish from the payload — even though a losing
piece can still be the right take for a set bonus. This module rebuilds the
full set-piece view from the pre-scoring ``rows`` list plus gamedata set
metadata and returns it as an additive ``set_drops`` block:

* ``status: 'won'``  — the piece survived scoring (it is the slot winner in
  its dungeon) and its delta is the one shown everywhere else;
* ``status: 'lost'`` — the piece lost its (player, dungeon, slot group) to a
  better item; ``lost_slot_to`` names the winner. The piece's own delta
  (mostly a Pawn estimate) is still published so the set-chasing trade-off
  is visible;
* ``status: 'worn'`` — the piece is already equipped (such candidates are
  filtered out of ``rows`` by the equipped-ids guard in ``cli.py``; that
  filter stays intact — the catalogue adds these rows back separately).

The winner grouping mirrors ``score_results`` exactly (same ``_slot_group``
and duplicate-drop dedupe) so 'won' can never disagree with the main tab.
"""
from __future__ import annotations

from typing import Any, Iterable

from .publish import WOWHEAD_ITEM
from .score import _effective_delta, _slot_group
from .sets import equipped_set_counts


def _winner_key(row: dict[str, Any]) -> tuple[float, int]:
    """Mirror score_results' max() ordering (delta first, low id wins ties)."""
    item_id = int(row.get('id', (row.get('item') or {}).get('id', 0)))
    return (_effective_delta(row), -item_id)


def _public_piece(
    row: dict[str, Any],
    player: str,
    status: str,
    lost_slot_to: dict[str, Any] | None = None,
) -> dict[str, Any]:
    item_id = int(row.get('id', (row.get('item') or {}).get('id')))
    piece = {
        'player': player,
        'id': item_id,
        'name': row.get('name', (row.get('item') or {}).get('name', f'Item {item_id}')),
        'slot': row.get('slot', (row.get('item') or {}).get('slot')),
        'suffix': row.get('suffix', 0) or 0,
        'wowhead_url': WOWHEAD_ITEM.format(id=item_id),
        'set': row['set'],
        'set_equipped': int(row.get('set_equipped', 0)),
        'set_bonus_pending': bool(row.get('set_bonus_pending', False)),
        'dungeon': row.get('dungeon'),
        'map_id': int(row.get('map_id', 0) or 0),
        'boss': row.get('boss') or '',
        'status': status,
        'lost_slot_to': lost_slot_to,
        'delta': _effective_delta(row) if row.get('delta') is not None \
            or row.get('pawn_delta') is not None else None,
        'simmed': bool(row.get('simmed', False)),
        'pawn_delta': (None if row.get('pawn_delta') is None
                       else float(row['pawn_delta'])),
    }
    return piece


def build_set_drops(
    rows: Iterable[dict[str, Any]],
    player_states: dict[str, dict[str, Any]],
    player_classes: dict[str, str | None],
    items: Any,
    candidates: Iterable[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Every set piece per player: pool drops with win/loss status + worn pieces.

    ``rows`` are the post-queue candidate rows (all pieces, including slot
    losers); ``candidates`` are the flattened loot rows used only to give
    already-worn pieces their dungeon/boss context. Worn pieces are included
    only for sets that also have drops in the pool, keeping the catalogue
    scoped to what the Set drops tab is about.
    """
    # Dedupe repeated boss rows for the same drop within a slot group, then
    # pick the winner per (player, dungeon, slot group) — same rules as
    # score_results, so the statuses agree with the published winners.
    # ALL rows enter the grouping (a set piece's real competition includes
    # non-set items); only set rows are catalogued afterwards.
    grouped: dict[tuple[str, str, str], dict[tuple[int, str], dict[str, Any]]] = {}
    for original in rows:
        row = dict(original)
        player = str(row['player'])
        class_name = player_classes.get(player)
        slot_group = _slot_group(
            row.get('slot', (row.get('item') or {}).get('slot')), class_name,
        )
        item_id = int(row.get('id', (row.get('item') or {}).get('id')))
        suffix = row.get('suffix', (row.get('item') or {}).get('suffix', 0)) or 0
        item_key = (item_id, str(suffix))
        entry = grouped.setdefault((player, str(row['dungeon']), slot_group), {})
        previous = entry.get(item_key)
        if previous is None or _effective_delta(row) > _effective_delta(previous):
            entry[item_key] = row

    catalogue: list[dict[str, Any]] = []
    sets_in_pool: dict[str, set[str]] = {}
    for (player, dungeon, _slot), entry in grouped.items():
        winner = max(entry.values(), key=_winner_key)
        winner_id = int(winner.get('id', (winner.get('item') or {}).get('id')))
        for row in entry.values():
            if not row.get('set'):
                continue  # plain items: they compete, but are not catalogued
            status = 'won' if int(row['id']) == winner_id else 'lost'
            lost_slot_to = None
            if status == 'lost':
                lost_slot_to = {
                    'id': winner_id,
                    'name': winner.get('name',
                                       (winner.get('item') or {}).get('name',
                                               f'Item {winner_id}')),
                }
            catalogue.append(_public_piece(row, player, status, lost_slot_to))
            sets_in_pool.setdefault(player, set()).add(row['set'])

    # Already-worn pieces: excluded from `rows` by the equipped-ids filter in
    # cli.py (which stays untouched), so rebuild them from armory data for
    # every set that also has pool drops for this player.
    drop_locations: dict[int, dict[str, Any]] = {}
    for candidate in candidates or []:
        drop_locations.setdefault(int(candidate.get('id', 0) or 0), candidate)
    for player, state in player_states.items():
        pool_sets = sets_in_pool.get(player)
        if not pool_sets:
            continue
        worn_counts = equipped_set_counts(state.get('armory_equipment'), items)
        for entry in state.get('armory_equipment') or []:
            item = entry.get('item') or {}
            base = item.get('baseItemId')
            if not base:
                continue
            base = int(base)
            set_name = items.metadata_for(base).get('set')
            if not set_name or set_name not in pool_sets:
                continue
            context = drop_locations.get(base)
            row = {
                'id': base,
                'name': item.get('name', f'Item {base}'),
                'slot': str(entry.get('slot', '')).strip().lower() or None,
                'suffix': 0,
                'set': set_name,
                'set_equipped': worn_counts.get(set_name, 0),
                'set_bonus_pending': False,
                'dungeon': context.get('dungeon') if context else None,
                'map_id': int(context.get('map_id', 0) or 0) if context else 0,
                'boss': (context.get('boss') or '') if context else '',
                'delta': None,
                'pawn_delta': None,
            }
            catalogue.append(_public_piece(row, player, 'worn'))

    catalogue.sort(key=lambda piece: (
        piece['player'], piece['set'], piece['dungeon'] or '',
        piece['status'] != 'worn', -_piece_order_delta(piece), piece['id'],
    ))
    return catalogue


def _piece_order_delta(piece: dict[str, Any]) -> float:
    delta = piece.get('delta')
    return float(delta) if delta is not None else float('-inf')
