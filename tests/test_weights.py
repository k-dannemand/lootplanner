import copy
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from lootplanner.weights import STATS_TO_WEIGH, WeightCache, calculate_weights  # noqa: E402


def player_state():
    return {
        'config': {'name': 'Test', 'preset_path': '/unused'},
        'preset': {
            'player': {
                'name': 'Test', 'race': 'RaceTroll',
                'bonusStats': {'stats': [0.0] * 22, 'pseudoStats': [0.0]},
            },
            'encounter': {'duration': 180},
        },
        'equipment': [{} for _ in range(17)],
        'talentsString': '1-2-3',
        'race': 'RaceTroll',
        'professions': [],
        'build': '1.60.1.1',
        'iterations': 50,
    }


class FakeSim:
    def __init__(self, coefficients):
        self.coefficients = coefficients
        self.requests = []

    def run(self, request):
        self.requests.append(copy.deepcopy(request))
        stats = request['raid']['parties'][0]['players'][0]['bonusStats']['stats']
        dps = 100.0
        for index, coefficient in self.coefficients.items():
            value = stats[index]
            # Model a hard cap: extra positive rating is worthless, while
            # removing rating still hurts. The calculator must explicitly zero it.
            if index in (17, 21) and value > 0:
                value = 0
            dps += value * coefficient
        return dps


def test_preset_without_bonus_stats_gets_proto_sized_zero_arrays():
    state = player_state()
    del state['preset']['player']['bonusStats']
    sim = FakeSim({14: 0.5})

    result = calculate_weights(state, baseline_dps=100, sim_engine=sim)

    assert result['ep_reference'] == 'AttackPower'
    first_stats = sim.requests[0]['raid']['parties'][0]['players'][0]['bonusStats']
    assert len(first_stats['stats']) == 41
    assert len(first_stats['pseudoStats']) == 40


def test_paired_stat_sims_use_fixed_seed_and_attack_power_ep_reference():
    sim = FakeSim({0: 1.1, 14: 0.5, 5: 0.1})
    state = player_state()

    result = calculate_weights(state, baseline_dps=100, sim_engine=sim)

    assert len(sim.requests) == 2 * len(STATS_TO_WEIGH)
    assert result['ep_reference'] == 'AttackPower'
    assert result['reference_dps_per_point'] == pytest.approx(0.5)
    assert result['dps_per_point']['Strength'] == pytest.approx(1.1)
    assert result['ep']['Strength'] == pytest.approx(2.2)
    assert result['ep']['AttackPower'] == pytest.approx(1.0)
    assert all(request['simOptions'] == {
        'iterations': 50, 'randomSeed': 777, 'useLabeledRands': True,
    } for request in sim.requests)
    assert state['preset']['player']['bonusStats']['stats'] == [0.0] * 22


def test_caster_uses_largest_positive_stat_when_attack_power_is_zero():
    sim = FakeSim({5: 2.0, 3: 0.4})

    result = calculate_weights(player_state(), baseline_dps=100, sim_engine=sim)

    assert result['ep_reference'] == 'SpellDamage'
    assert result['reference_dps_per_point'] == pytest.approx(2.0)
    assert result['ep']['SpellDamage'] == pytest.approx(1.0)
    assert result['ep']['Intellect'] == pytest.approx(0.2)
    assert result['ep']['AttackPower'] == pytest.approx(0.0)


def test_hit_and_expertise_are_zero_when_positive_step_is_capped():
    sim = FakeSim({14: 0.5, 17: 0.8, 21: 0.7})

    result = calculate_weights(player_state(), baseline_dps=100, sim_engine=sim)

    for stat in ('HitRating', 'ExpertiseRating'):
        assert result['notes'][stat + '_at_cap'] is True
        assert result['dps_per_point'][stat] == 0
        assert result['ep'][stat] == 0


def test_weights_are_cached_by_gear_and_build_and_force_recomputes(tmp_path):
    cache = WeightCache(tmp_path / 'cache.db')
    state = player_state()
    first_sim = FakeSim({14: 0.5})

    first = calculate_weights(
        state, baseline_dps=100, sim_engine=first_sim, result_cache=cache,
    )
    second_sim = FakeSim({14: 99})
    second = calculate_weights(
        state, baseline_dps=100, sim_engine=second_sim, result_cache=cache,
    )

    assert second == first
    assert not second_sim.requests
    forced_sim = FakeSim({14: 0.5})
    calculate_weights(
        state, baseline_dps=100, sim_engine=forced_sim,
        result_cache=cache, force=True,
    )
    assert len(forced_sim.requests) == 2 * len(STATS_TO_WEIGH)

    changed = copy.deepcopy(state)
    changed['build'] = '1.60.1.2'
    changed_sim = FakeSim({14: 0.5})
    calculate_weights(
        changed, baseline_dps=100, sim_engine=changed_sim, result_cache=cache,
    )
    assert len(changed_sim.requests) == 2 * len(STATS_TO_WEIGH)
