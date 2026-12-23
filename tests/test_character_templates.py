#!/usr/bin/env python3
"""Pytest for /opt/lootplanner/character_templates.py.

Verificerer:
 * talentsString-format/laengde pr. klasse (traestoerrelser fra proto-feltorden)
 * at Dr Muertas (Affliction 35/11/5) og Nk Exotics (Feral 9/32/10) faktiske
   armory-data korrelerer til de rigtige cifre i strengen
 * kryds-anker mod wowsims/forever-repoets egne presets:
     - ui/specs/warlock/dps/builds/aff_wrack.build.json:
       '25500020135201351-0050203001-05'
     - ui/specs/druid/feralcat/presets.ts (Cat/Hybrid): restauration-'055'
 * kanonisk trimming (trailing zeros pr. trae, tomme traer droppet)
 * navnemapping-faelderne (Nature's X -> natures_x; bool-clamp)

Live-check (integration, springes over hvis wowsimcli mangler): strenge fra
begge karakterer sendes gennem wowsimcli sim med 1 iteration.
"""
import json
import os
import re
import subprocess
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import character_templates as ct  # noqa: E402

CLI = '/opt/pawnscale/wowsimcli'

# --- fixtures: de to karakterers armory-talents-data (hentet fra
# https://gear-planner-api-forever.bisbeard.workers.dev/api/armory/character/eu/...,
# gemt lokalt i /tmp/{dr-muerta,nk-exotic}.json; her indlejret som kompakt
# fallback saet tests kan koere uden netvaerk). ------------------------------------------------

DR_MUERTA_TALENTS = [
    {'name': 'Affliction', 'talents': [
        {'name': 'Improved Life Tap', 'rank': 2},
        {'name': 'Suppression', 'rank': 5},
        {'name': 'Improved Corruption', 'rank': 5},
        {'name': 'Improved Bane of Agony', 'rank': 2},
        {'name': 'Amplify Curse', 'rank': 1},
        {'name': 'Pandemic', 'rank': 3},
        {'name': 'Malevolence', 'rank': 5},
        {'name': 'Nightfall', 'rank': 2},
        {'name': 'Siphon Life', 'rank': 1},
        {'name': 'Soul Siphon', 'rank': 3},
        {'name': 'Shadow Mastery', 'rank': 5},
        {'name': 'Wrack', 'rank': 1},
    ]},
    {'name': 'Demonology', 'talents': [
        {'name': 'Demonic Embrace', 'rank': 5},
        {'name': 'Demonic Aegis', 'rank': 2},
        {'name': 'Fel Vitality', 'rank': 3},
        {'name': 'Demonic Sacrifice', 'rank': 1},
    ]},
    {'name': 'Destruction', 'talents': [
        {'name': 'Improved Shadow Bolt', 'rank': 5},
    ]},
]

NK_EXOTIC_TALENTS = [
    {'name': 'Balance', 'talents': [
        {'name': 'Genesis', 'rank': 5},
        {'name': "Nature's Majesty", 'rank': 2},
        {'name': "Nature's Reach", 'rank': 2},
    ]},
    {'name': 'Feral Combat', 'talents': [
        {'name': 'Ferocity', 'rank': 5},
        {'name': 'Feral Swiftness', 'rank': 2},
        {'name': 'Feral Instinct', 'rank': 3},
        {'name': 'Thick Hide', 'rank': 3},
        {'name': 'Savage Fury', 'rank': 2},
        {'name': 'Feral Charge', 'rank': 1},
        {'name': 'Sharpened Claws', 'rank': 2},
        {'name': 'Predatory Strikes', 'rank': 3},
        {'name': 'Lacerate', 'rank': 1},
        {'name': 'Predatory Discipline', 'rank': 1},
        {'name': 'Leader of the Pack', 'rank': 1},
        {'name': 'Natural Instinct', 'rank': 2},
        {'name': 'Rend and Tear', 'rank': 4},
        {'name': 'Primal Bite', 'rank': 1},
        {'name': 'Shifting Power', 'rank': 1},
    ]},
    {'name': 'Restoration', 'talents': [
        {'name': 'Heart of the Wild', 'rank': 5},
        {'name': 'Naturalist', 'rank': 5},
    ]},
]


