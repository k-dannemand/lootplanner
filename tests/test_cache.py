import copy
import json
import sys
from datetime import datetime
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from lootplanner.cache import Cache, gear_hash, key_for  # noqa: E402


def player_state():
    equipment = [{} for _ in range(17)]
    equipment[0] = {'id': 100, 'enchant': 50}
    return {
        'equipment': equipment,
        'talents': '123-45-6',
        'race': 'RaceTroll',
        'build': 'v1.0.108',
    }


def candidate():
    return {'id': 12345, 'slot': 'Head', 'randomSuffix': 12728}


def test_cache_key_is_deterministic_sha256():
    state = player_state()
    first = key_for(state, candidate())
    second = key_for(copy.deepcopy(state), copy.deepcopy(candidate()))

    assert first == second
    assert len(first) == 64
    assert int(first, 16) >= 0


def test_cache_key_invalidates_on_gear_change():
    state = player_state()
    before = key_for(state, candidate())
    state['equipment'][1] = {'id': 999}

    assert key_for(state, candidate()) != before
    assert len(gear_hash(state)) == 16


@pytest.mark.parametrize('field', ['talents', 'build', 'race'])
def test_cache_key_invalidates_on_player_build_change(field):
    state = player_state()
    before = key_for(state, candidate())
    state[field] += '-changed'

    assert key_for(state, candidate()) != before


def test_cache_key_invalidates_on_item_suffix_and_slot():
    state = player_state()
    before = key_for(state, candidate())
    suffixed = candidate() | {'randomSuffix': 12729}
    other_slot = candidate() | {'slot': 'Neck'}

    assert key_for(state, suffixed) != before
    assert key_for(state, other_slot) != before


def test_sqlite_get_put_roundtrip(tmp_path):
    cache = Cache(tmp_path / 'cache.db')
    key = key_for(player_state(), candidate())

    assert cache.get(key) is None
    cache.put(key, 1234.5, iterations=1)
    cached = cache.get(key)

    assert cached['dps'] == pytest.approx(1234.5)
    assert cached['iterations'] == 1
    assert datetime.fromisoformat(cached['date']).tzinfo is not None

    cache.put(key, 1300.0, iterations=15000)
    assert cache.get(key)['dps'] == pytest.approx(1300.0)
    assert cache.get(key)['iterations'] == 15000
    assert json.dumps(cached)  # values remain JSON-serializable
