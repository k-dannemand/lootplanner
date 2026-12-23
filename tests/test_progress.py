"""Unit tests for job progress reporting (no gamedata, no sims)."""
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from lootplanner.progress import JobProgress  # noqa: E402


def _running_state(path, started=None):
    started = started or datetime.now(timezone.utc).isoformat(timespec='seconds')
    path.write_text(json.dumps({
        'started_at': started, 'finished_at': None,
        'exit_code': None, 'trigger': 'manual',
    }))
    return started


def test_update_writes_progress_block_while_running(tmp_path):
    state_file = tmp_path / 'job_state.json'
    _running_state(state_file)
    progress = JobProgress(state_file)

    progress.update('preparing')

    state = json.loads(state_file.read_text())
    assert state['progress']['phase'] == 'preparing'
    assert state['started_at']  # lifecycle keys untouched
    assert state['finished_at'] is None


def test_update_is_silent_without_state_file(tmp_path):
    progress = JobProgress(tmp_path / 'missing.json')

    progress.update('preparing')  # must not raise or create the file

    assert not (tmp_path / 'missing.json').exists()


def test_update_ignores_finished_and_garbage_states(tmp_path):
    state_file = tmp_path / 'job_state.json'
    state_file.write_text(json.dumps({
        'started_at': '2026-12-23T21:00:00+00:00',
        'finished_at': '2026-12-23T21:03:00+00:00',
        'exit_code': 0, 'trigger': 'nightly',
    }))
    progress = JobProgress(state_file)
    progress.update('preparing')
    assert 'progress' not in json.loads(state_file.read_text())

    state_file.write_text('not json at all{')
    progress.update('simulating', sims_done=1, sims_total=4)
    assert 'not json at all{' in state_file.read_text()


def test_simulating_sets_sim_started_at_once_and_keeps_counters(tmp_path):
    state_file = tmp_path / 'job_state.json'
    _running_state(state_file)
    progress = JobProgress(state_file)

    progress.update('simulating', sims_done=0, sims_total=4)
    first = json.loads(state_file.read_text())['progress']
    assert first['sims_total'] == 4
    assert first['sim_started_at']

    progress.update('simulating', sims_done=2, sims_total=4)
    second = json.loads(state_file.read_text())['progress']
    assert second['sims_done'] == 2
    assert second['sim_started_at'] == first['sim_started_at']
    assert second['updated_at'] >= first['updated_at']


def test_unknown_phase_is_a_programmer_error(tmp_path):
    state_file = tmp_path / 'job_state.json'
    _running_state(state_file)
    progress = JobProgress(state_file)

    # Loud on purpose: phases are hardcoded literals in cli.py, a typo here
    # must fail tests, not silently produce a broken progress bar.
    with pytest.raises(ValueError):
        progress.update('bogus-phase')

    assert 'progress' not in json.loads(state_file.read_text())
