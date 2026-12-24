#!/usr/bin/env python3
"""Group TTL — sletter inaktive pug-grupper efter kds 15-dages regel.

En gruppe er 'aktiv' hvis dens seneste koersel (job_state.json / planner.json)
er nyere end TTL_DAYS; en re-koersel genindfoeder linket automatisk. Sletter
bade data/groups/<id>/ og www/g/<id>/ samt forlaedte www/g-mapper uden config
(en halvfjerdlet gruppe maa ikke efterlade en doed link-flade).

Kaldes af nightly (foer regen): stilfaerdigt, fejler ALDRIG natten —
rydning er hygiejne, ikke kritisk vej.
"""
from __future__ import annotations

import argparse
import shutil
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GROUPS_DIR = ROOT / 'data' / 'groups'
WWW_GROUPS = ROOT / 'www' / 'g'
TTL_DAYS = 15


def _last_activity(group_dir: Path,
                   www_groups: Path | None = None) -> float:
    """Seneste aktivitet = nyeste mtime blandt gruppens egne filer og dens
    planner (www/g/<id>/planner.json skrives ved hver publicering)."""
    www = www_groups if www_groups is not None else WWW_GROUPS
    candidates = [
        group_dir / 'job_state.json',
        group_dir / 'config.json',
        group_dir / 'meta.json',
        www / group_dir.name / 'planner.json',
    ]
    mtimes = [p.stat().st_mtime for p in candidates if p.exists()]
    return max(mtimes) if mtimes else 0.0


def expired_groups(now: float | None = None,
                   groups_dir: Path | None = None,
                   ttl_days: int = TTL_DAYS,
                   www_groups: Path | None = None) -> list[str]:
    """Ids for grupper hvis seneste aktivitet er aeldre end ttl_days."""
    groups = groups_dir if groups_dir is not None else GROUPS_DIR
    www = www_groups if www_groups is not None else WWW_GROUPS
    now = now if now is not None else time.time()
    cutoff = now - ttl_days * 86400
    if not groups.exists():
        return []
    expired = []
    for entry in sorted(groups.iterdir()):
        if not entry.is_dir():
            continue
        if _last_activity(entry, www_groups=www) < cutoff:
            expired.append(entry.name)
    return expired


def orphans(www_groups: Path = WWW_GROUPS,
            groups_dir: Path = GROUPS_DIR) -> list[str]:
    """www/g-mapper uden tilhoerende config (haelfter fra afbrudte rydninger)."""
    if not www_groups.exists():
        return []
    return [entry.name for entry in sorted(www_groups.iterdir())
            if entry.is_dir() and not (groups_dir / entry.name / 'meta.json').exists()]


def cleanup(now: float | None = None, ttl_days: int = TTL_DAYS,
             dry_run: bool = False,
             groups_dir: Path | None = None,
             www_groups: Path | None = None) -> dict[str, list[str]]:
    """Slet udløbne + forladte grupper. Returnerer rapport (ids pr. kategori)."""
    groups = groups_dir if groups_dir is not None else GROUPS_DIR
    www = www_groups if www_groups is not None else WWW_GROUPS
    report: dict[str, list[str]] = {'expired': [], 'orphans': [], 'kept': []}
    for gid in expired_groups(now=now, ttl_days=ttl_days,
                              groups_dir=groups, www_groups=www):
        report['expired'].append(gid)
        if not dry_run:
            shutil.rmtree(groups / gid, ignore_errors=True)
            shutil.rmtree(www / gid, ignore_errors=True)
    for gid in orphans(www_groups=www, groups_dir=groups):
        report['orphans'].append(gid)
        if not dry_run:
            shutil.rmtree(www / gid, ignore_errors=True)
    if groups.exists():
        kept = [e.name for e in groups.iterdir() if e.is_dir()]
        report['kept'] = [g for g in kept if g not in report['expired']]
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--dry-run', action='store_true',
                        help='vis kun hvad der ville blive slettet')
    args = parser.parse_args()
    report = cleanup(dry_run=args.dry_run)
    verb = 'ville slette' if args.dry_run else 'slettede'
    if report['expired'] or report['orphans']:
        print(f"group TTL ({TTL_DAYS} dage): {verb} "
              f"{len(report['expired'])} udløbne + {len(report['orphans'])} "
              f"forladte; {len(report['kept'])} aktive beholdt")
        for gid in report['expired']:
            print(f'  expired: {gid}')
        for gid in report['orphans']:
            print(f'  orphan:  {gid}')
    else:
        print(f"group TTL ({TTL_DAYS} dage): ingen udløbne grupper "
              f"({len(report['kept'])} aktive)")
    return 0


if __name__ == '__main__':
    sys.exit(main())
