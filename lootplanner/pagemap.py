"""LootPlanner side-identitet: /p/<token>/ (token-spec v1).

Token = 128-bit trunkering af HMAC-SHA256(server_secret, canonical_composition),
base64url uden padding -> præcis 22 tegn.

Egenskaber (jf. /root/designs/lootplanner-redesign/token-spec.md):
- Samme komposition -> samme token, altid, på tværs af enheder og restarts.
- Token er u-gæsselig uden LOOTPLANNER_PAGE_SECRET.
- Ingen karakternavne i token — kompositionen lever server-side.

Kompositionens canonicalform er repoets egne armory-slugs (`eu/baron-kd`),
lowercase + sorteret + joined med ',' — deterministisk og uafhængig af
indtastningsrækkefølge. Spec'ens `eu:<name>@<realm>`-eksempel er realiseret
som slug-formen, da det er motorens native identifikator (ingen mapping-layer).
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import os
import re
from collections.abc import Iterable

_TOKEN_RE = re.compile(r"[A-Za-z0-9_-]{22}")

PAGE_SECRET_ENV = "LOOTPLANNER_PAGE_SECRET"


def canonical_composition(slugs: Iterable[str]) -> str:
    """Sorterede, lowercase, komma-joinede slugs. Deterministisk og ordensuafhængig."""
    entries = sorted(s.strip().lower() for s in slugs if s and s.strip())
    if not entries:
        raise ValueError("composition must contain at least one character slug")
    return ",".join(entries)


def derive_token(slugs: Iterable[str], secret: str | None = None) -> str:
    """22-tegns base64url-token for en komposition (128-bit HMAC-trunkering)."""
    key = secret if secret is not None else _secret()
    if not key:
        raise RuntimeError(
            f"{PAGE_SECRET_ENV} is not set — refusing to derive page tokens"
        )
    msg = canonical_composition(slugs).encode("utf-8")
    digest = hmac.new(key.encode("utf-8"), msg, hashlib.sha256).digest()[:16]
    return base64.urlsafe_b64encode(digest).decode("ascii").rstrip("=")


def validate_token_shape(token: str) -> bool:
    """Syntaks-tjek: 22 tegn base64url. Ægthed tjekkes mod server-state, ikke her."""
    return isinstance(token, str) and _TOKEN_RE.fullmatch(token) is not None


def _secret() -> str | None:
    return os.environ.get(PAGE_SECRET_ENV) or None
