"""Dynamic groups: ad-hoc grupper (pugs) uden hand-tuned characters.json.

En gruppe er 1-5 armory-navne. Main-gruppens karakterer genbruger deres
hand-tuned entries VERBATIM (presets, sanity-tal, armor-noter); ukendte
navne syntetiseres fra armory-data + klasse-defaults:

- klasse skal vaere understoettet (shaman/warlock/druid — de klasser vi
  HAR en porteret rotation/APL til; alt andet afvises aeaeligt)
- spec skal matche preset'ens spec (Wrack-leksen: en resto-druid med
  feral-APL simmer lydlst affald — traepoint-taelingen er porten)
- sanity auto-kalibreres: foerste koersel maaler baseline, post-regen
  skriver threshold (baseline x AUTO_SANITY_FACTOR) i gruppens config
  saa næste koersel er vagtet

Gruppe-data: data/groups/<id>/config.json + meta.json; planner output i
www/g/<id>/planner.json (offentligt serviceret — kds valg A, 24/12-26).
"""

from __future__ import annotations

import json
import secrets
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError

from .armory import fetch_character

ROOT = Path(__file__).resolve().parents[1]
GROUPS_DIR = ROOT / "data" / "groups"
WWW_GROUPS = ROOT / "www" / "g"
MAIN_CONFIG = ROOT / "characters.json"
MAX_GROUP = 5
# Grupper koerer med SAMME iterations-tal som nightly (15000): sim-cachen er
# iterations-keyed (cache-iterations-N.db), saa 15k genbruger nightly-cachen
# direkte — en gruppe af main-karakterer regenererer paa sekunder i stedet for
# en halv time. Pugs uden cache koster det samme uanset tal.
GROUP_ITERATIONS = 15000
# Auto-kalibreret sanity: maalt baseline x faktor = næste runs minimum.
# Raumt slid (APL/gear-aendringer fanges af koeberen selv), men stramt
# nok til at fange Wrack-klassens lydlse rotations-uheld.
AUTO_SANITY_FACTOR = 0.5

# De (klasse, spec)-kombinationer vi har en porteret, verificeret APL til.
# tree = armory-talenttrae-id/navn-substring der skal vaere spillerens hovedtrae.
SUPPORTED_SPECS: dict[str, dict[str, str]] = {
    "shaman": {
        "preset_file": "presets/shaman_enhancement.json",
        "wowsims_spec": "shaman/enhancement",
        "spec": "Enhancement",
        "tree": "enhancement",
    },
    "warlock": {
        "preset_file": "presets/warlock_dps.json",
        "wowsims_spec": "warlock/dps",
        "spec": "Affliction",
        "tree": "affliction",
    },
    "druid": {
        "preset_file": "presets/druid_feralcat.json",
        "wowsims_spec": "druid/feralcat",
        "spec": "Feral",
        "tree": "feral",
    },
    "mage": {
        "preset_file": "presets/mage_arcane.json",
        "wowsims_spec": "mage/dps",
        "spec": "Arcane",
        "tree": "arcane",
    },
    "warrior": {
        "preset_file": "presets/warrior_fury.json",
        "wowsims_spec": "warrior/fury",
        "spec": "Fury",
        "tree": "fury",
    },
    "priest": {
        "preset_file": "presets/priest_shadow.json",
        "wowsims_spec": "priest/dps",
        "spec": "Shadow",
        "tree": "shadow",
    },
    "hunter": {
        "preset_file": "presets/hunter_bm.json",
        "wowsims_spec": "hunter/dps",
        "spec": "Beast Mastery",
        "tree": "beast mastery",
    },
    "paladin": {
        "preset_file": "presets/paladin_ret.json",
        "wowsims_spec": "paladin/retribution",
        "spec": "Retribution",
        "tree": "retribution",
    },
    "rogue": {
        "preset_file": "presets/rogue_combat.json",
        "wowsims_spec": "rogue/dps",
        "spec": "Combat",
        "tree": "combat",
    },
}


class GroupError(ValueError):
    """Brugervenlig fejl (4xx i API'et) — ærlig grund, ingen interne detaljer.

    ``code`` er den maskinlæsbare fejlkode (token-spec §3a): frontend
    switcher på koden, aldrig på fejlteksten — teksten kan oversættes,
    koden er kontrakten.
    """

    def __init__(self, message: str, code: str = "invalid_input"):
        super().__init__(message)
        self.code = code


def _main_characters() -> dict[str, dict[str, Any]]:
    cfg = json.loads(MAIN_CONFIG.read_text(encoding="utf-8"))
    index: dict[str, dict[str, Any]] = {}
    for c in cfg["characters"]:
        # Alle identifikatorer: slug, armory-slug og displaynavn.
        for key in (c.get("slug", ""), c.get("armory_slug", ""), c.get("name", "")):
            if key:
                index[key.lower()] = c
    return index


