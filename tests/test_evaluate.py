import copy
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import lootplanner.evaluate as evaluate_module  # noqa: E402
from lootplanner.evaluate import build_request, evaluate_item  # noqa: E402
from lootplanner.cache import key_for  # noqa: E402
from lootplanner.sim import SimEngine  # noqa: E402


def player_state():
    equipment = [{} for _ in range(17)]
    equipment[0] = {'id': 100, 'enchant': 50}
    equipment[10] = {'id': 110, 'enchant': 111, 'stats': {'stamina': 10}}
    equipment[11] = {'id': 120, 'enchant': 222, 'stats': {'stamina': 2}}
    equipment[12] = {'id': 130, 'enchant': 333, 'stats': {'intellect': 10}}
    equipment[13] = {'id': 140, 'enchant': 444, 'stats': {'intellect': 1}}
    return {
        'config': {
            'name': 'Test Person',
            'preset_path': '/unused/in/tests.json',
        },
        'preset': {
            'player': {
                'name': 'Player',
                'race': 'RaceOrc',
                'class': 'ClassShaman',
                'profession1': 'Mining',
                'profession2': 'Skinning',
                'bonusStats': {'stats': [1.0, 2.0], 'pseudoStats': [3.0]},
            },
            'partyBuffs': {'bloodlust': True},
            'raidBuffs': {'markOfTheWild': True},
            'debuffs': {'sunderArmor': True},
            'encounter': {'duration': 180, 'durationVariation': 5},
        },
        'equipment': equipment,
        'talents': '123-45-6',
        'race': 'RaceTroll',
        'professions': ['Engineering', 'Leatherworking'],
        'build': 'v1.0.108',
        'iterations': 1,
        'weights': {'stamina': 1.0, 'intellect': 2.0},
    }


class FakeSim:
    def __init__(self, dps=125.0):
        self.dps = dps
        self.requests = []

    def run(self, settings):
        self.requests.append(copy.deepcopy(settings))
        return self.dps


def install_fake_sim(monkeypatch, fake):
    monkeypatch.setattr(evaluate_module, 'SimEngine', lambda: fake)


def test_candidate_replaces_slot_preserves_enchant_and_returns_delta(monkeypatch):
    state = player_state()
    original = copy.deepcopy(state)
    fake = FakeSim(125.0)
    install_fake_sim(monkeypatch, fake)

    delta = evaluate_item(state, 100.0, {'id': 999, 'slot': 'Head'})

    assert delta == pytest.approx(25.0)
    assert state == original
    assert len(fake.requests) == 1
    request = fake.requests[0]
    player = request['raid']['parties'][0]['players'][0]
    assert player['equipment']['items'][0] == {'id': 999, 'enchant': 50}
    assert player['name'] == 'TestPerson'
    assert player['race'] == 'RaceTroll'
    assert player['talentsString'] == '123-45-6'
    assert player['profession1'] == 'Engineering'
    assert player['profession2'] == 'Leatherworking'
    assert player['bonusStats'] == {'stats': [0.0, 0.0], 'pseudoStats': [0.0]}
    assert request['simOptions'] == {
        'iterations': 1, 'randomSeed': 777, 'useLabeledRands': True,
    }
    assert request['raid']['buffs'] == {'markOfTheWild': True}
    assert request['raid']['debuffs'] == {'sunderArmor': True}
    assert request['raid']['parties'][0]['buffs'] == {'bloodlust': True}
    assert request['encounter'] == {'duration': 180, 'durationVariation': 5}
    assert request['type'] == 'SimTypeIndividual'


@pytest.mark.parametrize(
    ('candidate_slot', 'expected_index', 'preserved_enchant', 'strong_index'),
    [
        ('Finger', 11, 222, 10),
        ('Trinket', 13, 444, 12),
        # Lowest Pawn score, not lowest item ID, chooses the replacement.
        ('Finger 1', 11, 222, 10),
        ('Trinket 1', 13, 444, 12),
    ],
)
def test_ring_and_trinket_replace_pawn_weakest(
    monkeypatch, candidate_slot, expected_index, preserved_enchant, strong_index,
):
    state = player_state()
    fake = FakeSim()
    install_fake_sim(monkeypatch, fake)

    evaluate_item(state, 100.0, {'id': 999, 'slot': candidate_slot})

    items = fake.requests[0]['raid']['parties'][0]['players'][0]['equipment']['items']
    assert items[expected_index]['id'] == 999
    assert items[expected_index]['enchant'] == preserved_enchant
    assert items[strong_index]['id'] == state['equipment'][strong_index]['id']


def test_candidate_suffix_is_used_and_existing_enchant_is_optional(monkeypatch):
    state = player_state()
    fake = FakeSim()
    install_fake_sim(monkeypatch, fake)

    evaluate_item(state, 100.0, {
        'baseItemId': '999', 'slot': 'Neck', 'randomSuffix': 12728,
    })

    item = fake.requests[0]['raid']['parties'][0]['players'][0]['equipment']['items'][1]
    assert item == {'id': 999, 'randomSuffix': 12728}


