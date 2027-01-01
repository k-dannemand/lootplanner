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
    # Trinkets simmes ALTID (kd 26/12-26): procs er usynlige for Pawn, saa
    # lav pawn_delta maa laengere ekskludere dem fra fuld sim.
    assert low['worth_simming'] is True
    assert low['simmed'] is False


TWO_HAND_SAMPLE = SAMPLE + """900 Great Two-Hand Axe
item      epic, Axe, two-hand
stats     +40 attack power
weapon    120 - 220 damage, speed 3.40, 50.0 dps
=======
901 Caster Frill
item      epic, Miscellaneous, held in off hand
stats     +18 spell power
=======
902 One-Hand Blade
item      rare, Sword, one-hand
stats     +10 attack power
weapon    50 - 100 damage, speed 2.20, 34.1 dps
=======
"""


def _hand_state(main_id=None, off_id=None):
    player = state()
    player['equipment'][14] = {'id': main_id} if main_id else {}
    player['equipment'][15] = {'id': off_id} if off_id else {}
    return player


def test_offhand_candidate_rejected_while_two_hand_equipped(tmp_path):
    path = tmp_path / 'items.txt'
    path.write_text(TWO_HAND_SAMPLE)
    items = GameDataItems(path)
    player = _hand_state(main_id=900)  # 2H i main hand
    result = prefilter_item(player, {'id': 901, 'slot': 'held in off hand'},
                            items)
    assert result is None  # 2H optager begge hænder: frill er ulovlig


def test_offhand_candidate_allowed_with_one_hand_equipped(tmp_path):
    path = tmp_path / 'items.txt'
    path.write_text(TWO_HAND_SAMPLE)
    items = GameDataItems(path)
    player = _hand_state(main_id=902, off_id=901)  # 1H + frill: lovligt
    result = prefilter_item(player, {'id': 901, 'slot': 'held in off hand'},
                            items)
    assert result is not None
def test_boe_flag_marks_binds_when_equipped(tmp_path):
    """BoE-badge-grundlaget (kds AH-oenske): binds-when-equipped skal flages."""
    path = tmp_path / 'items.txt'
    path.write_text(SAMPLE + """800 Buyable Ring
item      epic, Miscellaneous, finger
stats     +20 spell power
binds     binds when equipped
=======
801 Soulbound Ring
item      epic, Miscellaneous, finger
stats     +20 spell power
binds     binds when picked up
=======
""")
    from lootplanner.prefilter import GameDataItems, prefilter_item
    items = GameDataItems(path)
    boe = prefilter_item(_hand_state(), {'id': 800, 'slot': 'Finger 1'}, items)
    bop = prefilter_item(_hand_state(), {'id': 801, 'slot': 'Finger 1'}, items)
    assert boe is not None and boe.get('boe') is True
    assert bop is not None and bop.get('boe') is False


def test_trinkets_always_worth_simming(tmp_path):
    """Trinkets bor i proc-effekter Pawn ikke kan se (kd 26/12-26) — de
    simmes ALTID, ogsaa med pawn_delta under taersklen. Ringe (rene stats)
    beholdet taersklen."""
    path = tmp_path / 'items.txt'
    path.write_text(SAMPLE + """900 Proc Trinket
item      epic, Miscellaneous, trinket
stats     +5 strength
bonding   binds when picked up
=======
901 Plain Ring
item      epic, Miscellaneous, finger
stats     +5 strength
bonding   binds when picked up
=======
""")
    from lootplanner.prefilter import GameDataItems, prefilter_item
    items = GameDataItems(path)
    trinket = prefilter_item(_hand_state(), {'id': 900, 'slot': 'Trinket 1'},
                             items, min_gain_threshold=50)
    ring = prefilter_item(_hand_state(), {'id': 901, 'slot': 'Finger 1'},
                          items, min_gain_threshold=50)
    assert trinket is not None and trinket['worth_simming'] is True
    assert ring is not None and ring['worth_simming'] is False


def test_relics_always_worth_simming(tmp_path):
    """Relics (totem/idol/libram) har ZERO stats i gamedata — Pawn-estimatet
    er altid 0, saa taersklen sorterer dem ALDRIG til sim (kd 01-01-27:
    shamans/druids/paladins relics stod som +0,0-estimater, aldrig simmet,
    mens motoren sagtens kan modellere dem). Ranged-vaaben (wands) har rene
    stats og beholdet taersklen."""
    path = tmp_path / 'items.txt'
    path.write_text(SAMPLE + """910 Effect Totem
item      epic, Totem, relic
bonding   binds when picked up
=======
911 Stat Wand
item      epic, Wand, ranged
stats     +2 strength
bonding   binds when picked up
=======
""")
    from lootplanner.prefilter import GameDataItems, prefilter_item
    items = GameDataItems(path)
    totem = prefilter_item(_hand_state(), {'id': 910, 'slot': 'relic'},
                           items, min_gain_threshold=50)
    wand = prefilter_item(_hand_state(), {'id': 911, 'slot': 'Ranged'},
                          items, min_gain_threshold=50)
    assert totem is not None and totem['worth_simming'] is True
    assert totem['pawn_delta'] == 0.0  # zero stats: estimatet er 0, simmen er alt
    assert wand is not None and wand['worth_simming'] is False
