import json
import sqlite3
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from lootplanner.cache import Cache  # noqa: E402
from lootplanner.cli import (  # noqa: E402
    RuntimeCap, SanityGuardError, _candidate_cache_key, flatten_loot,
    load_player_state, run_candidate_queue, sync_build, validate_sanity,
)


def test_flatten_loot_mini_keeps_dungeon_boss_and_suffix_metadata():
    loot = [
        {'dungeon': 'A', 'map_id': 1, 'bosses': [
            {'boss': 'One', 'items': [
                {'id': 10, 'name': 'Ten', 'slot': 'head', 'suffixes': []},
                {'id': 11, 'name': 'Eleven', 'slot': 'finger', 'suffixes': [12733]},
            ]},
        ]},
        {'dungeon': 'B', 'map_id': 2, 'bosses': [
            {'boss': 'Two', 'items': [
                {'id': 12, 'name': 'Twelve', 'slot': 'waist', 'suffixes': []},
            ]},
        ]},
    ]

    rows = flatten_loot(loot, mini=2)

    assert len(rows) == 2
    assert rows[0] | {} == {
        'id': 10, 'name': 'Ten', 'slot': 'head', 'suffix': 0,
        'dungeon': 'A', 'map_id': 1, 'boss': 'One',
    }
    assert rows[1]['suffix'] == 12733
    assert rows[1]['boss'] == 'One'


def test_runtime_cap_finishes_current_sim_and_starts_no_more(monkeypatch):
    now = [0.0]
    cap = RuntimeCap(1 / 3600, clock=lambda: now[0])  # one second
    state = {
        'config': {'name': 'Test', 'preset_path': '/unused', 'slug': 'eu/test'},
        'preset': {'player': {'bonusStats': {'stats': [0.0] * 22,
                                               'pseudoStats': [0.0]}},
                   'encounter': {}},
        'equipment': [{} for _ in range(17)],
        'talentsString': '1-2-3', 'race': 'RaceTroll', 'build': 'b',
        'iterations': 50, 'weights': {},
    }
    rows = [{
        'player': 'eu/test', 'dungeon': 'A', 'map_id': 1, 'boss': 'B',
        'item': {'id': item_id, 'name': str(item_id)},
        'id': item_id, 'name': str(item_id), 'slot': 'head', '_slot': 0,
        'suffix': 0, 'worth_simming': True, 'pawn_delta': 10,
        'simmed': False, 'delta': None,
    } for item_id in (1, 2)]

    class Sim:
        def __init__(self):
            self.calls = 0

        def run(self, _request):
            self.calls += 1
            now[0] += 2
            return 110.0

    sim = Sim()
    stats = run_candidate_queue(
        {'eu/test': state}, rows, sim_engine=sim, result_cache=None, cap=cap,
        baseline_dps={'eu/test': 100.0},
    )

    assert sim.calls == 1  # the in-flight sim completed; the second never began
    assert rows[0]['simmed'] is True
    assert rows[0]['delta'] == pytest.approx(10)
    assert rows[1]['simmed'] is False
    assert stats == {'cached': 0, 'remaining': 1, 'runtime_cap_hit': True}


class _Recorder:
    """Duck-typed JobProgress: records update() calls for assertions."""

    def __init__(self):
        self.calls = []

    def update(self, phase, sims_done=None, sims_total=None):
        self.calls.append((phase, sims_done, sims_total))


def _queue_state():
    return {
        'config': {'name': 'Test', 'preset_path': '/unused', 'slug': 'eu/test'},
        'preset': {'player': {'bonusStats': {'stats': [0.0] * 22,
                                               'pseudoStats': [0.0]}},
                   'encounter': {}},
        'equipment': [{} for _ in range(17)],
        'talentsString': '1-2-3', 'race': 'RaceTroll', 'build': 'b',
        'iterations': 50, 'weights': {},
    }


def _queue_rows(*worth_simming):
    return [{
        'player': 'eu/test', 'dungeon': 'A', 'map_id': 1, 'boss': 'B',
        'item': {'id': item_id, 'name': str(item_id)},
        'id': item_id, 'name': str(item_id), 'slot': 'head', '_slot': 0,
        'suffix': 0, 'worth_simming': flag, 'pawn_delta': 10,
        'simmed': False, 'delta': None,
    } for item_id, flag in enumerate(worth_simming, start=1)]