def load_armory(path, fallback):
    if os.path.exists(path):
        with open(path) as f:
            data = json.load(f)
        if data.get('talents'):
            return data['talents']
    return fallback


DR_MUERTA = load_armory('/tmp/dr-muerta.json', DR_MUERTA_TALENTS)
NK_EXOTIC = load_armory('/tmp/nk-exotic.json', NK_EXOTIC_TALENTS)

# talenter hentet direkte fra wowsims/forever-repoet (empiriske ankere)
AFF_WRACK_PRESET_STRING = '25500020135201351-0050203001-05'  # builds/aff_wrack.build.json
FERALCAT_CAT_PRESET_STRING = '050021-53200032123012125001-055'  # presets.ts CatTalents


# ---------------------------------------------------------------------------
# Struktur / format
# ---------------------------------------------------------------------------

def test_tree_sizes_match_table_lengths():
    for cls, info in ct.CLASS_TALENTS.items():
        assert sum(info['tree_sizes']) == len(info['talents']), cls
    assert ct.CLASS_TALENTS['warlock']['tree_sizes'] == (17, 19, 16)
    assert ct.CLASS_TALENTS['druid']['tree_sizes'] == (16, 20, 16)


def test_talent_fields_are_unique_and_ranks_positive():
    for cls, info in ct.CLASS_TALENTS.items():
        names = [name for _, name, _, _ in info['talents']]
        assert len(names) == len(set(names)), cls
        nums = [fno for fno, *_ in info['talents']]
        assert nums == list(range(1, len(nums) + 1)), cls
        for _, name, max_rank, is_bool in info['talents']:
            assert 1 <= max_rank <= 5
            assert is_bool == (max_rank == 1)


@pytest.mark.parametrize('cls', ['warlock', 'druid'])
def test_string_format_regex(cls):
    s = ct.build_talents_string(cls, DR_MUERTA if cls == 'warlock' else NK_EXOTIC)
    # kun cifre, traeer adskilt af '-', mindst et ikke-tomt segment
    assert re.fullmatch(r'[0-9]+(-[0-9]*)*', s), s
    segments = s.split('-')
    assert len(segments) <= 3
    for seg, size in zip(segments, ct.CLASS_TALENTS[cls]['tree_sizes']):
        assert len(seg) <= size


# ---------------------------------------------------------------------------
# Warlock / Dr Muerta
# ---------------------------------------------------------------------------

def test_warlock_dr_muerta_string():
    s = ct.build_talents_string('warlock', DR_MUERTA)
    assert s == AFF_WRACK_PRESET_STRING
    assert ct.tree_points('warlock', s) == (35, 11, 5)


def test_warlock_named_talents_decodable():
    s = ct.build_talents_string('warlock', DR_MUERTA)
    parsed = ct.parse_talents_string('warlock', s)
    assert parsed['suppression'] == 5
    assert parsed['improved_corruption'] == 5
    assert parsed['shadow_mastery'] == 5
    assert parsed['demonic_sacrifice'] == 1
    assert parsed['improved_shadow_bolt'] == 5
    assert parsed['improved_life_tap'] == 2
    assert parsed['wrack'] == 1  # bool-talent
    assert parsed.get('soul_link', 0) == 0
    assert parsed.get('ruin', 0) == 0


def test_warlock_preset_roundtrip():
    parsed = ct.parse_talents_string('warlock', AFF_WRACK_PRESET_STRING)
    assert ct.tree_points('warlock', AFF_WRACK_PRESET_STRING) == (35, 11, 5)
    # aff_wrack-preset og Dr Muerta har identiske talenter
    assert parsed == ct.parse_talents_string(
        'warlock', ct.build_talents_string('warlock', DR_MUERTA))


