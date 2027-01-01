"""Tiny localhost-only HTTP service: manual resim trigger + job status.

Bound to 127.0.0.1:8768 and only reachable through Caddy's basic auth.
POST /api/resim runs exactly one fixed command (the nightly job) via the
flock-guarded wrapper — no parameters, no arbitrary execution. A shared
state file (written by the wrapper, also used by the nightly cron) makes
GET /api/status show runs from both manual and nightly triggers.
"""
from __future__ import annotations

import contextlib
import fcntl
import json
import logging
import subprocess
import threading
import time
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
STATE_FILE = ROOT / 'logs' / 'job_state.json'
WRAPPER = ROOT / 'scripts' / 'resim_run.sh'
GROUP_WRAPPER = ROOT / 'scripts' / 'group_regen.sh'
GROUPS_DIR = ROOT / 'data' / 'groups'
GROUP_RUNS_LOG = ROOT / 'logs' / 'group_regen_daily.log'
TRIGGER_LOG = ROOT / 'logs' / 'resim-api.log'
QUEUE_FILE = ROOT / 'data' / 'queue.json'
HOST, PORT = '127.0.0.1', 8768
# Pug-grupper er on-demand compute: et dagsbudget holder en laeckende
# share-link (eller en ihardtig gruppe) fra at br(a)ende sims hele natten.
GROUP_DAILY_BUDGET = 20
# Koe-foerste gaet paa jobvarighed (sekunder) foer historik findes.
DEFAULT_DURATION_S = {'main': 600, 'group': 900}
HISTORY_LEN = 10
# Wrapper-flock optaget (nightly/deploy koerer): job'et gaar tilbage i koen
# og proeves igen. Retry for evigt men med stigende pause.
FLOCK_RETRY_SLEEP_S = 60
# Tom-koen-pause: workeren skal samle nye job hurtigt (ikke flock-retry-takten).
IDLE_SLEEP_S = 5

LOGGER = logging.getLogger('lootplanner.resim')