class _OkSim:
    def __init__(self):
        self.calls = 0

    def run(self, _request):
        self.calls += 1
        return 110.0


def test_run_candidate_queue_reports_progress_per_sim():
    recorder = _Recorder()
    sim = _OkSim()
    rows = _queue_rows(True, True, False, True)  # 3 worth simming, 1 not

    stats = run_candidate_queue(
        {'eu/test': _queue_state()}, rows, sim_engine=sim, result_cache=None,
        cap=RuntimeCap(1), baseline_dps={'eu/test': 100.0},
        logger=None, progress=recorder,
    )

    assert recorder.calls[0] == ('simulating', 0, 3)  # announced before loop
    assert recorder.calls[-1] == ('simulating', 3, 3)
    assert len(recorder.calls) == 4  # one per completed sim
    assert stats['remaining'] == 1  # the not-worth row stays an estimate


def test_run_candidate_queue_progress_excludes_cached_rows(tmp_path):
    cache = Cache(tmp_path / 'cache.db')
    state = _queue_state()
    rows = _queue_rows(True, True)
    key = _candidate_cache_key(state, rows[0])
    cache.put(key, 150.0)  # first row fully cached

    recorder = _Recorder()
    sim = _OkSim()
    run_candidate_queue(
        {'eu/test': state}, rows, sim_engine=sim, result_cache=cache,
        cap=RuntimeCap(1), baseline_dps={'eu/test': 100.0},
        logger=None, progress=recorder,
    )

    assert recorder.calls == [('simulating', 0, 1), ('simulating', 1, 1)]
    assert sim.calls == 1  # only the uncached row was simmed


def test_guards_cover_baseline_and_enhancement_strength_ep():
    state = {
        'config': {'name': 'Enh', 'sanity': {
            'baseline_dps_min': 300, 'str_ep_near': 2.2,
            'str_ep_tolerance': 0.35,
        }},
        'baseline_dps': 500,
        'weights': {'ep': {'Strength': 2.2}, 'ep_reference': 'AttackPower'},
    }
    validate_sanity(state)
    state['baseline_dps'] = 200
    with pytest.raises(SanityGuardError, match='baseline'):
        validate_sanity(state)
    state['baseline_dps'] = 500
    state['weights']['ep']['Strength'] = 3.0
    with pytest.raises(SanityGuardError, match='Str-EP'):
        validate_sanity(state)


def test_build_change_clears_only_sim_results(tmp_path):
    path = tmp_path / 'cache.db'
    cache = Cache(path)
    cache.put('item-key', 123)
    with sqlite3.connect(path) as connection:
        connection.execute('CREATE TABLE stat_weights (key TEXT PRIMARY KEY, payload TEXT)')
        connection.execute('INSERT INTO stat_weights VALUES (?, ?)', ('weight-key', '{}'))

    assert sync_build(path, 'build-one') is True
    assert cache.get('item-key') is not None
    assert sync_build(path, 'build-one') is False
    assert sync_build(path, 'build-two') is True

    assert cache.get('item-key') is None
    with sqlite3.connect(path) as connection:
        assert connection.execute('SELECT key FROM stat_weights').fetchone() == ('weight-key',)


def test_load_player_state_uses_armory_gear_talents_race_and_professions():
    config = json.loads((ROOT / 'characters.json').read_text())['characters'][0]
    from lootplanner.config import load_config
    config = load_config(ROOT / 'characters.json')['characters'][0]
    armory = json.loads((ROOT / 'tests/fixtures/baron-kd.armory.json').read_text())

    state = load_player_state(
        config, '1.60.1.71619', iterations=50, fetcher=lambda *_args: armory,
    )

    assert len(state['equipment']) == 17
    assert state['race'] == 'RaceTroll'
    assert state['iterations'] == 50
    assert state['gear_hash']
    assert state['armory_equipment'] is armory['equipment']
    assert state['professions']
