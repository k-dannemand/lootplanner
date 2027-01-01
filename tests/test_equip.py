import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from lootplanner.equip import can_equip  # noqa: E402
from lootplanner.prefilter import GameDataItems, prefilter_item  # noqa: E402


# Den pinnede gamedata-cache er lokal-only (data/cache er gitignoreret) —
# spring hele modulet over når den mangler (fx på CI-runners).
pytestmark = pytest.mark.skipif(
    not (ROOT / 'data' / 'cache' / 'gamedata' / 'items.txt').exists(),
    reason='pinned gamedata (data/cache/gamedata/items.txt) not present',
)

ITEMS = GameDataItems()
CLASSES = ('shaman', 'warlock', 'druid')


@pytest.mark.parametrize('class_name', CLASSES)
def test_felstriker_is_a_dagger_all_three_classes_can_use(class_name):
    assert ITEMS.metadata_for(12590)['subclass'] == 'Dagger'
    assert can_equip(class_name, ITEMS.metadata_for(12590))


@pytest.mark.parametrize('class_name', CLASSES)
def test_dalrends_offhand_sword_cannot_be_equipped_by_any_group_member(class_name):
    item = ITEMS.metadata_for(12939)
    assert (item['subclass'], item['slot']) == ('Sword', 'off hand')
    assert not can_equip(class_name, item)


def test_mainhand_sword_is_warlock_only_for_this_group():
    item = ITEMS.metadata_for(12940)
    assert (item['subclass'], item['slot']) == ('Sword', 'main hand')
    assert can_equip('warlock', item)
    assert not can_equip('shaman', item)
    assert not can_equip('druid', item)


def test_offhand_frill_is_not_available_to_druid():
    item = ITEMS.metadata_for(22253)
    assert item['slot'] == 'held in off hand'
    assert can_equip('shaman', item)
    assert can_equip('warlock', item)
    assert not can_equip('druid', item)


def test_serpentine_skuller_is_a_wand_not_a_gun():
    item = ITEMS.metadata_for(12605)
    assert (item['subclass'], item['slot']) == ('Wand', 'ranged')
    assert can_equip('warlock', item)
    assert not can_equip('shaman', item)
    assert not can_equip('druid', item)


def test_idol_is_druid_only():
    item = ITEMS.metadata_for(23198)
    assert (item['subclass'], item['slot']) == ('Idol', 'relic')
    assert can_equip('druid', item)
    assert not can_equip('shaman', item)
    assert not can_equip('warlock', item)


def test_staff_is_valid_for_warlock_druid_and_shaman():
    # Politiskifte 25/12-26 (kds go): shaman-2H aabnet — classic shaman kan
    # bruge staves, og Baron-kd gaar selv med 2H. Den gamle dual-wield-spaerring
    # er bevidst fatt med paa samme tid som _TWO_HAND_WEAPONS-aabningen.
    item = ITEMS.metadata_for(35)
    assert (item['subclass'], item['slot']) == ('Staff', 'two-hand')
    assert can_equip('warlock', item)
    assert can_equip('druid', item)
    assert can_equip('shaman', item)


@pytest.mark.parametrize('class_name', ('warlock', 'druid'))
def test_magisters_cloth_robes_excluded_for_shaman(class_name):
    item = ITEMS.metadata_for(16688)
    assert item['subclass'] == 'Cloth'
    assert can_equip(class_name, item)
    assert not can_equip('shaman', item)  # shaman: kun Leather/Mail (kds præference)


@pytest.mark.parametrize('class_name', CLASSES)
def test_plate_cannot_be_equipped_by_any_group_member(class_name):
    item = ITEMS.metadata_for(16728)
    assert item['subclass'] == 'Plate'
    assert not can_equip(class_name, item)


def test_leather_is_available_to_shaman_and_druid_not_warlock():
    item = ITEMS.metadata_for(16721)
    assert item['subclass'] == 'Leather'
    assert can_equip('shaman', item)
    assert can_equip('druid', item)
    assert not can_equip('warlock', item)


def test_explicit_gamedata_class_allowlist_is_enforced():
    item = {'slot': 'head', 'subclass': 'Cloth', 'classes': ['warlock']}
    assert can_equip('warlock', item)
    assert not can_equip('shaman', item)
    assert not can_equip('druid', item)


def test_prefilter_rejects_invalid_candidate_before_scoring_or_simming():
    state = {
        'config': {'class_name': 'druid'},
        'equipment': [{} for _ in range(17)],
        'dps_per_point': {},
        'armory_equipment': [],
    }
    candidate = {
        'id': 12939, 'name': "Dal'Rend's Tribal Guardian", 'slot': 'off hand',
    }

    assert prefilter_item(state, candidate, ITEMS) is None


def test_shaman_two_hand_axes_and_maces_are_candidates():
    """kds go 25/12-26: shaman 2H er aabnet (Baron-kd gaar selv med 2H oeksen
    Flameslash Crescent) — 2H oekser/maces skal kunne equippe som kandidater."""
    assert can_equip('shaman', ITEMS.metadata_for(280056)) is True   # 2H Axe
    assert can_equip('shaman', ITEMS.metadata_for(11803)) is True    # 2H Mace


def test_shaman_two_hand_opening_does_not_unlock_everything():
    # en 2H Sword er stadig lukket for shaman
    sword = {'slot': 'two-hand', 'subclass': 'Sword', 'quality': 'epic'}
    from lootplanner.equip import equip_rejection
    assert equip_rejection('shaman', sword) is not None


def test_cloaks_exempt_from_armor_policy_but_chest_is_not():
    """Cloaks er typed 'Cloth' i gamedeta uanset bærer — armorpolitikken
    (shaman: kun Leather/Mail) må aldrig sile dem fra, ellers har klassen
    INGEN cloak-kandidater overhovedet (kd 01-01-27: Baron-kd 0 back-slot
    rækker mod 15 for de andre). Reelle armor-slots afvises stadig."""
    cloak = {'slot': 'back', 'subclass': 'Cloth'}
    assert can_equip('shaman', cloak) is True
    assert can_equip('warrior', cloak) is True
    cloth_chest = {'slot': 'chest', 'subclass': 'Cloth'}
    assert can_equip('shaman', cloth_chest) is False
    cloth_shoulders = {'slot': 'shoulders', 'subclass': 'Cloth'}
    assert can_equip('shaman', cloth_shoulders) is False
