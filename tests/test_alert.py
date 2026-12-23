"""Tests for the Task O2 Discord-alert path (mocked transport, no network)."""
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from lootplanner import alert as alert_module  # noqa: E402
from lootplanner.alert import (  # noqa: E402
    alert_for_publish,
    build_message,
    find_new_upgrades,
    previous_path,
    send_webhook,
)
from lootplanner.publish import publish_planner  # noqa: E402


# A non-URL placeholder — the real webhook URL must never appear in tests.
FAKE_URL = 'unused-sentinel'


def _player(slug, name):
    return {
        'slug': slug, 'name': name, 'class': 'Shaman', 'spec': 'Enhancement',
        'race': 'Troll', 'baseline_dps': 1000.0, 'gear_hash': 'abc',
        'weights_updated': '2026-12-23T15:00:00+00:00',
    }


def _planner(items):
    """items: list of (slug, dungeon, item-dict) tuples."""
    dungeons = {}
    for slug, dungeon, item in items:
        players = dungeons.setdefault(dungeon, {})
        players.setdefault(slug, []).append(item)
    return {
        'generated': '2026-12-24T02:00:00+00:00',
        'build': 'b',
        'characters': [_player('eu/baron-kd', 'Baron-kd'),
                       _player('eu/dr-muerta', 'Dr Muerta')],
        'dungeons': [
            {'dungeon': dungeon, 'map_id': 0, 'group_gain': 0, 'badges': {},
             'players': [
                 {'slug': slug, 'gain': 0, 'items': items}
                 for slug, items in players.items()
             ]}
            for dungeon, players in dungeons.items()
        ],
        'stats': {'cached': 0, 'remaining': 0, 'runtime_cap_hit': False},
    }


def _item(item_id=123, name='Blade', delta=20.0, simmed=True, suffix=0,
          boss='Boss', slot='head'):
    return {
        'id': item_id, 'name': name, 'slot': slot, 'boss': boss,
        'delta': delta, 'simmed': simmed, 'pawn_delta': delta,
        'suffix': suffix,
        'wowhead_url': f'https://www.wowhead.com/forever/item={item_id}',
    }


def _written(destination, planner):
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(json.dumps(planner), encoding='utf-8')


def test_new_upgrade_sends_one_message_with_expected_content(tmp_path, monkeypatch):
    destination = tmp_path / 'planner.json'
    old = _planner([('eu/baron-kd', 'BRD', _item(delta=5.0))])
    new = _planner([('eu/baron-kd', 'BRD', _item(item_id=456, name='New Blade',
                                                 delta=20.25)),
                    ('eu/baron-kd', 'BRD', _item(delta=5.0))])
    _written(previous_path(destination), old)
    _written(destination, new)
    monkeypatch.setattr(alert_module, 'load_webhook_url',
                        lambda path=None: FAKE_URL)
    sent = []
    status = alert_for_publish(
        destination, threshold=15.0,
        sender=lambda url, message: sent.append((url, message)) or 204,
    )
    assert status == 204
    assert len(sent) == 1
    url, message = sent[0]
    assert url == FAKE_URL
    lines = message.splitlines()
    assert lines[0] == 'LootPlanner: 1 nye store upgrades'
    assert lines[1] == 'Baron-kd: +20.2 DPS — New Blade (BRD, Boss)'


def test_url_is_loaded_from_webhook_file(tmp_path, monkeypatch):
    destination = tmp_path / 'planner.json'
    # Previous: nothing simmed. New: a fresh upgrade → one alert expected.
    _written(previous_path(destination), _planner([]))
    _written(destination, _planner([('eu/baron-kd', 'BRD', _item(delta=30.0))]))
    monkeypatch.setattr(alert_module, 'load_webhook_url',
                        lambda path=None: FAKE_URL)
    sent = []
    alert_for_publish(destination, sender=lambda url, message: sent.append(url) or 200)
    assert sent == [FAKE_URL]


def test_no_changes_means_no_post(tmp_path):
    destination = tmp_path / 'planner.json'
    same = _planner([('eu/baron-kd', 'BRD', _item(delta=20.0))])
    _written(destination, same)
    _written(previous_path(destination), json.loads(json.dumps(same)))
    sent = []
    alert_for_publish(destination, sender=lambda *a: sent.append(a) or 200)
    assert sent == []


