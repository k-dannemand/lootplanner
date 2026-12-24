"""Unit tests for the resim API queue + progress logic (no network, no subprocess).

Contract (kd 24/12-26): køen erstatter 30-min cooldownen —
- dedupe: samme job-identitet (main / group:<id>) kan kun ligge i koen
  een gang (pending eller current)
- position + ETA: current fra live-progress ellers snit af historikken
"""
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import lootplanner.resim_service as rs  # noqa: E402
from lootplanner.resim_service import (  # noqa: E402
    DEFAULT_DURATION_S, describe_progress, enqueue_job, is_running,
)


def _state(started, finished=None, exit_code=None):
    return {'started_at': started, 'finished_at': finished,
            'exit_code': exit_code, 'trigger': 'manual'}


NOW = datetime(2026, 12, 24, 18, 0, 0, tzinfo=timezone.utc)


@pytest.fixture
def queue_file(tmp_path, monkeypatch):
    path = tmp_path / 'queue.json'
    monkeypatch.setattr(rs, 'QUEUE_FILE', path)
    yield path


def test_is_running_variants():
    assert is_running(_state((NOW - timedelta(minutes=1)).isoformat(), None))
    assert not is_running(_state((NOW - timedelta(minutes=1)).isoformat(),
                                 NOW.isoformat(), 0))
    assert not is_running({})


def test_enqueue_and_dedupe_same_identity(queue_file):
    job, reason = enqueue_job('main', now=NOW)
    assert job is not None and reason == ''
    # Dobbeltklik: samme job afvises
    job2, reason2 = enqueue_job('main', now=NOW + timedelta(seconds=1))
    assert job2 is None
    assert 'already' in reason2


def test_dedupe_separate_identities(queue_file):
    enqueue_job('main', now=NOW)
    enqueue_job('group', 'abc123', now=NOW)
    # Forskellige grupper = forskellige job
    job, _ = enqueue_job('group', 'def456', now=NOW)
    assert job is not None
    # ... men samme gruppe igen = dedupe
    job2, reason2 = enqueue_job('group', 'abc123', now=NOW)
    assert job2 is None and 'already' in reason2


def test_dedupe_against_current(queue_file):
    rs.save_queue({'pending': [], 'current': {'id': 'x', 'kind': 'group',
                                              'group': 'abc123'}})
    job, reason = enqueue_job('group', 'abc123', now=NOW)
    assert job is None and 'running' in reason


def test_position_counts_current_first(queue_file):
    rs.save_queue({'pending': [
        {'id': 'a', 'kind': 'group', 'group': 'g1'},
        {'id': 'b', 'kind': 'main'},
    ], 'current': {'id': 'c', 'kind': 'group', 'group': 'g0'}, 'history': []})
    assert rs.queue_position('group', 'g0') == 0
    assert rs.queue_position('group', 'g1') == 1
    assert rs.queue_position('main') == 2
    assert rs.queue_position('group', 'zzz') == -1


def test_eta_uses_history_average(queue_file):
    rs.save_queue({'pending': [], 'history': [
        {'kind': 'group', 'duration_s': 100},
        {'kind': 'group', 'duration_s': 300},
    ]})
    assert rs.average_duration('group') == 200
    # Ingen historik for main → default-gaet
    assert rs.average_duration('main') == DEFAULT_DURATION_S['main']


def test_queue_summary_eta_chain(queue_file):
    rs.save_queue({'pending': [
        {'id': 'a', 'kind': 'group', 'group': 'g1'},
    ], 'history': [{'kind': 'group', 'duration_s': 300}]})
    summary = rs.queue_summary(now=NOW)
    # Ingen current: foerste job starter nu, slut efter snittet
    assert summary['pending'][0]['est_start_seconds'] == 0
    assert summary['pending'][0]['est_finish_seconds'] == 300
    assert summary['current'] is None


def _running_with_progress(progress):
    return {'started_at': (NOW - timedelta(minutes=20)).isoformat(),
            'finished_at': None, 'exit_code': None, 'trigger': 'manual',
            'progress': progress}


def test_describe_progress_none_when_not_running_or_unreported():
    assert describe_progress({}, NOW) is None
    assert describe_progress(_state((NOW - timedelta(minutes=1)).isoformat(),
                                    NOW.isoformat(), 0), NOW) is None
    assert describe_progress(_running_with_progress({}), NOW) is None


def test_describe_progress_preparing_has_no_eta():
    got = describe_progress(_running_with_progress({'phase': 'preparing'}), NOW)
    assert got == {'phase': 'preparing', 'sims_done': 0, 'sims_total': None,
                   'eta_seconds': None}


def test_describe_progress_eta_is_elapsed_average_times_remaining():
    sim_started = NOW - timedelta(minutes=10)
    state = _running_with_progress({
        'phase': 'simulating', 'sims_done': 2, 'sims_total': 6,
        'sim_started_at': sim_started.isoformat(),
    })
    got = describe_progress(state, NOW)
    # 600 s / 2 sims = 300 s per sim × 4 remaining = 1200 s
    assert got['eta_seconds'] == pytest.approx(1200.0)
    assert got['sims_done'] == 2
    assert got['sims_total'] == 6


def test_describe_progress_eta_zero_when_queue_drained():
    state = _running_with_progress({
        'phase': 'simulating', 'sims_done': 6, 'sims_total': 6,
        'sim_started_at': (NOW - timedelta(minutes=30)).isoformat(),
    })
    assert describe_progress(state, NOW)['eta_seconds'] == 0.0


def test_describe_progress_fully_cached_run_has_zero_total():
    state = _running_with_progress({
        'phase': 'simulating', 'sims_done': 0, 'sims_total': 0,
    })
    got = describe_progress(state, NOW)
    assert got['sims_total'] == 0
    assert got['eta_seconds'] == 0.0


def test_describe_progress_eta_none_without_sim_start_timestamp():
    state = _running_with_progress({
        'phase': 'simulating', 'sims_done': 3, 'sims_total': 9,
    })
    assert describe_progress(state, NOW)['eta_seconds'] is None
    state['progress']['sim_started_at'] = 'not-a-date'
    assert describe_progress(state, NOW)['eta_seconds'] is None
