"""Group TTL tests — kds 15-dages regel for delte pug-grupper."""
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import scripts.group_ttl as ttl  # noqa: E402


def _make_group(groups_dir: Path, www_dir: Path, gid: str,
                with_planner: bool = True) -> None:
    gdir = groups_dir / gid
    gdir.mkdir(parents=True, exist_ok=True)
    (gdir / 'meta.json').write_text('{"id": "%s"}' % gid)
    (gdir / 'job_state.json').write_text('{}')
    if with_planner:
        wdir = www_dir / gid
        wdir.mkdir(parents=True, exist_ok=True)
        (wdir / 'planner.json').write_text('{}')


def _age_files(groups_dir: Path, www_dir: Path, gid: str, age_days: float):
    """Stempel ALLE gruppens filer age_days tilbage i tiden."""
    targets = list((groups_dir / gid).rglob('*'))
    if (www_dir / gid).exists():
        targets += list((www_dir / gid).rglob('*'))
    past = time.time() - age_days * 86400
    for p in targets:
        if p.is_file():
            import os
            os.utime(p, (past, past))


def test_fresh_group_survives(tmp_path):
    groups, www = tmp_path / 'groups', tmp_path / 'g'
    _make_group(groups, www, 'fresh')
    _age_files(groups, www, 'fresh', age_days=3)
    expired = ttl.expired_groups(now=None, groups_dir=groups, ttl_days=15, www_groups=www)
    assert expired == []


def test_old_group_expires(tmp_path):
    groups, www = tmp_path / 'groups', tmp_path / 'g'
    _make_group(groups, www, 'old')
    _age_files(groups, www, 'old', age_days=20)
    expired = ttl.expired_groups(now=None, groups_dir=groups, ttl_days=15, www_groups=www)
    assert expired == ['old']


def test_rerun_refreshes_activity(tmp_path):
    groups, www = tmp_path / 'groups', tmp_path / 'g'
    _make_group(groups, www, 'active')
    _age_files(groups, www, 'active', age_days=20)
    # re-kørsel: planner + job_state skrives nu
    (www / 'active' / 'planner.json').write_text('{"new": 1}')
    expired = ttl.expired_groups(now=None, groups_dir=groups, ttl_days=15, www_groups=www)
    assert expired == []  # genindført af re-kørslen


def test_cleanup_deletes_both_sides(tmp_path, monkeypatch):
    groups, www = tmp_path / 'groups', tmp_path / 'g'
    _make_group(groups, www, 'dead')
    _make_group(groups, www, 'alive')
    _age_files(groups, www, 'dead', age_days=30)
    _age_files(groups, www, 'alive', age_days=1)
    monkeypatch.setattr(ttl, 'GROUPS_DIR', groups)
    monkeypatch.setattr(ttl, 'WWW_GROUPS', www)
    report = ttl.cleanup(groups_dir=groups, www_groups=www)
    assert report['expired'] == ['dead']
    assert report['kept'] == ['alive']
    assert not (groups / 'dead').exists()
    assert not (www / 'dead').exists()
    assert (groups / 'alive').exists()


def test_orphan_www_dirs_removed(tmp_path, monkeypatch):
    groups, www = tmp_path / 'groups', tmp_path / 'g'
    _make_group(groups, www, 'ok')
    # forladt www-mappe uden config
    orphan_dir = www / 'ghost'
    orphan_dir.mkdir(parents=True)
    (orphan_dir / 'planner.json').write_text('{}')
    monkeypatch.setattr(ttl, 'GROUPS_DIR', groups)
    monkeypatch.setattr(ttl, 'WWW_GROUPS', www)
    report = ttl.cleanup(groups_dir=groups, www_groups=www)
    assert report['orphans'] == ['ghost']
    assert not orphan_dir.exists()
    assert (groups / 'ok').exists()


def test_dry_run_touches_nothing(tmp_path, monkeypatch):
    groups, www = tmp_path / 'groups', tmp_path / 'g'
    _make_group(groups, www, 'dead')
    _age_files(groups, www, 'dead', age_days=30)
    monkeypatch.setattr(ttl, 'GROUPS_DIR', groups)
    monkeypatch.setattr(ttl, 'WWW_GROUPS', www)
    report = ttl.cleanup(dry_run=True)
    assert report['expired'] == ['dead']
    assert (groups / 'dead').exists()  # intet slettet
