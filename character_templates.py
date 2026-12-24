#!/usr/bin/env python3
"""LootPlanner character templates — empirically verificeret talentsString-mekanik
for Warlock (Affliction) og Druid (Feral Cat) i WoW Forever, generaliseret fra
/opt/pawnscale/pawnscale_job.py (Enhancement Shaman).

Kilde for feltorden (EMPIRISK verificeret, ikke gaettet):
  * proto/warlock.proto + proto/druid.proto i github.com/wowsims/forever
    (message WarlockTalents / DruidTalents, "DO NOT REMOVE THE COMMENTS /
    BEGIN GENERATED" — feltorden = talentsString-cifreorden).
  * Krydsverificeret mod repoets egne presets:
      - ui/specs/warlock/dps/builds/aff_wrack.build.json har talentsString
        '25500020135201351-0050203001-05' = AFFLICTION 35 paa proto-felterne
        1-17 i prcis proto-orden (Dr Muertas build), Demonology 11 paa felterne
        18-27, Destruction 5 paa felterne 37-38.
      - ui/specs/druid/feralcat/presets.ts: '050021-53200032123012125001-055'
        hvor restauration-segmentet '055' = natures_focus/heart_of_the_wild/
        naturalist i proto-orden (Heart of the Wild 5/5, Naturalist 5/5).

talentsString-format (fra tools/database/talent_string.go i forever-repoet):
  "one digit per talent in tree order, trees joined by '-', trailing zeros and
  dashes dropped" — dvs. hver trae bidrager med cifre for sine talenter i
  proto-feltorden, efterfoelgende '0'-cifre trimmes pr. trae, og tomme
  efterfoelgende traeer droppes. Traestoerrelser er defineret af protoen.

Traestoerrelser (antal talenter pr. trae, fra protokollens feltnumre):
  Warlock: Affliction 17, Demonology 19, Destruction 16  (ialt 52 felter)
  Druid:   Balance 16, Feral Combat 20, Restoration 16   (ialt 52 felter)
  (Shaman-reference: 16-18-16, 50 felter — se /opt/pawnscale/pawnscale_job.py)

is_bool-faelder: bool-talenter har KUN (talent_spell_id) i protoen, ingen
(talent_max_rank) — de er 1-pointer. Armory-API'et rapporterer rank 1 for dem;
max_rank=1 i tabellen sikrer korrekt clamp.

Navnemapping (armory -> proto, dokumenteret hvor de afviger):
  Armory-navne gribes snake_case med apostrofer fjernet FOERST:
  "Nature's Majesty" -> natures_majesty (pawnscale's blotte snake() ville give
  'nature_s_majesty' = fejl). Opgaatte afvigelser (druid): Nature's Majesty,
  Nature's Reach, Nature's Splendor, Nature's Grace, Nature's Focus,
  Nature's Swiftness. Warlock: ingen afvigelser (alle armory-navne matcher
  proto-navne direkte).
"""
import json
import re
from pathlib import Path

# ---------------------------------------------------------------------------
# RACE_MAP — identisk med /opt/pawnscale/pawnscale_job.py (Undead + Tauren
# var allerede til stede; ingen udvidelse noedvendig).
# ---------------------------------------------------------------------------
RACE_MAP = {'Orc': 'RaceOrc', 'Troll': 'RaceTroll', 'Tauren': 'RaceTauren',
            'Undead': 'RaceUndead', 'BloodElf': 'RaceBloodElf',
            'Dwarf': 'RaceDwarf', 'Human': 'RaceHuman', 'NightElf': 'RaceNightElf',
            'Gnome': 'RaceGnome'}

