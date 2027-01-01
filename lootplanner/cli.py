"""Nightly LootPlanner orchestration, prioritization, caps and sanity guards."""
from __future__ import annotations

import argparse
import copy
from datetime import datetime, timezone
import json
import logging
from pathlib import Path
import sqlite3
import time
from typing import Any, Callable
import urllib.request

from .armory import fetch_character
from .bis import bis_tooltip_ids, build_bis_targets
from .cache import Cache, gear_hash as calculate_gear_hash, key_for
from .config import load_config
from .equipment import build_equipment, build_talents_string, race_proto
from .evaluate import build_request, evaluate_item, replacement_slot
from .loot import OUTPUT_FILE as DEFAULT_LOOT
from .prefilter import GameDataItems, prefilter_item
from .progress import JobProgress
from .publish import DEFAULT_OUTPUT, notify_discord, publish_planner
from .score import score_results
from .set_drops import build_set_drops
from .sets import equipped_set_counts, set_annotation
from .sim import SimEngine
from .tooltips import write_tooltips
from .weights import WeightCache, calculate_weights

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CONFIG = ROOT / 'characters.json'
GAMEDATA_STATE = 'https://raw.githubusercontent.com/wowsims/gamedata/main/state.json'
CACHED_GAMEDATA_STATE = ROOT / 'data/cache/gamedata/state.json'
UA = {'User-Agent': 'Mozilla/5.0 (X11; Linux x86_64) lootplanner/1.0',
      'Accept': 'application/json'}
DEFAULT_ITERATIONS = 15000


class SanityGuardError(RuntimeError):
    """A character result is too suspicious to publish."""


def log(message: str) -> None:
    print(f'[lootplanner {datetime.now(timezone.utc):%Y-%m-%d %H:%M:%S}Z] {message}',
          flush=True)


def http_json(url: str, timeout: int = 30) -> dict[str, Any]:
    request = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read().decode())


def current_gamedata_build() -> str:
    """Check live gamedata state, falling back to the pinned loot snapshot."""
    try:
        state = http_json(GAMEDATA_STATE)
        source = 'live'
    except Exception as error:
        log(f'ADVARSEL: live gamedata state fejlede ({error}); bruger pinned cache')
        state = json.loads(CACHED_GAMEDATA_STATE.read_text())
        source = 'pinned cache'
    build = str(state['version'])
    log(f'forever-build: {build} ({source}, gamedata {state.get("date", "ukendt")})')
    return build


def sync_build(cache_path: str | Path, build: str) -> bool:
    """Record build and clear item sims (not keyed weight rows) on changes."""
    path = Path(cache_path)
    with sqlite3.connect(path) as connection:
        connection.execute('''
            CREATE TABLE IF NOT EXISTS job_metadata (
                key TEXT PRIMARY KEY, value TEXT NOT NULL
            )
        ''')
        row = connection.execute(
            'SELECT value FROM job_metadata WHERE key = ?', ('build',),
        ).fetchone()
        previous = row[0] if row else None
        changed = previous != build
        if previous is not None and changed:
            connection.execute('DELETE FROM sim_results')
            log(f'build-skift {previous} -> {build}: sim-cache ryddet; '
                'vægt-cache invalidates via nøglen')
        connection.execute('''
            INSERT INTO job_metadata (key, value) VALUES ('build', ?)
            ON CONFLICT(key) DO UPDATE SET value = excluded.value
        ''', (build,))
    return changed


