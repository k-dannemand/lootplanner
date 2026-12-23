"""Tiny localhost-only HTTP service: manual resim trigger + job status.

Bound to 127.0.0.1:8768 and only reachable through Caddy's basic auth.
POST /api/resim runs exactly one fixed command (the nightly job) via the
flock-guarded wrapper — no parameters, no arbitrary execution. A shared
state file (written by the wrapper, also used by the nightly cron) makes
GET /api/status show runs from both manual and nightly triggers.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import logging
import subprocess
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
STATE_FILE = ROOT / 'logs' / 'job_state.json'
WRAPPER = ROOT / 'scripts' / 'resim_run.sh'
TRIGGER_LOG = ROOT / 'logs' / 'resim-api.log'
HOST, PORT = '127.0.0.1', 8768
MIN_TRIGGER_INTERVAL = timedelta(minutes=30)

LOGGER = logging.getLogger('lootplanner.resim')


def read_state() -> dict[str, Any]:
    try:
        return json.loads(STATE_FILE.read_text())
    except (OSError, ValueError):
        return {}


def is_running(state: dict[str, Any]) -> bool:
    return bool(state.get('started_at')) and not state.get('finished_at')


def describe_progress(state: dict[str, Any],
                      now: datetime) -> dict[str, Any] | None:
    """Progress summary for the UI: phase, counters and an ETA estimate.

    The ETA is a simple average: seconds elapsed since the sim loop started
    divided by sims done, extrapolated over the remaining sims. Returns None
    when no run is in flight or the job has not reported progress yet.
    """
    if not is_running(state):
        return None
    progress = state.get('progress') or {}
    if not progress.get('phase'):
        return None
    sims_done = int(progress.get('sims_done') or 0)
    sims_total = progress.get('sims_total')
    sims_total = int(sims_total) if sims_total is not None else None
    eta_seconds: float | None = None
    if progress.get('phase') == 'simulating' and sims_total is not None:
        remaining = sims_total - sims_done
        if remaining <= 0:
            eta_seconds = 0.0
        elif sims_done > 0:
            try:
                started = datetime.fromisoformat(progress['sim_started_at'])
            except (KeyError, TypeError, ValueError):
                started = None
            if started is not None:
                elapsed = max((now - started).total_seconds(), 0.0)
                eta_seconds = elapsed / sims_done * remaining
    return {
        'phase': progress.get('phase'),
        'sims_done': sims_done,
        'sims_total': sims_total,
        'eta_seconds': eta_seconds,
    }



def should_accept(state: dict[str, Any], now: datetime) -> tuple[bool, str]:
    """Pure decision: may we start a manual run right now?"""
    if is_running(state):
        return False, 'a run is already in progress'
    started = state.get('started_at')
    if started:
        try:
            last = datetime.fromisoformat(started)
        except ValueError:
            return True, ''
        if now - last < MIN_TRIGGER_INTERVAL:
            wait_min = int((MIN_TRIGGER_INTERVAL - (now - last)).total_seconds() // 60)
            return False, f'rate limit: last run started less than 30 minutes ago (wait ~{wait_min} min)'
    return True, ''


def trigger(who: str = 'manual') -> None:
    TRIGGER_LOG.parent.mkdir(parents=True, exist_ok=True)
    with open(TRIGGER_LOG, 'ab') as log:
        subprocess.Popen(
            ['bash', str(WRAPPER), who],
            cwd=str(ROOT), stdout=log, stderr=log,
            start_new_session=True)


class Handler(BaseHTTPRequestHandler):
    def _json(self, code: int, payload: dict[str, Any]) -> None:
        body = json.dumps(payload).encode()
        self.send_response(code)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):  # noqa: N802
        if self.path.split('?')[0] != '/api/status':
            self._json(404, {'error': 'not found'})
            return
        state = read_state()
        self._json(200, {
            'running': is_running(state),
            'progress': describe_progress(state, datetime.now(timezone.utc)),
            'state': state,
        })

    def do_POST(self):  # noqa: N802
        if self.path.split('?')[0] != '/api/resim':
            self._json(404, {'error': 'not found'})
            return
        now = datetime.now(timezone.utc)
        ok, reason = should_accept(read_state(), now)
        if not ok:
            code = 409 if 'in progress' in reason else 429
            self._json(code, {'error': reason})
            return
        trigger('manual')
        LOGGER.info('manual resim triggered from %s', self.client_address[0])
        self._json(202, {'accepted': True})

    def log_message(self, format: str, *args):  # noqa: A002,002  # quiet access log
        LOGGER.debug('%s ' + format, self.client_address[0], *args)


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    print(f'lootplanner resim API on http://{HOST}:{PORT} (use via Caddy)')
    ThreadingHTTPServer((HOST, PORT), Handler).serve_forever()


if __name__ == '__main__':
    main()