# ---------------------------------------------------------------------------
# proto/warlock.proto — WarlockTalents (feltnr, navn, max_rank, is_bool)
# Traestoerrelser: Affliction 17 / Demonology 19 / Destruction 16.
# ---------------------------------------------------------------------------
WARLOCK_TALENTS = [
    # Affliction (felter 1-17)
    (1, 'improved_life_tap', 2, False), (2, 'suppression', 5, False),
    (3, 'improved_corruption', 5, False), (4, 'grim_reach', 2, False),
    (5, 'soul_harvest', 2, False), (6, 'improved_drains', 3, False),
    (7, 'improved_bane_of_agony', 2, False), (8, 'fel_concentration', 3, False),
    (9, 'amplify_curse', 1, True), (10, 'pandemic', 3, False),
    (11, 'malevolence', 5, False), (12, 'nightfall', 2, False),
    (13, 'curse_of_exhaustion', 1, True), (14, 'siphon_life', 1, True),
    (15, 'soul_siphon', 3, False), (16, 'shadow_mastery', 5, False),
    (17, 'wrack', 1, True),
    # Demonology (felter 18-36)
    (18, 'improved_health_funnel', 2, False), (19, 'improved_imp', 3, False),
    (20, 'demonic_embrace', 5, False), (21, 'unholy_power', 5, False),
    (22, 'demonic_aegis', 2, False), (23, 'improved_voidwalker', 3, False),
    (24, 'fel_vitality', 3, False), (25, 'demonic_energies', 2, False),
    (26, 'improved_sayaad', 3, False), (27, 'demonic_sacrifice', 1, True),
    (28, 'master_summoner', 2, False), (29, 'decimation', 2, False),
    (30, 'fel_domination', 1, True), (31, 'demonic_brand', 3, False),
    (32, 'improved_felhunter', 3, False), (33, 'soul_link', 1, True),
    (34, 'demonic_knowledge', 3, False), (35, 'master_demonologist', 5, False),
    (36, 'demonic_pact', 1, True),
    # Destruction (felter 37-52)
    (37, 'destructive_reach', 2, False), (38, 'improved_shadow_bolt', 5, False),
    (39, 'bane', 5, False), (40, 'molten_skin', 5, False),
    (41, 'cataclysm', 3, False), (42, 'aftermath', 5, False),
    (43, 'ruin', 5, False), (44, 'shadowburn', 1, True),
    (45, 'intensity', 3, False), (46, 'agonizing_flames', 3, False),
    (47, 'conflagrate', 1, True), (48, 'pyroclasm', 2, False),
    (49, 'bane_of_havoc', 1, True), (50, 'fire_and_brimstone', 3, False),
    (51, 'shadow_and_flame', 5, False), (52, 'incinerate', 1, True),
]

# ---------------------------------------------------------------------------
# proto/druid.proto — DruidTalents (feltnr, navn, max_rank, is_bool)
# Traestoerrelser: Balance 16 / Feral Combat 20 / Restoration 16.
# ---------------------------------------------------------------------------
DRUID_TALENTS = [
    # Balance (felter 1-16)
    (1, 'starlight_wrath', 5, False), (2, 'genesis', 5, False),
    (3, 'moonglow', 3, False), (4, 'moon_and_stars', 2, False),
    (5, 'natures_majesty', 2, False), (6, 'natures_reach', 2, False),
    (7, 'improved_entangling_roots', 3, False), (8, 'natures_splendor', 1, True),
    (9, 'insect_swarm', 1, True), (10, 'vengeance', 5, False),
    (11, 'improved_starfire', 2, False), (12, 'overgrowth', 2, False),
    (13, 'natures_grace', 1, True), (14, 'eclipse', 3, False),
    (15, 'dreamstate', 5, False), (16, 'moonkin_form', 1, True),
    # Feral Combat (felter 17-36)
    (17, 'ferocity', 5, False), (18, 'furor', 5, False),
    (19, 'feral_swiftness', 2, False), (20, 'feral_instinct', 3, False),
    (21, 'brutal_impact', 2, False), (22, 'thick_hide', 3, False),
    (23, 'shredding_attacks', 3, False), (24, 'savage_fury', 2, False),
    (25, 'feral_charge', 1, True), (26, 'sharpened_claws', 2, False),
    (27, 'predatory_strikes', 3, False), (28, 'lacerate', 1, True),
    (29, 'predatory_discipline', 1, True), (30, 'blood_frenzy', 2, False),
    (31, 'leader_of_the_pack', 1, True), (32, 'natural_instinct', 2, False),
    (33, 'rend_and_tear', 5, False), (34, 'natural_reaction', 5, False),
    (35, 'primal_bite', 1, True), (36, 'shifting_power', 1, True),
    # Restoration (felter 37-52)
    (37, 'natures_focus', 5, False), (38, 'heart_of_the_wild', 5, False),
    (39, 'naturalist', 5, False), (40, 'reflection', 3, False),
    (41, 'natural_shapeshifter', 3, False), (42, 'subtlety', 3, False),
    (43, 'gift_of_nature', 5, False), (44, 'bloom', 1, True),
    (45, 'tranquil_spirit', 5, False), (46, 'improved_rejuvenation', 3, False),
    (47, 'swiftmend', 1, True), (48, 'natures_swiftness', 1, True),
    (49, 'living_spirit', 3, False), (50, 'improved_tranquility', 2, False),
    (51, 'improved_regrowth', 5, False), (52, 'wild_growth', 1, True),
]