# ---------------------------------------------------------------------------
# Druid / Nk Exotic
# ---------------------------------------------------------------------------

def test_druid_nk_exotic_string():
    s = ct.build_talents_string('druid', NK_EXOTIC)
    assert ct.tree_points('druid', s) == (9, 32, 10)
    parsed = ct.parse_talents_string('druid', s)
    assert parsed['leader_of_the_pack'] == 1
    assert parsed['heart_of_the_wild'] == 5
    assert parsed['naturalist'] == 5
    assert parsed['ferocity'] == 5
    assert parsed['feral_swiftness'] == 2
    assert parsed['rend_and_tear'] == 4
    assert parsed['genesis'] == 5
    assert parsed['natures_majesty'] == 2  # apostrof-mapping
    assert parsed['natures_reach'] == 2
    assert parsed['shifting_power'] == 1  # bool, sidste feral-felt -> 20 cifre
    assert parsed.get('moonkin_form', 0) == 0
    assert parsed.get('swiftmend', 0) == 0


def test_druid_string_shape():
    s = ct.build_talents_string('druid', NK_EXOTIC)
    # balance-segment slutter ved natures_reach (felt 6), feral-segment dækker
    # alle 20 feral-felter (shifting_power = felt 36 er taget), resto slutter
    # ved naturalist (felt 39 -> 3 cifre, som feralcat-presetternes '055').
    assert s == '050022-50230302123110124011-055'
    segments = s.split('-')
    assert [len(seg) for seg in segments] == [6, 20, 3]


def test_druid_preset_anchor_resto_segment():
    # feralcat-presetternes restauration-'055' = heart_of_the_wild 5 + naturalist 5
    parsed = ct.parse_talents_string('druid', FERALCAT_CAT_PRESET_STRING)
    assert parsed['heart_of_the_wild'] == 5
    assert parsed['naturalist'] == 5
    assert parsed.get('natures_focus', 0) == 0
    # Cat-preset: genesis 5, nature's majesty 2, nature's reach 1; fuld feral
    assert ct.tree_points('druid', FERALCAT_CAT_PRESET_STRING) == (8, 33, 10)
    assert parsed['ferocity'] == 5
    assert parsed['leader_of_the_pack'] == 1
    assert parsed['rend_and_tear'] == 5
    assert parsed['shifting_power'] == 1


# ---------------------------------------------------------------------------
# Kanonisk trimming + faelder
# ---------------------------------------------------------------------------

def test_trailing_zeros_trimmed_and_empty_trees_dropped():
    # kun shadow_mastery (felt 16, position 16 i affliction) -> 16 cifre
    only_sm = [{'name': 'Affliction', 'talents': [{'name': 'Shadow Mastery', 'rank': 5}]}]
    assert ct.build_talents_string('warlock', only_sm) == '0000000000000005'
    # talent i sidste trae foerst, ingen efterfoelgende tomme segmenter
    only_naturalist = [{'name': 'Restoration', 'talents': [{'name': 'Naturalist', 'rank': 5}]}]
    assert ct.build_talents_string('druid', only_naturalist) == '--005'
    # midterste tomt segment bevares som tomt (repoets Join semantics)
    s = ct.build_talents_string('druid', only_naturalist)
    assert s.startswith('--') and ct.tree_points('druid', s) == (0, 0, 5)


def test_bool_talent_and_rank_clamping():
    # rank over max clamps; bool-talent (max_rank 1) clamper til 1
    over = [{'name': 'Feral Combat', 'talents': [
        {'name': 'Leader of the Pack', 'rank': 5},
        {'name': 'Rend and Tear', 'rank': 9},
    ]}]
    parsed = ct.parse_talents_string('druid', ct.build_talents_string('druid', over))
    assert parsed['leader_of_the_pack'] == 1
    assert parsed['rend_and_tear'] == 5


