"""Unit tests for the resim API decision logic (no network, no subprocess)."""
from datetime import datetime, timedelta, timezone

from lootplanner.resim_service import is_running, should_accept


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