# Traestoerrelser pr. klasse (afledt af proto-feltnumrene, verificeret mod
# repoets presets — se modul-dokstring).
CLASS_TALENTS = {
    'warlock': {
        'talents': WARLOCK_TALENTS,
        'tree_sizes': (17, 19, 16),
    },
    'druid': {
        'talents': DRUID_TALENTS,
        'tree_sizes': (16, 20, 16),
    },
}

# Mage + Warrior (24/12-26): tabellerne er portaført fra wowsims/forever-protoerne
# og leveret som datofiler (subagent-verificeret mod rigtige karakterer) —
# indlæses ved import og flades til kernens tuple-format:
# (feltindeks, proto_navn, max_rank, is_bool) i proto-orden, traeer i
# tree_sizes-raekkefoelge (dict-indsaettelsesorden i fragmentet ER proto-orden,
# det var saadan subagenten kunne reproducere reference-talentsString'ene).
_FRAGMENT_DIR = Path(__file__).resolve().parent / 'data' / 'talent_templates'
for _cls in ('mage', 'warrior', 'priest', 'hunter', 'paladin', 'rogue'):
    _frag = _FRAGMENT_DIR / f'{_cls}.json'
    if _frag.exists():
        _data = json.loads(_frag.read_text(encoding='utf-8'))
        _flat = []
        _i = 0
        for _tree in _data['talents'].values():
            for _name, _meta in _tree.items():
                _i += 1
                _flat.append((_i, _name, int(_meta['max_rank']),
                              bool(_meta.get('is_bool', False))))
        CLASS_TALENTS[_cls] = {
            'talents': _flat,
            'tree_sizes': tuple(_data['tree_sizes']),
        }


def snake(name):
    """Armory-talentnavn -> proto-feltnavn.

    Apostrofer fjernes FOERST ("Nature's Majesty" -> natures_majesty, ikke
    nature_s_majesty), derefter standard snake_case.
    """
    s = re.sub(r"[^a-z0-9]+", '_', name.lower().replace("'", "").replace("’", ""))
    return s.strip('_')


def normalize_api_talents(api_talents):
    """Armory-talents-trae-struktur -> {proto_feltnavn: rank}.

    api_talents er listen af traeer fra BisBeard-armory-API'et, hvor hvert
    trae er {'name': ..., 'talents': [{'name': ..., 'rank': ...}, ...]}.
    Ukendte talentnavne ignoreres (logges ikke her; kalderen kan sammenligne
    mod tabellen via unknown_api_talents()).
    """
    flat = []
    for tree in (api_talents or []):
        flat.extend(tree.get('talents') or [])
    by_name = {}
    for t in flat:
        by_name.setdefault(snake(t['name']), []).append(t['rank'])
    return {name: max(ranks) for name, ranks in by_name.items()}


def unknown_api_talents(class_name, api_talents):
    """Returner snake-navne fra armory-data der ikke findes i klassens tabel."""
    table = CLASS_TALENTS[class_name]['talents']
    known = {name for _, name, _, _ in table}
    return sorted(set(normalize_api_talents(api_talents)) - known)


