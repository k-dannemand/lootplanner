"""Hover-tooltip data: a small static item database for the frontend.

The frontend renders its own tooltips from ``www/items.json`` so nobody has
to leave the page for Wowhead just to see what an item does. The database
covers every item the planner can display: all pool candidates plus every
piece the three characters currently wear (the "replaces" items).

Data comes from the pinned gamedata snapshot — same source as the sims —
so tooltips can never disagree with the numbers.
"""
from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any, Iterable

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUTPUT = ROOT / 'www' / 'items.json'

QUALITY_COLORS = {
    'poor': '#9d9d9d',
    'common': '#ffffff',
    'uncommon': '#1eff00',
    'rare': '#0070dd',
    'epic': '#a335ee',
    'legendary': '#ff8000',
}


def item_tooltip_entry(item_id: int, items: Any) -> dict[str, Any] | None:
    """Build the frontend tooltip record for one item."""
    meta = items.metadata_for(item_id)
    if not meta or not meta.get('name'):
        return None
    return {
        'id': int(item_id),
        'name': meta['name'],
        'quality': meta.get('quality', ''),
        'color': QUALITY_COLORS.get(meta.get('quality', ''), '#ffffff'),
        'type': meta.get('subclass', ''),
        'slot': meta.get('slot', ''),
        'ilvl': meta.get('ilvl', 0),
        'req_level': meta.get('req_level', 0),
        'stats': meta.get('stats_raw', ''),
        'weapon': meta.get('weapon_raw', ''),
        'set': meta.get('set', ''),
    }


def build_item_db(ids: Iterable[int], items: Any) -> dict[str, dict[str, Any]]:
    """id -> tooltip entry for every id that exists in gamedata."""
    db: dict[str, dict[str, Any]] = {}
    for item_id in ids:
        entry = item_tooltip_entry(int(item_id), items)
        if entry:
            db[str(item_id)] = entry
    return db


def write_tooltips(
    ids: Iterable[int],
    items: Any,
    path: str | Path = DEFAULT_OUTPUT,
) -> Path:
    """Write the static tooltip database next to planner.json."""
    destination = Path(path)
    db = build_item_db(ids, items)
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_name(destination.name + '.tmp')
    temporary.write_text(json.dumps(db, ensure_ascii=False) + '\n',
                         encoding='utf-8')
    temporary.replace(destination)
    logging.getLogger(__name__).info(
        'skrev %s med %d items', destination, len(db))
    return destination
