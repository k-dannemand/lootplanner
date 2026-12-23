"""Unit tests for the resim API decision logic (no network, no subprocess)."""
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from lootplanner.resim_service import describe_progress, is_running, should_accept  # noqa: E402


def _state(started, finished=None, exit_code=None):
    return {'started_at': started, 'finished_at': finished,
            'exit_code': exit_code, 'trigger': 'manual'}


NOW = datetime(2026, 12, 23, 17, 0, 0, tzinfo=timezone.utc)


def test_accepts_when_no_state():
    ok, _ = should_accept({}, NOW)
    assert ok


def test_rejects_when_running():
    state = _state((NOW - timedelta(minutes=2)).isoformat(), None)
    ok, reason = should_accept(state, NOW)
    assert not ok
    assert 'in progress' in reason


def test_rejects_within_rate_limit():
    state = _state((NOW - timedelta(minutes=10)).isoformat(),
                   (NOW - timedelta(minutes=5)).isoformat(), 0)
    ok, reason = should_accept(state, NOW)
    assert not ok
    assert 'rate limit' in reason


def test_accepts_after_rate_limit():
    state = _state((NOW - timedelta(minutes=31)).isoformat(),
                   (NOW - timedelta(minutes=30)).isoformat(), 0)
    ok, _ = should_accept(state, NOW)
    assert ok


def test_accepts_when_start_time_is_garbage():
    ok, _ = should_accept(_state('not-a-date', 'not-a-date', 0), NOW)
    assert ok


def test_is_running_variants():
    assert is_running(_state((NOW - timedelta(minutes=1)).isoformat(), None))
    assert not is_running(_state((NOW - timedelta(minutes=1)).isoformat(),
                                 NOW.isoformat(), 0))
    assert not is_running({})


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