def _armory_slug(name: str) -> str:
    """Display-navn → armory-slug: 'Dr Muerta' → 'dr-muerta'."""
    return name.strip().lower().replace(" ", "-")


def _primary_tree(talents: list[dict[str, Any]]) -> str:
    """Armory-talenter → hovedtrae-navn (hoejeste point-tal)."""
    best_name, best_points = "", -1
    for tree in talents or []:
        pts = sum(int(t.get("rank", 0)) for t in tree.get("talents") or [])
        if pts > best_points:
            best_name, best_points = tree.get("name", ""), pts
    return best_name


def preview_character(name: str) -> dict[str, Any]:
    """Navne-opslag uden sideeffekter: vis kandidaten FOER gruppen bygges.

    Bruges af UI'ets Add character-flow: 'ramte jeg det rigtige navn?'
    Returnerer klasse/race/level/spec + understøttelses-status — samme
    regler som resolve_character, men intet skrives.
    """
    name = (name or "").strip()
    if not name:
        raise GroupError("Empty character name", "invalid_input")
    if "/" in name:
        raise GroupError("Use the character name only, without region",
                         "invalid_input")
    slug = f"eu/{_armory_slug(name)}"

    main = _main_characters()
    main_entry = main.get(name.lower()) or main.get(slug.lower())
    if main_entry is not None:
        return {
            "slug": slug, "name": main_entry["name"], "class": main_entry["class"],
            "race": main_entry.get("race", ""), "level": 60,
            "spec": main_entry.get("spec", ""),
            "supported": True, "main": True,
        }

    try:
        data = fetch_character("eu", _armory_slug(name))
    except HTTPError as exc:
        if exc.code in (404, 502):
            raise GroupError(f"Character {name!r} not found on the armory",
                             "character_not_found") from exc
        if 400 <= exc.code < 500:
            # BisBeard svarer 400 + 'Enter a character name of 2–80 characters'
            # paa ENKELTORDS-navne den ikke kender (fund 1/1-2027: 'Baron',
            # 'Nobody' → 400, 'nobody-x' → 502). For os er ethvert 4xx paa et
            # opslag 'ikke fundet' — aldrig 'armory er nede'.
            raise GroupError(f"Character {name!r} not found on the armory",
                             "character_not_found") from exc
        raise GroupError("The armory is unavailable right now — try again shortly",
                         "armory_unavailable") from exc
    except URLError as exc:
        raise GroupError("The armory is unreachable — try again shortly",
                         "armory_unavailable") from exc
    if not data or not data.get("equipment"):
        raise GroupError(f"Character {name!r} not found on the armory",
                         "character_not_found")

    class_name = str(data.get("className", "")).strip()
    key = class_name.lower()
    spec_def = SUPPORTED_SPECS.get(key)
    tree = _primary_tree(data.get("talents") or []).lower()
    return {
        "slug": slug,
        "name": str(data.get("name", name)),
        "class": class_name,
        "race": str(data.get("race", "")),
        "level": int(data.get("level") or 60),
        "spec": tree.title() or "Unknown",
        "supported": bool(spec_def and spec_def["tree"] in tree),
        "main": False,
        "reason": "" if (spec_def and spec_def["tree"] in tree) else (
            f"Only {spec_def['spec']} {class_name} is supported"
            if spec_def else
            f"Only {', '.join(s.title() for s in SUPPORTED_SPECS)} are supported so far"),
    }


