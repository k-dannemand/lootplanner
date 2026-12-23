#!/usr/bin/env python3
"""Run real one-iteration baseline sims for Baron-kd and Dr Muerta."""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import urllib.error
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from lootplanner.armory import fetch_character  # noqa: E402
from lootplanner.cache import gear_hash  # noqa: E402
from lootplanner.config import load_characters  # noqa: E402
from lootplanner.equipment import (  # noqa: E402
    build_equipment,
    build_talents_string,
    race_proto,
)
from lootplanner.evaluate import build_request  # noqa: E402
from lootplanner.sim import CLI, SimEngine  # noqa: E402


def armory_for(character, offline=False):
    if not offline:
        try:
            return fetch_character(character['region'], character['armory_slug'])
        except (OSError, ValueError, urllib.error.URLError) as exc:
            print(f'Armory live fetch failed for {character["name"]}; '
                  f'using cached fixture: {exc}', file=sys.stderr)
    fixture = ROOT / 'tests/fixtures' / f'{character["armory_slug"]}.armory.json'
    return json.loads(fixture.read_text())


def make_player_state(character, armory, build):
    warnings = []
    professions = [entry['name'] for entry in armory.get('professions') or []][:2]
    state = {
        'config': character,
        'equipment': build_equipment(armory['equipment'], warnings),
        'armory_equipment': armory['equipment'],
        'talents': build_talents_string(character, armory.get('talents') or []),
        'race': race_proto(armory['race']),
        'professions': professions,
        'build': build,
        'iterations': 1,
    }
    for warning in warnings:
        print(f'WARNING {character["name"]}: {warning}', file=sys.stderr)
    return state


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--offline', action='store_true',
                        help='use cached armory fixtures instead of live HTTP')
    args = parser.parse_args()
    version = subprocess.run(
        [str(CLI), 'version'], capture_output=True, text=True, check=True,
    ).stdout.strip()
    characters = {c['name']: c for c in load_characters()}
    engine = SimEngine()
    results = []
    for name in ('Baron-kd', 'Dr Muerta'):
        character = characters[name]
        armory = armory_for(character, offline=args.offline)
        state = make_player_state(character, armory, version)
        dps = engine.run(build_request(state))
        result = {
            'name': name,
            'dps': dps,
            'gear_hash': gear_hash(state),
            'iterations': 1,
            'build': version,
            'talents': state['talents'],
        }
        results.append(result)
        print(json.dumps(result), flush=True)
    return results


if __name__ == '__main__':
    main()
