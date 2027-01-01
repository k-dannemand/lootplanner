"""Tests for lootplanner.bis — BiS-target-blokken (kd 27/12-26)."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from lootplanner.bis import (  # noqa: E402
    MAX_ALTERNATIVES,
    build_bis_targets,
    bis_tooltip_ids,
    load_bis_targets,
)

CATALOG = {
    'source': 'wowtbc.gg/warcraftforever/bis-list',
    'fetched_at': '2026-12-27T10:00:00+00:00',
    'specs': {
        'enhancement-shaman': {
            'class': 'shaman', 'spec': 'enhancement', 'simmed': True,
            't1': {
                'gear': {
                    'head': [
                        {'id': 278488, 'name': 'Thaloruun',
                         'alternative': False},
                        {'id': 278972, 'name': 'Hood', 'alternative': True,
                         'delta': -0.5},
                    ],
                    'weapon': [
                        {'id': 19364, 'name': 'Felstriker',
                         'alternative': False},
                    ],
                },
                'enchants': {'head': {'name': 'Arcanum of Rapidity'}},
            },
            'pre-raid': {
                'gear': {
                    'head': [
                        {'id': 227021, 'name': 'Face of Five Thunders',
                         'alternative': False},
                        {'id': 12587, 'name': 'Eye of Rend',
                         'alternative': True, 'delta': -1},
                        {'id': 18807, 'name': 'Helm of Latent Power',
                         'alternative': True, 'delta': -1.5},
                        {'id': 13404, 'name': 'Mask', 'alternative': True,
                         'delta': -2},
                        {'id': 10001, 'name': 'Alt4', 'alternative': True,
                         'delta': -3},
                        {'id': 10002, 'name': 'Alt5 (skæres)', 'alternative':
                         True, 'delta': -4},
                    ],
                },
                'note': {'text': 'You can have up to 3% more hit.'},
            },
        },
    },
}


class FakeItems:
    """Gamedata-stub: kun de id'er testene behøver."""

    _META = {
        278488: {'name': 'Thaloruun', 'quality': 'epic'},
        227021: {'name': 'Face of Five Thunders', 'quality': 'rare'},
    }

    def metadata_for(self, item_id):
        return dict(self._META.get(int(item_id), {}))


def _state():
    return {
        'config': {
            'slug': 'eu/baron-kd',
            'name': 'Baron-kd',
            'class_name': 'shaman',
            'spec_key': 'enhancement',
        },
        'armory_equipment': [
            {'slot': 'Head', 'item': {'baseItemId': 227021,
                                      'name': 'Face of Five Thunders'}},
            {'slot': 'Main Hand', 'item': {'baseItemId': 19019,
                                           'name': 'Rockpounder'}},
        ],
    }


def _rows():
    # 278488 simmed for baron-kd; 19364 har KUN et pawn-estimat.
    return [
        {'player': 'eu/baron-kd', 'id': 278488, 'name': 'Thaloruun',
         'delta': 14.2, 'simmed': True, 'pawn_delta': 12.0},
        {'player': 'eu/baron-kd', 'id': 19364, 'name': 'Felstriker',
         'delta': None, 'simmed': False, 'pawn_delta': 3.1},
        # suffix-variant af samme id: den BEDSTE skal vinde joinet
        {'player': 'eu/baron-kd', 'id': 19364, 'name': 'Felstriker',
         'delta': None, 'simmed': False, 'pawn_delta': 4.0},
    ]


def _candidates():
    return [
        {'id': 278488, 'dungeon': 'Hyjal Summit', 'boss': 'The Wild King'},
        {'id': 19364, 'dungeon': 'Blackrock Spire', 'boss': 'Drakonid'},
    ]


def test_missing_catalog_gives_empty_payload(tmp_path):
    assert build_bis_targets([_state()], rows=[], candidates=[],
                             items=FakeItems(), catalog={}) == {}
    assert load_bis_targets(tmp_path / 'findes-ikke.json') == {}


def test_unknown_spec_is_skipped():
    state = _state()
    state['config'] = {**state['config'], 'class_name': 'deathknight'}
    assert build_bis_targets([state], rows=_rows(), candidates=_candidates(),
                             items=FakeItems(), catalog=CATALOG) == {}


