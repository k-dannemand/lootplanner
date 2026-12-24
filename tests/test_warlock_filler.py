"""Regression tests for issue #11: warlock APL spec-agnostic Shadow Bolt filler.

The warlock preset's main filler was the Wrack channel, an Affliction TALENT
spell. Without the Wrack talent the channel silently failed and every spare
GCD fell through to the unconditional Life Tap (252 vs ~600 DPS). These tests
pin the fix: an unconditional damaging filler sits directly before the final
Life Tap fallback, so non-Affliction builds always have a real filler.
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from lootplanner.cache import key_for, preset_hash  # noqa: E402

PRESET = ROOT / 'presets' / 'warlock_dps.json'
LIFE_TAP = {'spellId': 11689, 'rank': 6}
SHADOW_BOLT = {'spellId': 11661, 'rank': 9}


def _action(entry):
    action = entry['action']
    kind = next(k for k in action if k not in ('condition', 'hide'))
    return kind, action[kind], 'condition' not in action


def test_warlock_has_unconditional_damaging_filler_before_life_tap():
    import json

    rotation = json.loads(PRESET.read_text())['player']['rotation']
    priority = rotation['priorityList']

    kind, payload, unconditional = _action(priority[-1])
    assert kind == 'castSpell' and payload['spellId'] == LIFE_TAP and unconditional

    kind, payload, unconditional = _action(priority[-2])
    assert kind == 'castSpell' and payload['spellId'] == SHADOW_BOLT and unconditional


def test_cache_key_invalidates_on_preset_change():
    import copy

    state = {
        'equipment': [{'id': 100}] + [{}] * 16,
        'talents': '123-45-6',
        'race': 'RaceOrc',
        'build': 'v1.0.108',
        'preset': {'player': {'name': 'A'}},
    }
    candidate = {'id': 12345, 'slot': 'Head', 'randomSuffix': 0}
    before = key_for(copy.deepcopy(state), candidate)
    assert key_for(copy.deepcopy(state), copy.deepcopy(candidate)) == before

    changed = copy.deepcopy(state)
    changed['preset']['player']['rotation'] = {'priorityList': [{'action': {}}]}
    assert key_for(changed, candidate) != before


def test_preset_hash_resolves_path_via_config():
    import json

    state = {'config': {'preset_path': str(PRESET)}, 'preset': json.loads(PRESET.read_text())}
    assert preset_hash({'config': {'preset_path': str(PRESET)}}) == preset_hash(state)
    assert preset_hash({}) == preset_hash({'config': {}}) == 'no-preset'
