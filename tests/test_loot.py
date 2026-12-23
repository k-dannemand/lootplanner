"""Validate the generated dungeon-loot artifact, not third-party source HTML."""
from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys

import pytest


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
DATA_FILE = ROOT / "data" / "dungeon_loot.json"
EXPECTED_DUNGEONS = {
    "Blackmaw Hold": 2974,
    "Blackrock Depths": 230,
    "Dire Maul East": 429,
    "Dire Maul North": 429,
    "Dire Maul West": 429,
    "Lower Blackrock Spire": 229,
    "Scholomance": 289,
    "Shaper's Terrace": 3001,
    "Stratholme (Live)": 329,
    "Stratholme (Undead)": 329,
    "Sunken Temple": 109,
    "Upper Blackrock Spire": 229,
}
STALE_ITEM_IDS = {12588, 13148, 13950, 14543}


@pytest.fixture(scope="session")
def loot_data() -> list[dict]:
    """Use the committed artifact; build once only when it is absent."""
    if not DATA_FILE.exists():
        result = subprocess.run(
            [sys.executable, "-m", "lootplanner.loot"],
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=600,
        )
        assert result.returncode == 0, (
            f"loot build failed\nstdout:\n{result.stdout}\nstderr:\n{result.stderr}"
        )
    return json.loads(DATA_FILE.read_text(encoding="utf-8"))


def all_items(loot_data: list[dict]):
    for dungeon in loot_data:
        for boss in dungeon["bosses"]:
            for item in boss["items"]:
                yield dungeon, boss, item


def test_all_twelve_dungeon_views_are_present(loot_data):
    actual = {dungeon["dungeon"]: dungeon["map_id"] for dungeon in loot_data}
    assert actual == EXPECTED_DUNGEONS
    assert len(loot_data) == len(EXPECTED_DUNGEONS)


def test_no_duplicate_dungeon_boss_item_rows(loot_data):
    rows = [
        (dungeon["dungeon"], boss["boss"], item["id"])
        for dungeon, boss, item in all_items(loot_data)
    ]
    assert rows
    assert len(rows) == len(set(rows))


def test_all_slots_are_known_equipment_inventory_types(loot_data):
    from lootplanner.loot import SLOT_MAP

    assert loot_data
    unknown = sorted(
        {(item["id"], item["name"], item["slot"]) for _, _, item in all_items(loot_data)
         if item["slot"] not in SLOT_MAP}
    )
    assert not unknown
    assert {item["quality"] for _, _, item in all_items(loot_data)} <= {"rare", "epic"}


def test_item_ids_are_positive_and_not_stale(loot_data):
    assert loot_data
    for _, _, item in all_items(loot_data):
        assert type(item["id"]) is int
        assert 0 < item["id"] <= 2_147_483_647
        assert item["id"] not in STALE_ITEM_IDS


def test_distinct_item_pool_is_bounded(loot_data):
    distinct_ids = {item["id"] for _, _, item in all_items(loot_data)}
    assert 0 < len(distinct_ids) < 1000


def test_suffixes_match_the_pawnscale_suffix_table(loot_data):
    from lootplanner.loot import SUFFIX_IDS

    assert loot_data
    for _, _, item in all_items(loot_data):
        expected = [
            suffix_id for suffix, suffix_id in SUFFIX_IDS.items()
            if item["name"].endswith(" " + suffix)
        ]
        assert item["suffixes"] == expected
