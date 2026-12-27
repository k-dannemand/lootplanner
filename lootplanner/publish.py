"""Frozen static JSON contract consumed by the LootPlanner frontend."""
from __future__ import annotations

import copy
from datetime import datetime, timezone
import json
import logging
from pathlib import Path
import re
from typing import Any

from .alert import DEFAULT_THRESHOLD_DPS, alert_for_publish, previous_path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUTPUT = ROOT / 'www' / 'planner.json'
WOWHEAD_ITEM = 'https://www.wowhead.com/forever/item={id}'

# O2 fills this slot with the project's Discord notifier. Publishing never
# depends on a hook being configured.
DISCORD_HOOK = None


def notify_discord(message: str) -> None:
    """Optional alert hook; deliberately a no-op until Task O2."""
    if DISCORD_HOOK is not None:
        DISCORD_HOOK(message)


_SLOT_ALIASES = {
    # armory-slot (lowercase) -> liste af slot-grupper den registreres under
    'off hand': [],  # håndteres dynamisk ud fra item-type nedenfor
}


def _equipped(state: dict[str, Any]) -> dict[str, list[dict[str, Any]]]:
    """Karakterens nuværende gear som slot-gruppe -> [{id, name, wowhead_url}].

    Slot-grupper matcher kandidaternes 'slot'-værdier: armory 'Finger 1/2'
    gruppes til 'finger', 'Trinket 1/2' til 'trinket', og off-hand genstande
    aliases til 'shield'/'held in off hand'/'off hand' ud fra item-type, så
    kandidater kan slå op direkte.
    """
    equipped: dict[str, list[dict[str, Any]]] = {}
    for entry in state.get('armory_equipment') or []:
        armory_slot = str(entry.get('slot', '')).strip().lower()
        item = entry.get('item') or {}
        base_id = item.get('baseItemId')
        if not armory_slot or not base_id:
            continue
        record = {
            'id': int(base_id),
            'name': item.get('name', f'item {base_id}'),
            'wowhead_url': WOWHEAD_ITEM.format(id=int(base_id)),
        }
        group = re.sub(r'\s*\d+$', '', armory_slot)  # 'finger 1' -> 'finger'
        groups = [group]
        if armory_slot == 'off hand':
            item_type = str(item.get('type', '')).strip().lower()
            if item_type == 'shield':
                groups.append('shield')
            else:
                groups.append('held in off hand')
        if group in ('main hand',):
            groups.append('one-hand')
            groups.append('two-hand')
        for key in groups:
            equipped.setdefault(key, []).append(record)
    return equipped


def _character(state: dict[str, Any]) -> dict[str, Any]:
    config = state['config']
    return {
        'slug': config['slug'],
        'name': config['name'],
        'class': config['class'],
        'spec': config['spec'],
        'race': config['race'],
        'baseline_dps': state['baseline_dps'],
        'gear_hash': state['gear_hash'],
        'weights_updated': state['weights']['weights_updated'],
        'equipped': _equipped(state),
    }


def _item(item: dict[str, Any]) -> dict[str, Any]:
    simmed = bool(item.get('simmed', False))
    pawn_delta = item.get('pawn_delta')
    delta = item.get('delta') if simmed else pawn_delta
    if delta is None:
        delta = item.get('delta', pawn_delta)
    if delta is None:
        raise ValueError(f'Item {item.get("id")} has neither delta nor pawn_delta')
    public = {
        'id': int(item['id']),
        'name': item['name'],
        'slot': item['slot'],
        'boss': item.get('boss', ''),
        'delta': delta,
        'simmed': simmed,
        'pawn_delta': None if pawn_delta is None else pawn_delta,
        'suffix': item.get('suffix', 0) or 0,
        'wowhead_url': WOWHEAD_ITEM.format(id=int(item['id'])),
    }
    if item.get('source'):
        # 'pvp' (Rank 14-våben) eller 'quest' (0.5-sæt-opgraderinger,
        # kd 25/12-26: Five Thunders m.fl.) — UI'et badger rækken derefter.
        public['source'] = item['source']
    if item.get('set'):
        public['set'] = item['set']
        public['set_equipped'] = int(item.get('set_equipped', 0))
        public['set_bonus_pending'] = bool(item.get('set_bonus_pending', False))
    if item.get('boe'):
        public['boe'] = True
    return public


