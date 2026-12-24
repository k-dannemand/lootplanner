#!/usr/bin/env python3
"""Sim engine auto-opgradering — GATED, Aldrig blind.

Kaldes af nightly: henter nyeste wowsims/forever-release og opgraderer
wowsimcli AUTOMATISK naar alle gates er passeret — kd behoever ikke ind
over. Gates (fejl i EN = opdatering afbrydes, gamle binary koer vidre):

  1. checksum: binaryens SHA256 matcher releaseens checksums.txt
  2. version:  ny binary rapporterer release-tagget
  3. sanity:   et REELT pipeline-baseline-sim med ny binary giver DPS
               inden for 30% af den gamle binarys resultat (fanger
               schema-brud, crash, tosset tuning)

Efter succes: gammel binary bevares som wowsimcli.bak.<version> (rollback),
sim-cachen ryddes (motorskift = alle gamle tal er stale), og neste regen
koerer paa den nye fysik. Alert-filen (data/sim_engine_alert.json) ryddes
ved succes og SKRIVES med aarsag ved afbrydelse — /api/status viser den.

Fejler ALDRIG natten: alle fejlstier er stille exit 0.
"""
from __future__ import annotations

import hashlib
import json
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.request
import zipfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

ALERT_FILE = ROOT / 'data' / 'sim_engine_alert.json'
UPDATE_LOG = ROOT / 'logs' / 'sim_engine_updates.log'
BINARY = ROOT.parent / 'pawnscale' / 'wowsimcli'
RELEASES_URL = 'https://api.github.com/repos/wowsims/forever/releases/latest'
ASSET_NAME = 'wowsimcli_linux_amd64.zip'
USER_AGENT = 'LootPlanner/1.0 (auto update)'
TIMEOUT_S = 120
SANITY_TOLERANCE = 0.30  # ny binary maks 30% fra den gamle på baseline


def _log(message: str) -> None:
    print(message)
    UPDATE_LOG.parent.mkdir(parents=True, exist_ok=True)
    with open(UPDATE_LOG, 'a', encoding='utf-8') as log:
        log.write(f'{datetime.now(timezone.utc).isoformat(timespec="seconds")}'
                  f' {message}\n')


def _alert(reason: str, **fields) -> None:
    ALERT_FILE.parent.mkdir(parents=True, exist_ok=True)
    ALERT_FILE.write_text(json.dumps({
        'reason': reason,
        'checked_at': datetime.now(timezone.utc).isoformat(
            timespec='seconds'),
        **fields,
    }, indent=2), encoding='utf-8')


def _version_tuple(version: str) -> tuple[int, ...]:
    return tuple(int(d) for d in re.findall(r'\d+', version))


def _version_of(binary: Path) -> str:
    proc = subprocess.run([str(binary), 'version'],
                          capture_output=True, text=True, timeout=60)
    match = re.search(r'v?\d+\.\d+\.\d+', proc.stdout or '')
    return match.group(0) if match else ''


def _download(url: str, target: Path) -> None:
    request = urllib.request.Request(url, headers={'User-Agent': USER_AGENT})
    with urllib.request.urlopen(request, timeout=TIMEOUT_S) as response:
        target.write_bytes(response.read())


def _checksum_ok(data: bytes, checksums: str) -> bool:
    digest = hashlib.sha256(data).hexdigest()
    for line in checksums.splitlines():
        parts = line.split()
        if len(parts) == 2 and parts[1] == ASSET_NAME:
            return parts[0].lower() == digest
    return False


def _sanity_request() -> dict:
    """Reel baseline-request fra pipelinen (Baron-kd) — fanger schema-brud."""
    from lootplanner.config import load_config
    from lootplanner.cli import load_player_state, build_request
    state = load_player_state(load_config()['characters'][0],
                              '1.60.1.71619', 15000)
    return build_request(state)


def _run_sim(binary: Path, request: dict, workdir: Path) -> float:
    infile = workdir / 'req.json'
    outfile = workdir / 'res.json'
    infile.write_text(json.dumps(request))
    proc = subprocess.run(
        [str(binary), 'sim', '--infile', str(infile), '--outfile',
         str(outfile)],
        capture_output=True, text=True, timeout=600)
    if proc.returncode != 0:
        raise RuntimeError(f'exit {proc.returncode}: '
                           f'{(proc.stderr or "")[:200]}')
    result = json.loads(outfile.read_text())
    metrics = result.get('raidMetrics')
    if metrics is None:
        raise RuntimeError(f'ingen raidMetrics: '
                           f'{str(result.get("error"))[:200]}')
    return float(metrics['dps']['avg'])


