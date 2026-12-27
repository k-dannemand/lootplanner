import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from lootplanner.publish import build_planner, publish_planner  # noqa: E402


def inputs():
    characters = [{
        'config': {
            'slug': 'eu/baron-kd', 'name': 'Baron-kd', 'class': 'Shaman',
            'spec': 'Enhancement', 'race': 'Troll',
        },
        'baseline_dps': 1234.567,
        'gear_hash': 'abc123',
        'weights': {'weights_updated': '2026-12-23T15:00:00+00:00'},
        'armory_equipment': [
            {'slot': 'Head', 'item': {'name': 'Old Helm', 'baseItemId': '999'}},
            {'slot': 'Finger 1', 'item': {'name': 'Ring A', 'baseItemId': '998'}},
            {'slot': 'Finger 2', 'item': {'name': 'Ring B', 'baseItemId': '997'}},
            {'slot': 'Main Hand', 'item': {'name': 'Axe of Doom', 'baseItemId': '996'}},
            {'slot': 'Off Hand', 'item': {'name': 'Bulwark', 'baseItemId': '995',
                                          'type': 'Shield'}},
        ],
    }]
    scored = {'dungeons': [{
        'dungeon': 'BRD', 'map_id': 230, 'group_gain': 18.5,
        'badges': {'count': 1, 'threshold': 15},
        'players': [{'slug': 'eu/baron-kd', 'gain': 18.5, 'items': [
            {'id': 123, 'name': 'Upgrade', 'slot': 'head', 'boss': 'Boss',
             'delta': 20.25, 'simmed': True, 'pawn_delta': 18.0, 'suffix': 0},
            {'id': 124, 'name': 'Estimate', 'slot': 'waist', 'boss': 'Boss 2',
             'delta': -1.75, 'simmed': False, 'pawn_delta': -1.75,
             'suffix': 12733},
            {'id': 16719, 'name': 'Wildheart Kilt', 'slot': 'legs',
             'boss': 'Boss 3', 'delta': 6.8, 'simmed': True,
             'pawn_delta': 5.5, 'suffix': 0,
             'set': 'Wildheart Raiment', 'set_equipped': 1,
             'set_bonus_pending': True},
        ]}],
    }]}
    stats = {'cached': 2, 'remaining': 1, 'runtime_cap_hit': True}
    return characters, scored, stats


