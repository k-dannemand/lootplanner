"""Armory equipment and talents conversion for every supported class."""
from __future__ import annotations

from typing import Any

import character_templates as character_templates

# BisBeard slot-navn -> proto/common.proto ItemSlot-index.
SLOT_MAP = {
    'Head': 0, 'Neck': 1, 'Shoulders': 2, 'Back': 3, 'Chest': 4, 'Wrists': 5,
    'Hands': 6, 'Waist': 7, 'Legs': 8, 'Feet': 9, 'Finger 1': 10, 'Finger 2': 11,
    'Trinket 1': 12, 'Trinket 2': 13, 'Main Hand': 14, 'Secondary Hand': 15,
    'Off Hand': 15, 'Ranged': 16,
}

# Sim-DB random-suffix IDs (samme numeriske IDs som Wowhead bonus-listen).
SUFFIX_IDS = {
    'of the Eagle': 12718, 'of the Whale': 12719, 'of the Owl': 12720,
    'of the Monkey': 12721, 'of the Bear': 12722, 'of the Gorilla': 12723,
    'of the Falcon': 12724, 'of the Boar': 12725, 'of the Wolf': 12726,
    'of the Tiger': 12727, 'of Agility': 12728, 'of Intellect': 12729,
    'of Spirit': 12730, 'of Stamina': 12731, 'of Strength': 12732,
    'of Power': 12733, 'of Magic': 12734, 'of Healing': 12735,
    'of Defense': 12736, 'of Regeneration': 12737, 'of Concentration': 12738,
    'of Eluding': 12739, 'of Arcane Protection': 12740, 'of Fire Protection': 12741,
    'of Frost Protection': 12742, 'of Nature Protection': 12743,
    'of Shadow Protection': 12744, 'of the Sorcerer': 12745, 'of the Elder': 12746,
    'of the Channeler': 12747, 'of the Physician': 12748, 'of the Prophet': 12749,
    'of the Hierophant': 12750, 'of the Bandit': 12751, 'of the Beast': 12752,
    'of the Champion': 12753, 'of the Defender': 12754, 'of the Knight': 12755,
    'of Arcane Wrath': 12756, 'of Fiery Wrath': 12757, 'of Frozen Wrath': 12758,
    'of Holy Wrath': 12759, "of Nature's Wrath": 12760, 'of Shadow Wrath': 12761,
}

RACE_MAP = {
    'Orc': 'RaceOrc', 'Troll': 'RaceTroll', 'Tauren': 'RaceTauren',
    'Undead': 'RaceUndead', 'BloodElf': 'RaceBloodElf', 'Dwarf': 'RaceDwarf',
    'Human': 'RaceHuman', 'NightElf': 'RaceNightElf', 'Gnome': 'RaceGnome',
}

