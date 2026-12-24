"""Build the deterministic dungeon -> boss -> item loot pool.

Run with ``python3 -m lootplanner.loot``. Source responses and the gamedata
snapshot are cached below data/cache; a normal run is therefore offline and
uses the same pinned build every time. ``--refresh`` requests fresh sources,
falling back to a usable cached response when a server is unavailable.

WOWTBC supplies the broad datamined tables. ForeverChanges supplements them
with observed/classic drops. Their disagreement is not resolved by deleting
items: every rare/epic equipment ID in the union is checked against the
pinned wowsims/gamedata snapshot and retained. Source-only coverage on a
shared boss and disjoint boss attribution are logged and written to
loot_audit.json. Nether Wowhead is used only as an audit of the latter;
gamedata remains authoritative if Nether is unavailable or disagrees.
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass
import html
import json
import logging
from pathlib import Path
import re
import time
from typing import Iterable
import urllib.request


ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = ROOT / "data"
CACHE_DIR = DATA_DIR / "cache"
OUTPUT_FILE = DATA_DIR / "dungeon_loot.json"
GAMEDATA_BASE = "https://raw.githubusercontent.com/wowsims/gamedata/master"
WOWTBC_BASE = (
    "https://wowtbc.gg/page-data/warcraftforever/loot-tables/dungeons"
)
FOREVERCHANGES_BASE = "https://foreverchanges.pro/dungeons"
FOREVERCHANGES_RAID_BASE = "https://foreverchanges.pro/raids"
NETHER_BASE = "https://nether.wowhead.com/forever/tooltip/item"
USER_AGENT = "LootPlanner/1.0 (+https://github.com/wowsims/gamedata)"

# wowsims ItemSlot indices. Keys are the InventoryType strings in items.txt.
SLOT_MAP = {
    "head": 0,
    "neck": 1,
    "shoulders": 2,
    "back": 3,
    "chest": 4,
    "wrists": 5,
    "hands": 6,
    "waist": 7,
    "legs": 8,
    "feet": 9,
    "finger": 10,
    "trinket": 12,
    "main hand": 14,
    "one-hand": 14,
    "two-hand": 14,
    "off hand": 15,
    "shield": 15,
    "held in off hand": 15,
    "ranged": 16,
    "thrown": 16,
    "relic": 16,
}

# Sim-DB random suffix IDs, copied from the verified PawnScale table.
SUFFIX_IDS = {
    "of the Eagle": 12718, "of the Whale": 12719, "of the Owl": 12720,
    "of the Monkey": 12721, "of the Bear": 12722, "of the Gorilla": 12723,
    "of the Falcon": 12724, "of the Boar": 12725, "of the Wolf": 12726,
    "of the Tiger": 12727, "of Agility": 12728, "of Intellect": 12729,
    "of Spirit": 12730, "of Stamina": 12731, "of Strength": 12732,
    "of Power": 12733, "of Magic": 12734, "of Healing": 12735,
    "of Defense": 12736, "of Regeneration": 12737,
    "of Concentration": 12738, "of Eluding": 12739,
    "of Arcane Protection": 12740, "of Fire Protection": 12741,
    "of Frost Protection": 12742, "of Nature Protection": 12743,
    "of Shadow Protection": 12744, "of the Sorcerer": 12745,
    "of the Elder": 12746, "of the Channeler": 12747,
    "of the Physician": 12748, "of the Prophet": 12749,
    "of the Hierophant": 12750, "of the Bandit": 12751,
    "of the Beast": 12752, "of the Champion": 12753,
    "of the Defender": 12754, "of the Knight": 12755,
    "of Arcane Wrath": 12756, "of Fiery Wrath": 12757,
    "of Frozen Wrath": 12758, "of Holy Wrath": 12759,
    "of Nature's Wrath": 12760, "of Shadow Wrath": 12761,
}

STALE_ITEM_IDS = {12588, 13148, 13950, 14543}
QUALITY_RANK = {
    "poor": 0, "common": 1, "uncommon": 2, "rare": 3,
    "epic": 4, "legendary": 5, "artifact": 6,
}


@dataclass(frozen=True)
class DungeonSpec:
    name: str
    map_id: int
    wowtbc_slug: str
    foreverchanges_slug: str
    raid: bool = False
    players: int = 0


DUNGEONS = (
    DungeonSpec("Blackmaw Hold", 2974, "blackmaw-hold", "blackmaw-hold"),
    DungeonSpec("Blackrock Depths", 230, "blackrock-depths", "blackrock-depths"),
    DungeonSpec("Dire Maul East", 429, "dire-maul-east", "dire-maul-east"),
    DungeonSpec("Dire Maul North", 429, "dire-maul-north", "dire-maul-north"),
    DungeonSpec("Dire Maul West", 429, "dire-maul-west", "dire-maul-west"),
    DungeonSpec(
        "Lower Blackrock Spire", 229,
        "blackrock-spire-lower", "lower-blackrock-spire",
    ),
    DungeonSpec("Scholomance", 289, "scholomance", "scholomance"),
    DungeonSpec(
        "Shaper's Terrace", 3001, "shaper-s-terrace", "shapers-terrace",
    ),
    DungeonSpec("Stratholme (Live)", 329, "stratholme", "stratholme-main-gate"),
    DungeonSpec(
        "Stratholme (Undead)", 329,
        "stratholme", "stratholme-service-gate",
    ),
    DungeonSpec(
        "Sunken Temple", 109,
        "the-temple-of-atal-hakkar", "sunken-temple",
    ),
    DungeonSpec(
        "Upper Blackrock Spire", 229,
        "blackrock-spire-upper", "upper-blackrock-spire",
    ),
)

BOSS_ALIASES = {
    "Trash": "Trash mobs",
    "Kirtonos": "Kirtonos the Herald",
    "Ras Frostwhisperer": "Ras Frostwhisper",
    "Grand Crusader Dathrohan / Balnazzar": "Balnazzar",
    "Tor'Rel": "Ravasaur Hunters",
    "Sothon and Jarien's Heirlooms": "Jarien and Sothos",
    "Tribute": "Gordok Tribute",
    "Chest of The Seven": "The Seven",
}

STRATHOLME_LIVE = {
    "Hearthsinger Forresten", "Timmy the Cruel", "Cannon Master Willey",
    "Malor the Zealous", "Archivist Galford", "Balnazzar",
    "Postmaster Malown", "Skul", "The Unforgiven", "Balzaphon",
    "Jarien and Sothos", "Crimson Hammersmith", "Ezra Grimm",
}
STRATHOLME_UNDEAD = {
    "Stonespine", "Baroness Anastari", "Nerub'enkan", "Maleki the Pallid",
    "Magistrate Barthilas", "Ramstein the Gorger", "Baron Rivendare",
    "Black Guard Swordsmith",
}
STRATHOLME_SIDES = {
    **{boss: "Stratholme (Live)" for boss in STRATHOLME_LIVE},
    **{boss: "Stratholme (Undead)" for boss in STRATHOLME_UNDEAD},
}

# MapID alone cannot partition wings. These tables also cover encounters that
# have no source loot rows, so they can be retained with an empty item list.
DIRE_MAUL_PARTITION = {
    **{boss: "Dire Maul East" for boss in {
        "Zevrim Thornhoof", "Hydrospawn", "Lethtendris",
        "Alzzin the Wildshaper", "Pusillin", "Isalien",
    }},
    **{boss: "Dire Maul West" for boss in {
        "Illyanna Ravenoak", "Magister Kalendris", "Immol'thar",
        "Tendris Warpwood", "Prince Tortheldrin", "Lord Hel'nurath", "Tsu'zee",
    }},
    **{boss: "Dire Maul North" for boss in {
        "Guard Mol'dar", "Stomper Kreeg", "Guard Fengus", "Guard Slip'kik",
        "Captain Kromcrush", "Cho'Rush the Observer", "King Gordok",
    }},
}
BLACKROCK_SPIRE_PARTITION = {
    **{boss: "Lower Blackrock Spire" for boss in {
        "Highlord Omokk", "Shadow Hunter Vosh'gajin", "War Master Voone",
        "Mother Smolderweb", "Urok Doomhowl", "Quartermaster Zigris",
        "Gizrul the Slavener", "Halycon", "Overlord Wyrmthalak", "Mor Grayhoof",
    }},
    **{boss: "Upper Blackrock Spire" for boss in {
        "Pyroguard Emberseer", "Warchief Rend Blackhand", "The Beast",
        "General Drakkisath", "Lord Valthalak",
    }},
}
SHARED_MAP_PARTITIONS = {
    329: STRATHOLME_SIDES,
    429: DIRE_MAUL_PARTITION,
    229: BLACKROCK_SPIRE_PARTITION,
}


def canonical_boss(name: str) -> str:
    name = re.sub(r"\s+", " ", html.unescape(name)).strip()
    if name.startswith("Ring of Law: "):
        name = name.removeprefix("Ring of Law: ")
    return BOSS_ALIASES.get(name, name)


def suffixes_for(name: str) -> list[int]:
    return [
        suffix_id for suffix, suffix_id in SUFFIX_IDS.items()
        if name.endswith(" " + suffix)
    ]


def fetch_bytes(url: str, destination: Path, refresh: bool = False) -> bytes:
    """Return a cached response, or atomically refresh it with stale fallback."""
    if destination.exists() and destination.stat().st_size and not refresh:
        return destination.read_bytes()
    destination.parent.mkdir(parents=True, exist_ok=True)
    request = urllib.request.Request(
        url, headers={"User-Agent": USER_AGENT, "Accept": "*/*"},
    )
    last_error: Exception | None = None
    for attempt in range(3):
        try:
            with urllib.request.urlopen(request, timeout=60) as response:
                payload = response.read()
            if not payload:
                raise ValueError(f"empty response: {url}")
            temporary = destination.with_name(destination.name + ".tmp")
            temporary.write_bytes(payload)
            temporary.replace(destination)
            return payload
        except Exception as error:  # network and HTTP errors use the same fallback
            last_error = error
            if attempt < 2:
                time.sleep(1 + attempt)
    if destination.exists() and destination.stat().st_size:
        logging.warning("%s failed (%s); using cached %s", url, last_error, destination)
        return destination.read_bytes()
    raise RuntimeError(f"cannot fetch {url}: {last_error}")


def fetch_text(url: str, destination: Path, refresh: bool = False) -> str:
    return fetch_bytes(url, destination, refresh).decode("utf-8")


def cards(text: str) -> Iterable[tuple[int, str, list[str]]]:
    for card in text.split("=======\n"):
        lines = card.strip().splitlines()
        if not lines:
            continue
        match = re.match(r"^(\d+)\s*(.*)$", lines[0])
        if match:
            yield int(match.group(1)), match.group(2).strip(), lines[1:]


def field(lines: list[str], name: str) -> str | None:
    prefix = name + " "
    return next(
        (line[len(prefix):].strip() for line in lines if line.startswith(prefix)),
        None,
    )


def parse_items(text: str) -> dict[int, dict]:
    items = {}
    for item_id, name, lines in cards(text):
        item_line = field(lines, "item")
        if not item_line:
            continue
        parts = [part.strip() for part in item_line.split(",")]
        if len(parts) < 3:
            continue
        quality, slot = parts[0].lower(), parts[-1].lower()
        items[item_id] = {
            "id": item_id, "name": name, "quality": quality, "slot": slot,
        }
    if not items:
        raise ValueError("gamedata items.txt contained no item cards")
    return items


def parse_maps(text: str) -> dict[int, str]:
    maps = {}
    for map_id, _, lines in cards(text):
        name = field(lines, "MapName_lang")
        if name:
            maps[map_id] = name
    return maps


def parse_encounters(text: str) -> list[dict]:
    encounters = []
    for encounter_id, _, lines in cards(text):
        map_id, name = field(lines, "MapID"), field(lines, "Name_lang")
        if map_id and name:
            encounters.append({
                "id": encounter_id, "map_id": int(map_id), "name": name,
                "order": int(field(lines, "OrderIndex") or 0),
            })
    return encounters


def load_gamedata(cache_dir: Path, refresh: bool) -> tuple[dict, dict, dict, list]:
    gamedata_dir = cache_dir / "gamedata"
    state_text = fetch_text(
        GAMEDATA_BASE + "/state.json", gamedata_dir / "state.json", refresh,
    )
    state = json.loads(state_text)
    if not re.fullmatch(r"\d+\.\d+\.\d+\.\d+", state.get("version", "")):
        raise ValueError(f"invalid gamedata version in state.json: {state!r}")
    if type(state.get("build")) is not int or state["build"] <= 0:
        raise ValueError(f"invalid gamedata build in state.json: {state!r}")
    files = {}
    for name in ("Map.txt", "DungeonEncounter.txt", "items.txt"):
        files[name] = fetch_text(
            f"{GAMEDATA_BASE}/{'tables' if name != 'items.txt' else 'items'}/{name}",
            gamedata_dir / name,
            refresh,
        )
    maps = parse_maps(files["Map.txt"])
    encounters = parse_encounters(files["DungeonEncounter.txt"])
    items = parse_items(files["items.txt"])
    missing_maps = sorted({spec.map_id for spec in DUNGEONS} - maps.keys())
    if missing_maps:
        raise ValueError(f"pinned gamedata is missing map IDs: {missing_maps}")
    logging.info(
        "Pinned gamedata build %s (%s): %d items, %d encounters",
        state["version"], state.get("date", "unknown date"), len(items), len(encounters),
    )
    return state, maps, items, encounters


# Raids (siden tier-open 9/12-2026): samme WOWTBC-format (loot[0].bosses),
# men ingen ForeverChanges-supplement og ingen encounter-metadata —
# WOWTBC leverer boss-navnene direkte, og raid-loot er opdagelsesbaseret
# (Forever skjuler item-stats til første drop), saa partielle tabeller er
# forventede. foreverchanges_slug=None springer supplement-kilden over.
RAIDS = (
    DungeonSpec("Barrow Deeps", 0, "barrow-deeps", "barrow-deeps", raid=True, players=10),
    DungeonSpec("Hyjal Summit", 0, "hyjal-summit", "hyjal-summit", raid=True, players=20),
    DungeonSpec("Onyxia's Lair", 0, "onyxia-s-lair", None, raid=True, players=40),
)

ALL_INSTANCES = DUNGEONS + RAIDS

WOWTBC_RAID_BASE = (
    "https://wowtbc.gg/page-data/warcraftforever/loot-tables/raids"
)


def parse_wowtbc(text: str) -> dict[str, set[int]]:
    context = json.loads(text)["result"]["pageContext"]
    loot = context["loot"]
    if len(loot) != 1:
        raise ValueError(f"expected one WOWTBC loot object, got {len(loot)}")
    result: dict[str, set[int]] = {}
    for boss in loot[0]["bosses"]:
        result.setdefault(boss["name"], set()).update(int(i) for i in boss["items"])
    return result


def clean_html(value: str) -> str:
    return html.unescape(re.sub(r"<[^>]+>", "", value)).replace("<!-- -->", "").strip()


def parse_foreverchanges(text: str) -> dict[str, set[int]]:
    sections = re.findall(
        r"<section\b[^>]*class=[\"'][^\"']*\blb-boss\b[^\"']*[\"'][^>]*>"
        r".*?</section>",
        text,
        re.DOTALL,
    )
    result: dict[str, set[int]] = {}
    for section in sections:
        heading = re.search(r"<h2[^>]*>(.*?)</h2>", section, re.DOTALL)
        if not heading:
            continue
        boss = clean_html(heading.group(1))
        ids = {
            int(match.group(1)) for match in re.finditer(
                r"<a\b[^>]*href=[\"']/item/(\d+)(?:/[^\"']*)?[\"'][^>]*>",
                section,
                re.DOTALL,
            )
        }
        result.setdefault(boss, set()).update(ids)
    if not result:
        raise ValueError("ForeverChanges page contained no lb-boss sections")
    return result


def normalized_rows(rows: dict[str, set[int]]) -> dict[str, set[int]]:
    normalized: dict[str, set[int]] = {}
    for boss, item_ids in rows.items():
        normalized.setdefault(canonical_boss(boss), set()).update(item_ids)
    return normalized


def select_wowtbc_rows(spec: DungeonSpec, rows: dict[str, set[int]]) -> dict[str, set[int]]:
    if spec.map_id != 329:
        return normalized_rows(rows)
    selected: dict[str, set[int]] = {}
    for source_boss, item_ids in rows.items():
        boss = canonical_boss(source_boss)
        if boss == "Trash mobs" or STRATHOLME_SIDES.get(boss) == spec.name:
            selected.setdefault(boss, set()).update(item_ids)
        elif boss not in STRATHOLME_SIDES:
            raise ValueError(f"unpartitioned Stratholme boss {source_boss!r}")
    return selected


def encounter_names(spec: DungeonSpec, encounters: list[dict]) -> tuple[set[str], list[str]]:
    names, unassigned = set(), []
    partition = SHARED_MAP_PARTITIONS.get(spec.map_id)
    for encounter in encounters:
        if encounter["map_id"] != spec.map_id:
            continue
        boss = canonical_boss(encounter["name"])
        if partition is not None and partition.get(boss) != spec.name:
            if boss not in partition:
                unassigned.append(boss)
            continue
        names.add(boss)
    return names, sorted(set(unassigned))


def load_sources(
    cache_dir: Path, refresh: bool, encounters: list[dict],
) -> dict:
    sources = {"wowtbc": {}, "foreverchanges": {}}
    encounter_metadata = {}
    for spec in ALL_INSTANCES:
        base = WOWTBC_RAID_BASE if spec.raid else WOWTBC_BASE
        wowtbc_text = fetch_text(
            f"{base}/{spec.wowtbc_slug}/page-data.json",
            cache_dir / ("wowtbc-raids" if spec.raid else "wowtbc") / f"{spec.wowtbc_slug}.json",
            refresh,
        )
        sources["wowtbc"][spec.name] = select_wowtbc_rows(
            spec, parse_wowtbc(wowtbc_text),
        )
        if spec.foreverchanges_slug is None:
            sources["foreverchanges"][spec.name] = {}
        else:
            fc_base = FOREVERCHANGES_RAID_BASE if spec.raid else FOREVERCHANGES_BASE
            foreverchanges_text = fetch_text(
                f"{fc_base}/{spec.foreverchanges_slug}",
                cache_dir / ("foreverchanges-raids" if spec.raid else "foreverchanges") / f"{spec.foreverchanges_slug}.html",
                refresh,
            )
            sources["foreverchanges"][spec.name] = normalized_rows(
                parse_foreverchanges(foreverchanges_text),
            )
            if spec.raid:
                # FC markerer u-attribuerede raid-drops under en pseudo-boss;
                # WOWTBC har allerede attribueret dem til konkrete bosser.
                sources["foreverchanges"][spec.name].pop("Boss not known yet", None)
        if spec.raid:
            encounter_metadata[spec.name] = {"names": set(), "unassigned": []}
            continue
        names, unassigned = encounter_names(spec, encounters)
        encounter_metadata[spec.name] = {
            "names": names, "unassigned": unassigned,
        }
        if unassigned:
            logging.warning(
                "%s: encounters without a controlled wing partition: %s",
                spec.name, ", ".join(unassigned),
            )
    sources["encounters"] = encounter_metadata
    return sources


def filter_rows(
    sources: dict, items: dict[int, dict],
) -> tuple[dict, dict]:
    filtered = {"wowtbc": {}, "foreverchanges": {}}
    excluded = {}
    for source in ("wowtbc", "foreverchanges"):
        for spec in ALL_INSTANCES:
            filtered[source][spec.name] = {}
            for boss, item_ids in sources[source][spec.name].items():
                valid = set()
                for item_id in item_ids:
                    item = items.get(item_id)
                    if item_id in STALE_ITEM_IDS:
                        excluded[str(item_id)] = "stale Classic ID absent from current build"
                    elif not item:
                        excluded[str(item_id)] = "absent from pinned gamedata"
                    elif item["quality"] not in {"rare", "epic"}:
                        excluded[str(item_id)] = f"quality {item['quality']}"
                    elif item["slot"] not in SLOT_MAP:
                        excluded[str(item_id)] = f"non-equipment slot {item['slot']}"
                    else:
                        valid.add(item_id)
                filtered[source][spec.name][boss] = valid
    return filtered, excluded


def audit_conflicts(
    filtered: dict, cache_dir: Path, refresh: bool,
) -> dict:
    """Log disagreements and retain the union; absence alone is not deletion."""
    coverage: list[dict] = []
    placement: list[dict] = []
    for spec in DUNGEONS:
        wowtbc = filtered["wowtbc"][spec.name]
        foreverchanges = filtered["foreverchanges"][spec.name]
        for boss in sorted(wowtbc.keys() & foreverchanges.keys()):
            only_wowtbc = wowtbc[boss] - foreverchanges[boss]
            only_foreverchanges = foreverchanges[boss] - wowtbc[boss]
            if only_wowtbc or only_foreverchanges:
                coverage.append({
                    "dungeon": spec.name, "boss": boss,
                    "only_wowtbc": sorted(only_wowtbc),
                    "only_foreverchanges": sorted(only_foreverchanges),
                })
                logging.warning(
                    "Source conflict %s / %s: WOWTBC-only=%d, "
                    "ForeverChanges-only=%d; keeping gamedata-validated union",
                    spec.name, boss, len(only_wowtbc), len(only_foreverchanges),
                )
        wowtbc_locations: dict[int, set[str]] = {}
        foreverchanges_locations: dict[int, set[str]] = {}
        for boss, ids in wowtbc.items():
            for item_id in ids:
                wowtbc_locations.setdefault(item_id, set()).add(boss)
        for boss, ids in foreverchanges.items():
            for item_id in ids:
                foreverchanges_locations.setdefault(item_id, set()).add(boss)
        for item_id in sorted(wowtbc_locations.keys() & foreverchanges_locations.keys()):
            wowtbc_bosses = wowtbc_locations[item_id]
            foreverchanges_bosses = foreverchanges_locations[item_id]
            if wowtbc_bosses.isdisjoint(foreverchanges_bosses):
                placement.append({
                    "dungeon": spec.name, "item_id": item_id,
                    "wowtbc_bosses": sorted(wowtbc_bosses),
                    "foreverchanges_bosses": sorted(foreverchanges_bosses),
                })
                logging.warning(
                    "Boss attribution conflict for item %d in %s: %s vs %s; "
                    "keeping both gamedata-validated rows",
                    item_id, spec.name, sorted(wowtbc_bosses),
                    sorted(foreverchanges_bosses),
                )

    # Nether is an audit fallback, never a filter. Only direct placement
    # conflicts need tooltip requests; all rows already passed gamedata checks.
    for conflict in placement:
        item_id = conflict["item_id"]
        try:
            payload = json.loads(fetch_text(
                f"{NETHER_BASE}/{item_id}",
                cache_dir / "nether" / f"{item_id}.json",
                refresh,
            ))
            conflict["nether"] = {
                "status": "ok", "name": payload.get("name"),
                "quality": payload.get("quality"),
            }
        except (RuntimeError, ValueError, json.JSONDecodeError) as error:
            logging.warning("Nether audit unavailable for item %d: %s", item_id, error)
            conflict["nether"] = {"status": "unavailable"}
    return {
        "policy": (
            "Keep the gamedata-validated union. Shared-boss source-exclusive "
            "rows are coverage differences; disjoint attribution is audited "
            "with Nether but never resolved by deleting a valid row."
        ),
        "coverage_differences": coverage,
        "placement_conflicts": placement,
    }


def emit_loot(filtered: dict, encounters: dict, items: dict[int, dict]) -> list[dict]:
    output = []
    for spec in ALL_INSTANCES:
        wowtbc = filtered["wowtbc"][spec.name]
        foreverchanges = filtered["foreverchanges"][spec.name]
        sourced_bosses = {
            boss for source in (wowtbc, foreverchanges)
            for boss, ids in source.items() if ids
        }
        boss_names = sorted(sourced_bosses | encounters[spec.name]["names"])
        bosses = []
        for boss in boss_names:
            item_ids = sorted(wowtbc.get(boss, set()) | foreverchanges.get(boss, set()))
            bosses.append({
                "boss": boss,
                "items": [
                    {
                        "id": item_id,
                        "name": items[item_id]["name"],
                        "slot": items[item_id]["slot"],
                        "quality": items[item_id]["quality"],
                        "suffixes": suffixes_for(items[item_id]["name"]),
                    }
                    for item_id in item_ids
                ],
            })
        entry = {"dungeon": spec.name, "map_id": spec.map_id, "bosses": bosses}
        if spec.raid:
            entry["raid"] = True
            entry["players"] = spec.players
        output.append(entry)
    return output


def write_json(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(
        json.dumps(value, indent=2, ensure_ascii=False) + "\n", encoding="utf-8",
    )
    temporary.replace(path)


def build_loot(cache_dir: Path = CACHE_DIR, refresh: bool = False) -> list[dict]:
    state, _, items, encounter_rows = load_gamedata(cache_dir, refresh)
    sources = load_sources(cache_dir, refresh, encounter_rows)
    filtered, excluded = filter_rows(sources, items)
    output = emit_loot(filtered, sources["encounters"], items)
    distinct_items = {
        item["id"] for dungeon in output for boss in dungeon["bosses"]
        for item in boss["items"]
    }
    if len(output) != len(ALL_INSTANCES) or not 500 <= len(distinct_items) < 1600:
        raise ValueError(
            f"loot sanity guard failed: {len(output)} instances, "
            f"{len(distinct_items)} distinct items",
        )
    audit = audit_conflicts(filtered, cache_dir, refresh)
    audit.update({
        "gamedata_build": state["version"],
        "distinct_items": len(distinct_items),
        "unassigned_encounters": {
            spec.name: sources["encounters"][spec.name]["unassigned"]
            for spec in DUNGEONS
            if sources["encounters"][spec.name]["unassigned"]
        },
        "excluded_items": dict(sorted(excluded.items())),
    })
    write_json(OUTPUT_FILE, output)
    write_json(cache_dir / "loot_audit.json", audit)
    logging.info(
        "Wrote %s: %d dungeon views, %d distinct items, "
        "%d boss-coverage differences, %d placement conflicts",
        OUTPUT_FILE, len(output), len(distinct_items),
        len(audit["coverage_differences"]), len(audit["placement_conflicts"]),
    )
    return output


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--refresh", action="store_true",
        help="refresh cached sources; fall back to cache on fetch failure",
    )
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    build_loot(refresh=args.refresh)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
