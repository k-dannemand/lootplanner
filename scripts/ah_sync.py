#!/usr/bin/env python3
"""AH-prissync — henter wow.gg-priser for poolens BoE-items.

Kaldes af nightly: for hver BoE-item i planneren hentes wow.gg's item-side
(https://wow.gg/auction-house/forever/item/<id>) og det INDELEJREDE JSON
med alle markeder (minBuyout, median, antal, 7/30-dages historik) parses.
Resultat: www/ah_prices.json (offentlig statisk fil, som UI'et henter).

BoE-BADGET lever af lokale gamedata og fejler aldrig — priserne er et lag
ovenpaa: ved scrape-fejl beholdes den gamle prisfil (fallback), og scriptet
exit'er ALTID 0 (pris-sync maa aldrig faelde nightlyen).

Datakilde-citat (wow.gg FAQ): "Min buyout is the cheapest price per unit
right now, Median is the middle price of the current listings." Ca. hver
time opdateret. Polite crawl: 1 request pr. item, 1 s pause.
"""
from __future__ import annotations

import json
import re
import sys
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

PLANNER = ROOT / 'www' / 'planner.json'
OUTPUT = ROOT / 'www' / 'ah_prices.json'
ITEM_URL = 'https://wow.gg/auction-house/forever/item/{}'
USER_AGENT = 'LootPlanner/1.0 (ah price sync; nightly)'
TIMEOUT_S = 30
PAUSE_S = 1.0
MAX_ITEMS = 200  # sikkerheds loft — poolen har ~40 BoE-items

MARKET_RE = re.compile(r'"market"\s*:\s*"([^"]+)"')


def boe_item_ids(planner_path: Path = PLANNER) -> list[int]:
    """Unikke BoE-item-ids i planneren (alle spillere)."""
    data = json.loads(planner_path.read_text(encoding='utf-8'))
    ids: set[int] = set()
    for dungeon in data.get('dungeons', []):
        for player in dungeon.get('players', []):
            for item in player.get('items', []):
                if item.get('boe') and item.get('id'):
                    ids.add(int(item['id']))
    for drop in data.get('set_drops', []):
        if drop.get('boe') and drop.get('id'):
            ids.add(int(drop['id']))
    return sorted(ids)[:MAX_ITEMS]


def parse_markets(html: str) -> list[dict] | None:
    """Udtræk markets-arrayet fra den indlejrede JSON på item-siden.

    Data sidder ofte som JSON-i-JSON (escapede citattegn, fx \\"markets\\") —
    derfor proeves baade raa og unescapet form. Vaerdierne (labels, tal)
    indeholder ingen citattegn, saa unescape er sikkert for denne data.
    """
    markets = None
    # Data sidder som JSON-i-JSON-i-JSON (dobbelt escapede citattegn) — prisen-
    # data (labels, tal, market-noegler) indeholder ingen legitime backslashes,
    # saa alle backslashes kan streges ud for en sikker parse. Foerste
    # 'markets'-træffer kan desuden være FAQ-tekst — ankre paa data-formen.
    stripped = html.replace('\\', '')
    anchor = stripped.find('"markets":[')
    if anchor >= 0:
        try:
            # Ingen vinduesloft: hvert marked bærer lang pris-historik, saa
            # arrayet er stoerre end et fast skæringspunkt. raw_decode
            # stopper selv ved den matchende lukkeparentes.
            markets, _ = json.JSONDecoder().raw_decode(
                stripped[anchor + len('"markets":[') - 1:])
        except json.JSONDecodeError:
            markets = None
    if not isinstance(markets, list):
        return None
    return [
        {
            'market': m.get('market'),
            'label': m.get('label'),
            'min_buyout': m.get('minBuyout'),
            'median': m.get('median'),
            'quantity': m.get('quantity'),
            'captured_at': m.get('capturedAt'),
        }
        for m in markets if isinstance(m, dict) and m.get('market')
    ]


def fetch_item_markets(item_id: int) -> list[dict] | None:
    request = urllib.request.Request(
        ITEM_URL.format(item_id), headers={'User-Agent': USER_AGENT})
    with urllib.request.urlopen(request, timeout=TIMEOUT_S) as response:
        html = response.read().decode('utf-8', errors='replace')
    return parse_markets(html)


def sync() -> int:
    try:
        ids = boe_item_ids()
    except (OSError, ValueError):
        print('ah_sync: kan ikke laese planner.json — springer over')
        return 0
    if not ids:
        print('ah_sync: ingen BoE-items i planneren')
        return 0
    prices: dict[str, list] = {}
    failures = 0
    for item_id in ids:
        try:
            markets = fetch_item_markets(item_id)
            if markets:
                prices[str(item_id)] = markets
            else:
                failures += 1
                print(f'ah_sync: {item_id} — ingen markets fundet')
        except Exception as error:  # noqa: BLE001 — aldrig fatal
            failures += 1
            print(f'ah_sync: {item_id} fejlede: {str(error)[:120]}')
        time.sleep(PAUSE_S)
    if not prices:
        print('ah_sync: INGEN priser hentet — beholder gammel fil')
        return 0
    OUTPUT.write_text(json.dumps({
        'fetched_at': datetime.now(timezone.utc).isoformat(
            timespec='seconds'),
        'item_count': len(prices),
        'failure_count': failures,
        'items': prices,
    }, indent=1), encoding='utf-8')
    print(f'ah_sync: {len(prices)} items, {failures} fejlede — '
          f'skrev {OUTPUT.name}')
    return 0


if __name__ == '__main__':
    sys.exit(sync())
