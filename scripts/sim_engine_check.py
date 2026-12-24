#!/usr/bin/env python3
"""Sim engine release-vagt — holder oeje med wowsims/forever-releases.

Kaldes af nightly: sammenligner den installerede wowsimcli-version med
nyeste GitHub-release. Ved fund skrives data/sim_engine_alert.json som
/api/status videresoeger til UI'et — vagten ALERTER kun, den opdaterer
aldrig binaryen selv: et motorskift aendrer alle sim-resultater og skal
vaere en bevidst beslutning (se lootplanner-pipeline skillen).

Fejler ALDRIG natten: netvaerksfejl = stille exit, alert-fil bestaar.
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ALERT_FILE = ROOT / 'data' / 'sim_engine_alert.json'
RELEASES_URL = 'https://api.github.com/repos/wowsims/forever/releases/latest'
USER_AGENT = 'LootPlanner/1.0 (release watch)'
TIMEOUT_S = 20


def installed_version() -> str:
    proc = subprocess.run(
        [str(ROOT.parent / 'pawnscale' / 'wowsimcli'), 'version'],
        capture_output=True, text=True, timeout=30)
    match = re.search(r'v?\d+\.\d+\.\d+', proc.stdout or '')
    return match.group(0) if match else ''


def latest_release() -> tuple[str, str] | None:
    """(tag, url) for nyeste release — None ved netvaerksfejl."""
    request = urllib.request.Request(
        RELEASES_URL, headers={'User-Agent': USER_AGENT})
    with urllib.request.urlopen(request, timeout=TIMEOUT_S) as response:
        data = json.loads(response.read())
    tag = str(data.get('tag_name') or '')
    if not tag:
        return None
    return tag, str(data.get('html_url') or
                   f'https://github.com/wowsims/forever/releases/tag/{tag}')


def _version_tuple(version: str) -> tuple[int, ...]:
    digits = re.findall(r'\d+', version)
    return tuple(int(d) for d in digits)


def check() -> int:
    current = installed_version()
    if not current:
        print('sim engine check: kan ikke laese lokal wowsimcli-version — '
              'afbryder stille (aldrig fatal)')
        return 0
    release = latest_release()
    if release is None:
        print(f'sim engine check: GitHub utilgængelig — beholder '
              f'aktuel alert-status (lokal v{current})')
        return 0
    tag, url = release
    if _version_tuple(tag) > _version_tuple(current):
        ALERT_FILE.parent.mkdir(parents=True, exist_ok=True)
        ALERT_FILE.write_text(json.dumps({
            'installed': current,
            'latest': tag,
            'url': url,
            'checked_at': datetime.now(timezone.utc).isoformat(
                timespec='seconds'),
        }, indent=2), encoding='utf-8')
        print(f'SIM ENGINE: ny version tilgængelig — {tag} '
              f'(installeret: {current}). Opdatering + cache-rydning er en '
              f'manuel beslutning: {url}')
    else:
        if ALERT_FILE.exists():
            ALERT_FILE.unlink()
        print(f'sim engine check: opdateret (v{current} = latest)')
    return 0


if __name__ == '__main__':
    sys.exit(check())