def load_player_state(
    config: dict[str, Any], build: str, iterations: int,
    fetcher: Callable[[str, str], dict[str, Any]] = fetch_character,
) -> dict[str, Any]:
    armory = fetcher(config['region'], config['armory_slug'])
    if not armory.get('equipment'):
        raise RuntimeError(f'{config["name"]}: armory returnerede intet gear')
    # Rå armory-snapshot bevares til Character sheet-panelet (kd 25/12-26):
    # avatar, guild, itemLevel, stats, talents, professions + equipment med
    # kvalitet — alt præsentationsdata, ingen nye API-kald.
    state_armory = {
        'name': armory.get('name'),
        'class_name': armory.get('className'),
        'race': armory.get('race'),
        'level': armory.get('level'),
        'guild': armory.get('guild'),
        'faction': armory.get('faction'),
        # API'ets top-niveau itemLevel er 0 (upålideligt) — gennemsnit af
        # de udstyrede items er den reelle værdi.
        'item_level': (
            round(sum(int((e.get('item') or {}).get('itemLevel') or 0)
                      for e in armory.get('equipment') or []) /
                  max(len(armory.get('equipment') or []), 1))
            or armory.get('itemLevel')),
        'avatar': armory.get('avatar'),
        'updated_at': armory.get('updatedAt') or armory.get('fetchedAt'),
        'stats': [
            {'name': s.get('name'), 'value': s.get('value'),
             'base': s.get('base'), 'bonus': s.get('bonus')}
            for s in (armory.get('stats') or []) if s.get('name')
        ],
        'talents': [
            {'name': t.get('name'), 'points': t.get('points')}
            for t in (armory.get('talents') or []) if t.get('name')
        ],
        'professions': [
            {'name': p.get('name'), 'rank': p.get('rank'), 'max': p.get('max')}
            for p in (armory.get('professions') or []) if p.get('name')
        ],
        'equipped': [
            {'slot': e.get('slot'),
             'name': (e.get('item') or {}).get('name'),
             'quality': (e.get('item') or {}).get('quality'),
             'type': (e.get('item') or {}).get('type'),
             'id': (e.get('item') or {}).get('baseItemId')}
            for e in (armory.get('equipment') or [])
            if e.get('item')
        ],
    }
    warnings: list[str] = []
    equipment = build_equipment(armory['equipment'], warnings)
    for warning in warnings:
        log(f'ADVARSEL: {config["name"]}: {warning}')
    preset = json.loads(Path(config['preset_path']).read_text())
    professions = [entry['name'] for entry in armory.get('professions') or []][:2]
    if not professions:
        professions = [preset['player'][key] for key in ('profession1', 'profession2')
                       if preset['player'].get(key)]
    state = {
        'config': config,
        'preset': preset,
        'equipment': equipment,
        'talentsString': build_talents_string(config, armory.get('talents') or []),
        'race': race_proto(armory['race']),
        # Faction fra armory (PvP-katalog-filtrering, 25/12-26).
        'faction': armory.get('faction') or '',
        'professions': professions,
        'armory_equipment': armory['equipment'],
        'armory_sheet': state_armory,
        'build': build,
        'iterations': int(iterations),
        'weights': {},
    }
    state['gear_hash'] = calculate_gear_hash(state)
    log(f'{config["name"]}: armory gear_hash={state["gear_hash"]}, '
        f'race={armory["race"]}, {len(equipment)} slots')
    return state


def validate_sanity(state: dict[str, Any]) -> None:
    config = state['config']
    sanity = config.get('sanity') or {}
    name = config['name']
    minimum = sanity.get('baseline_dps_min')
    baseline = float(state['baseline_dps'])
    if minimum is not None and baseline < float(minimum):
        raise SanityGuardError(
            f'{name}: baseline {baseline:.2f} under sanity-min {minimum}',
        )
    expected = sanity.get('str_ep_near')
    if expected is not None:
        actual = float(state['weights']['ep']['Strength'])
        tolerance = float(sanity.get('str_ep_tolerance', 0.35))
        if abs(actual - float(expected)) >= tolerance:
            raise SanityGuardError(
                f'{name}: Str-EP {actual:.3f} langt fra {expected} '
                f'(tolerance {tolerance})',
            )
    log(f'{name}: sanity OK (baseline {baseline:.2f} DPS)')


class RuntimeCap:
    """A UTC-epoch deadline checked only before starting new sims."""

    def __init__(self, hours: float, clock: Callable[[], float] = time.time):
        self.clock = clock
        self.deadline = clock() + float(hours) * 3600

    def expired(self) -> bool:
        return self.clock() >= self.deadline


