"""BiS-target-blok — community-BiS koblet på vores egne sim-tal (kd 27/12-26).

Kilde: wowtbc.gg's sim-baserede BiS-lister pr. spec, hentet maskinlæsbart
via deres Gatsby ``page-data.json`` (samme mønster som loot-tabellerne)
og opdateret natligt af :mod:`scripts.bis_sync` til ``data/bis_targets.json``.

Design: BiS-listen er community'ets MENING om målgearing; vores pipeline
har allerede sim-tal for de fleste af de items (poolen dækker dungeons +
T1-raids, og rækkerne bærer både simmede og Pawn-estimaterede tal).
``build_bis_targets`` joiner derfor hvert BiS-item mod spillerens egne
sim-rækker: ``our_delta``/``our_simmed`` er vor reel vurdering for lige
præcis den karakter, ``equipped`` afgøres mod armory-snapshottet, og
``dungeon``/``boss`` kommer fra loot-poolen — så panelet kan sige både
'hvad community'et sigter efter' og 'hvad det reelt giver DIG, og hvor
det dropper'.

Ærlighed: BiS-items uden for poolen (crafted, BoE) får
``our_delta=None`` og aldrig et opdigtet tal; non-drop-kilder (PvP,
quest) joines via deres egne rækker og bærer selv deres kilde-labels.
Enchant-navne vises som tekst uden link (wowtbc's enchant-id'er er
deres egen reference, ikke verificerbare wowhead-item-id'er).
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Iterable

from .publish import WOWHEAD_ITEM
from .score import _effective_delta

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_PATH = ROOT / 'data' / 'bis_targets.json'

# (class_name, spec_key) → wowtbc.gg bis-list slug. Alle 9 understøttede
# specs verificeret 27/12-26; feral-KAT hedder 'feral-dps-druid' (ikke
# 'feral-druid', som 404'er — deres tank-liste er en separat spec).
WOWTBC_BIS_SLUGS = {
    ('shaman', 'enhancement'): 'enhancement-shaman',
    ('warlock', 'affliction'): 'affliction-warlock',
    ('druid', 'feral'): 'feral-dps-druid',
    ('mage', 'arcane'): 'arcane-mage',
    ('warrior', 'fury'): 'fury-warrior',
    ('priest', 'shadow'): 'shadow-priest',
    ('hunter', 'beast mastery'): 'beast-mastery-hunter',
    ('paladin', 'retribution'): 'retribution-paladin',
    ('rogue', 'combat'): 'combat-rogue',
}

# wowtbc-slot → armory-slot (BisBeard SLOT_MAP-vokabular, equipment.py)
_ARMORY_SLOT = {
    'head': 'Head', 'neck': 'Neck', 'shoulder': 'Shoulders',
    'back': 'Back', 'chest': 'Chest', 'wrist': 'Wrists', 'hands': 'Hands',
    'waist': 'Waist', 'legs': 'Legs', 'feet': 'Feet',
    'finger 1': 'Finger 1', 'finger 2': 'Finger 2',
    'trinket 1': 'Trinket 1', 'trinket 2': 'Trinket 2',
    'weapon': 'Main Hand', 'ranged': 'Ranged',
}

_SLOT_LABELS = {
    'head': 'Head', 'neck': 'Neck', 'shoulder': 'Shoulder', 'back': 'Back',
    'chest': 'Chest', 'wrist': 'Wrist', 'hands': 'Hands', 'waist': 'Waist',
    'legs': 'Legs', 'feet': 'Feet', 'finger 1': 'Finger 1',
    'finger 2': 'Finger 2', 'trinket 1': 'Trinket 1',
    'trinket 2': 'Trinket 2', 'weapon': 'Weapon', 'ranged': 'Ranged',
}

# wowtbc-sektion → publiceret nøgle/label. t1 først: raids er den aktuelle
# indholdsphase, pre-raid er 'hvad du kan nå uden raid'.
_SECTIONS = (
    ('t1', 't1', 'Raid BiS (T1)'),
    ('pre-raid', 'pre_raid', 'Pre-raid'),
)
MAX_ALTERNATIVES = 4


def load_bis_targets(path: str | Path = DEFAULT_PATH) -> dict[str, Any]:
    """Læs data/bis_targets.json; manglende/øjeblikkelig fil = {} (UI skjuler)."""
    try:
        data = json.loads(Path(path).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _best_delta_index(
    rows: Iterable[dict[str, Any]],
) -> dict[tuple[str, int], dict[str, Any]]:
    """(player, item-id) → rækken med det bedste effektive delta.

    Random-suffix-BoE'er optræder med flere suffix-rækker på samme id —
    joinet må tage den bedste, ikke den første.
    """
    index: dict[tuple[str, int], dict[str, Any]] = {}
    for row in rows:
        player = str(row.get('player') or '')
        item_id = row.get('id', (row.get('item') or {}).get('id'))
        if not player or item_id is None:
            continue
        key = (player, int(item_id))
        previous = index.get(key)
        if previous is None or _effective_delta(row) > _effective_delta(previous):
            index[key] = row
    return index


def _drop_index(
    candidates: Iterable[dict[str, Any]] | None,
) -> dict[int, dict[str, Any]]:
    """item-id → loot-pool-kontekst ({dungeon, boss}) for kilde-attribution."""
    index: dict[int, dict[str, Any]] = {}
    for candidate in candidates or []:
        item_id = candidate.get('id')
        if item_id is None:
            continue
        index.setdefault(int(item_id), candidate)
    return index


def _equipped_snapshot(state: dict[str, Any]) -> tuple[set[int], dict[str, str]]:
    """(equippede item-id'er, armory-slot → item-navn) for spilleren."""
    equipped_ids: set[int] = set()
    slot_names: dict[str, str] = {}
    for entry in state.get('armory_equipment') or []:
        item = entry.get('item') or {}
        base_id = item.get('baseItemId')
        if not base_id:
            continue
        equipped_ids.add(int(base_id))
        armory_slot = str(entry.get('slot') or '').strip()
        if armory_slot and armory_slot not in slot_names:
            slot_names[armory_slot] = item.get('name', f'Item {base_id}')
    return equipped_ids, slot_names


def _bis_item(
    entry: dict[str, Any],
    slug: str,
    equipped_ids: set[int],
    delta_index: dict[tuple[str, int], dict[str, Any]],
    drop_index: dict[int, dict[str, Any]],
    items: Any,
) -> dict[str, Any]:
    item_id = int(entry['id'])
    meta = items.metadata_for(item_id) if items is not None else {}
    meta = meta or {}
    row = delta_index.get((slug, item_id))
    context = drop_index.get(item_id)
    public = {
        'id': item_id,
        'name': entry.get('name', f'Item {item_id}'),
        'wowhead_url': WOWHEAD_ITEM.format(id=item_id),
        'quality': meta.get('quality') or '',
        'bis': bool(entry.get('alternative') is False),
        'wowtbc_delta': entry.get('delta'),
        'equipped': item_id in equipped_ids,
        # Vor vurdering for DENNE karakter — None = uden for pool/prefilter
        # (crafted, BoE, quest eller filtreret af armor-præference).
        'our_delta': _effective_delta(row) if row is not None else None,
        'our_simmed': bool(row.get('simmed')) if row is not None else False,
        'dungeon': (context or {}).get('dungeon'),
        'boss': ((context or {}).get('boss') or '') or None,
    }
    return public


def build_bis_targets(
    states: Iterable[dict[str, Any]],
    rows: Iterable[dict[str, Any]] | None = None,
    candidates: Iterable[dict[str, Any]] | None = None,
    items: Any = None,
    catalog: dict[str, Any] | None = None,
    path: str | Path = DEFAULT_PATH,
) -> dict[str, dict[str, Any]]:
    """slug → BiS-payload for alle spillere med en kendt spec.

    ``catalog`` kan sendes med i tests (ellers læses DEFAULT_PATH).
    Returnerer {} for specs uden BiS-data — panelet skjules for dem.
    """
    catalog = catalog if catalog is not None else load_bis_targets(path)
    specs = catalog.get('specs') if isinstance(catalog, dict) else None
    if not specs:
        return {}
    delta_index = _best_delta_index(rows or [])
    drop_index = _drop_index(candidates)
    payload: dict[str, dict[str, Any]] = {}
    for state in states:
        config = state.get('config') or {}
        slug = config.get('slug')
        spec_data = WOWTBC_BIS_SLUGS.get(
            (config.get('class_name'), config.get('spec_key')))
        section_data = specs.get(spec_data) if spec_data else None
        if not slug or not section_data:
            continue  # ukendt spec: intet panel, aldrig opdigtet indhold
        equipped_ids, slot_names = _equipped_snapshot(state)
        sections = []
        for source_key, key, label in _SECTIONS:
            source = section_data.get(source_key) or {}
            gear = source.get('gear') or {}
            slots = []
            for wowtbc_slot, entries in gear.items():
                if not isinstance(entries, list) or not entries:
                    continue
                armory_slot = _ARMORY_SLOT.get(wowtbc_slot)
                primary = entries[0]
                # Første post er BiS; resten er allerede delta-rangerede
                # alternativer — behold de bedste MAX_ALTERNATIVES.
                alternatives = [
                    _bis_item(alt, slug, equipped_ids, delta_index,
                              drop_index, items)
                    for alt in entries[1:1 + MAX_ALTERNATIVES]
                    if isinstance(alt, dict) and alt.get('id')
                ]
                bis = _bis_item(primary, slug, equipped_ids,
                                delta_index, drop_index, items)
                bis['bis'] = True
                slots.append({
                    'slot': wowtbc_slot,
                    'label': _SLOT_LABELS.get(wowtbc_slot, wowtbc_slot),
                    'equipped_name': slot_names.get(armory_slot),
                    'enchant': (source.get('enchants') or {}).get(
                        wowtbc_slot, {}).get('name'),
                    'items': [bis] + alternatives,
                })
            if not slots:
                continue
            section = {'key': key, 'label': label, 'slots': slots}
            note = source.get('note')
            if isinstance(note, dict) and note.get('text'):
                section['note'] = note['text']
            sections.append(section)
        if not sections:
            continue
        payload[slug] = {
            'source': 'wowtbc.gg',
            'fetched_at': catalog.get('fetched_at'),
            'simmed': bool(section_data.get('simmed')),
            'sections': sections,
        }
    return payload


def bis_tooltip_ids(payload: dict[str, Any]) -> set[int]:
    """Alle BiS-item-id'er — til tooltip-databasen i cli.py."""
    ids: set[int] = set()
    for block in payload.values():
        for section in block.get('sections', []):
            for slot in section.get('slots', []):
                for item in slot.get('items', []):
                    if item.get('id'):
                        ids.add(int(item['id']))
    return ids
