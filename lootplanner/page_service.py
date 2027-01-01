"""Page-service: HTTP-laget over pages.py — /p/, /api/run, /api/stale, /api/lookup.

Kører på egen port (default 127.0.0.1:8769) og nås udefra via Caddy.
Adgangsregimet (Kims beslutning 1/1-2027): sider + stale + lookup er åbne
(GET), /api/run er POST og lægges bag Caddy basic auth — se deploy.md.

Kontrakter: token-spec §1–§3a — PageError-payloads sendes uændret med den
§3a-statuskode der matcher error-koden; succes-payloads kommer direkte fra
pages.run/preview/stale.
"""
from __future__ import annotations

import json
import logging
import os
import re
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from lootplanner.pages import (  # noqa: E402
    PageError,
    get_page,
    page_status,
    preview,
    run,
    stale,
)

HOST = os.environ.get("PAGE_SERVICE_HOST", "127.0.0.1")
PORT = int(os.environ.get("PAGE_SERVICE_PORT", "8769"))

LOGGER = logging.getLogger("lootplanner.page")

# §3a-kode → HTTP-status. Teksten i payload er frontendens; koden er vores.
ERROR_STATUS = {
    "character_not_found": 422,
    "unsupported_spec": 422,
    "level_below_cap": 422,
    "armory_unavailable": 502,
    "cooldown": 429,
    "daily_budget": 429,
    "invalid_input": 400,
}

_TOKEN_PATH = re.compile(r"/p/([A-Za-z0-9_-]{22})/?")
_TOKEN_STATUS_PATH = re.compile(r"/p/([A-Za-z0-9_-]{22})/status/?")
_MAX_BODY = 4 * 1024


class Handler(BaseHTTPRequestHandler):
    def _json(self, code: int, payload: dict[str, Any]) -> None:
        body = json.dumps(payload).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _page_error(self, exc: PageError) -> None:
        code = ERROR_STATUS.get(str(exc.payload.get("error")), 400)
        self._json(code, exc.payload)

    def _read_body(self) -> dict[str, Any]:
        try:
            length = int(self.headers.get("Content-Length") or 0)
            if length > _MAX_BODY:
                raise ValueError("body too large")
            return json.loads(self.rfile.read(length) or b"{}")
        except (ValueError, json.JSONDecodeError):
            return {}

    def do_GET(self):  # noqa: N802
        parsed = urlparse(self.path)
        path = parsed.path

        if path == "/api/lookup":
            name = (parse_qs(parsed.query).get("name") or [""])[0]
            try:
                self._json(200, preview(name))
            except PageError as exc:
                self._page_error(exc)
            return

        if path == "/api/stale":
            token = (parse_qs(parsed.query).get("token") or [""])[0]
            try:
                self._json(200, stale(token))
            except PageError as exc:
                self._page_error(exc)
            return

        status_match = _TOKEN_STATUS_PATH.fullmatch(path)
        if status_match:
            try:
                self._json(200, page_status(status_match.group(1)))
            except PageError as exc:
                self._page_error(exc)
            return

        token_match = _TOKEN_PATH.fullmatch(path)
        if token_match:
            entry = get_page(token_match.group(1))
            if entry is None:
                self._json(404, {
                    "error": "invalid_input",
                    "detail": "unknown page token",
                })
                return
            # Ny resultat-side: design leverer www/page.html — serves direkte
            # og henter selv data via /p/<token>/planner.json + /status.
            # Fallback til /g/-redirect hvis templaten endnu ikke findes
            # (interim, linket uændret).
            template = ROOT / "www" / "page.html"
            if template.exists():
                body = template.read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(body)
                return
            self.send_response(302)
            self.send_header("Location", f"/g/{entry['group_id']}/")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return

        # /p/<token>/planner.json: sidens egne data (samme fil som /g/-flowet,
        # men under token-URL'en så siden er selvbærende på sit eget link).
        planner_match = re.fullmatch(
            r"/p/([A-Za-z0-9_-]{22})/planner\.json", path)
        if planner_match:
            entry = get_page(planner_match.group(1))
            if entry is None:
                self._json(404, {
                    "error": "invalid_input",
                    "detail": "unknown page token",
                })
                return
            planner = ROOT / "www" / "g" / entry["group_id"] / "planner.json"
            try:
                body = planner.read_bytes()
            except OSError:
                self._json(404, {
                    "error": "invalid_input",
                    "detail": "no run published yet",
                })
                return
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)
            return

        self._json(404, {"error": "not found"})

    def do_POST(self):  # noqa: N802
        if urlparse(self.path).path == "/api/run":
            body = self._read_body()
            try:
                self._json(202, run(body.get("chars")))
            except PageError as exc:
                self._page_error(exc)
            return
        self._json(404, {"error": "not found"})

    def log_message(self, format: str, *args):  # noqa: A002,002  # quiet
        LOGGER.debug("%s " + format, self.client_address[0], *args)


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    own_worker = os.environ.get("PAGE_SERVICE_OWN_WORKER") == "1"
    if own_worker:
        # Staging-topologi: prod-resim-worker laeser KUN prod-koen; en
        # page-service-instans der koerer fra staging-worktreeet har egen
        # ko-fil og skal derfor selv forbraende den. Prod-instans satte
        # aldrig denne flag — prod-resim ejer worker + flock-diskursen.
        # absolut import: page_service koeres som script (ingen parent-pakke),
        # saa relative imports fejler — lootplanner-pakken ligger paa sys.path.
        from lootplanner.resim_service import queue_worker
        threading.Thread(target=queue_worker, daemon=True,
                         name="lootplanner-queue").start()
        LOGGER.info("own queue worker started")
    print(f"lootplanner page-service on http://{HOST}:{PORT} (use via Caddy)")
    ThreadingHTTPServer((HOST, PORT), Handler).serve_forever()


if __name__ == "__main__":
    main()
