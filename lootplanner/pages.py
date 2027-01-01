"""Page-service-kernen: /p/<token>-registeret + run-kontrakten (token-spec v1, §1–§3a).

En *page* er en komposition (1–5 karakterer) med en deterministisk token.
Under motorhjelmen er en page en pug-gruppe: registeret mapper
token ↔ komposition ↔ gruppe-id, så hele den eksisterende compute-vej
(kø i resim_service, regen, publicering til www/g/<id>/) genbruges uændret.

Kontrakthierarki (jf. /root/designs/lootplanner-redesign/token-spec.md):
- §3a: alle afvisninger bærer maskinlæsbar `error`-kode + strukturerede
  felter; frontend switcher på koden, aldrig på teksten.
- §3: run-respons bærer {token, status, eta_seconds} — serverens sandhed.
- §1: samme komposition → samme token, altid (pagemap.derive_token).
"""
from __future__ import annotations

import contextlib
import fcntl
import json
import re
from datetime import datetime, time as dtime, timedelta, timezone
from pathlib import Path
from typing import Any

from .pagemap import canonical_composition, derive_token, validate_token_shape

ROOT = Path(__file__).resolve().parents[1]
PAGES_FILE = ROOT / "data" / "pages.json"
LEVEL_REQUIRED = 60  # Forever level-cap — ét sted (§3a level_below_cap)
COOLDOWN_S = 60     # spec §3 — justeres efter målt sim-tid


