"""Discord alerts for new full-sim upgrades (Task O2).

Comparison contract: an upgrade candidate is a (player, dungeon, item) row
that is ``simmed: true`` with ``delta >= threshold`` in the NEW publication
and was NOT ``simmed: true`` in the previous publication (new knowledge, no
repeats). The previous snapshot is saved next to the output by
``publish.publish_planner`` BEFORE it overwrites the file.

The webhook URL lives in ``secrets/discord_webhook_url`` (chmod 600) and is
read at runtime — never hardcoded, never logged. A missing file, a missing
previous snapshot or any webhook error is a logged no-op: alerting must
never fail publishing.
"""
from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any, Callable
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
WEBHOOK_FILE = ROOT / 'secrets' / 'discord_webhook_url'
DEFAULT_THRESHOLD_DPS = 15.0
MAX_LINES = 10
USER_AGENT = 'lootplanner/1.0 (Discord alert)'

LOGGER = logging.getLogger('lootplanner.alert')


def previous_path(destination: str | Path) -> Path:
    """Snapshot location for the previous publication, next to the output."""
    destination = Path(destination)
    return destination.with_name(f'.{destination.stem}_previous.json')


def load_webhook_url(path: str | Path = WEBHOOK_FILE) -> str | None:
    """Read the webhook URL at runtime; missing file = logged no-op."""
    try:
        url = Path(path).read_text(encoding='utf-8').strip()
    except OSError:
        LOGGER.warning('Discord-alert: webhook-fil %s mangler — alert er no-op', path)
        return None
    if not url:
        LOGGER.warning('Discord-alert: webhook-fil %s er tom — alert er no-op', path)
        return None
    return url


def read_planner(path: str | Path) -> dict[str, Any] | None:
    try:
        return json.loads(Path(path).read_text(encoding='utf-8'))
    except (OSError, json.JSONDecodeError):
        return None


def _simmed_keys(planner: dict[str, Any]) -> set[tuple]:
    keys: set[tuple] = set()
    for dungeon in planner.get('dungeons', []):
        for player in dungeon.get('players', []):
            for item in player.get('items', []):
                if item.get('simmed'):
                    keys.add((
                        player.get('slug'), dungeon.get('dungeon'),
                        int(item.get('id', 0)), item.get('suffix', 0) or 0,
                    ))
    return keys


def find_new_upgrades(
    planner: dict[str, Any] | None,
    previous: dict[str, Any] | None,
    threshold: float = DEFAULT_THRESHOLD_DPS,
) -> list[dict[str, Any]]:
    """New full-sim upgrades: simmed, delta >= threshold, not simmed before.

    No previous snapshot (first run) means nothing can be called "new" —
    this also keeps smoke/first runs from flooding the channel.
    """
    if planner is None or previous is None:
        return []
    known = _simmed_keys(previous)
    names = {character.get('slug'): character.get('name', character.get('slug'))
             for character in planner.get('characters', [])}
    upgrades: list[dict[str, Any]] = []
    for dungeon in planner.get('dungeons', []):
        for player in dungeon.get('players', []):
            for item in player.get('items', []):
                if not item.get('simmed'):
                    continue
                delta = float(item.get('delta') or 0.0)
                if delta < threshold:
                    continue
                key = (
                    player.get('slug'), dungeon.get('dungeon'),
                    int(item.get('id', 0)), item.get('suffix', 0) or 0,
                )
                if key in known:
                    continue
                upgrades.append({
                    'player': names.get(player.get('slug'), player.get('slug')),
                    'delta': delta,
                    'item': item.get('name', str(item.get('id'))),
                    'dungeon': dungeon.get('dungeon', ''),
                    'boss': item.get('boss', ''),
                })
    upgrades.sort(key=lambda upgrade: (-upgrade['delta'], upgrade['player'],
                                       upgrade['item']))
    return upgrades


def build_message(upgrades: list[dict[str, Any]]) -> str | None:
    """One collective message per run, capped at ~10 lines + overflow line."""
    if not upgrades:
        return None
    shown = upgrades[:MAX_LINES]
    lines = [f'LootPlanner: {len(upgrades)} nye store upgrades']
    lines += [f'{upgrade["player"]}: +{upgrade["delta"]:.1f} DPS — '
              f'{upgrade["item"]} ({upgrade["dungeon"]}, {upgrade["boss"]})'
              for upgrade in shown]
    if len(upgrades) > MAX_LINES:
        lines.append(f'... og {len(upgrades) - MAX_LINES} flere')
    return '\n'.join(lines)


def send_webhook(
    url: str,
    message: str,
    timeout: int = 10,
    poster: Callable[[str, str], int] | None = None,
) -> int | None:
    """POST plain content to the webhook; any failure is a logged no-op.

    The URL and any response body are never logged — only the outcome.
    """
    if poster is not None:
        try:
            return poster(url, message)
        except Exception as error:
            LOGGER.warning('Discord-alert fejlede (publicering fortsætter): %s',
                           type(error).__name__)
            return None
    try:
        payload = json.dumps({'content': message}).encode('utf-8')
        request = urllib.request.Request(
            url, data=payload, method='POST',
            headers={'Content-Type': 'application/json', 'User-Agent': USER_AGENT},
        )
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status
    except Exception as error:
        LOGGER.warning('Discord-alert fejlede (publicering fortsætter): %s',
                       type(error).__name__)
        return None


def alert_for_publish(
    destination: str | Path,
    threshold: float = DEFAULT_THRESHOLD_DPS,
    webhook_file: str | Path = WEBHOOK_FILE,
    sender: Callable[..., Any] | None = None,
) -> int | None:
    """Compare the fresh publication against the previous snapshot and alert.

    Returns the webhook HTTP status (or the fake sender's result), or None
    when there was nothing to send. Never raises.
    """
    try:
        planner = read_planner(destination)
        if planner is None:
            LOGGER.warning('Discord-alert: kunne ikke læse %s — no-op', destination)
            return None
        previous = read_planner(previous_path(destination))
        if previous is None:
            LOGGER.info('Discord-alert: ingen forrige publicering at sammenligne '
                        'med — ingen alerts denne kørsel')
            return None
        message = build_message(find_new_upgrades(planner, previous, threshold))
        if message is None:
            return None
        url = load_webhook_url(webhook_file)
        if url is None:
            return None
        if sender is None:
            sender = send_webhook
        return sender(url, message)
    except Exception as error:
        LOGGER.warning('Discord-alert fejlede (publicering fortsætter): %s',
                       type(error).__name__)
        return None