def test_named_suffix_is_normalized_in_cache_key(monkeypatch):
    state = player_state()
    fake = FakeSim()
    install_fake_sim(monkeypatch, fake)

    class RecordingCache:
        def __init__(self):
            self.key = None

        def get(self, key):
            self.key = key
            return None

        def put(self, key, dps, iterations):
            self.key = key

    cache = RecordingCache()
    candidate = {'id': 999, 'slot': 'Head', 'suffix': 'of Agility'}
    evaluate_item(state, 100.0, candidate, result_cache=cache)

    expected = key_for(state, {
        'id': 999, '_slot': 0, 'randomSuffix': 12728,
    })
    assert cache.key == expected


def test_build_request_accepts_preset_path(tmp_path):
    state = player_state()
    preset_path = tmp_path / 'preset.json'
    preset_path.write_text(json.dumps(state.pop('preset')))
    state['config']['preset_path'] = str(preset_path)

    request = build_request(state)

    assert request['raid']['parties'][0]['players'][0]['equipment']['items'] == (
        state['equipment']
    )


def test_sim_engine_retries_without_enchants_then_suffixes(monkeypatch, tmp_path):
    attempts = []
    messages = iter(['No enchant with id 999', 'No random suffix with id 12728', None])

    def fake_run(command, capture_output, text, timeout):
        infile = Path(command[command.index('--infile') + 1])
        outfile = Path(command[command.index('--outfile') + 1])
        attempts.append(json.loads(infile.read_text()))
        message = next(messages)
        result = ({'raidMetrics': {'dps': {'avg': 42.0}}} if message is None
                  else {'error': {'message': message}})
        outfile.write_text(json.dumps(result))

        class Result:
            returncode = 0
            stderr = ''

        return Result()

    monkeypatch.setattr('subprocess.run', fake_run)
    state = player_state()
    settings = build_request(state)
    items = settings['raid']['parties'][0]['players'][0]['equipment']['items']
    items[0]['randomSuffix'] = 12728

    dps = SimEngine(workdir=tmp_path).run(settings)

    assert dps == pytest.approx(42.0)
    assert len(attempts) == 3
    first_items = attempts[0]['raid']['parties'][0]['players'][0]['equipment']['items']
    second_items = attempts[1]['raid']['parties'][0]['players'][0]['equipment']['items']
    third_items = attempts[2]['raid']['parties'][0]['players'][0]['equipment']['items']
    assert first_items[0]['enchant'] == 50
    assert all('enchant' not in item for item in second_items)
    assert second_items[0]['randomSuffix'] == 12728
    assert all('enchant' not in item and 'randomSuffix' not in item for item in third_items)


def test_sim_engine_does_not_hide_unknown_item_errors(monkeypatch, tmp_path):
    def fake_run(command, capture_output, text, timeout):
        outfile = Path(command[command.index('--outfile') + 1])
        outfile.write_text(json.dumps({'error': {'message': 'No item with id 999'}}))

        class Result:
            returncode = 0
            stderr = ''

        return Result()

    monkeypatch.setattr('subprocess.run', fake_run)
    with pytest.raises(RuntimeError, match='No item with id 999'):
        SimEngine(workdir=tmp_path).run(build_request(player_state()))
def test_two_hand_candidate_unequips_offhand_in_request(monkeypatch):
    """Hånd-paritetsregel: 2H optager begge hænder — en siddende offhand skal
    væk fra requestet, ellers simmer motoren den ulovlige kombination."""
    state = player_state()
    state['equipment'][14] = {'id': 902}   # 1H main hand
    state['equipment'][15] = {'id': 901}   # frill i offhand
    fake = FakeSim(125.0)
    install_fake_sim(monkeypatch, fake)

    evaluate_item(state, 100.0, {'id': 900, 'slot': 'two-hand', '_slot': 14})

    assert len(fake.requests) == 1
    items = fake.requests[0]['raid']['parties'][0]['players'][0]['equipment']['items']
    assert items[14] == {'id': 900}   # 2H på main hand
    assert items[15] == {}             # offhand AFMONTERET


def test_one_hand_candidate_keeps_offhand_in_request(monkeypatch):
    state = player_state()
    state['equipment'][14] = {'id': 902}
    state['equipment'][15] = {'id': 901}
    fake = FakeSim(125.0)
    install_fake_sim(monkeypatch, fake)

    evaluate_item(state, 100.0, {'id': 903, 'slot': 'one-hand', '_slot': 14})

    items = fake.requests[0]['raid']['parties'][0]['players'][0]['equipment']['items']
    assert items[14] == {'id': 903}
    assert items[15] == {'id': 901}    # frill bliver siddende ved 1H-swap


def test_relic_and_thrown_candidates_resolve_to_ranged_slot():
    """Relics (totem/idol/libram) og thrown sidder i ranged-slotten (16) —
    wowsims har ingen separat relic-slot, og relics simmes nu altid
    (kd 01-01-27), saa replacement_slot SKAL resolve dem uden ValueError."""
    from lootplanner.evaluate import replacement_slot
    state = {'equipment': [{} for _ in range(17)]}
    assert replacement_slot(state, {'slot': 'relic'}) == 16
    assert replacement_slot(state, {'slot': 'relic', '_slot': 16}) == 16
    assert replacement_slot(state, {'slot': 'thrown'}) == 16
    assert replacement_slot(state, {'slot': 'Ranged'}) == 16
