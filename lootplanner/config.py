"""Loading and validation of ``characters.json``."""
from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CONFIG = ROOT / 'characters.json'

SUPPORTED_SPECS = {
    ('shaman', 'enhancement'): 'shaman/enhancement',
    ('warlock', 'affliction'): 'warlock/dps',
    ('druid', 'feral'): 'druid/feralcat',
    ('mage', 'arcane'): 'mage/dps',
    ('warrior', 'fury'): 'warrior/fury',
    ('priest', 'shadow'): 'priest/dps',
    ('hunter', 'beast mastery'): 'hunter/dps',
    ('paladin', 'retribution'): 'paladin/retribution',
    ('rogue', 'combat'): 'rogue/dps',
}
REQUIRED_FIELDS = ('slug', 'name', 'class', 'spec', 'race', 'preset_file')


class ConfigError(ValueError):
    """A character configuration is missing or unsupported."""


def load_config(path: str | Path = DEFAULT_CONFIG) -> dict[str, Any]:
    """Load and validate the complete configuration without mutating its file.

    Each returned character keeps its JSON fields and gains ``class_name``,
    ``spec_key``, ``region``, ``armory_slug`` and absolute ``preset_path``.
    Presets are checked for existence; JSON parsing is deferred until a sim is
    requested so the documented druid placeholder does not block other specs.
    """
    config_path = Path(path)
    try:
        raw = json.loads(config_path.read_text())
    except (OSError, json.JSONDecodeError) as exc:
        raise ConfigError(f'Cannot load character config {config_path}: {exc}') from exc
    if not isinstance(raw, dict) or not isinstance(raw.get('characters'), list):
        raise ConfigError('Character config must contain a "characters" list')
    if not raw['characters']:
        raise ConfigError('Character config contains no characters')

    root = config_path.resolve().parent
    result = copy.deepcopy(raw)
    validated = []
    for index, original in enumerate(result['characters']):
        if not isinstance(original, dict):
            raise ConfigError(f'Character #{index + 1} must be an object')
        character = original
        missing = [field for field in REQUIRED_FIELDS if not character.get(field)]
        if missing:
            label = character.get('name') or f'#{index + 1}'
            raise ConfigError(f'{label}: missing required fields: {", ".join(missing)}')

        class_name = character['class'].strip().lower()
        spec_key = character['spec'].strip().lower()
        supported_spec = SUPPORTED_SPECS.get((class_name, spec_key))
        if supported_spec is None:
            supported = ', '.join(f'{c}/{s}' for c, s in sorted(SUPPORTED_SPECS))
            raise ConfigError(
                f"Unknown class/spec: {character['class']}/{character['spec']} "
                f'for {character["name"]}; supported: {supported}'
            )
        declared_spec = character.get('wowsims_spec')
        if declared_spec != supported_spec:
            raise ConfigError(
                f'{character["name"]}: wowsims_spec {declared_spec!r} does not '
                f'match {class_name}/{spec_key} ({supported_spec})'
            )

        slug_parts = character['slug'].split('/')
        if len(slug_parts) != 2 or not all(slug_parts):
            raise ConfigError(
                f'{character["name"]}: slug must be <region>/<character-slug>'
            )
        preset_path = root / character['preset_file']
        if not preset_path.is_file():
            raise ConfigError(f'{character["name"]}: preset {preset_path} does not exist')

        character.update({
            'class_name': class_name,
            'spec_key': spec_key,
            'region': slug_parts[0],
            'armory_slug': slug_parts[1],
            'preset_path': str(preset_path),
        })
        validated.append(character)
    result['characters'] = validated
    return result


def load_characters(path: str | Path = DEFAULT_CONFIG) -> list[dict[str, Any]]:
    """Return the validated character entries."""
    return load_config(path)['characters']