def _candidate_cache_key(state: dict[str, Any], row: dict[str, Any]) -> str:
    candidate = copy.deepcopy(row)
    candidate['_slot'] = replacement_slot(state, candidate)
    candidate['id'] = int(row.get('id', (row.get('item') or {}).get('id')))
    candidate['randomSuffix'] = row.get('randomSuffix', row.get('suffix', 0)) or 0
    return key_for(state, candidate)


def run_candidate_queue(
    player_states: dict[str, dict[str, Any]],
    rows: list[dict[str, Any]],
    sim_engine: Any,
    result_cache: Cache | None,
    cap: RuntimeCap,
    baseline_dps: dict[str, float],
    full: bool = False,
    logger: Callable[[str], None] | None = log,
    progress: JobProgress | None = None,
) -> dict[str, Any]:
    """Fill sim deltas in-place; cached rows remain usable after the cap."""
    cached_count = 0
    cap_hit = False
    sims_done = 0
    # The full sim count is known before the loop starts: every row marked
    # worth_simming that is not already cached will be simmed (unless the
    # runtime cap hits, which merely stalls the bar near the end).
    sims_total = None
    if progress is not None:
        sims_total = sum(
            1 for row in rows
            if row.get('worth_simming', False)
            and (full or result_cache is None
                 or result_cache.get(
                     _candidate_cache_key(player_states[row['player']],
                                           row)) is None)
        )
        progress.update('simulating', sims_done=0, sims_total=sims_total)
    for index, row in enumerate(rows, start=1):
        state = player_states[row['player']]
        cached = None
        if result_cache is not None and not full:
            cached = result_cache.get(_candidate_cache_key(state, row))
        if cached is not None:
            row['delta'] = float(cached['dps']) - baseline_dps[row['player']]
            row['simmed'] = True
            cached_count += 1
            continue
        if not row.get('worth_simming', False):
            continue
        if cap.expired():
            cap_hit = True
            continue
        if logger:
            logger(f'sim {index}/{len(rows)} {row["player"]}: '
                   f'{row["name"]} (Pawn {row["pawn_delta"]:+.2f})')
        try:
            # --full deliberately neither reads nor writes the item cache:
            # besides forcing fresh results this avoids mixing iteration counts.
            delta = evaluate_item(
                state, baseline_dps[row['player']], row,
                sim_engine=sim_engine,
                result_cache=None if full else result_cache,
            )
        except Exception as error:
            if logger:
                logger(f'ADVARSEL: {row["player"]} item {row["id"]}: {error}; '
                       'beholder Pawn-estimat')
            if progress is not None:
                sims_done += 1
                progress.update('simulating', sims_done=sims_done,
                                sims_total=sims_total)
            continue
        row['delta'] = delta
        row['simmed'] = True
        if progress is not None:
            sims_done += 1
            progress.update('simulating', sims_done=sims_done,
                            sims_total=sims_total)
    return {
        'cached': cached_count,
        'remaining': sum(not row.get('simmed', False) for row in rows),
        'runtime_cap_hit': cap_hit,
    }


def flatten_loot(loot: list[dict[str, Any]], mini: int | None = None) -> list[dict[str, Any]]:
    rows = []
    for dungeon in loot:
        for boss in dungeon['bosses']:
            for item in boss['items']:
                rows.append({
                    **{key: value for key, value in item.items() if key != 'suffixes'},
                    'suffix': (item.get('suffixes') or [0])[0],
                    'dungeon': dungeon['dungeon'],
                    'map_id': dungeon['map_id'],
                    'boss': boss['boss'],
                    **({'raid': True, 'players': int(dungeon.get('players') or 0)}
                       if dungeon.get('raid') else {}),
                })
                if mini is not None and len(rows) >= mini:
                    return rows
    return rows