def build_planner(
    characters: list[dict[str, Any]],
    scored: dict[str, Any],
    build: str,
    stats: dict[str, Any],
    generated: str | None = None,
    set_drops: list[dict[str, Any]] | None = None,
    pvp: list[dict[str, Any]] | None = None,
    armory: list[dict[str, Any]] | None = None,
    bis_targets: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build the stable W1 schema without changing ranking or numeric values."""
    dungeons = copy.deepcopy(scored['dungeons'])
    for dungeon in dungeons:
        for player in dungeon['players']:
            player['items'] = [_item(item) for item in player['items']]
    return {
        'generated': generated or datetime.now(timezone.utc).isoformat(timespec='seconds'),
        'build': build,
        'characters': [_character(state) for state in characters],
        'dungeons': dungeons,
        # Additive (#8): full set-piece catalogue incl. slot losers and worn
        # pieces — the dungeons block stays winner-compressed and untouched.
        'set_drops': copy.deepcopy(list(set_drops or [])),
        'pvp': [
            {'player': row.get('player'),
             'items': [_item(row)]}
            for row in (pvp or []) if row.get('player')
        ],
        'armory': {
            sheet.get('slug'): sheet for sheet in (armory or [])
            if sheet.get('slug')
        },
        # Additive (BiS-targets, kd 27/12-26): community-BiS (wowtbc.gg)
        # joinet med spillerens egne sim-tal — slug → payload; tomt = skjul.
        'bis_targets': copy.deepcopy(bis_targets or {}),
        # Additive (raids): kuraterede entry-krav — attunement, stoerrelse,
        # lockout. Vedligeholdes manuelt i data/raid_requirements.json.
        'raid_requirements': copy.deepcopy(_raid_requirements()),
        'stats': {
            'cached': int(stats.get('cached', 0)),
            'remaining': int(stats.get('remaining', 0)),
            'runtime_cap_hit': bool(stats.get('runtime_cap_hit', False)),
        },
    }


def _raid_requirements() -> dict[str, Any]:
    """Curated raid entry requirements; absent file = empty block (UI hides)."""
    path = Path(__file__).resolve().parents[1] / 'data' / 'raid_requirements.json'
    try:
        return json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}


def publish_planner(
    path: str | Path,
    characters: list[dict[str, Any]],
    scored: dict[str, Any],
    build: str,
    stats: dict[str, Any],
    generated: str | None = None,
    alert_threshold: float = DEFAULT_THRESHOLD_DPS,
    set_drops: list[dict[str, Any]] | None = None,
    pvp: list[dict[str, Any]] | None = None,
    armory: list[dict[str, Any]] | None = None,
    bis_targets: dict[str, Any] | None = None,
) -> Path:
    destination = Path(path)
    payload = build_planner(characters, scored, build, stats, generated,
                            set_drops=set_drops, pvp=pvp, armory=armory,
                            bis_targets=bis_targets)
    destination.parent.mkdir(parents=True, exist_ok=True)
    # Snapshot the previous publication BEFORE overwriting, so the alert step
    # can diff new full-sim knowledge against what was already known.
    snapshot = previous_path(destination)
    if destination.exists():
        try:
            snapshot.write_text(destination.read_text(encoding='utf-8'),
                                encoding='utf-8')
        except OSError as error:
            logging.getLogger(__name__).warning(
                'kunne ikke gemme forrige planner-snapshot %s: %s', snapshot, error)
    temporary = destination.with_name(destination.name + '.tmp')
    temporary.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + '\n',
                         encoding='utf-8')
    temporary.replace(destination)
    # Best-effort Discord alert; a webhook error never fails publishing.
    try:
        alert_for_publish(destination, threshold=alert_threshold)
    except Exception as error:
        logging.getLogger(__name__).warning(
            'Discord-alert fejlede (publicering fortsætter): %s',
            type(error).__name__)
    return destination