class PageError(Exception):
    """Afvisning med færdig §3a-payload i ``payload`` (HTTP-laget sender den direkte)."""

    def __init__(self, payload: dict[str, Any]):
        super().__init__(str(payload.get("error", "page_error")))
        self.payload = payload


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _load_pages() -> dict[str, Any]:
    try:
        data = json.loads(PAGES_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    if not isinstance(data, dict):
        data = {}
    data.setdefault("pages", {})
    return data


@contextlib.contextmanager
def _pages_lock():
    PAGES_FILE.parent.mkdir(parents=True, exist_ok=True)
    lock_path = PAGES_FILE.with_suffix(".lock")
    with open(lock_path, "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(lock, fcntl.LOCK_UN)


def _supported_specs() -> list[str]:
    """§3a `supported`-feltet: LIVE fra motorens SUPPORTED_SPECS — ét sted."""
    from .groups import SUPPORTED_SPECS
    return [f"{v['spec']} {k.title()}" for k, v in sorted(SUPPORTED_SPECS.items())]


def preview(name: str) -> dict[str, Any]:
    """Lookup-payload (§3a): found-kortets data + runnable/reason-gate.

    Gates allerede HER, så launcheren kan tegne blok-kortet før Run sim
    investeres (Kims beslutning: below-cap spærres høfligt, ikke hårdt).
    """
    from .groups import GroupError, preview_character

    try:
        data = preview_character(name)
    except GroupError as exc:
        payload: dict[str, Any] = {"error": exc.code, "character": name}
        if exc.code == "unsupported_spec":
            payload["supported"] = _supported_specs()
        raise PageError(payload) from exc

    payload = dict(data)
    payload["runnable"] = bool(data.get("supported"))
    payload["reason"] = ""
    if not data.get("supported"):
        payload["runnable"] = False
        payload["reason"] = "unsupported_spec"
        payload["supported"] = _supported_specs()
    elif int(data.get("level") or 0) < LEVEL_REQUIRED:
        payload["runnable"] = False
        payload["reason"] = "level_below_cap"
        payload["level_required"] = LEVEL_REQUIRED
    return payload


def get_page(token: str) -> dict[str, Any] | None:
    """Registry-opslag: token → page-entry (composition, group_id, last_run_at)."""
    if not validate_token_shape(token):
        return None
    return _load_pages()["pages"].get(token)


def _next_budget_opens_at(now: datetime) -> str:
    """Dagsbudgettet åbner ved næste UTC-midnat (§3a opens_at)."""
    tomorrow = (now + timedelta(days=1)).date()
    return datetime.combine(tomorrow, dtime.min, tzinfo=timezone.utc).isoformat()


def run(names: list[str], now: datetime | None = None) -> dict[str, Any]:
    """POST /api/run-kernen: komposition → token → find-eller-opret → enqueue.

    Returnerer §3-status-payload ({token, status, ...}) eller rejser
    PageError med færdig §3a-payload. Idempotent: samme komposition giver
    altid samme token og samme gruppe — re-run opdaterer in place.
    """
    from .groups import MAX_GROUP, GroupError, create_group, resolve_character
    from . import resim_service

    now = now or _now()

    if not isinstance(names, list) or not names \
            or not all(isinstance(n, str) and n.strip() for n in names):
        raise PageError({"error": "invalid_input",
                         "detail": "chars must be a non-empty list of names"})
    if len(names) > MAX_GROUP:
        raise PageError({"error": "invalid_input",
                         "detail": f"a plan can have at most {MAX_GROUP} characters"})

    # Gates FØR compute: preview pr. karakter (level + spec) — 2e/2c-kortene
    # tegner fra samme payload, og /api/run afviser med samme koder.
    resolved: list[dict[str, Any]] = []
    for name in names:
        payload = preview(name)  # rejser PageError ved opslagsfejl
        if not payload.get("runnable"):
            error = {
                "error": payload.get("reason", "invalid_input"),
                "character": payload.get("name", name),
            }
            if error["error"] == "level_below_cap":
                error["level"] = payload.get("level")
                error["level_required"] = payload.get("level_required")
            elif error["error"] == "unsupported_spec":
                error["class"] = payload.get("class")
                error["spec"] = payload.get("spec")
                error["supported"] = payload.get("supported")
            raise PageError(error)
        try:
            resolved.append(resolve_character(name))
        except GroupError as exc:
            raise PageError({"error": exc.code, "character": name}) from exc

    slugs = [entry["slug"] for entry in resolved]
    composition = canonical_composition(slugs)
    token = derive_token(slugs)

    # Dagsbudget (§3a daily_budget): page-kørsler ER gruppe-regens under
    # motorhjelmen og tæller på det samme budget som pug-grupperne.
    if resim_service.group_runs_today() >= resim_service.GROUP_DAILY_BUDGET:
        raise PageError({"error": "daily_budget",
                         "opens_at": _next_budget_opens_at(now)})

    with _pages_lock():
        pages = _load_pages()
        entry = pages["pages"].get(token)

        if entry is not None:
            last_run = datetime.fromisoformat(entry["last_run_at"]) \
                if entry.get("last_run_at") else None
            if last_run is not None:
                remaining = COOLDOWN_S - (now - last_run).total_seconds()
                if remaining > 0:
                    raise PageError({"error": "cooldown",
                                     "retry_seconds": round(remaining)})
            group_id = entry["group_id"]
        else:
            try:
                meta = create_group(names)
            except GroupError as exc:
                raise PageError({"error": exc.code,
                                 "detail": str(exc)}) from exc
            group_id = meta["id"]
            pages["pages"][token] = {
                "composition": slugs,
                "names": [entry["name"] for entry in resolved],
                "group_id": group_id,
                "created_at": now.isoformat(timespec="seconds"),
                "last_run_at": None,
            }

        # Enqueue gennem prod-køen (flock-wrapper gør resten): dedupe pr.
        # gruppe-id, position + ETA fra køens egen bogholderi.
        job, reason = resim_service.enqueue_job("group", group_id)
        entry = pages["pages"][token]
        entry["last_run_at"] = now.isoformat(timespec="seconds")
        pages["pages"][token] = entry
        PAGES_FILE.write_text(json.dumps(pages, indent=2), encoding="utf-8")

    status = "queued"
    raw_position = resim_service.queue_position("group", group_id)
    position = max(raw_position, 1)
    summary = resim_service.queue_summary()
    mine = next(
        (j for j in summary.get("pending", [])
         if j.get("group") == group_id), None)
    if job is None:
        # Allerede i køen eller kørende: saml sandhed fra køen (idempotent).
        status = "running" if raw_position == 0 else "queued"
    eta = None
    if mine is not None:
        eta = mine.get("est_finish_seconds")
    elif summary.get("current") and summary["current"].get("group") == group_id:
        status = "running"
        eta = summary["current"].get("eta_seconds")

    return {
        "token": token,
        "status": status,
        "group_id": group_id,
        "position": position,
        "eta_seconds": eta,
    }


# ---------------------------------------------------------------------------
# Stale-check (spec §3): frisk armory vs sidste publicerede kørsel.
# ---------------------------------------------------------------------------

# Publicerede 'equipped'-nøgler inkluderer alias-grupper ('shield',
# 'one-hand', ...) — stale-sammenligningen bruger kun armory-basisgrupperne.
_BASE_SLOT_GROUPS = {
    "head", "neck", "shoulders", "back", "chest", "wrists", "hands",
    "waist", "legs", "feet", "finger", "trinket", "main hand",
    "off hand", "ranged",
}


def _slot_group(armory_slot: str) -> str:
    """'Finger 1' → 'finger' — samme primærgruppering som publish._equipped."""
    return re.sub(r"\s*\d+$", "", armory_slot.strip().lower())


def _equipped_ids(equipment: list[dict[str, Any]]) -> dict[str, list[int]]:
    out: dict[str, list[int]] = {}
    for entry in equipment or []:
        slot = _slot_group(str(entry.get("slot", "")))
        base_id = (entry.get("item") or {}).get("baseItemId")
        if not slot or not base_id or slot not in _BASE_SLOT_GROUPS:
            continue
        out.setdefault(slot, []).append(int(base_id))
    return {k: sorted(v) for k, v in out.items()}


def stale(token: str) -> dict[str, Any]:
    """GET /api/stale-kernen: 'er der nyt loot siden sidste kørsel?'

    Sammenligner frisk armory-udstyr (slot → item-id) med sidste publicerede
    planner.json pr. karakter. Ærlig ved armory-nedtid: `stale: null` +
    `armory_unavailable`, aldrig et falskt 'stale: true'.
    """
    from .armory import fetch_character

    entry = get_page(token)
    if entry is None:
        raise PageError({"error": "invalid_input", "detail": "unknown page token"})

    planner_path = ROOT / "www" / "g" / entry["group_id"] / "planner.json"
    try:
        planner = json.loads(planner_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"stale": False, "detail": "no run published yet"}

    published = {c.get("slug"): c for c in planner.get("characters", [])}
    changed: list[str] = []
    per_character: dict[str, list[str]] = {}
    for slug in entry["composition"]:
        region, _, char_slug = slug.partition("/")
        try:
            data = fetch_character(region, char_slug)
        except (OSError, ValueError):
            return {"stale": None, "detail": "armory_unavailable", "changed": []}
        char = published.get(slug)
        if char is None:
            continue
        pub_ids = {
            slot: sorted(int(i["id"]) for i in items)
            for slot, items in (char.get("equipped") or {}).items()
            if slot in _BASE_SLOT_GROUPS
        }
        fresh = _equipped_ids(data.get("equipment") or [])
        slots = sorted(
            {s for s in set(pub_ids) | set(fresh)
             if pub_ids.get(s) != fresh.get(s)})
        if slots:
            name = char.get("name", slug)
            per_character[name] = slots
            changed.extend(f"{name}:{s}" for s in slots)
    return {
        "stale": bool(changed),
        "changed": changed,
        "characters": per_character,
        "last_run": planner.get("generated"),
    }


def page_status(token: str) -> dict[str, Any]:
    """GET /p/<token>/status-kernen (spec §3): køens sandhed for knappen.

    Fire tilstande, som design tegner dem: queued (mørk, "Queued · #N (≈ X min)"),
    running (aktivitets-prik), done/failed (tilbage til cream). Alt fra
    resim-køens egen bogholderi — intet tal findes herude.
    """
    from . import resim_service

    entry = get_page(token)
    if entry is None:
        raise PageError({"error": "invalid_input", "detail": "unknown page token"})
    group_id = entry["group_id"]

    raw_position = resim_service.queue_position("group", group_id)
    summary = resim_service.queue_summary()
    state = resim_service.group_state(group_id) or {}
    finished = bool(state.get("finished_at")) or \
        state.get("status") in ("done", "failed")

    if raw_position == 0:
        current = summary.get("current") or {}
        return {
            "token": token, "status": "running",
            "group_id": group_id, "position": 0,
            "eta_seconds": current.get("eta_seconds"),
        }
    if raw_position > 0:
        mine = next(
            (j for j in summary.get("pending", [])
             if j.get("group") == group_id), None)
        return {
            "token": token, "status": "queued",
            "group_id": group_id, "position": raw_position,
            "eta_seconds": (mine or {}).get("est_finish_seconds"),
        }
    return {
        "token": token,
        "status": ("done" if state.get("status") != "failed" else "failed")
        if finished else "unknown",
        "group_id": group_id,
        "position": 0,
        "eta_seconds": None,
    }