def test_apostrophe_name_mapping():
    assert ct.snake("Nature's Reach") == 'natures_reach'
    assert ct.snake("Nature's Majesty") == 'natures_majesty'
    # armory-navnet med apostrof mappes ind i tabellen (ingen unknown-talenter)
    assert ct.unknown_api_talents('druid', NK_EXOTIC) == []
    assert ct.unknown_api_talents('warlock', DR_MUERTA) == []


def test_race_map_has_needed_races():
    assert ct.RACE_MAP['Undead'] == 'RaceUndead'
    assert ct.RACE_MAP['Tauren'] == 'RaceTauren'
    assert ct.RACE_MAP['Troll'] == 'RaceTroll'


def test_parse_rejects_oversized_tree():
    with pytest.raises(ValueError):
        ct.parse_talents_string('druid', '0' * 17 + '-x')


# ---------------------------------------------------------------------------
# Integration (kræver /opt/pawnscale/wowsimcli; springes over uden)
# ---------------------------------------------------------------------------

requires_cli = pytest.mark.skipif(
    not os.path.exists(CLI), reason='wowsimcli ikke tilgaengelig')


def _run_tiny_sim(settings):
    assert settings['simOptions']['iterations'] == 1  # guard: ingen lange sims
    root = os.environ.get('LOOTPLANNER_TMP', '/tmp')
    inf = os.path.join(root, 'lp_test_req.json')
    outf = os.path.join(root, 'lp_test_res.json')
    with open(inf, 'w') as f:
        json.dump(settings, f)
    r = subprocess.run([CLI, 'sim', '--infile', inf, '--outfile', outf],
                       capture_output=True, text=True, timeout=300)
    assert r.returncode == 0, r.stderr[:500]
    with open(outf) as f:
        res = json.load(f)
    assert res.get('raidMetrics') is not None, res.get('error')
    return res['raidMetrics']['dps']['avg']


def _encounter():
    with open('/opt/pawnscale/preraid_settings.json') as f:
        return json.load(f)['encounter']


@requires_cli
def test_warlock_talentsstring_accepted_by_sim():
    """Dr Muertas talentsString (i aff_wrack-build-settings) sim'mer."""
    with open('/tmp/wl_build.json') as f:
        settings = json.load(f)
    player = settings['player']
    player['race'] = 'RaceUndead'
    player['talentsString'] = ct.build_talents_string('warlock', DR_MUERTA)
    settings['encounter'] = _encounter()
    settings['simOptions'] = {'iterations': 1, 'randomSeed': 777,
                              'useLabeledRands': True}
    settings['raid'] = {'parties': [{'players': [player],
                                     'buffs': settings.get('partyBuffs') or {}}],
                        'buffs': settings.get('raidBuffs') or {},
                        'debuffs': settings.get('debuffs') or {}}
    _run_tiny_sim(settings)


@requires_cli
def test_druid_talentsstring_accepted_by_sim():
    """Nk Exotics talentsString parses af simmen som gyldig feral-cat-spec."""
    talents = ct.build_talents_string('druid', NK_EXOTIC)
    player = {
        'apiVersion': 2, 'name': 'Nkexotic', 'race': 'RaceTauren',
        'class': 'ClassDruid',
        'equipment': {'items': [{} for _ in range(17)]},
        'consumables': {}, 'buffs': {},
        'feralCatDruid': {'options': {'classOptions': {'assumeBleedActive': True}}},
        'talentsString': talents,
        'profession1': 'Engineering', 'profession2': 'Enchanting',
        'cooldowns': {},
    }
    settings = {'raidBuffs': {}, 'partyBuffs': {}, 'debuffs': {},
                'player': player, 'encounter': _encounter(),
                'simOptions': {'iterations': 1, 'randomSeed': 777,
                               'useLabeledRands': True},
                'raid': {'parties': [{'players': [player], 'buffs': {}}],
                         'buffs': {}, 'debuffs': {}}}
    _run_tiny_sim(settings)
