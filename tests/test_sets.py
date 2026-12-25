"""Unit tests for item-set annotations (option B: honest set-bonus flag)."""
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from lootplanner.prefilter import GameDataItems  # noqa: E402
from lootplanner.sets import (
    BONUS_THRESHOLDS,
    SIMULATED_SETS,
    equipped_set_counts,
    set_annotation,
)

# Den pinnede gamedata-cache er lokal-only (data/cache er gitignoreret) —
# spring hele modulet over når den mangler (fx på CI-runners).
pytestmark = pytest.mark.skipif(
    not (ROOT / 'data' / 'cache' / 'gamedata' / 'items.txt').exists(),
    reason='pinned gamedata (data/cache/gamedata/items.txt) not present',
)

ITEMS = GameDataItems()

# Kendte items fra den pinnede gamedata-cache:
WILDHEART_KILT = 16719          # Wildheart Raiment (druid T0, legs)
WILDHEART_BRACERS = 16714       # Wildheart Raiment (wrists)
FELARHEART_BRACERS = 22108      # Feralheart Raiment (druid T0.5)
ELEMENTS_KILT = 16668           # Kilt of Elements (The Elements, shaman T0)
TOMBSTONE = 13944               # Tombstone Breastplate — ingen sæt


def _meta(item_id):
    meta = ITEMS.metadata_for(item_id)
    assert meta, f'item {item_id} mangler i gamedata'
    return meta


def _annot(item_id, worn):
    annotation = set_annotation(item_id, worn, ITEMS)
    assert annotation is not None
    return annotation


def test_gamedata_carries_set_names():
    assert _meta(WILDHEART_KILT)['set'] == 'Wildheart Raiment'
    assert _meta(FELARHEART_BRACERS)['set'] == 'Feralheart Raiment'
    assert _meta(ELEMENTS_KILT)['set'] == 'The Elements'
    assert _meta(TOMBSTONE)['set'] == ''


def test_non_set_item_has_no_annotation():
    assert set_annotation(TOMBSTONE, {}, ITEMS) is None


def test_counts_equipped_set_pieces():
    armory = [
        {'slot': 'Legs', 'item': {'baseItemId': str(WILDHEART_KILT)}},
        {'slot': 'Bracers', 'item': {'baseItemId': str(WILDHEART_BRACERS)}},
        {'slot': 'Head', 'item': {'baseItemId': str(TOMBSTONE)}},
    ]
    counts = equipped_set_counts(armory, ITEMS)
    assert counts == {'Wildheart Raiment': 2}


def test_annotation_flags_threshold_crossing(monkeypatch):
    # 1 -> 2 krydser den første bonus-taerskel (USIMULERET sæt — Wildheart
    # er simuleret i motoren siden items_sets.go-genåbningen 25/12-26)
    import lootplanner.sets as sets_mod
    monkeypatch.setattr(sets_mod, 'SIMULATED_SETS',
                        {s for s in sets_mod.SIMULATED_SETS
                         if s != 'Wildheart Raiment'})
    annotation = _annot(WILDHEART_KILT, {'Wildheart Raiment': 1})
    assert annotation == {'set': 'Wildheart Raiment', 'set_equipped': 1,
                          'set_bonus_pending': True}


def test_simulated_set_never_flags_pending():
    # Regressionsvagt (25/12-26): Wildheart Raiment ER simuleret — motoren
    # regner selv bonuserne, saa deltaet maa ikke markers 'understated'.
    for worn in range(0, 8):
        assert _annot(WILDHEART_KILT,
                      {'Wildheart Raiment': worn})['set_bonus_pending'] is False


def test_annotation_calm_between_and_at_thresholds(monkeypatch):
    import lootplanner.sets as sets_mod
    monkeypatch.setattr(sets_mod, 'SIMULATED_SETS',
                        {s for s in sets_mod.SIMULATED_SETS
                         if s != 'Wildheart Raiment'})
    assert _annot(WILDHEART_KILT, {})['set_bonus_pending'] is False        # 0 -> 1
    assert _annot(WILDHEART_KILT, {'Wildheart Raiment': 2})['set_bonus_pending'] is False  # 2 -> 3
    assert _annot(WILDHEART_KILT, {'Wildheart Raiment': 3})['set_bonus_pending'] is True   # 3 -> 4
    assert _annot(WILDHEART_KILT, {'Wildheart Raiment': 4})['set_bonus_pending'] is False  # 4 -> 5
    assert _annot(WILDHEART_KILT, {'Wildheart Raiment': 7})['set_bonus_pending'] is True   # 7 -> 8


def test_all_thresholds_flagged_for_unregistered_set(monkeypatch):
    import lootplanner.sets as sets_mod
    monkeypatch.setattr(sets_mod, 'SIMULATED_SETS',
                        {s for s in sets_mod.SIMULATED_SETS
                         if s != 'Wildheart Raiment'})
    for worn_count in range(0, 8):
        expected = (worn_count + 1) in BONUS_THRESHOLDS
        assert _annot(WILDHEART_KILT,
                      {'Wildheart Raiment': worn_count})['set_bonus_pending'] is expected


def test_annotation_counts_are_per_player():
    assert _annot(WILDHEART_KILT, {})['set_equipped'] == 0
    assert _annot(WILDHEART_KILT, {'Wildheart Raiment': 4})['set_equipped'] == 4


def test_simulated_sets_matches_engine_251226_extraction():
    # 25/12-26: komplet genudtraekning fra motorens master. Den oprindelige
    # 23/12-liste udtrak KUN per-klasse-filerne og fejlede dermed dungeon-
    # saettene (de ligger i sim/common/forever/items_sets.go) — bonuserne
    # har altid vaeret regnet med i sims. auto_gen-skallerne taeler ikke.
    assert 'Grovekeeper Ferocity' in SIMULATED_SETS
    assert 'Stormcaller\'s Garb' in SIMULATED_SETS
    assert 'Plagueheart Raiment' in SIMULATED_SETS
    # dungeon-saettene ER simuleret (den gamle antagelse var forkert):
    assert 'Wildheart Raiment' in SIMULATED_SETS
    assert 'Feralheart Raiment' in SIMULATED_SETS
    assert 'The Elements' in SIMULATED_SETS
    assert 'Dreadmist Raiment' in SIMULATED_SETS
    # men auto_gen-skaller uden bonuser er IKKE:
    assert 'The Postmaster' not in SIMULATED_SETS
    assert "Dal'Rend's Arms" not in SIMULATED_SETS
