"""Job progress reporting into the shared job_state.json.

The wrapper (scripts/resim_run.sh) owns the run lifecycle keys
(started_at/finished_at/exit_code/trigger). While a run is in flight the
job itself may add a nested ``progress`` block so /api/status (and the web
UI's progress bar) can show phase and sim counts.

Rules that keep this safe:
- The wrapper writes the state file only BEFORE the job starts and AFTER
  it exits, so during a run the job is the sole writer — no locking needed.
- Progress is only written when the state file exists AND marks a run as
  in flight (started_at set, finished_at null). A manual
  ``python3 lootplanner_job.py`` run without the wrapper therefore never
  invents a run or disturbs the resim rate limiter.
- Any failure is swallowed: progress reporting must never break a job.
"""
from __future__ import annotations

from datetime import datetime, timezone
import json
import logging
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_STATE_FILE = ROOT / 'logs' / 'job_state.json'

PHASES = ('preparing', 'simulating', 'publishing')

LOGGER = logging.getLogger('lootplanner.progress')


class JobProgress:
    """Read-modify-write progress updates on the shared job state file."""

    def __init__(self, state_file: str | Path = DEFAULT_STATE_FILE):
        self.state_file = Path(state_file)

    def update(self, phase: str, sims_done: int | None = None,
               sims_total: int | None = None) -> None:
        """Record the current phase (and sim counters) if a run is in flight."""
        if phase not in PHASES:
            raise ValueError(f'unknown phase {phase!r}')
        try:
            self._write(phase, sims_done, sims_total)
        except Exception as error:  # never let reporting break the job
            LOGGER.debug('progress update failed: %s', error)

    def _write(self, phase: str, sims_done: int | None,
               sims_total: int | None) -> None:
        try:
            state = json.loads(self.state_file.read_text())
        except (OSError, ValueError):
            return  # no state file yet, or unreadable: not our run
        if not state.get('started_at') or state.get('finished_at'):
            return  # no run in flight (or a finished one): leave it alone
        progress = state.get('progress') or {}
        progress['phase'] = phase
        if sims_done is not None:
            progress['sims_done'] = int(sims_done)
        if sims_total is not None:
            progress['sims_total'] = int(sims_total)
        if phase == 'simulating' and not progress.get('sim_started_at'):
            # First simulating report == the sim loop is starting; this
            # timestamp anchors the average-seconds-per-sim ETA estimate.
            progress['sim_started_at'] = datetime.now(
                timezone.utc).isoformat(timespec='seconds')
        progress['updated_at'] = datetime.now(
            timezone.utc).isoformat(timespec='seconds')
        state['progress'] = progress
        self.state_file.write_text(json.dumps(state))