# ---------------------------------------------------------------------------
# Job queue (24/12, kds design): koen erstatter 30-min cooldownen — dedupe
# pr. job-identitet (main = een, gruppe = een pr. gruppe-id), eet job ad
# gangen, synlig position + ETA. Nightly/deploy koerer fortsat DIREKTE via
# wrapper-flocken; ko-workerens flock-99-retry handterer samspillet.
# ---------------------------------------------------------------------------
def load_queue() -> dict[str, Any]:
    try:
        return json.loads(QUEUE_FILE.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {'pending': [], 'history': []}


def save_queue(queue: dict[str, Any]) -> None:
    QUEUE_FILE.parent.mkdir(parents=True, exist_ok=True)
    QUEUE_FILE.write_text(json.dumps(queue, indent=2), encoding='utf-8')


@contextlib.contextmanager
def queue_lock():
    """Fillås omkring køens læs-og-skriv (page-service er skriver nr. 2).

    queue.json var enkelt-skriver (kun denne proces) indtil page-service
    kom til. Alle læs-modificér-skriv-cyklusser (enqueue, claim, reinsert,
    complete) skal holde denne lås, ellers kan en samtidig skriver tabe et job.
    """
    QUEUE_FILE.parent.mkdir(parents=True, exist_ok=True)
    lock_file = QUEUE_FILE.with_suffix('.lock')
    with open(lock_file, 'w') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(lock, fcntl.LOCK_UN)


def _job_key(kind: str, group: str | None) -> str:
    return 'main' if kind == 'main' else f'group:{group}'


def enqueue_job(kind: str, group: str | None = None,
                now: datetime | None = None) -> tuple[dict[str, Any] | None,
                                                       str]:
    """Tilfoej et job til koen; dedupe: samme identitet maa kun laegge i
    koen een gang (pending eller current). Returnerer (job, reason)."""
    now = now or datetime.now(timezone.utc)
    with queue_lock():
        queue = load_queue()
        key = _job_key(kind, group)
        if any(_job_key(j['kind'], j.get('group')) == key
               for j in queue.get('pending', [])):
            return None, 'this job is already in the queue'
        if queue.get('current') and \
                _job_key(queue['current']['kind'], queue['current'].get('group')) == key:
            return None, 'this job is already running'
        job = {
            'id': f'{key}-{now.strftime("%H%M%S")}-{len(queue["history"]) % 97}',
            'kind': kind, 'group': group,
            'enqueued_at': now.isoformat(timespec='seconds'),
        }
        queue.setdefault('pending', []).append(job)
        save_queue(queue)
    return job, ''


def queue_position(kind: str, group: str | None = None) -> int:
    """0-baseret position i koen for en identitet (inkl. current)."""
    queue = load_queue()
    key = _job_key(kind, group)
    if queue.get('current') and \
            _job_key(queue['current']['kind'], queue['current'].get('group')) == key:
        return 0
    for index, job in enumerate(queue.get('pending', [])):
        if _job_key(job['kind'], job.get('group')) == key:
            return index + 1
    return -1


def average_duration(kind: str) -> float:
    queue = load_queue()
    durations = [j['duration_s'] for j in queue.get('history', [])
                 if j.get('kind') == kind and j.get('duration_s')]
    if not durations:
        return float(DEFAULT_DURATION_S.get(kind, 900))
    return sum(durations) / len(durations)


def queue_summary(now: datetime | None = None) -> dict[str, Any]:
    """/api/queue payload: koen + ETA pr. job (start + slut).

    Koerende jobs ETA kommer fra dets live-progress (describe_progress),
    ellers gennemsnittet af tidligere koersler af samme slags.
    """
    now = now or datetime.now(timezone.utc)
    queue = load_queue()
    current = queue.get('current')
    current_payload = None
    ahead_s = 0.0
    if current:
        state = read_state() if current['kind'] == 'main' \
            else (group_state(current['group']) or {})
        progress = describe_progress(state, now) or {}
        eta = progress.get('eta_seconds')
        current_eta = float(eta) if eta is not None \
            else average_duration(current['kind'])
        current_payload = {
            'kind': current['kind'], 'group': current.get('group'),
            'started_at': current.get('started_at'),
            'eta_seconds': round(current_eta),
        }
        ahead_s += max(0.0, current_eta)
    pending_payload = []
    for job in queue.get('pending', []):
        est_start = ahead_s
        est_finish = est_start + average_duration(job['kind'])
        pending_payload.append({
            'kind': job['kind'], 'group': job.get('group'),
            'position': len(pending_payload) + 1,
            'est_start_seconds': round(est_start),
            'est_finish_seconds': round(est_finish),
        })
        ahead_s = est_finish
    return {
        'current': current_payload,
        'pending': pending_payload,
        'averages': {k: round(v) for k, v in DEFAULT_DURATION_S.items()},
    }


def _run_wrapper(kind: str, group: str | None) -> int:
    if kind == 'group':
        proc = subprocess.run(
            ['bash', str(GROUP_WRAPPER), str(group)],
            cwd=str(ROOT), capture_output=True, text=True, timeout=7200)
    else:
        proc = subprocess.run(
            ['bash', str(WRAPPER), 'manual'],
            cwd=str(ROOT), capture_output=True, text=True, timeout=7200)
    return proc.returncode


def queue_worker() -> None:
    """Daemon: koer eet job ad gangen indtil koen er tom.

    Wrapperne bruger flock -n: optaget flock (nightly/deploy) giver exit 99
    og job'et gaar tilbage i koen til naeste retry-runde.
    """
    while True:
        try:
            with queue_lock():
                queue = load_queue()
                current = queue.get('current')
                job = None
                if current is None and queue.get('pending'):
                    job = queue['pending'].pop(0)
                    job['status'] = 'running'
                    job['started_at'] = datetime.now(
                        timezone.utc).isoformat(timespec='seconds')
                    queue['current'] = job
                    save_queue(queue)
                elif current is not None:
                    job = current
            if job is None:
                time.sleep(IDLE_SLEEP_S)
                continue

            started = datetime.now(timezone.utc)
            rc = _run_wrapper(job['kind'], job.get('group'))
            duration = (datetime.now(timezone.utc) - started).total_seconds()
            if rc == 99 and datetime.now(timezone.utc) - started < timedelta(seconds=30):
                # Flock var allerede optaget (nightly/deploy): tilbage i koen.
                with queue_lock():
                    queue = load_queue()
                    job_back = queue.pop('current', None)
                    if job_back is not None:
                        job_back.pop('status', None)
                        job_back.pop('started_at', None)
                        queue['pending'].insert(0, job_back)
                    save_queue(queue)
                time.sleep(FLOCK_RETRY_SLEEP_S)
                continue
            with queue_lock():
                queue = load_queue()
                if queue.get('current', {}).get('id') == job['id']:
                    queue['current'] = None
                    job['duration_s'] = round(duration)
                    job['status'] = 'done' if rc == 0 else 'failed'
                    job['exit_code'] = rc
                    job['finished_at'] = datetime.now(
                        timezone.utc).isoformat(timespec='seconds')
                    queue.setdefault('history', []).append(job)
                    queue['history'] = queue['history'][-HISTORY_LEN:]
                    save_queue(queue)
        except Exception:  # noqa: BLE001 — worker maa aldrig doe
            LOGGER.exception('queue worker error')
            time.sleep(FLOCK_RETRY_SLEEP_S)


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



def trigger(who: str = 'manual') -> None:
    """(Gammelt trigger — koen har overtaget: beholdt til referencer.)"""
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
            # Sim engine release-vagt: alert-filen skrives af nightly
            # (scripts/sim_engine_check.py) og videresoeger til UI'et her.
            sim_engine = None
            try:
                sim_engine = json.loads(
                    (ROOT / 'data' / 'sim_engine_alert.json').read_text(
                        encoding='utf-8'))
            except (OSError, ValueError):
                pass
            self._json(200, {
                'running': is_running(state),
                'progress': describe_progress(state, datetime.now(timezone.utc)),
                'state': state,
                'sim_engine_update': sim_engine,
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
        if path == '/api/queue':
            # Offentlig laesning af koen: UI viser position + ETA for ens job.
            self._json(200, queue_summary())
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
            # Initial job-state SKRIVES SYNKRON (status: queued) og FOERSTE
            # regen laegges i KOEN — ikke spawn direkte: koen giver dedupe,
            # position + ETA paa /g/-ventesiden.
            (GROUPS_DIR / meta['id'] / 'job_state.json').write_text(json.dumps({
                'status': 'queued',
                'started_at': datetime.now(timezone.utc).isoformat(timespec='seconds'),
            }), encoding='utf-8')
            enqueue_job('group', meta['id'])
            LOGGER.info('group regen queued: %s (%s)', meta['id'], meta['chars'])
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
                # Gruppe-genkoersel: gennem koen (dedupe pr. gruppe) + budget.
                if not isinstance(group_id, str) or not group_id.isalnum():
                    self._json(400, {'error': 'invalid group id'})
                    return
                if not (GROUPS_DIR / group_id / 'meta.json').exists():
                    self._json(404, {'error': 'unknown group'})
                    return
                if group_runs_today() >= GROUP_DAILY_BUDGET:
                    self._json(429, {'error': 'daily group-regen budget reached — try again tomorrow'})
                    return
                job, reason = enqueue_job('group', group_id)
                if job is None:
                    self._json(409, {'error': reason})
                    return
                LOGGER.info('group job queued: %s from %s', group_id,
                            self.client_address[0])
                position = max(queue_position('group', group_id), 1)
                summary = queue_summary()
                mine = next((j for j in summary['pending']
                             if j.get('group') == group_id), None)
                self._json(202, {
                    'accepted': True, 'queued': True, 'group': group_id,
                    'position': position,
                    'est_start_seconds': (mine or {}).get('est_start_seconds'),
                    'est_finish_seconds': (mine or {}).get('est_finish_seconds'),
                })
                return
            # Main-resim: gennem koen (dedupe: kun ét main-job ad gangen).
            job, reason = enqueue_job('main')
            if job is None:
                self._json(409, {'error': reason})
                return
            LOGGER.info('main job queued from %s', self.client_address[0])
            position = max(queue_position('main'), 1)
            summary = queue_summary()
            mine = next((j for j in summary['pending']
                         if j['kind'] == 'main'), None)
            self._json(202, {
                'accepted': True, 'queued': True,
                'position': position,
                'est_start_seconds': (mine or {}).get('est_start_seconds'),
                'est_finish_seconds': (mine or {}).get('est_finish_seconds'),
            })
            return
        self._json(404, {'error': 'not found'})

    def log_message(self, format: str, *args):  # noqa: A002,002  # quiet access log
        LOGGER.debug('%s ' + format, self.client_address[0], *args)


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    print(f'lootplanner resim API on http://{HOST}:{PORT} (use via Caddy)')
    worker = threading.Thread(target=queue_worker, daemon=True,
                               name='lootplanner-queue')
    worker.start()
    LOGGER.info('queue worker started')
    ThreadingHTTPServer((HOST, PORT), Handler).serve_forever()


if __name__ == '__main__':
    main()
