"""Deterministic gear hashing and persistent simulation result cache."""
from __future__ import annotations

import hashlib
import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DB = ROOT / 'cache.db'


def sha16(text: str) -> str:
    """Return the same 16-character digest prefix used by PawnScale."""
    return hashlib.sha256(text.encode()).hexdigest()[:16]


def gear_hash(player_state: dict[str, Any]) -> str:
    """Hash current equipment, talents, race and gamedata build.

    Key names and JSON serialization intentionally match pawnscale_job.py so a
    given player state has the same gear hash in both pipelines.
    """
    payload = {
        'eq': player_state['equipment'],
        'talents': player_state.get('talents', player_state.get('talentsString', '')),
        'race': player_state['race'],
        'build': player_state['build'],
    }
    return sha16(json.dumps(payload))


def _item_slot(item: dict[str, Any]) -> int:
    from .equipment import SLOT_MAP

    slot = item.get('_slot', item.get('slot'))
    if isinstance(slot, int):
        return slot
    if slot not in SLOT_MAP:
        raise ValueError(f'Unknown item slot for cache key: {slot!r}')
    return SLOT_MAP[slot]


def preset_hash(player_state: dict[str, Any]) -> str:
    """Hash the sim preset (APL, buffs, pet config, consumables, ...).

    The preset changes sim results but is deliberately NOT part of
    ``gear_hash`` (whose payload must stay comparable with pawnscale_job.py).
    Cache keys include this hash so preset/APL edits invalidate stale rows
    instead of serving pre-fix numbers for identical gear+talents.
    """
    source = player_state.get('preset', player_state.get('settings'))
    if source is None:
        config = player_state.get('config') or {}
        source = config.get('preset_path', config.get('preset_file'))
    if source is None:
        return 'no-preset'
    if isinstance(source, (str, Path)):
        # Parse before hashing so a preset given as a path and the same
        # preset passed as a dict produce identical hashes.
        return sha16(json.dumps(json.loads(Path(source).read_text())))
    return sha16(json.dumps(source))


def key_for(player_state: dict[str, Any], item: dict[str, Any]) -> str:
    """Key = sha256(gear_hash + talents + build + preset + item_id + suffix + slot).

    ``_slot`` is an internal, already-resolved replacement slot used for the
    weaker of two rings/trinkets. Empty suffixes are represented by integer 0.
    The preset hash covers APL/buffs/pet-config changes that alter sim output
    without changing gear, talents or gamedata build.
    """
    talents = player_state.get('talents', player_state.get('talentsString', ''))
    item_id = item.get('id', item.get('baseItemId'))
    if item_id is None:
        raise ValueError('Candidate item has no id/baseItemId')
    suffix = item.get('randomSuffix', 0) or 0
    material = (
        f'{gear_hash(player_state)}{talents}{player_state["build"]}'
        f'{preset_hash(player_state)}'
        f'{int(item_id)}{int(suffix)}{_item_slot(item)}'
    )
    return hashlib.sha256(material.encode()).hexdigest()


class Cache:
    """Small SQLite cache; each operation opens a short-lived connection."""

    def __init__(self, path: str | Path = DEFAULT_DB):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as connection:
            connection.execute('''
                CREATE TABLE IF NOT EXISTS sim_results (
                    key TEXT PRIMARY KEY,
                    dps REAL NOT NULL,
                    iterations INTEGER NOT NULL,
                    date TEXT NOT NULL
                )
            ''')

    def _connect(self) -> sqlite3.Connection:
        return sqlite3.connect(self.path)

    def get(self, key: str) -> dict[str, Any] | None:
        with self._connect() as connection:
            row = connection.execute(
                'SELECT dps, iterations, date FROM sim_results WHERE key = ?',
                (key,),
            ).fetchone()
        if row is None:
            return None
        return {'dps': row[0], 'iterations': row[1], 'date': row[2]}

    def put(self, key: str, dps: float, iterations: int = 15000) -> None:
        timestamp = datetime.now(timezone.utc).isoformat(timespec='seconds')
        with self._connect() as connection:
            connection.execute('''
                INSERT INTO sim_results (key, dps, iterations, date)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(key) DO UPDATE SET
                    dps = excluded.dps,
                    iterations = excluded.iterations,
                    date = excluded.date
            ''', (key, float(dps), int(iterations), timestamp))


SimCache = Cache