def test_planner_schema_is_frozen_and_wowhead_links_are_complete():
    characters, scored, stats = inputs()
    planner = build_planner(
        characters, scored, build='1.60.1.71619', stats=stats,
        generated='2026-12-23T16:00:00+00:00',
    )

    # Frozen contract v1.2 (raids, 2026-12-24): raid_requirements er additiv og
    # laeses fra data/raid_requirements.json — i testsuden løb er filen tom {}
    # (build_planner kører fra repo-roden, hvor filen findes: i testkontekst
    # er indholdet den kuraterede blok; derfor assertes kun nøglen findes).
    assert set(planner) == {'generated', 'build', 'characters', 'dungeons',
                            'set_drops', 'raid_requirements', 'stats',
                            # additivt felt 25/12-26 (kds PvP-våben-ønske):
                            'pvp',
                            # additivt felt 25/12-26 (kds armory-view-ønske):
                            'armory',
                            # additivt felt 27/12-26 (kds BiS-targets-ønske):
                            'bis_targets'}
    assert planner['bis_targets'] == {}
    assert 'lockout' in planner['raid_requirements'] or planner['raid_requirements'] == {}
    assert planner['set_drops'] == []
    assert planner['generated'] == '2026-12-23T16:00:00+00:00'
    assert planner['build'] == '1.60.1.71619'
    equipped_expected = {
        'head': [{'id': 999, 'name': 'Old Helm',
                  'wowhead_url': 'https://www.wowhead.com/forever/item=999'}],
        'finger': [
            {'id': 998, 'name': 'Ring A',
             'wowhead_url': 'https://www.wowhead.com/forever/item=998'},
            {'id': 997, 'name': 'Ring B',
             'wowhead_url': 'https://www.wowhead.com/forever/item=997'},
        ],
        'main hand': [{'id': 996, 'name': 'Axe of Doom',
                       'wowhead_url': 'https://www.wowhead.com/forever/item=996'}],
        'one-hand': [{'id': 996, 'name': 'Axe of Doom',
                      'wowhead_url': 'https://www.wowhead.com/forever/item=996'}],
        'two-hand': [{'id': 996, 'name': 'Axe of Doom',
                      'wowhead_url': 'https://www.wowhead.com/forever/item=996'}],
        'off hand': [{'id': 995, 'name': 'Bulwark',
                      'wowhead_url': 'https://www.wowhead.com/forever/item=995'}],
        'shield': [{'id': 995, 'name': 'Bulwark',
                    'wowhead_url': 'https://www.wowhead.com/forever/item=995'}],
    }
    assert planner['characters'] == [{
        'slug': 'eu/baron-kd', 'name': 'Baron-kd', 'class': 'Shaman',
        'spec': 'Enhancement', 'race': 'Troll', 'baseline_dps': 1234.567,
        'gear_hash': 'abc123', 'weights_updated': '2026-12-23T15:00:00+00:00',
        'equipped': equipped_expected,
    }]
    dungeon = planner['dungeons'][0]
    assert set(dungeon) == {'dungeon', 'map_id', 'group_gain', 'badges', 'players'}
    assert set(dungeon['players'][0]) == {'slug', 'gain', 'items'}
    for item in dungeon['players'][0]['items']:
        expected_fields = {
            'id', 'name', 'slot', 'boss', 'delta', 'simmed', 'pawn_delta',
            'suffix', 'wowhead_url',
        }
        if item['id'] == 16719:
            # saet-annoteringerne gaar med hele vejen igennem publish
            expected_fields |= {'set', 'set_equipped', 'set_bonus_pending'}
            assert item['set'] == 'Wildheart Raiment'
            assert item['set_equipped'] == 1
            assert item['set_bonus_pending'] is True
        assert set(item) == expected_fields
        assert item['wowhead_url'] == f'https://www.wowhead.com/forever/item={item["id"]}'
    assert dungeon['players'][0]['items'][1]['simmed'] is False
    assert planner['stats'] == stats


def test_set_drops_block_is_additive_and_embedded_verbatim():
    characters, scored, stats = inputs()
    piece = {
        'player': 'eu/baron-kd', 'id': 16720, 'name': 'Kilt of the Elements',
        'slot': 'legs', 'suffix': 0,
        'wowhead_url': 'https://www.wowhead.com/forever/item=16720',
        'set': 'The Elements', 'set_equipped': 2,
        'set_bonus_pending': False,
        'dungeon': 'Stratholme', 'map_id': 329, 'boss': 'Baron Rivendare',
        'status': 'lost',
        'lost_slot_to': {'id': 1, 'name': 'Plaguehound Leggings'},
        'delta': -1.4, 'simmed': False, 'pawn_delta': -1.4,
    }
    planner = build_planner(
        characters, scored, build='1.60.1.71619', stats=stats,
        generated='2026-12-23T16:00:00+00:00', set_drops=[piece],
    )

    assert planner['set_drops'] == [piece]
    # The block is deep-copied: later mutation of the source never leaks in.
    piece['status'] = 'won'
    assert planner['set_drops'][0]['status'] == 'lost'


def test_publish_writes_gitignored_json_atomically(tmp_path):
    characters, scored, stats = inputs()
    destination = tmp_path / 'www' / 'planner.json'

    result = publish_planner(
        destination, characters, scored, build='build-x', stats=stats,
        generated='2026-12-23T16:00:00+00:00',
    )

    assert result == destination
    assert not (destination.parent / 'planner.json.tmp').exists()
    saved = json.loads(destination.read_text())
    assert saved['build'] == 'build-x'
    assert saved['dungeons'][0]['players'][0]['items'][1]['simmed'] is False
