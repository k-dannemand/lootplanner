"""Tests for lootplanner.pages — run-kontrakten mod token-spec §1–§3a.

Alt armory-/gruppe-/kø-adgang mockes: disse tests verifikérer KONTRAKTEN
(payload-former, gates, idempotens, cooldown, budget), ikke netværk.
"""
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

# Token-derivition kræver server-secret — tests bruger en fast test-secret.
os.environ.setdefault("LOOTPLANNER_PAGE_SECRET", "page-service-test-secret")

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import lootplanner.pages as pages_mod  # noqa: E402
from lootplanner.pages import PageError, preview, run  # noqa: E402

NOW = datetime(2027, 1, 1, 18, 0, 0, tzinfo=timezone.utc)


@pytest.fixture
def pages_file(tmp_path, monkeypatch):
    monkeypatch.setattr(pages_mod, "PAGES_FILE", tmp_path / "pages.json")
    return tmp_path / "pages.json"


def armory_entry(name, slug, level=60, supported=True):
    return {
        "slug": slug, "name": name, "class": "Shaman", "race": "Troll",
        "level": level, "spec": "Enhancement", "supported": supported,
    }


@pytest.fixture
def happy_flow(monkeypatch, pages_file):
    """Mock grupper + kø: armory findes, create_group laver forudsigelige id'er."""
    calls = {"created": []}

    def fake_preview(name):
        if name.lower() == "pray overtime":
            return armory_entry("Pray Overtime", "eu/pray-overtime", level=42)
        return armory_entry(name.title(), f"eu/{name.lower().replace(' ', '-')}")

    def fake_resolve(name):
        entry = fake_preview(name)
        return {"slug": entry["slug"], "name": entry["name"], "class": "Shaman"}

    def fake_create(names):
        gid = f"grp{len(calls['created']):03d}"
        calls["created"].append(list(names))
        return {"id": gid, "chars": list(names)}

    monkeypatch.setattr("lootplanner.groups.preview_character", fake_preview)
    monkeypatch.setattr("lootplanner.groups.resolve_character", fake_resolve)
    monkeypatch.setattr("lootplanner.groups.create_group", fake_create)
    monkeypatch.setattr(
        "lootplanner.resim_service.group_runs_today", lambda: 0)
    monkeypatch.setattr(
        "lootplanner.resim_service.GROUP_DAILY_BUDGET", 20, raising=False)
    monkeypatch.setattr(
        "lootplanner.resim_service.enqueue_job",
        lambda kind, group=None, now=None: ({"id": f"{group}-1"}, ""))
    monkeypatch.setattr(
        "lootplanner.resim_service.queue_position", lambda kind, group=None: -1)
    monkeypatch.setattr(
        "lootplanner.resim_service.queue_summary",
        lambda: {"current": None, "pending": []})
    return calls


class TestPreview:
    def test_runnable_true_for_supported_level60(self, happy_flow, pages_file):
        payload = preview("Baron-kd")
        assert payload["runnable"] is True
        assert payload["reason"] == ""
        assert payload["level"] == 60

    def test_level_gate_blocks_below_cap(self, happy_flow, pages_file):
        payload = preview("Pray Overtime")
        assert payload["runnable"] is False
        assert payload["reason"] == "level_below_cap"
        assert payload["level"] == 42
        assert payload["level_required"] == 60

    def test_unsupported_spec_gets_code_and_live_list(
            self, monkeypatch, pages_file):
        monkeypatch.setattr(
            "lootplanner.groups.preview_character",
            lambda name: armory_entry("X", "eu/x", supported=False))
        payload = preview("X")
        assert payload["runnable"] is False
        assert payload["reason"] == "unsupported_spec"
        assert "supported" in payload and len(payload["supported"]) == 9

    def test_group_error_maps_to_code(self, monkeypatch, pages_file):
        from lootplanner.groups import GroupError
        monkeypatch.setattr(
            "lootplanner.groups.preview_character",
            lambda name: (_ for _ in ()).throw(
                GroupError("Character 'Z' not found on the armory",
                           "character_not_found")))
        with pytest.raises(PageError) as exc_info:
            preview("Z")
        assert exc_info.value.payload["error"] == "character_not_found"


class TestRun:
    def test_first_run_creates_page_with_deterministic_token(
            self, happy_flow, pages_file):
        result = run(["Baron-kd"], now=NOW)
        assert result["status"] == "queued"
        again = run(["Baron-kd"], now=NOW + timedelta(seconds=120))
        assert result["token"] == again["token"]
        assert happy_flow["created"] == [["Baron-kd"]]

    def test_re_run_reuses_group_not_new_one(self, happy_flow, pages_file):
        first = run(["Baron-kd"], now=NOW)
        later = NOW + timedelta(seconds=120)
        second = run(["Baron-kd"], now=later)
        assert first["token"] == second["token"]
        assert first["group_id"] == second["group_id"]
        assert len(happy_flow["created"]) == 1  # ingen duplikeret gruppe

    def test_composition_order_does_not_matter(self, happy_flow, pages_file):
        a = run(["baron-kd", "dr muerta"], now=NOW)
        b = run(["Dr Muerta", "Baron-kd"], now=NOW + timedelta(seconds=120))
        assert a["token"] == b["token"]

    def test_cooldown_within_window(self, happy_flow, pages_file):
        run(["Baron-kd"], now=NOW)
        with pytest.raises(PageError) as exc_info:
            run(["Baron-kd"], now=NOW + timedelta(seconds=30))
        payload = exc_info.value.payload
        assert payload["error"] == "cooldown"
        assert 25 <= payload["retry_seconds"] <= 30

    def test_level_gate_blocks_run(self, happy_flow, pages_file):
        with pytest.raises(PageError) as exc_info:
            run(["Pray Overtime"], now=NOW)
        payload = exc_info.value.payload
        assert payload["error"] == "level_below_cap"
        assert payload["level"] == 42
        assert payload["level_required"] == 60
        assert happy_flow["created"] == []  # ingen gruppe, intet compute

    def test_daily_budget_payload(self, happy_flow, monkeypatch):
        monkeypatch.setattr(
            "lootplanner.resim_service.group_runs_today", lambda: 20)
        with pytest.raises(PageError) as exc_info:
            run(["Baron-kd"], now=NOW)
        payload = exc_info.value.payload
        assert payload["error"] == "daily_budget"
        assert payload["opens_at"] == "2027-01-02T00:00:00+00:00"

    def test_invalid_input(self, happy_flow, pages_file):
        with pytest.raises(PageError) as exc_info:
            run([], now=NOW)
        assert exc_info.value.payload["error"] == "invalid_input"
        with pytest.raises(PageError) as exc_info:
            run([f"char{i}" for i in range(6)], now=NOW)
        assert exc_info.value.payload["error"] == "invalid_input"

    def test_get_page_roundtrip(self, happy_flow, pages_file):
        result = run(["Baron-kd"], now=NOW)
        entry = pages_mod.get_page(result["token"])
        assert entry is not None
        assert entry["composition"] == ["eu/baron-kd"]
        assert entry["group_id"] == result["group_id"]
        assert pages_mod.get_page("not-a-token") is None