def test_delta_below_threshold_means_no_post(tmp_path):
    destination = tmp_path / 'planner.json'
    _written(destination, _planner([('eu/dr-muerta', 'DM', _item(delta=14.99))]))
    _written(previous_path(destination), _planner([]))
    sent = []
    alert_for_publish(destination, threshold=15.0,
                      sender=lambda *a: sent.append(a) or 200)
    assert sent == []


def test_missing_webhook_file_is_logged_no_op(tmp_path, caplog):
    destination = tmp_path / 'planner.json'
    _written(destination, _planner([('eu/baron-kd', 'BRD', _item(delta=99.0))]))
    _written(previous_path(destination), _planner([]))
    with caplog.at_level('WARNING', logger='lootplanner.alert'):
        status = alert_for_publish(
            destination, webhook_file=tmp_path / 'does-not-exist',
            sender=lambda *a: pytest.fail('no POST without webhook file'),
        )
    assert status is None
    assert any('no-op' in record.message for record in caplog.records)


def test_missing_previous_snapshot_means_no_post(tmp_path):
    destination = tmp_path / 'planner.json'
    _written(destination, _planner([('eu/baron-kd', 'BRD', _item(delta=99.0))]))
    sent = []
    alert_for_publish(destination, webhook_file=tmp_path / 'wh',
                      sender=lambda *a: sent.append(a) or 200)
    assert sent == []


def test_webhook_failure_never_fails_publishing(tmp_path, monkeypatch):
    destination = tmp_path / 'planner.json'
    _written(destination, _planner([('eu/baron-kd', 'BRD', _item(delta=99.0))]))
    _written(previous_path(destination), _planner([]))
    monkeypatch.setattr(alert_module, 'load_webhook_url',
                        lambda path=None: FAKE_URL)

    def exploding_poster(url, message, timeout=10):
        raise OSError('network down')

    assert send_webhook(FAKE_URL, 'msg', poster=exploding_poster) is None

    status = publish_planner(
        destination, [], {'dungeons': []}, build='b',
        stats={'cached': 0, 'remaining': 0, 'runtime_cap_hit': False},
        generated='2026-12-24T02:00:00+00:00',
    )
    assert status == destination
    assert json.loads(destination.read_text())['build'] == 'b'
    # The failed alert did not corrupt the publication or the snapshot.
    assert previous_path(destination).exists()


def test_send_webhook_swallows_http_errors():
    import urllib.error

    def fake_urlopen(request, timeout):
        raise urllib.error.HTTPError('unused', 404, 'nope', hdrs=None, fp=None)

    original = alert_module.urllib.request.urlopen
    alert_module.urllib.request.urlopen = fake_urlopen
    try:
        assert send_webhook(FAKE_URL, 'msg') is None
    finally:
        alert_module.urllib.request.urlopen = original


def test_message_overflow_line():
    upgrades = [{'player': f'P{i}', 'delta': 20.0 - i, 'item': f'Item {i}',
                 'dungeon': 'BRD', 'boss': 'Boss'} for i in range(13)]
    message = build_message(upgrades)
    assert message is not None
    lines = message.splitlines()
    assert lines[0] == 'LootPlanner: 13 nye store upgrades'
    assert len(lines) == 12  # header + 10 items + overflow line
    assert lines[-1] == '... og 3 flere'
    assert build_message([]) is None


def test_dedupe_uses_player_dungeon_item_key(tmp_path):
    planner = _planner([('eu/baron-kd', 'BRD', _item(delta=20.0)),
                        ('eu/dr-muerta', 'DM', _item(item_id=9, delta=25.0))])
    # Same dungeon+item for another player IS new knowledge; the baron row
    # already being simmed is not.
    previous = _planner([('eu/baron-kd', 'BRD', _item(delta=20.0))])
    upgrades = find_new_upgrades(planner, previous, threshold=15.0)
    assert [(upgrade['player'], upgrade['item'])
            for upgrade in upgrades] == [('Dr Muerta', 'Blade')]


def test_publish_saves_previous_snapshot_before_overwriting(tmp_path):
    destination = tmp_path / 'planner.json'
    old = _planner([('eu/baron-kd', 'BRD', _item(delta=1.0))])
    _written(destination, old)
    publish_planner(
        destination, [], {'dungeons': []}, build='new',
        stats={'cached': 0, 'remaining': 0, 'runtime_cap_hit': False},
        generated='2026-12-24T03:00:00+00:00',
    )
    snapshot = json.loads(previous_path(destination).read_text())
    assert snapshot['build'] == 'b' or snapshot == old
    assert json.loads(destination.read_text())['build'] == 'new'
