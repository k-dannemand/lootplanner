#!/usr/bin/env python3
"""BiS-sync — henter wowtbc.gg's sim-baserede BiS-lister pr. spec.

Kaldes af nightly (samme position som ah_sync: før regen, fejler ALDRIG
natten). Kilden er wowtbc.gg's Gatsby page-data JSON — én HTTP-fetch pr.
spec, ingen browser, ingen rate-limit-problemer (9 requests total).

Output: data/bis_targets.json (TRACKED — nightly committerer ændringer
som data-only commit, samme mekanisme som dungeon_loot.json). Ved
netværks-/parsefejl beholdes den gamle fil; scriptet exit'er ALTID 0.
"""
from __future__ import annotations

import json
import sys
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from lootplanner.bis import WOWTBC_BIS_SLUGS  # noqa: E402

OUTPUT = ROOT / 'data' / 'bis_targets.json'
BASE_URL = 'https://wowtbc.gg/page-data/warcraftforever/bis-list/{slug}/page-data.json'
USER_AGENT = 'LootPlanner/1.0 (bis targets sync; nightly)'
TIMEOUT_S = 30

# Sektioner vi gemmer. 'pre-raid-realistic' og UI-tilstand (pinned/caps)
# droppes bevidst — panelet viser målgearing, ikke deres UI-hygiene.
_KEEP_GEAR_SLOTS = ('pre-raid', 't1')


def _fetch_spec(slug: str) -> dict | None:
    url = BASE_URL.format(slug=slug)
    request = urllib.request.Request(url, headers={'User-Agent': USER_AGENT})
    with urllib.request.urlopen(request, timeout=TIMEOUT_S) as response:
        data = json.load(response)
    bis = data['result']['pageContext']['bisList']
    spec: dict = {
        'class': bis.get('class'),
        'spec': bis.get('spec'),
        'simmed': bool(bis.get('simmed')),
    }
    for key in _KEEP_GEAR_SLOTS:
        section = bis.get(key) or {}
        gear = section.get('gear') or {}
        if not gear:
            continue
        kept = {'gear': {
            slot: [
                {'id': int(entry['id']), 'name': entry.get('name'),
                 'alternative': bool(entry.get('alternative')),
                 'delta': entry.get('delta')}
                for entry in entries
                if isinstance(entry, dict) and entry.get('id')
            ]
            for slot, entries in gear.items()
            if isinstance(entries, list) and entries
        }}
        enchants = section.get('enchants') or {}
        if enchants:
            kept['enchants'] = {
                slot: {'name': entry.get('name')}
                for slot, entry in enchants.items()
                if isinstance(entry, dict) and entry.get('name')
            }
        note = section.get('note')
        if isinstance(note, dict) and note.get('text'):
            kept['note'] = {'text': note['text']}
        spec[key] = kept
    return spec if 'pre-raid' in spec or 't1' in spec else None


def _gamedata_audit(specs: dict) -> tuple[int, int]:
    """Tæl BiS-id'er uden for gamedata — audit, ikke filter.

    gamedata kan ligge bag wowtbc ved nye items; manglende id'er logges
    men fjernes ikke (et reelt BiS-item må aldrig fjernes pga. vores
    datalag). Kaldes kun når items.txt findes lokalt.
    """
    from lootplanner.prefilter import GameDataItems
    try:
        items = GameDataItems()
        known = 0
        total = 0
        for spec in specs.values():
            for key in _KEEP_GEAR_SLOTS:
                for entries in (spec.get(key) or {}).get('gear', {}).values():
                    for entry in entries:
                        total += 1
                        if items.metadata_for(int(entry['id'])).get('name'):
                            known += 1
        return known, total
    except OSError:
        return -1, -1


def sync() -> int:
    specs: dict[str, dict] = {}
    failures = 0
    for slug in sorted(set(WOWTBC_BIS_SLUGS.values())):
        try:
            spec = _fetch_spec(slug)
            if spec is None:
                failures += 1
                print(f'bis_sync: {slug} — ingen gear-data i svaret')
            else:
                specs[slug] = spec
        except Exception as error:  # noqa: BLE001 — aldrig fatal
            failures += 1
            print(f'bis_sync: {slug} fejlede: {str(error)[:120]}')
    if not specs:
        print('bis_sync: INGEN specs hentet — beholder gammel fil')
        return 0
    payload = {
        'source': 'wowtbc.gg/warcraftforever/bis-list',
        'fetched_at': datetime.now(timezone.utc).isoformat(timespec='seconds'),
        'spec_count': len(specs),
        'failure_count': failures,
        'specs': specs,
    }
    known, total = _gamedata_audit(specs)
    if total > 0:
        print(f'bis_sync: gamedata-audit: {known}/{total} BiS-idér kendt i gamedata')
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(json.dumps(payload, indent=1, ensure_ascii=False) + '\n',
                      encoding='utf-8')
    print(f'bis_sync: {len(specs)} specs, {failures} fejlede — skrev {OUTPUT.name}')
    return 0


if __name__ == '__main__':
    sys.exit(sync())