def test_payload_shape_and_join():
    payload = build_bis_targets([_state()], rows=_rows(),
                                 candidates=_candidates(),
                                 items=FakeItems(), catalog=CATALOG)
    assert set(payload) == {'eu/baron-kd'}
    block = payload['eu/baron-kd']
    assert block['source'] == 'wowtbc.gg'
    assert block['simmed'] is True
    # t1-sektionen er først (aktuel indholdsphase)
    assert [section['key'] for section in block['sections']] == ['t1',
                                                                 'pre_raid']
    t1, pre_raid = block['sections']

    # --- t1 head: BiS joinet med sim-tal + drop-kilde
    head = next(slot for slot in t1['slots'] if slot['slot'] == 'head')
    assert head['enchant'] == 'Arcanum of Rapidity'
    bis = head['items'][0]
    assert bis['bis'] is True
    assert bis['our_delta'] == 14.2 and bis['our_simmed'] is True
    assert bis['dungeon'] == 'Hyjal Summit'
    assert bis['boss'] == 'The Wild King'
    assert bis['quality'] == 'epic'
    assert bis['wowhead_url'] == 'https://www.wowhead.com/forever/item=278488'
    # alternativ med uden-for-pool-tal må aldrig opdigte et our_delta
    alt = head['items'][1]
    assert alt['bis'] is False and alt['our_delta'] is None

    # --- pawn-estimat + bedste suffix-variant vinder
    weapon = next(slot for slot in t1['slots'] if slot['slot'] == 'weapon')
    felstriker = weapon['items'][0]
    assert felstriker['our_delta'] == 4.0 and felstriker['our_simmed'] is False

    # --- pre-raid: equipped-flag + note + alternative-cap
    pre_head = next(slot for slot in pre_raid['slots']
                    if slot['slot'] == 'head')
    assert pre_raid['note'] == 'You can have up to 3% more hit.'
    assert pre_head['items'][0]['equipped'] is True
    assert pre_head['equipped_name'] == 'Face of Five Thunders'
    # første er BiS + max 4 alternativer (den 5. skæres væk)
    assert len(pre_head['items']) == 1 + MAX_ALTERNATIVES
    assert pre_head['items'][-1]['id'] == 10001


def test_quest_source_rows_join_and_carry_own_labels():
    """Non-drop-rækker (PvP/quest) skal med i BiS-joinet (kd 01-01-27).

    Five Thunders er T1-BiS hos wowtbc men er ALDRIG dungeon-drops — uden
    quest-rækkerne i ``rows`` viser panelet 'uden for poolen' for items,
    vi har reelle sim-tal for. Quest-rækkerne bærer selv deres
    dungeon/boss-labels, så de også giver drop-kontekst.
    """
    quest_row = {
        'player': 'eu/baron-kd', 'id': 227021,
        'name': 'Face of The Five Thunders',
        'delta': 9.55, 'simmed': True, 'pawn_delta': 8.0,
        'source': 'quest', 'dungeon': 'Quest upgrade',
        'boss': '0.5 quest chain',
    }
    payload = build_bis_targets(
        [_state()], rows=_rows() + [quest_row],
        candidates=_candidates() + [quest_row],
        items=FakeItems(), catalog=CATALOG)
    pre_raid = payload['eu/baron-kd']['sections'][1]
    face = next(item for slot in pre_raid['slots'] if slot['slot'] == 'head'
                for item in slot['items'] if item['id'] == 227021)
    assert face['our_delta'] == 9.55 and face['our_simmed'] is True
    assert face['dungeon'] == 'Quest upgrade'
    assert face['boss'] == '0.5 quest chain'


def test_tooltip_ids_covers_all_items():
    payload = build_bis_targets([_state()], rows=_rows(),
                                candidates=_candidates(),
                                items=FakeItems(), catalog=CATALOG)
    ids = bis_tooltip_ids(payload)
    assert {278488, 278972, 19364, 227021, 12587, 18807, 13404, 10001} <= ids
    assert 10002 not in ids
