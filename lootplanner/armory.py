"""BisBeard armory API access with the proven PawnScale request headers."""
from __future__ import annotations

import json
import urllib.request
from typing import Any
from urllib.parse import quote

ARMORY_API = 'https://gear-planner-api-forever.bisbeard.workers.dev/api/armory/character'
UA = {
    'User-Agent': 'Mozilla/5.0 (X11; Linux x86_64) pawn-scale-sync/1.0',
    'Accept': 'application/json',
}


def fetch_character(region: str, slug: str, timeout: int = 30) -> dict[str, Any]:
    """Fetch one ``<region>/<slug>`` armory character as decoded JSON."""
    url = f'{ARMORY_API}/{quote(region, safe="")}/{quote(slug, safe="")}'
    request = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read().decode())
