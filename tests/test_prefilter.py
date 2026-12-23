import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from lootplanner.prefilter import GameDataItems, pawn_delta, prefilter_item  # noqa: E402


SAMPLE = '''280065 Behemoth Bones
item      rare, Miscellaneous, trinket
stats     +34 attack power
=======
280066 Trousers of the Ebon Giant
item      rare, Cloth, legs
stats     +21 spell power, +20 stamina, +16 spirit
=======
280068 Bloody Claws of Attack
item      rare, Fist Weapon, one-hand
stats     +8 attack power, +7 crit rating
weapon    73 - 136 damage, speed 2.60, 40.2 dps
=======
10249 Master's Cloak
item      uncommon, Cloth, back
stats     +5 intellect, +5 strength
=======
'''


def state():
    equipment = [{} for _ in range(17)]
    equipment[10] = {'id': 500}
    equipment[11] = {'id': 501}
    return {
        'equipment': equipment,
        'dps_per_point': {'AttackPower': 0.5, 'SpellDamage': 2.0,
                          'Strength': 1.0, 'Intellect': 0.25},
        'armory_equipment': [
            {'slot': 'Finger 1', 'item': {'baseItemId': '500',
                                          'stats': {'attackPower': 20}}},
            {'slot': 'Finger 2', 'item': {'baseItemId': '501',
                                          'stats': {'attackPower': 4}}},
        ],
    }


def test_gamedata_parser_reads_stats_and_weapon_dps(tmp_path):
    path = tmp_path / 'items.txt'
    path.write_text(SAMPLE)
    items = GameDataItems(path)

    assert items.stats_for(280066) == {
        'SpellDamage': 21.0, 'Stamina': 20.0, 'Spirit': 16.0,
    }
    assert items.stats_for(280068) == {
        'AttackPower': 8.0, 'CritRating': 7.0, 'MHDps': 40.2,
    }


def test_pawn_delta_uses_candidate_stats_and_weakest_equipped_ring(tmp_path):
    path = tmp_path / 'items.txt'
    path.write_text(SAMPLE + '''600 Upgrade Ring
item      epic, Miscellaneous, finger
stats     +30 attack power
''')
    items = GameDataItems(path)
    candidate = {'id': 600, 'slot': 'finger'}

    assert pawn_delta(state(), candidate, items) == pytest.approx(13.0)


def test_armory_stats_win_but_missing_equipped_item_falls_back_to_gamedata(tmp_path):
    path = tmp_path / 'items.txt'
    path.write_text(SAMPLE + '''700 New Cloak
item      rare, Cloth, back
stats     +20 intellect
''')
    items = GameDataItems(path)
    player = state()
    player['equipment'][3] = {'id': 10249}
    # Armory has 10+10 rather than base item's 5+5, including its suffix.
    player['armory_equipment'].append({
        'slot': 'Back',
        'item': {'baseItemId': '10249',
                 'stats': {'intellect': 10, 'strength': 10}},
    })

    assert pawn_delta(player, {'id': 700, 'slot': 'back'}, items) == pytest.approx(-7.5)


def test_prefilter_marks_low_estimates_without_hiding_them(tmp_path):
    path = tmp_path / 'items.txt'
    path.write_text(SAMPLE)
    items = GameDataItems(path)

    result = prefilter_item(
        state(), {'id': 280066, 'name': 'Trousers', 'slot': 'legs'},
        items, min_gain_threshold=5,
    )

    assert result['pawn_delta'] == pytest.approx(42.0)
    assert result['worth_simming'] is True
    low = prefilter_item(
        state(), {'id': 280065, 'name': 'Bones', 'slot': 'trinket'},
        items, min_gain_threshold=20,
    )
    assert low['pawn_delta'] == pytest.approx(17.0)
    assert low['worth_simming'] is False
    assert low['simmed'] is False