# proto/shaman.proto ShamanTalents, copied from the stable PawnScale reference.
# S3 deliberately kept this table out of character_templates.py; registering it
# here lets ALL classes use that module's tested builder without modifying it.
SHAMAN_TALENTS = [
    (1, 'convection', 5, False), (2, 'concussion', 5, False),
    (3, 'elemental_devastation', 3, False), (4, 'reverberation', 5, False),
    (5, 'elemental_alacrity', 3, False), (6, 'call_of_flame', 3, False),
    (7, 'elemental_focus', 1, True), (8, 'elemental_warding', 3, False),
    (9, 'trial_by_fire', 2, False), (10, 'eye_of_the_storm', 3, False),
    (11, 'earthbound', 1, True), (12, 'elemental_reach', 2, False),
    (13, 'call_of_thunder', 1, True), (14, 'lightning_overload', 3, False),
    (15, 'elemental_fury', 5, False), (16, 'lightning_mastery', 1, True),
    (17, 'earths_grasp', 2, False), (18, 'thundering_strikes', 5, False),
    (19, 'ancestral_knowledge', 5, False), (20, 'guardian_totems', 2, False),
    (21, 'mental_dexterity', 3, False), (22, 'improved_lightning_shield', 3, False),
    (23, 'elemental_weapons', 3, False), (24, 'shamanistic_focus', 1, True),
    (25, 'anticipation', 3, False), (26, 'toughness', 5, False),
    (27, 'flurry', 5, False), (28, 'stormstrike', 1, True),
    (29, 'improved_ghost_wolf', 2, False), (30, 'spirit_weapons', 1, True),
    (31, 'mental_quickness', 2, False), (32, 'improved_stormstrike', 2, False),
    (33, 'maelstrom_weapon', 5, False), (34, 'rage_of_the_farseer', 1, True),
    (35, 'improved_healing_wave', 5, False), (36, 'tidal_focus', 5, False),
    (37, 'mindfulness', 3, False), (38, 'natural_grace', 3, False),
    (39, 'totemic_focus', 5, False), (40, 'improved_reincarnation', 2, False),
    (41, 'ancestral_healing', 3, False), (42, 'healing_focus', 3, False),
    (43, 'water_shield', 1, True), (44, 'tidal_mastery', 5, False),
    (45, 'restorative_totems', 5, False), (46, 'mana_tide_totem', 1, True),
    (47, 'healing_way', 3, False), (48, 'natures_swiftness', 1, True),
    (49, 'purification', 5, False), (50, 'riptide', 1, True),
]
character_templates.CLASS_TALENTS.setdefault('shaman', {
    'talents': SHAMAN_TALENTS,
    'tree_sizes': (16, 18, 16),
})


def suffix_of(item: dict[str, Any]) -> int:
    """Resolve an armory item name to its sim random-suffix ID, or zero."""
    name = item.get('name', '')
    for suffix, suffix_id in SUFFIX_IDS.items():
        if name.endswith(' ' + suffix):
            return suffix_id
    return 0


def build_equipment(
    api_equipment: list[dict[str, Any]],
    log_warnings: list[str] | None = None,
) -> list[dict[str, Any]]:
    """Convert BisBeard equipment to the sim's fixed 17-slot item list."""
    warnings = log_warnings if log_warnings is not None else []
    items: list[dict[str, Any] | None] = [None] * 17
    for entry in api_equipment:
        slot = entry.get('slot')
        if slot in ('Shirt', 'Tabard'):
            continue
        index = SLOT_MAP.get(slot)
        if index is None:
            warnings.append(f'ukendt slot {slot!r} ({entry["item"]["name"]})')
            continue
        armory_item = entry['item']
        spec: dict[str, Any] = {'id': int(armory_item['baseItemId'])}
        random_suffix = suffix_of(armory_item)
        if random_suffix:
            spec['randomSuffix'] = random_suffix
        enchantments = entry.get('enchantments') or []
        if enchantments and enchantments[0].get('id'):
            spec['enchant'] = int(enchantments[0]['id'])
        items[index] = spec
    return [item if item else {} for item in items]


def build_talents_string(
    character: str | dict[str, Any],
    api_talents: list[dict[str, Any]],
) -> str:
    """Build a talentsString through S3's tested character_templates module."""
    if isinstance(character, dict):
        class_name = character.get('class_name', character.get('class', '')).lower()
    else:
        class_name = character.lower()
    if class_name not in character_templates.CLASS_TALENTS:
        raise ValueError(f'Unknown class for talentsString: {class_name!r}')
    return character_templates.build_talents_string(class_name, api_talents)


def race_proto(race: str) -> str:
    """Map an armory race to its proto enum; never silently default races.

    Armory-raecenavne indeholder mellemrum ('Night Elf'), tabellen ikke —
    whitespace strippes foer opslag (24/12: Alliance-raecer i pug-grupper).
    """
    try:
        return RACE_MAP[race.strip().replace(' ', '')]
    except KeyError as exc:
        raise ValueError(f'Unknown race: {race!r}') from exc
