"""Per-character paired-simulation stat weights (DPS/point and EP)."""
from __future__ import annotations

import copy
from datetime import datetime, timezone
import hashlib
import json
import logging
from pathlib import Path
import sqlite3
from typing import Any, Callable

from .cache import gear_hash, preset_hash
from .evaluate import build_request
from .sim import SimEngine

SEED = 777
DEFAULT_ITERATIONS = 15000

# proto Stat indices, copied from the production-verified PawnScale method.
STATS_TO_WEIGH = {
    'Strength': ('stats', 0, 10),
    'Agility': ('stats', 1, 10),
    'Intellect': ('stats', 3, 10),
    'SpellDamage': ('stats', 5, 10),
    'FireDamage': ('stats', 7, 10),
    'NatureDamage': ('stats', 10, 10),
    'SpellPiercing': ('stats', 12, 10),
    'Spirit': ('stats', 13, 10),
    'AttackPower': ('stats', 14, 10),
    'HitRating': ('stats', 17, 10),
    'CritRating': ('stats', 18, 14),
    'HasteRating': ('stats', 19, 10),
    'ArmorPenetration': ('stats', 20, 100),
    'ExpertiseRating': ('stats', 21, 10),
    'MHDps': ('pseudoStats', 0, 10),
}


def weight_cache_key(player_state: dict[str, Any]) -> str:
    """Weights are invalidated by gear/talents/race, gamedata build and preset.

    The preset (APL, buffs, pet config) changes the sim behaviour the weights
    are measured against, so its hash is part of the key.
    """
    material = (
        f'{gear_hash(player_state)}:{player_state["build"]}'
        f':{preset_hash(player_state)}'
    )
    return 'stat_weights:' + hashlib.sha256(material.encode()).hexdigest()


class WeightCache:
    """SQLite weight cache sharing LootPlanner's DB, with its own table."""

    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as connection:
            connection.execute('''
                CREATE TABLE IF NOT EXISTS stat_weights (
                    key TEXT PRIMARY KEY,
                    iterations INTEGER NOT NULL,
                    payload TEXT NOT NULL,
                    updated TEXT NOT NULL
                )
            ''')

    def _connect(self) -> sqlite3.Connection:
        return sqlite3.connect(self.path)

    def get(self, key: str, iterations: int) -> dict[str, Any] | None:
        with self._connect() as connection:
            row = connection.execute(
                'SELECT iterations, payload FROM stat_weights WHERE key = ?', (key,),
            ).fetchone()
        if row is None or int(row[0]) != int(iterations):
            return None
        return json.loads(row[1])

    def put(self, key: str, iterations: int, payload: dict[str, Any]) -> None:
        updated = payload['weights_updated']
        with self._connect() as connection:
            connection.execute('''
                INSERT INTO stat_weights (key, iterations, payload, updated)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(key) DO UPDATE SET
                    iterations = excluded.iterations,
                    payload = excluded.payload,
                    updated = excluded.updated
            ''', (key, int(iterations), json.dumps(payload, sort_keys=True), updated))


def _request_with_delta(
    player_state: dict[str, Any], delta: tuple[str, int, int] | None,
    iterations: int,
) -> dict[str, Any]:
    state = copy.deepcopy(player_state)
    state['iterations'] = iterations
    request = build_request(state)
    if delta is not None:
        kind, index, amount = delta
        player = request['raid']['parties'][0]['players'][0]
        bonus = player.setdefault('bonusStats', {'apiVersion': 5})
        for array_name, minimum_size in (('stats', 41), ('pseudoStats', 40)):
            values = bonus.setdefault(array_name, [])
            if len(values) < minimum_size:
                values.extend([0.0] * (minimum_size - len(values)))
        bonus[kind][index] += amount
    # These are contractual for paired comparisons, even if a caller supplied
    # a custom request preset.
    request['simOptions'].update({
        'iterations': int(iterations), 'randomSeed': SEED, 'useLabeledRands': True,
    })
    return request


def calculate_weights(
    player_state: dict[str, Any],
    baseline_dps: float | None = None,
    sim_engine: Any = None,
    iterations: int | None = None,
    result_cache: WeightCache | None = None,
    force: bool = False,
    logger: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    """Calculate all generic stat weights using paired +/- step simulations.

    AttackPower=1 EP is used when AP has a positive measurable DPS value. For
    casters where AP is approximately zero, the largest positive DPS/point stat
    becomes the EP reference instead; its name and value are explicit output.
    Positive hit/expertise steps with <0.05 DPS gain are treated as capped and
    their scoring weights are zeroed, matching PawnScale.
    """
    iterations = int(iterations or player_state.get('iterations', DEFAULT_ITERATIONS))
    key = weight_cache_key(player_state)
    if result_cache is not None and not force:
        cached = result_cache.get(key, iterations)
        if cached is not None:
            if logger:
                logger(f'stat-vægte: cache hit ({key[:24]}…)')
            return cached

    engine = sim_engine if sim_engine is not None else SimEngine()
    if baseline_dps is None:
        baseline_dps = engine.run(_request_with_delta(player_state, None, iterations))
    baseline_dps = float(baseline_dps)
    per_point: dict[str, float] = {}
    notes: dict[str, Any] = {}
    for stat, (kind, index, step) in STATS_TO_WEIGH.items():
        plus = engine.run(_request_with_delta(
            player_state, (kind, index, step), iterations,
        ))
        minus = engine.run(_request_with_delta(
            player_state, (kind, index, -step), iterations,
        ))
        value = (plus - minus) / (2 * step)
        if stat in ('HitRating', 'ExpertiseRating'):
            capped = plus - baseline_dps < 0.05
            notes[stat + '_at_cap'] = capped
            if capped:
                value = 0.0
            if logger:
                logger(f'{stat}: {"PÅ CAP" if capped else "under cap"} '
                       f'(+{step} rating gav {plus - baseline_dps:+.2f} DPS)')
        per_point[stat] = value
        if logger:
            logger(f'{stat:18s} DPS/pt = {value:.5f} (+{plus:.2f}/-{minus:.2f})')

    ap_dps = per_point['AttackPower']
    if abs(ap_dps) > 1e-6 and ap_dps > 0:
        reference = 'AttackPower'
    else:
        positive = {name: value for name, value in per_point.items() if value > 0}
        if not positive:
            raise RuntimeError('Kan ikke vælge EP-reference: ingen positive stat-vægte')
        reference = max(positive, key=positive.get)
    reference_dps = per_point[reference]
    ep = {name: value / reference_dps for name, value in per_point.items()}
    notes['ep_reference_reason'] = (
        'AttackPower er målbart positiv; standard EP=AP1.'
        if reference == 'AttackPower' else
        'AttackPower er ca. 0 for denne spec; største positive DPS/pt-stat er EP-reference.'
    )
    result = {
        'gear_hash': gear_hash(player_state),
        'build': player_state['build'],
        'iterations': iterations,
        'weights_updated': datetime.now(timezone.utc).isoformat(timespec='seconds'),
        'baseline_dps': baseline_dps,
        'dps_per_point': per_point,
        'ep': ep,
        'ep_reference': reference,
        'reference_dps_per_point': reference_dps,
        'notes': notes,
    }
    if result_cache is not None:
        result_cache.put(key, iterations, result)
    return result
