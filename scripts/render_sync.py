#!/usr/bin/env python3
"""Render-sync — trimmer fuldkrops-karakterrenders og serverer dem lokalt.

CDN'ens main-raw.png er 1600x1200, men karakteren fylder kun ~30%x58% af
rammen (maalt 25/12-26: bbox 474x697 for Baron) — resten er transperant luft,
og panelet viste derfor en lille figur med stor tom margen (kds punkt).

Scriptet henter hver karakterens main-raw.png (URL afledt af armory-avataren),
beskærer til alpha-bounding-boxen + PAD px margen og skriver
www/renders/<slug>.png. Kaldes af nightly EFTER regen; fejler ALDRIG natten
(gammel render beholdes ved hentefejl — UI'et har CDN-fallback).

Koeres med 3.14-toelspythonen (PIL): se kaldet i lootplanner_nightly.sh.
"""
from __future__ import annotations

import io
import json
import re
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from PIL import Image  # noqa: E402  (kræver 3.14-toolpython, se docstring)

RENDERS = ROOT / 'www' / 'renders'
PAD = 16
TIMEOUT_S = 30
USER_AGENT = 'LootPlanner/1.0 (render sync; nightly)'
SAFE = re.compile(r'[^a-z0-9-]+')


def collect_targets() -> dict[str, str]:
    """slug → avatar-URL fra alle publicerede planer (main + grupper)."""
    targets: dict[str, str] = {}
    planners = [ROOT / 'www' / 'planner.json']
    planners += sorted((ROOT / 'www' / 'g').glob('*/planner.json'))
    for path in planners:
        try:
            data = json.loads(path.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            continue
        for slug, sheet in (data.get('armory') or {}).items():
            avatar = sheet.get('avatar')
            if avatar:
                targets[slug] = avatar
    return targets


def full_render_url(avatar_url: str) -> str:
    """avatar.jpg → main-raw.png (1600x1200; -main.jpg 403'er, se 25/12-26)."""
    return re.sub(r'-avatar\.(jpg|webp)$', '-main-raw.png', avatar_url)


def slug_filename(slug: str) -> str:
    return SAFE.sub('-', slug.strip().lower()) + '.png'


def sync_one(slug: str, avatar_url: str) -> bool:
    url = full_render_url(avatar_url)
    request = urllib.request.Request(url, headers={'User-Agent': USER_AGENT})
    with urllib.request.urlopen(request, timeout=TIMEOUT_S) as response:
        raw = response.read()
    image = Image.open(io.BytesIO(raw)).convert('RGBA')
    alpha = image.getchannel('A')
    bbox = alpha.getbbox()
    if not bbox:
        print(f'render_sync: {slug} — helt transperant render, springer over')
        return False
    left = max(bbox[0] - PAD, 0)
    top = max(bbox[1] - PAD, 0)
    right = min(bbox[2] + PAD, image.width)
    bottom = min(bbox[3] + PAD, image.height)
    trimmed = image.crop((left, top, right, bottom))
    RENDERS.mkdir(parents=True, exist_ok=True)
    trimmed.save(RENDERS / slug_filename(slug), optimize=True)
    print(f'render_sync: {slug} → {trimmed.width}x{trimmed.height}px')
    return True


def sync() -> int:
    targets = collect_targets()
    if not targets:
        print('render_sync: ingen armory-snapshots fundet')
        return 0
    ok = 0
    for slug, avatar_url in sorted(targets.items()):
        try:
            if sync_one(slug, avatar_url):
                ok += 1
        except Exception as error:  # noqa: BLE001 — aldrig fatal
            print(f'render_sync: {slug} fejlede: {str(error)[:120]}')
    print(f'render_sync: {ok}/{len(targets)} renders synket til {RENDERS.name}/')
    return 0


if __name__ == '__main__':
    sys.exit(sync())
