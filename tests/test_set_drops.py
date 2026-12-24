import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from lootplanner.set_drops import build_set_drops  # noqa: E402


class StubItems:
    """metadata_for() stub matching GameDataItems' contract."""

    SETS = {2: 'The Elements', 3: 'The Elements', 5: 'The Elements',
            6: 'The Elements', 7: 'Grovekeeper Eclipse'}

    def metadata_for(self, item_id):
        return {'set': self.SETS.get(int(item_id), '')}


def row(item_id, name, slot, dungeon, boss, pawn_delta, **extra):
    base = {
        'player': 'eu/baron-kd',
        'id': item_id,
        'name': name,
        'slot': slot,
        'suffix': 0,
        'dungeon': dungeon,
        'map_id': 329,
        'boss': boss,
        'pawn_delta': pawn_delta,
        'worth_simming': pawn_delta >= 5,
        'item': {'id': item_id, 'name': name},
    }
    base.update(extra)
    return base


def by_id(catalogue, item_id):
    return [piece for piece in catalogue if piece['id'] == item_id]


def inputs():
    rows = [
        # Stratholme legs: the set piece loses its slot to a plain item.
        row(1, 'Plaguehound Leggings', 'legs', 'Stratholme', 'Balnazzar', -0.6),
        row(2, 'Kilt of the Elements', 'legs', 'Stratholme', 'Baron Rivendare',
            -1.4, set='The Elements', set_equipped=2, set_bonus_pending=True),
        # Scholomance feet: same story.
        row(3, 'Boots of the Elements', 'feet', 'Scholomance', 'Kirtonos',
            0.1, set='The Elements', set_equipped=2, set_bonus_pending=False),
        row(4, 'Bloodmail Boots', 'feet', 'Scholomance', 'Kirtonos', 0.4),
        # Scholomance head: the set piece IS the winner.
        row(5, 'Coif of the Elements', 'head', 'Scholomance', 'Gandling',
            2.0, set='The Elements', set_equipped=2, set_bonus_pending=False),
    ]
    player_states = {'eu/baron-kd': {'armory_equipment': [
        # Cord of the Elements: worn, and dropped in UBRS.
        {'slot': 'Waist', 'item': {'name': 'Cord of the Elements',
                                   'baseItemId': '6'}},
        # Raid-set piece whose set has NO pool drops: must stay out.
        {'slot': 'Head', 'item': {'name': 'Grovekeeper Helm',
                                  'baseItemId': '7'}},
    ]}}
    candidates = [
        {'id': 6, 'dungeon': 'Upper Blackrock Spire', 'map_id': 229,
         'boss': 'Wyrmthalak'},
    ]
    return rows, player_states, candidates


def test_slot_losers_are_catalogued_with_the_winner():
    rows, player_states, candidates = inputs()

    catalogue = build_set_drops(
        rows, player_states, {'eu/baron-kd': 'Shaman'},
        StubItems(), candidates,
    )

    kilt = by_id(catalogue, 2)
    assert len(kilt) == 1
    assert kilt[0]['status'] == 'lost'
    assert kilt[0]['lost_slot_to'] == {'id': 1, 'name': 'Plaguehound Leggings'}
    assert kilt[0]['delta'] == -1.4
    assert kilt[0]['simmed'] is False
    assert kilt[0]['set'] == 'The Elements'
    assert kilt[0]['set_equipped'] == 2
    assert kilt[0]['wowhead_url'] == 'https://www.wowhead.com/forever/item=2'

    boots = by_id(catalogue, 3)
    assert boots[0]['status'] == 'lost'
    assert boots[0]['lost_slot_to']['name'] == 'Bloodmail Boots'

    # The plain winners are not set pieces and never appear in the catalogue.
    assert by_id(catalogue, 1) == []
    assert by_id(catalogue, 4) == []


def test_won_pieces_carry_no_lost_flag():
    rows, player_states, candidates = inputs()

    catalogue = build_set_drops(
        rows, player_states, {'eu/baron-kd': 'Shaman'},
        StubItems(), candidates,
    )

    coif = by_id(catalogue, 5)
    assert len(coif) == 1
    assert coif[0]['status'] == 'won'
    assert coif[0]['lost_slot_to'] is None
    assert coif[0]['delta'] == 2.0


def test_worn_pieces_are_included_with_drop_context():
    rows, player_states, candidates = inputs()

    catalogue = build_set_drops(
        rows, player_states, {'eu/baron-kd': 'Shaman'},
        StubItems(), candidates,
    )

    cord = by_id(catalogue, 6)
    assert len(cord) == 1
    assert cord[0]['status'] == 'worn'
    assert cord[0]['lost_slot_to'] is None
    assert cord[0]['delta'] is None
    assert cord[0]['pawn_delta'] is None
    assert cord[0]['simmed'] is False
    # dungeon/boss context comes from the loot pool candidates
    assert cord[0]['dungeon'] == 'Upper Blackrock Spire'
    assert cord[0]['map_id'] == 229
    assert cord[0]['boss'] == 'Wyrmthalak'
    assert cord[0]['set_equipped'] == 1
    assert cord[0]['set_bonus_pending'] is False
    assert cord[0]['slot'] == 'waist'

    # A worn piece of a set with no pool drops stays out of the catalogue.
    assert by_id(catalogue, 7) == []


def test_duplicate_boss_rows_dedupe_to_the_best_instance():
    rows, player_states, candidates = inputs()
    # Same piece drops from two bosses in the same dungeon: only the better
    # (full-simmed) instance is catalogued, mirroring score_results.
    rows.append(row(3, 'Boots of the Elements', 'feet', 'Scholomance',
                    'Jandice Barov', 0.9, delta=0.9, simmed=True,
                    set='The Elements', set_equipped=2,
                    set_bonus_pending=False))
    rows.append(row(4, 'Bloodmail Boots', 'feet', 'Scholomance',
                    'Jandice Barov', 0.4))

    catalogue = build_set_drops(
        rows, player_states, {'eu/baron-kd': 'Shaman'},
        StubItems(), candidates,
    )

    boots = by_id(catalogue, 3)
    assert len(boots) == 1
    assert boots[0]['boss'] == 'Jandice Barov'
    assert boots[0]['delta'] == 0.9
    assert boots[0]['simmed'] is True
    # The deduped set piece (0.9) now beats Bloodmail (0.4), so it WINS.
    assert boots[0]['status'] == 'won'
    assert boots[0]['lost_slot_to'] is None


def test_full_sim_delta_wins_over_pawn_estimate_for_status():
    rows, player_states, candidates = inputs()
    # The set piece sims above its Pawn estimate and beats the plain winner.
    rows.append(row(2, 'Kilt of the Elements', 'legs', 'Stratholme',
                    'Baron Rivendare', -1.4, delta=1.2, simmed=True,
                    set='The Elements', set_equipped=2,
                    set_bonus_pending=True))

    catalogue = build_set_drops(
        rows, player_states, {'eu/baron-kd': 'Shaman'},
        StubItems(), candidates,
    )

    kilt = by_id(catalogue, 2)
    assert len(kilt) == 1
    assert kilt[0]['status'] == 'won'
    assert kilt[0]['delta'] == 1.2
    assert kilt[0]['simmed'] is True


def test_empty_inputs_yield_empty_catalogue():
    catalogue = build_set_drops(
        [], {'eu/baron-kd': {'armory_equipment': [
            {'slot': 'Waist', 'item': {'name': 'Cord', 'baseItemId': '6'}},
        ]}},
        {'eu/baron-kd': 'Shaman'}, StubItems(), None,
    )
    assert catalogue == []
