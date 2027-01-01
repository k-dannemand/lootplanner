"""Class/Item equip rules for the three configured LootPlanner characters.

Item subtype, inventory slot and the optional class allowlist come from the
pinned ``wowsims/gamedata/items/items.txt`` snapshot. The class capabilities
mirror ``wowsims/forever/sim/core/character_constants.go`` with two deliberate
planner policies: the configured Enhancement Shaman is evaluated only as a
1H dual wielder, and the Feral Druid gets no off-hand candidates.
"""
from __future__ import annotations

from typing import Any


_ARMOR_TYPES = {
    # kd 2026-12-23: shaman exkluderer Cloth — kun Leather/Mail anbefales,
    # selvom cloth er lovligt at equippe i Classic/Forever-reglerne.
    'shaman': {'Leather', 'Mail'},
    'warlock': {'Cloth'},
    'druid': {'Cloth', 'Leather'},
    # Mage 24/12: Cloth (eneste fornuftige for caster; policy i shamanens aand).
    'mage': {'Cloth'},
    # Warrior 24/12: Leather/Mail/Plate — Cloth ekskluderes i samme aand
    # (aldrig fornuftigt for DPS-krigeren; sim-optimum-goer ikke adgangen).
    'warrior': {'Leather', 'Mail', 'Plate'},
    # Priest 24/12: Cloth (shadow-caster, samme policy som mage).
    'priest': {'Cloth'},
    # Hunter 24/12: Leather/Mail (klassisk hunter-progression; Cloth spildt).
    'hunter': {'Leather', 'Mail'},
    # Paladin 24/12: Leather/Mail/Plate (Ret-DPS; Cloth aldrig fornuftigt).
    'paladin': {'Leather', 'Mail', 'Plate'},
    # Rogue 24/12: Leather (klassisk; Cloth ekskluderes som altid her).
    'rogue': {'Leather'},
}
_ONE_HAND_WEAPONS = {
    'shaman': {'Axe', 'Dagger', 'Fist Weapon', 'Mace'},
    'warlock': {'Dagger', 'Sword'},
    'druid': {'Dagger', 'Mace'},
    'mage': {'Dagger', 'Sword'},
    'warrior': {'Axe', 'Dagger', 'Fist Weapon', 'Mace', 'Sword'},
    'priest': {'Dagger', 'Mace'},
    'hunter': {'Axe', 'Dagger', 'Fist Weapon', 'Mace', 'Sword'},
    'paladin': {'Axe', 'Mace', 'Sword'},
    'rogue': {'Axe', 'Dagger', 'Fist Weapon', 'Mace', 'Sword'},
}
_TWO_HAND_WEAPONS = {
    # Shaman 2H (25/12-26, kds go): Baron-kd går selv med 2H økse; motoren
    # er EMPIRISK verificeret tolerant (Lava Lash no-ops uden offhand, ingen
    # crash) og paritetsreglen afviser offhand-kandidater når 2H sidder.
    'shaman': {'Axe', 'Mace', 'Staff'},
    'warlock': {'Staff'},
    'druid': {'Mace', 'Polearm', 'Staff'},
    'mage': {'Staff'},
    # Fury-Warrior er strengt 1H dual wield (samme policy som Enhancement).
    'warrior': set(),
    'priest': {'Staff'},
    # Hunter: 2H melee-stats-sticks er lovende sidegevalg (bue er i ranged).
    'hunter': {'Axe', 'Polearm', 'Staff', 'Sword'},
    # Ret-Paladin: 2H er klassens vaaben.
    'paladin': {'Axe', 'Mace', 'Sword'},
    # Rogue kan ikke 2H.
    'rogue': set(),
}
_RANGED_TYPES = {
    'shaman': {'Totem'}, 'warlock': {'Wand'}, 'druid': {'Idol'},
    'mage': {'Wand'}, 'priest': {'Wand'},
    # Warrior bruger alle tre ranged-typer (stats-stick for Fury).
    'warrior': {'Bow', 'Crossbow', 'Gun'},
    'hunter': {'Bow', 'Crossbow', 'Gun'},
    'paladin': {'Libram'},
    'rogue': {'Bow', 'Crossbow', 'Gun'},
}
_DUAL_WIELD = {'shaman', 'warrior', 'rogue'}
_HAND_SLOTS = {'main hand', 'one-hand', 'two-hand', 'off hand'}


def equip_rejection(class_name: str, item: dict[str, Any]) -> str | None:
    """Return why ``item`` cannot be equipped, or ``None`` when it is valid.

    ``item`` is the metadata returned by ``GameDataItems.metadata_for``. An
    absent class allowlist means unrestricted; an explicitly populated one is
    authoritative even when the armor/weapon subtype would otherwise pass.
    """
    class_name = class_name.strip().lower()
    if class_name not in _ARMOR_TYPES:
        return f'unsupported class {class_name!r}'
    if not item:
        return 'item is absent from pinned gamedata'

    allowed_classes = item.get('classes') or []
    if allowed_classes and class_name not in allowed_classes:
        return f'item class allowlist excludes {class_name}'

    subclass = str(item.get('subclass', '')).strip()
    slot = str(item.get('slot', '')).strip().lower()

    if subclass in {'Cloth', 'Leather', 'Mail', 'Plate'}:
        # Cloaks (slot 'back') er one-size-armor: ALLE cloaks er typed
        # 'Cloth' i gamedata, uanset hvilke klasser der bærer dem —
        # armorpolitikken gælder reelle armor-slots, ellers ser en
        # Leather/Mail-klasse ALDRIG en cloak-kandidat (kd 01-01-27:
        # Baron-kd havde 0 cloak-rækker mod 15 for de andre).
        if slot != 'back' and subclass not in _ARMOR_TYPES[class_name]:
            return f'{class_name} cannot equip {subclass}'
        return None

    if slot in {'ranged', 'relic', 'thrown'}:
        if subclass not in _RANGED_TYPES[class_name]:
            return f'{class_name} ranged slot requires one of {sorted(_RANGED_TYPES[class_name])}'
        return None

    if slot == 'held in off hand':
        if class_name == 'druid':
            return 'this planner gives Feral Druid no off-hand slot'
        return None

    if slot == 'shield' or subclass == 'Shield':
        if class_name != 'shaman':
            return f'{class_name} cannot equip shields'
        return None

    if slot == 'off hand':
        if class_name not in _DUAL_WIELD:
            return f'{class_name} cannot dual wield'
        if subclass not in _ONE_HAND_WEAPONS[class_name]:
            return f'{class_name} cannot wield {subclass} in off hand'
        return None

    if slot in {'main hand', 'one-hand'}:
        if subclass not in _ONE_HAND_WEAPONS[class_name]:
            return f'{class_name} cannot wield {subclass}'
        return None

    if slot == 'two-hand':
        if subclass not in _TWO_HAND_WEAPONS[class_name]:
            return f'{class_name} cannot wield two-hand {subclass}'
        return None

    if slot in _HAND_SLOTS:
        return f'unrecognized weapon metadata {subclass!r}/{slot!r}'

    # Trinkets, rings, necks and Miscellaneous non-armor items have no further
    # class capability restriction in the three rulesets above.
    return None


def can_equip(class_name: str, item: dict[str, Any]) -> bool:
    """Boolean convenience wrapper around :func:`equip_rejection`."""
    return equip_rejection(class_name, item) is None
