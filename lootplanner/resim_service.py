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
GROUP_WRAPPER = ROOT / 'scripts' / 'group_regen.sh'
GROUPS_DIR = ROOT / 'data' / 'groups'
GROUP_RUNS_LOG = ROOT / 'logs' / 'group_regen_daily.log'
TRIGGER_LOG = ROOT / 'logs' / 'resim-api.log'
HOST, PORT = '127.0.0.1', 8768
MIN_TRIGGER_INTERVAL = timedelta(minutes=30)
# Pug-grupper er on-demand compute: et dagsbudget holder en laeckende
# share-link (eller en ihardtig gruppe) fra at br(a)ende sims hele natten.
GROUP_DAILY_BUDGET = 20

LOGGER = logging.getLogger('lootplanner.resim')


def group_runs_today() -> int:
    """Antal gruppe-regens i dag (UTC) — dagsbudget-taeler."""
    today = datetime.now(timezone.utc).strftime('%Y-%m-%d')
    if not GROUP_RUNS_LOG.exists():
        return 0
    return sum(1 for line in GROUP_RUNS_LOG.read_text().splitlines()
               if line.startswith(today))


def group_state(group_id: str) -> dict[str, Any] | None:
    path = GROUPS_DIR / group_id / 'job_state.json'
    try:
        return json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None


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
        path = self.path.split('?')[0]
        if path == '/api/status':
            state = read_state()
            self._json(200, {
                'running': is_running(state),
                'progress': describe_progress(state, datetime.now(timezone.utc)),
                'state': state,
            })
            return
        # Offentlig gruppe-status: puggerne poller denne mens deres
        # gruppe genereres (ingen auth — read-only, ingen compute).
        # Samme lifecycle-semantik som main: started_at uden finished_at.
        parts = path.split('/')
        if len(parts) == 5 and parts[1] == 'api' and parts[2] == 'group' \
                and parts[4] == 'status':
            gid = parts[3]
            state = group_state(gid)
            if state is None:
                self._json(404, {'error': 'unknown group'})
                return
            finished = bool(state.get('finished_at')) or \
                state.get('status') in ('done', 'failed')
            running = bool(state.get('started_at')) and not finished
            self._json(200, {
                'running': running,
                'failed': state.get('status') == 'failed',
                'progress': describe_progress(state, datetime.now(timezone.utc)) or {
                    'phase': state.get('status', 'unknown')},
                'state': state,
            })
            return
        # Offentligt navne-opslag: preview FOER en karakter foejes til en
        # gruppe (read-only armory-kald — ingen compute, ingen tilstand).
        if path == '/api/lookup':
            from urllib.parse import parse_qs, urlparse
            name = (parse_qs(urlparse(self.path).query).get('name') or [''])[0]
            try:
                import sys
                if str(ROOT) not in sys.path:
                    sys.path.insert(0, str(ROOT))
                from lootplanner.groups import preview_character, GroupError
                self._json(200, preview_character(name))
            except GroupError as exc:
                self._json(422, {'error': str(exc)})
            except Exception:  # noqa: BLE001
                LOGGER.exception('lookup failed')
                self._json(502, {'error': 'armory lookup failed'})
            return
        self._json(404, {'error': 'not found'})

    def do_POST(self):  # noqa: N802
        path = self.path.split('?')[0]
        if path == '/api/group/create':
            try:
                length = int(self.headers.get('Content-Length') or 0)
                body = json.loads(self.rfile.read(length) or b'{}')
                chars = body.get('chars') or []
                if not isinstance(chars, list) or not all(isinstance(c, str) for c in chars):
                    raise ValueError('chars must be a list of names')
            except ValueError as exc:
                self._json(400, {'error': f'bad request: {exc}'})
                return
            if group_runs_today() >= GROUP_DAILY_BUDGET:
                self._json(429, {'error': 'daily group-regen budget reached — try again tomorrow'})
                return
            try:
                import sys
                if str(ROOT) not in sys.path:
                    sys.path.insert(0, str(ROOT))
                from lootplanner.groups import create_group, GroupError
                meta = create_group(chars)
            except GroupError as exc:
                self._json(422, {'error': str(exc)})
                return
            except Exception as exc:  # noqa: BLE001 — API-grænseflade
                LOGGER.exception('group create failed')
                self._json(502, {'error': f'armory lookup failed: {exc}'})
                return
            # Initial job-state SKRIVES SYNKRON foer wrapperen spawnes: den
            # foerste poll maa se running=true (ellers tror panelet 'færdig').
            (GROUPS_DIR / meta['id'] / 'job_state.json').write_text(json.dumps({
                'status': 'starting',
                'started_at': datetime.now(timezone.utc).isoformat(timespec='seconds'),
            }), encoding='utf-8')
            subprocess.Popen(
                ['bash', str(GROUP_WRAPPER), meta['id']],
                cwd=str(ROOT), stdout=open(TRIGGER_LOG, 'ab'),
                stderr=subprocess.STDOUT, start_new_session=True)
            LOGGER.info('group regen triggered: %s (%s)', meta['id'], meta['chars'])
            self._json(202, meta)
            return
        if path == '/api/resim':
            try:
                length = int(self.headers.get('Content-Length') or 0)
                body = json.loads(self.rfile.read(length) or b'{}')
            except ValueError:
                body = {}
            group_id = (body or {}).get('group')
            if group_id:
                # Gruppe-genkoersel: egen wrapper + budget, IKKE main-raten.
                if not isinstance(group_id, str) or not group_id.isalnum():
                    self._json(400, {'error': 'invalid group id'})
                    return
                if not (GROUPS_DIR / group_id / 'meta.json').exists():
                    self._json(404, {'error': 'unknown group'})
                    return
                if group_runs_today() >= GROUP_DAILY_BUDGET:
                    self._json(429, {'error': 'daily group-regen budget reached — try again tomorrow'})
                    return
                state = group_state(group_id) or {}
                if state.get('status') in ('starting', 'simulating'):
                    self._json(409, {'error': 'group regen already in progress'})
                    return
                subprocess.Popen(
                    ['bash', str(GROUP_WRAPPER), group_id],
                    cwd=str(ROOT), stdout=open(TRIGGER_LOG, 'ab'),
                    stderr=subprocess.STDOUT, start_new_session=True)
                self._json(202, {'accepted': True, 'group': group_id})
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
            return
        self._json(404, {'error': 'not found'})

    def log_message(self, format: str, *args):  # noqa: A002,002  # quiet access log
        LOGGER.debug('%s ' + format, self.client_address[0], *args)


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    print(f'lootplanner resim API on http://{HOST}:{PORT} (use via Caddy)')
    ThreadingHTTPServer((HOST, PORT), Handler).serve_forever()


if __name__ == '__main__':
    main()
