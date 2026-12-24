import copy
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from lootplanner.config import ConfigError, load_characters, load_config  # noqa: E402
from lootplanner.armory import fetch_character  # noqa: E402
from lootplanner.equipment import (  # noqa: E402
    SLOT_MAP,
    build_equipment,
    build_talents_string,
    race_proto,
)


def test_loads_all_supported_characters():
    config = load_config()
    characters = load_characters()

    assert len(characters) == 3
    assert [(c['name'], c['class_name'], c['spec_key']) for c in characters] == [
        ('Baron-kd', 'shaman', 'enhancement'),
        ('Dr Muerta', 'warlock', 'affliction'),
        ('Nk Exotic', 'druid', 'feral'),
    ]
    assert characters[0]['region'] == 'eu'
    assert characters[0]['armory_slug'] == 'baron-kd'
    assert characters[1]['wowsims_spec'] == 'warlock/dps'
    assert config['group']['badge_threshold_dps'] == 15


@pytest.mark.parametrize(
    ('class_name', 'spec'),
    [('Mage', 'Frost'), ('Warlock', 'Destruction')],
)
def test_rejects_unknown_class_or_spec(tmp_path, class_name, spec):
    source = json.loads((ROOT / 'characters.json').read_text())
    source['characters'] = [copy.deepcopy(source['characters'][0])]
    source['characters'][0]['class'] = class_name
    source['characters'][0]['spec'] = spec
    path = tmp_path / 'characters.json'
    path.write_text(json.dumps(source))

    with pytest.raises(ConfigError, match='Unknown class/spec'):
        load_config(path)


def test_rejects_missing_preset_file(tmp_path):
    source = json.loads((ROOT / 'characters.json').read_text())
    source['characters'][0]['preset_file'] = 'presets/does-not-exist.json'
    path = tmp_path / 'characters.json'
    path.write_text(json.dumps(source))

    with pytest.raises(ConfigError, match='preset.*does not exist'):
        load_config(path)


def test_armory_equipment_and_talents_are_class_driven():
    baron = json.loads((ROOT / 'tests/fixtures/baron-kd.armory.json').read_text())
    warnings = []
    equipment = build_equipment(baron['equipment'], warnings)

    assert len(equipment) == 17
    assert equipment[SLOT_MAP['Back']] == {'id': 10249, 'randomSuffix': 12723}
    assert equipment[SLOT_MAP['Feet']] == {'id': 10192, 'randomSuffix': 12733}
    assert equipment[SLOT_MAP['Main Hand']]['id'] == 280056
    assert warnings == []
    assert build_talents_string('shaman', baron['talents']) == (
        '0505001-054030310051212251-05'
    )
    assert race_proto(baron['race']) == 'RaceTroll'

    muerta = json.loads((ROOT / 'tests/fixtures/dr-muerta.armory.json').read_text())
    assert build_talents_string('warlock', muerta['talents']) == (
        '25500020135201351-0050203001-05'
    )
    assert race_proto(muerta['race']) == 'RaceUndead'


def test_talent_builder_accepts_character_config_and_rejects_unknown_class():
    muerta = json.loads((ROOT / 'tests/fixtures/dr-muerta.armory.json').read_text())
    character = load_characters()[1]
    assert build_talents_string(character, muerta['talents']).endswith('-05')
    # Alle 9 klassiske klasser er understoettet siden 24/12-26 — negative-case
    # bruger en klasse der ikke findes i eraens talent-system.
    with pytest.raises(ValueError, match='Unknown class'):
        build_talents_string('deathknight', [])
    with pytest.raises(ValueError, match='Unknown race'):
        race_proto('Vulpera')


def test_armory_fetch_uses_expected_url_and_user_agent(monkeypatch):
    observed = {}

    class Response:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self):
            return b'{"name":"Dr Muerta","equipment":[]}'

    def fake_urlopen(request, timeout):
        observed['url'] = request.full_url
        observed['ua'] = request.get_header('User-agent')
        observed['accept'] = request.get_header('Accept')
        observed['timeout'] = timeout
        return Response()

    monkeypatch.setattr('urllib.request.urlopen', fake_urlopen)
    result = fetch_character('eu', 'dr-muerta')

    assert result['name'] == 'Dr Muerta'
    assert observed == {
        'url': 'https://gear-planner-api-forever.bisbeard.workers.dev/api/armory/character/eu/dr-muerta',
        'ua': 'Mozilla/5.0 (X11; Linux x86_64) pawn-scale-sync/1.0',
        'accept': 'application/json',
        'timeout': 30,
    }