def resolve_character(name: str) -> dict[str, Any]:
    """Armory-navn → pipeline-karakter-entry (main-preset genbruges hvis muligt)."""
    name = (name or "").strip()
    if not name:
        raise GroupError("Empty character name", "invalid_input")
    if "/" in name:
        raise GroupError("Use the character name only, without region",
                         "invalid_input")
    slug = f"eu/{_armory_slug(name)}"

    main = _main_characters()
    main_entry = main.get(name.lower()) or main.get(slug.lower())
    if main_entry is not None:
        # Genbrug main-entry VERBATIM: preset, sanity-tal og armor-noter er
        # hand-tuned og goer alle futures runs stabile.
        entry = json.loads(json.dumps(main_entry))
        entry["_main"] = True
        return entry

    try:
        data = fetch_character("eu", _armory_slug(name))
    except HTTPError as exc:
        # BisBeard svarer 502 paa ukendte navne — brugeren skal aldrig se en traceback.
        if exc.code in (404, 502):
            raise GroupError(
                f"Character {name!r} not found on the armory",
                "character_not_found") from exc
        if 400 <= exc.code < 500:
            # Enkeltords-navne BisBeard ikke kender → 400 (se preview_character).
            raise GroupError(
                f"Character {name!r} not found on the armory",
                "character_not_found") from exc
        raise GroupError(
            "The armory is unavailable right now — try again shortly",
            "armory_unavailable") from exc
    except URLError as exc:
        raise GroupError(
            "The armory is unreachable — try again shortly",
            "armory_unavailable") from exc
    if not data or not data.get("equipment"):
        raise GroupError(f"Character {name!r} not found on the armory",
                         "character_not_found")
    class_name = str(data.get("className", "")).strip()
    key = class_name.lower()
    if key not in SUPPORTED_SPECS:
        raise GroupError(
            f"{name} is a {class_name} — only "
            f"{', '.join(s.title() for s in SUPPORTED_SPECS)} "
            "are supported so far",
            "unsupported_spec")
    tree = _primary_tree(data.get("talents") or []).lower()
    spec_def = SUPPORTED_SPECS[key]
    if spec_def["tree"] not in tree:
        raise GroupError(
            f"{name} is a {tree.title()} {class_name} — only "
            f"{spec_def['spec']} {class_name} is supported",
            "unsupported_spec")

    return {
        "slug": slug,
        "name": str(data.get("name", name)),
        "class": class_name,
        "spec": spec_def["spec"],
        "wowsims_spec": spec_def["wowsims_spec"],
        "race": str(data.get("race", "")),
        "preset_file": spec_def["preset_file"],
        "sanity": {},  # auto-kalibreres efter foerste koersel
        "notes": "Dynamic pug entry (auto-configured from armory)",
        "_main": False,
    }


def create_group(names: list[str]) -> dict[str, Any]:
    """Navne-liste → gruppe med config; returnerer meta inkl. delt URL."""
    if not names:
        raise GroupError("A group needs at least 1 character", "invalid_input")
    if len(names) > MAX_GROUP:
        raise GroupError(f"A group can have at most {MAX_GROUP} characters",
                         "invalid_input")

    seen: set[str] = set()
    entries: list[dict[str, Any]] = []
    for name in names:
        entry = resolve_character(name)
        if entry["slug"].lower() in seen:
            raise GroupError(f"{entry['name']} is already in the group",
                             "invalid_input")
        seen.add(entry["slug"].lower())
        entries.append(entry)

    group_id = secrets.token_hex(3)  # 6 tegn, ikke-gaetbar for share-links
    gdir = GROUPS_DIR / group_id
    gdir.mkdir(parents=True, exist_ok=True)

    config = {
        "characters": [
            {**e, "preset_file": str((ROOT / e["preset_file"]).resolve())}
            for e in entries
        ],
        "group": {
            "badge_threshold_dps": 15,
            "alert_threshold_dps": 15,
            "iterations": GROUP_ITERATIONS,
        },
    }
    (gdir / "config.json").write_text(
        json.dumps(config, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    meta = {
        "id": group_id,
        "chars": [e["slug"] for e in entries],
    }
    (gdir / "meta.json").write_text(
        json.dumps(meta, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    (WWW_GROUPS / group_id).mkdir(parents=True, exist_ok=True)
    return {
        "id": group_id,
        "url": f"/g/{group_id}/",
        "chars": meta["chars"],
    }


def group_dir(group_id: str) -> Path:
    if not group_id or not group_id.isalnum():
        raise GroupError("Invalid group id")
    return GROUPS_DIR / group_id


def auto_calibrate_sanity(group_id: str) -> int:
    """Post-regen: maalt baseline → sanity-taerskel i gruppens config.

    Laeser www/g/<id>/planner.json og skriver baseline_dps_min =
    baseline x AUTO_SANITY_FACTOR for alle dynamiske karakterer uden
    eksisterende taerskel. Main-karakterer røres ikke (deres tal er
    hand-kalibreret). Returnerer antal opdaterede karakterer.
    """
    gdir = group_dir(group_id)
    config_path = gdir / "config.json"
    planner_path = WWW_GROUPS / group_id / "planner.json"
    if not config_path.exists() or not planner_path.exists():
        return 0
    config = json.loads(config_path.read_text(encoding="utf-8"))
    planner = json.loads(planner_path.read_text(encoding="utf-8"))
    baselines = {c["slug"]: c.get("baseline_dps") for c in planner.get("characters", [])}
    updated = 0
    for entry in config["characters"]:
        if entry.get("_main"):
            continue
        baseline = baselines.get(entry["slug"])
        if baseline is None:
            continue
        sanity = entry.setdefault("sanity", {})
        if sanity.get("baseline_dps_min") is None:
            sanity["baseline_dps_min"] = round(float(baseline) * AUTO_SANITY_FACTOR, 1)
            updated += 1
    if updated:
        config_path.write_text(
            json.dumps(config, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return updated
