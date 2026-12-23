import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from lootplanner.score import score_results  # noqa: E402


def row(player, dungeon, item_id, slot, delta, **extra):
    value = {
        'player': player,
        'dungeon': dungeon,
        'map_id': 230 if dungeon == 'BRD' else 289,
        'item': {'id': item_id, 'name': f'Item {item_id}'},
        'slot': slot,
        'delta': delta,
        'simmed': True,
        'pawn_delta': None,
        'boss': 'Boss',
        'suffix': 0,
    }
    value.update(extra)
    return value


def test_scores_best_item_once_per_slot_and_ranks_group_and_players():
    rows = [
        row('shaman', 'BRD', 1, 'head', 8),
        row('shaman', 'BRD', 2, 'head', 12),
        # Same drop repeated by another boss must only count once.
        row('shaman', 'BRD', 2, 'head', 12, boss='Other boss'),
        row('shaman', 'BRD', 3, 'waist', 4),
        row('warlock', 'BRD', 4, 'chest', 20),
        row('druid', 'BRD', 5, 'feet', 2),
        row('shaman', 'Scholo', 6, 'head', 25),
        row('warlock', 'Scholo', 7, 'chest', -3),
        row('druid', 'Scholo', 8, 'feet', 16),
    ]

    result = score_results(rows, badge_threshold=15)

    # Negative best-in-slot rows remain visible but cannot lower dungeon gain.
    assert [dungeon['dungeon'] for dungeon in result['dungeons']] == ['Scholo', 'BRD']
    assert result['dungeons'][0]['group_gain'] == pytest.approx(41)
    brd = result['dungeons'][1]
    assert brd['group_gain'] == pytest.approx(38)
    assert brd['badges'] == {'count': 2, 'threshold': 15}
    assert {p['slug']: p['gain'] for p in brd['players']} == {
        'shaman': 16, 'warlock': 20, 'druid': 2,
    }
    shaman_brd = next(p for p in brd['players'] if p['slug'] == 'shaman')
    assert [item['id'] for item in shaman_brd['items']] == [2, 3]
    assert result['players']['shaman'][0]['dungeon'] == 'Scholo'
    assert result['players']['shaman'][1]['gain'] == pytest.approx(16)


def test_unsimmed_rows_use_pawn_estimate_and_remain_explicitly_unsimmed():
    result = score_results([
        row('shaman', 'BRD', 1, 'head', None, simmed=False, pawn_delta=7.25),
        row('shaman', 'BRD', 2, 'waist', 11.5, pawn_delta=10.0),
    ])

    player = result['dungeons'][0]['players'][0]
    assert player['gain'] == pytest.approx(18.75)
    assert player['items'][0]['delta'] == pytest.approx(11.5)
    assert player['items'][0]['simmed'] is True
    estimate = next(item for item in player['items'] if item['id'] == 1)
    assert estimate['delta'] == pytest.approx(7.25)
    assert estimate['pawn_delta'] == pytest.approx(7.25)
    assert estimate['simmed'] is False


def test_paired_slots_have_one_shared_best_entry():
    result = score_results([
        row('shaman', 'BRD', 1, 'Finger 1', 5),
        row('shaman', 'BRD', 2, 'finger', 9),
        row('shaman', 'BRD', 3, 'Trinket', 7),
        row('shaman', 'BRD', 4, 'trinket', 6),
    ])

    player = result['dungeons'][0]['players'][0]
    assert player['gain'] == pytest.approx(16)
    assert {item['id'] for item in player['items']} == {2, 3}


def test_non_dual_wield_hand_slots_are_one_choice_and_ranged_is_independent():
    result = score_results([
        row('warlock', 'BRD', 1, 'main hand', 8),
        row('warlock', 'BRD', 2, 'one-hand', 9),
        row('warlock', 'BRD', 3, 'two-hand', 12),
        row('warlock', 'BRD', 4, 'held in off hand', 4),
        row('warlock', 'BRD', 5, 'ranged', 3),
        row('warlock', 'BRD', 6, 'head', -5),
    ], player_classes={'warlock': 'warlock'})

    player = result['dungeons'][0]['players'][0]
    assert player['gain'] == pytest.approx(15)
    assert {item['id'] for item in player['items']} == {3, 5, 6}
    assert next(item for item in player['items'] if item['id'] == 6)['delta'] == -5


def test_dual_wield_shaman_has_separate_main_and_off_hand_choices():
    result = score_results([
        row('shaman', 'BRD', 1, 'main hand', 8),
        row('shaman', 'BRD', 2, 'one-hand', 9),
        row('shaman', 'BRD', 3, 'off hand', 7),
        row('shaman', 'BRD', 4, 'held in off hand', 6),
        row('shaman', 'BRD', 5, 'shield', 5),
        row('shaman', 'BRD', 6, 'relic', 2),
    ], player_classes={'shaman': 'shaman'})

    player = result['dungeons'][0]['players'][0]
    assert player['gain'] == pytest.approx(18)
    assert {item['id'] for item in player['items']} == {2, 3, 6}


def test_negative_best_rows_are_listed_but_contribute_zero_to_gain():
    result = score_results([
        row('druid', 'BRD', 1, 'head', -5),
        row('druid', 'BRD', 2, 'feet', 4),
        row('druid', 'BRD', 3, 'two-hand', -7),
    ], player_classes={'druid': 'druid'})

    player = result['dungeons'][0]['players'][0]
    assert player['gain'] == pytest.approx(4)
    assert result['dungeons'][0]['group_gain'] == pytest.approx(4)
    assert {item['id']: item['delta'] for item in player['items']} == {
        1: -5, 2: 4, 3: -7,
    }