def _positive(value: str) -> int:
    parsed = int(value)
    if parsed <= 0:
        raise argparse.ArgumentTypeError('skal være et positivt heltal')
    return parsed


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--nightly', action='store_true', help='normal cachet kørsel (default)')
    mode.add_argument('--full', action='store_true', help='ignorer sim/vægt-cache og genberegn')
    parser.add_argument('--mini', type=_positive, help='brug kun de første N loot-items')
    parser.add_argument('--iterations', type=_positive, default=None,
                        help=f'sim-iterationer (default {DEFAULT_ITERATIONS})')
    parser.add_argument('--character', help='kør kun slug, fuld region/slug eller navn')
    parser.add_argument('--config', type=Path, default=DEFAULT_CONFIG)
    parser.add_argument('--loot', type=Path, default=DEFAULT_LOOT)
    parser.add_argument('--output', type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument('--progress-file', type=Path, default=None,
                        help='alternativ job_state-fil (gruppe-regens skriver '
                             'pr. gruppe saa /g/<id>-siden kan polle den)')
    return parser


def run(args: argparse.Namespace) -> Path:
    started = time.monotonic()
    config = load_config(args.config)
    group = config.get('group') or {}
    iterations = args.iterations or int(group.get('iterations', DEFAULT_ITERATIONS))
    characters = config['characters']
    if args.character:
        wanted = args.character.lower()
        characters = [character for character in characters
                      if wanted in {character['slug'].lower(),
                                    character['armory_slug'].lower(),
                                    character['name'].lower()}]
        if not characters:
            raise ValueError(f'Ingen konfigureret karakter matcher {args.character!r}')

    # Reduced-iteration smoke runs get a separate DB so their low-precision
    # results can never poison the production 15k cache.
    cache_path = (ROOT / 'cache.db' if iterations == DEFAULT_ITERATIONS
                  else ROOT / f'cache-iterations-{iterations}.db')
    sim_cache = Cache(cache_path)
    weight_cache = WeightCache(cache_path)
    progress = JobProgress(args.progress_file) if getattr(args, 'progress_file', None) else JobProgress()
    progress.update('preparing')
    build = current_gamedata_build()
    sync_build(cache_path, build)
    cap = RuntimeCap(float(group.get('nightly_runtime_cap_hours', 4)))
    engine = SimEngine()
    states = []
    # Every guard for every selected character runs before candidate work or
    # publication. A late guard therefore cannot leave a partial planner.json.
    for character in characters:
        state = load_player_state(character, build, iterations)
        baseline_started = time.monotonic()
        baseline = engine.run(build_request(state))
        state['baseline_dps'] = baseline
        log(f'{character["name"]}: baseline {baseline:.2f} DPS '
            f'({time.monotonic() - baseline_started:.2f}s, {iterations} iterationer)')
        state['weights'] = calculate_weights(
            state, baseline_dps=baseline, sim_engine=engine,
            iterations=iterations, result_cache=weight_cache,
            force=args.full, logger=log,
        )
        state['dps_per_point'] = state['weights']['dps_per_point']
        log(f'{character["name"]}: EP-reference={state["weights"]["ep_reference"]}; '
            + ', '.join(f'{name}={value:.3f}' for name, value in sorted(
                state['weights']['ep'].items(), key=lambda pair: -pair[1],
            )[:6]))
        validate_sanity(state)
        states.append(state)

    loot = json.loads(args.loot.read_text())
    candidates = flatten_loot(loot, args.mini)
    log(f'prefilter: {len(candidates)} loot-rækker × {len(states)} spillere, '
        f'{iterations} iterationer')
    item_data = GameDataItems()
    threshold = float(group.get('min_gain_threshold',
                                config.get('min_gain_threshold', 5)))
    rows = []
    rejected = {state['config']['slug']: 0 for state in states}
    for state in states:
        # Items the player already has equipped are never upgrade candidates:
        # replacing an item with itself is noise (delta 0).
        equipped_ids = {
            int((entry.get('item') or {}).get('baseItemId') or 0)
            for entry in state.get('armory_equipment') or []
            if (entry.get('item') or {}).get('baseItemId')
        }
        worn_sets = equipped_set_counts(state.get('armory_equipment'), item_data)
        for candidate in candidates:
            if int(candidate.get('id', 0) or 0) in equipped_ids:
                rejected[state['config']['slug']] += 1
                continue
            row = prefilter_item(state, candidate, item_data, threshold)
            if row is None:
                rejected[state['config']['slug']] += 1
                continue
            row['player'] = state['config']['slug']
            row['item'] = {'id': row['id'], 'name': row['name']}
            annotation = set_annotation(int(row['id']), worn_sets, item_data)
            if annotation:
                row.update(annotation)
            rows.append(row)
    log('equip-filter: ' + ', '.join(
        f'{slug} afviste {count}' for slug, count in rejected.items()
    ))
    # High-value full sims first; low-value Pawn-only rows stay in the output.
    rows.sort(key=lambda row: (not row['worth_simming'], -row['pawn_delta'],
                               row['player'], row['id']))
    queue_states = {
        state['config']['slug']: {**state, 'weights': state['dps_per_point']}
        for state in states
    }
    stats = run_candidate_queue(
        queue_states, rows, engine, sim_cache, cap,
        {state['config']['slug']: state['baseline_dps'] for state in states},
        full=args.full,
        progress=progress,
    )
    progress.update('publishing')
    player_classes = {
        state['config']['slug']: state['config']['class_name']
        for state in states
    }
    # PvP-kandidater (kd 25/12-26): Premier GM/HWL-våben fra data/pvp_items.json
    # — ikke instans-drops, so simmes i deres egen koere og publiceres som
    # planner['pvp'] (additive). Factionafiltrering via armoryens faction-felt;
    # hand-paritets- og equip-regler gaelder automatisk via prefilter_item.
    pvp_rows: list[dict[str, Any]] = []
    pvp_catalog_path = ROOT / 'data' / 'pvp_items.json'
    quest_catalog_path = ROOT / 'data' / 'quest_items.json'
    # 0.5-quest-opgraderingssæt (kd 25/12-26: Five Thunders m.fl.) — hvert
    # klasse-sæts quest-upgrade; motoren har alle 9 registreret med bonuser.
    quest_catalog = json.loads(quest_catalog_path.read_text(
        encoding='utf-8')) if quest_catalog_path.exists() else []
    if pvp_catalog_path.exists() or quest_catalog:
        pvp_catalog = json.loads(pvp_catalog_path.read_text(
            encoding='utf-8')) if pvp_catalog_path.exists() else []
        for state in states:
            faction = str(state.get('faction') or '').lower()
            worn_sets = equipped_set_counts(
                state.get('armory_equipment'), item_data)
            for cand, source, dungeon, boss in (
                    [(c, 'pvp', 'PvP vendor', 'Rank 14 · Honor vendor')
                     for c in pvp_catalog]
                    + [(c, 'quest', 'Quest upgrade', '0.5 quest chain')
                       for c in quest_catalog]):
                if source == 'pvp' and faction \
                        and cand.get('faction') \
                        and cand['faction'] not in faction:
                    continue
                row = prefilter_item(state, cand, item_data,
                                     float(group.get('min_gain_threshold',
                                                     config.get(
                                                         'min_gain_threshold',
                                                         5))))
                if row is None:
                    continue
                row['player'] = state['config']['slug']
                row['item'] = {'id': row['id'], 'name': row['name']}
                row['dungeon'] = dungeon
                row['boss'] = boss
                row['source'] = source
                row['pvp'] = source == 'pvp'
                if source == 'quest':
                    annotation = set_annotation(int(row['id']), worn_sets,
                                               item_data)
                    if annotation:
                        row.update(annotation)
                pvp_rows.append(row)
        if pvp_rows:
            log(f'non-drop: {len(pvp_rows)} kandidater (PvP + quest) '
                f'på tværs af {len(states)} karakterer')
            run_candidate_queue(
                queue_states, pvp_rows, engine, sim_cache,
                RuntimeCap(600),
                {state['config']['slug']: state['baseline_dps']
                 for state in states},
                full=args.full,
            )
    # Udsend ALLE prefilter-godkendte non-drop-rækker — også dem under
    # Pawn-tærsklen (fx Five Thunders wrist/feet): de vises som ~-estimater
    # præcis som dungeon-rækkerne, i stedet for stille at forsvinde (kd
    # 01-01-27: quest-panelet + tier-panelet ellers ufuldstændige, og
    # BiS-panelet kan aldrig matche dem).
    pvp_published = [row for row in pvp_rows
                     if row.get('delta') is not None
                     or row.get('pawn_delta') is not None]
    # Character sheet-data (kd 25/12-26): armory-snapshots pr. karakter.
    armory_sheets = [
        {**state.get('armory_sheet'),
         'slug': state['config']['slug']}
        for state in states if state.get('armory_sheet')
    ]
    # item level: armory-API'et returnerer 0 for ALLE items (verificeret) —
    # gennemsnittet beregnes i stedet fra gamedatas ilvl pr. baseItemId.
    for sheet in armory_sheets:
        levels = []
        for piece in sheet.get('equipped') or []:
            meta = item_data.metadata_for(int(piece['id'])) if piece.get('id') else None
            try:
                levels.append(int((meta or {}).get('ilvl') or 0))
            except (TypeError, ValueError):
                continue
        sheet['item_level'] = (round(sum(levels) / len(levels)) if levels
                               else sheet.get('item_level') or 0)
    scored = score_results(
        rows, float(group.get('badge_threshold_dps', 15)),
        player_classes=player_classes,
    )
    # #8: full set-piece catalogue (slot losers + worn pieces included) —
    # built from the same rows the scorer compressed, statuses mirror it.
    set_drops = build_set_drops(
        rows,
        {state['config']['slug']: state for state in states},
        player_classes=player_classes,
        items=item_data,
        candidates=candidates,
    )
    # BiS-targets (kd 27/12-26): wowtbc.gg-BiS joinet med spillerens egne
    # sim-rækker — additive blok; manglende data/bis_targets.json = {} (UI
    # skjuler panelet). Ingen nye sims: genbruger rækkerne fra køen ovenfor.
    # Non-drop-rækkerne (PvP/quest) SKAL med i joinet — 0.5-sæt som Five
    # Thunders er T1-BiS hos wowtbc men er ALDRIG dungeon-drops, så de
    # ellers alle vises som 'uden for poolen' på trods af reelle sim-tal
    # (kd 01-01-27). De bærer selv deres dungeon/boss-labels, så de også
    # giver drop-kontekst i BiS-panelet.
    bis_targets = build_bis_targets(
        states, rows=[*rows, *pvp_published],
        candidates=[*candidates, *pvp_published],
        items=item_data)
    destination = publish_planner(
        args.output, states, scored, build, stats,
        alert_threshold=float(group.get('alert_threshold_dps', 15)),
        set_drops=set_drops,
        pvp=pvp_published,
        armory=armory_sheets,
        bis_targets=bis_targets,
    )
    # Hover-tooltip database: alle kandidater + alles equipped gear,
    # saadan viser 'replaces'-items ogsaa tooltips.
    tooltip_ids = {int(row['id']) for row in rows}
    tooltip_ids |= bis_tooltip_ids(bis_targets)
    for state in states:
        for entry in state.get('armory_equipment') or []:
            base = (entry.get('item') or {}).get('baseItemId')
            if base:
                tooltip_ids.add(int(base))
    write_tooltips(sorted(tooltip_ids), item_data)
    log(f'publicerede {destination}: {len(scored["dungeons"])} dungeons, '
        f'{sum(row["simmed"] for row in rows)} fuld-simmede, '
        f'{stats["cached"]} cache hits, {stats["remaining"]} estimates/rester, '
        f'runtime_cap_hit={stats["runtime_cap_hit"]}; '
        f'{time.monotonic() - started:.1f}s total')
    return destination


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        run(args)
    except SanityGuardError as error:
        message = f'SANITY-GUARD: {error}; publicerer INTET'
        log(message)
        notify_discord(message)
        return 2
    except Exception as error:
        log(f'FEJL: {error}; publicerer INTET')
        raise
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