def update() -> int:
    current = _version_of(BINARY)
    if not current:
        _log('auto-update: kan ikke laese aktuel binary-version — afbryder')
        return 0
    request = urllib.request.Request(RELEASES_URL,
                                     headers={'User-Agent': USER_AGENT})
    with urllib.request.urlopen(request, timeout=TIMEOUT_S) as response:
        release = json.loads(response.read())
    tag = str(release.get('tag_name') or '')
    if not tag or _version_tuple(tag) <= _version_tuple(current):
        if ALERT_FILE.exists():
            ALERT_FILE.unlink()
        _log(f'auto-update: opdateret (v{current} = latest)')
        return 0

    assets = {a['name']: a for a in release.get('assets', [])}
    if ASSET_NAME not in assets or 'checksums.txt' not in assets:
        _alert('release mangler linux-binary eller checksums',
               installed=current, latest=tag)
        _log(f'auto-update: {tag} har ikke {ASSET_NAME}/checksums — afbryder')
        return 0

    with tempfile.TemporaryDirectory(prefix='wowsimcli-update-') as tmp:
        tmp = Path(tmp)
        _download(assets[ASSET_NAME]['browser_download_url'], tmp / 'bin.zip')
        _download(assets['checksums.txt']['browser_download_url'],
                  tmp / 'checksums.txt')
        if not _checksum_ok((tmp / 'bin.zip').read_bytes(),
                            (tmp / 'checksums.txt').read_text()):
            _alert('checksum mismatch — release afbrudt',
                   installed=current, latest=tag)
            _log(f'auto-update: {tag} checksum FEJL — afbryder (gylden regel)')
            return 0
        with zipfile.ZipFile(tmp / 'bin.zip') as archive:
            archive.extractall(tmp / 'unzipped')
        candidates = [p for p in (tmp / 'unzipped').rglob('*')
                      if p.is_file() and p.name == 'wowsimcli']
        if not candidates:
            _alert('zip indeholder ingen wowsimcli', installed=current,
                   latest=tag)
            return 0
        new_binary = candidates[0]
        new_binary.chmod(0o755)

        # Gate 2: version
        new_version = _version_of(new_binary)
        if _version_tuple(new_version) != _version_tuple(tag):
            _alert('ny binary rapporterer forkert version',
                   installed=current, latest=tag, reports=new_version)
            _log(f'auto-update: binary siger {new_version} != {tag} — afbryder')
            return 0

        # Gate 3: sanity — reel baseline med begge binaryer
        baseline_request = _sanity_request()
        old_dps = _run_sim(BINARY, baseline_request, tmp)
        new_dps = _run_sim(new_binary, baseline_request, tmp)
        drift = abs(new_dps - old_dps) / old_dps
        if drift > SANITY_TOLERANCE:
            _alert(f'sanity gate: ny binary afviger {drift:.0%} på baseline '
                   f'(gammel {old_dps:.1f}, ny {new_dps:.1f} DPS, toleranse '
                   f'{SANITY_TOLERANCE:.0%})',
                   installed=current, latest=tag,
                   old_dps=round(old_dps, 2), new_dps=round(new_dps, 2))
            _log(f'auto-update: {tag} sanity FEJL — {drift:.0%} drift '
                 f'({old_dps:.1f} → {new_dps:.1f} DPS) — afbryder')
            return 0

        # Alle gates pass: skift binary, bevar rollback, rydd cache.
        backup = BINARY.with_name(f'wowsimcli.bak.{current}')
        shutil.copy2(BINARY, backup)
        shutil.move(str(new_binary), str(BINARY))
        BINARY.chmod(0o755)
        for cache in ROOT.glob('cache*.db*'):
            cache.unlink()
        if ALERT_FILE.exists():
            ALERT_FILE.unlink()
        _log(f'auto-update: {current} → {new_version} OK — '
             f'sanity {drift:.1%} drift ({old_dps:.1f} → {new_dps:.1f} DPS), '
             f'cache ryddet, rollback: {backup.name}')
    return 0


if __name__ == '__main__':
    sys.exit(update())