def build_talents_string(class_name, api_talents):
    """Armory-talenter (trae-struktur) -> wowsim talentsString.

    Samme logik som pawnscale_job.build_talents_string, men:
      * klassens TALENTS-tabel og traestoerrelser slaas op i CLASS_TALENTS,
      * navnenormalisering fjerner apostrofer (Nature's X -> natures_x),
      * output foelger repoets kanoniske format (tools/database/talent_string.go):
        trailing-'0' trimmes pr. trae og tomme efterfoelgende traeer droppes.
        (Full-length strenge med alle cifre accepteres ogsaa af parseren —
        shaman-pipelinen bruger dem — men trimmet er det format presets.ts
        selv bruger.)
    """
    talents = CLASS_TALENTS[class_name]['talents']
    tree_sizes = CLASS_TALENTS[class_name]['tree_sizes']
    by_name = normalize_api_talents(api_talents)
    digits = [min(by_name.get(name, 0), max_rank)
              for _, name, max_rank, _ in talents]
    trees = []
    for size in tree_sizes:
        tree_digits, digits = digits[:size], digits[size:]
        trees.append(''.join(str(d) for d in tree_digits).rstrip('0'))
    return '-'.join(trees).rstrip('-')


def parse_talents_string(class_name, talents_string):
    """talentsString -> {feltnavn: rank} (traeling-zeros er implicitte 0'er)."""
    talents = CLASS_TALENTS[class_name]['talents']
    tree_sizes = CLASS_TALENTS[class_name]['tree_sizes']
    segments = talents_string.split('-')
    digits = []
    for i, size in enumerate(tree_sizes):
        seg = segments[i] if i < len(segments) else ''
        if len(seg) > size:
            raise ValueError(
                f'{class_name}: trae {i} har {len(seg)} cifre, max {size}')
        digits.extend(int(c) for c in seg)
        digits.extend([0] * (size - len(seg)))
    return {name: rank for (_, name, _, _), rank in zip(talents, digits) if rank}


def tree_points(class_name, talents_string):
    """Spec-point-fordeling pr. trae, fx (35, 11, 5) for Dr Muerta."""
    talents = CLASS_TALENTS[class_name]['talents']
    tree_sizes = CLASS_TALENTS[class_name]['tree_sizes']
    parsed = parse_talents_string(class_name, talents_string)
    ranks = {name: parsed.get(name, 0) for _, name, _, _ in talents}
    result, offset = [], 0
    for size in tree_sizes:
        names_in_tree = [name for _, name, _, _ in talents[offset:offset + size]]
        result.append(sum(ranks[n] for n in names_in_tree))
        offset += size
    return tuple(result)


# Bekvemmelighed: karakter-templates til LootPlanner-pipelinen.
CHARACTER_TEMPLATES = {
    'dr-muerta': {
        'slug': 'dr-muerta', 'class_name': 'warlock', 'race': 'Undead',
        'race_proto': 'RaceUndead', 'spec_label': 'Affliction 35/11/5',
        'wowsims_spec': 'warlock/dps',
        'expected_tree_points': (35, 11, 5),
    },
    'nk-exotic': {
        'slug': 'nk-exotic', 'class_name': 'druid', 'race': 'Tauren',
        'race_proto': 'RaceTauren', 'spec_label': 'Feral Cat 9/32/10',
        'wowsims_spec': 'druid/feralcat',
        'expected_tree_points': (9, 32, 10),
    },
    'baron-kd': {
        'slug': 'baron-kd', 'class_name': 'shaman', 'race': 'Troll',
        'race_proto': 'RaceTroll', 'spec_label': 'Enhancement',
        'wowsims_spec': 'shaman/enhancement',
        # shaman-tabellen bor i /opt/pawnscale/pawnscale_job.py (TALENTS,
        # traer 16-18-16) — refereres, ikke duplikeres her.
        'expected_tree_points': None,
    },
}
