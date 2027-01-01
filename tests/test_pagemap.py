"""Tests for lootplanner.pagemap — token-spec v1-kontrakten."""
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from lootplanner.pagemap import (  # noqa: E402
    canonical_composition,
    derive_token,
    validate_token_shape,
)

SECRET = "test-secret-not-for-prod"


class TestCanonicalComposition:
    def test_lowercase_and_sorted(self):
        assert (
            canonical_composition(["EU/Baron-kd", "eu/dr-muerta"])
            == "eu/baron-kd,eu/dr-muerta"
        )

    def test_order_independent(self):
        assert (
            canonical_composition(["eu/b", "eu/a"])
            == canonical_composition(["eu/a", "eu/b"])
        )

    def test_whitespace_stripped_and_empties_dropped(self):
        assert canonical_composition([" eu/a ", "", "  "]) == "eu/a"

    def test_empty_composition_rejected(self):
        with pytest.raises(ValueError):
            canonical_composition([])

    def test_duplicate_slug_kept(self):
        # Duplicates er kommando-fejl opstrøms, men canonicalform er stadig
        # deterministisk — samme input giver samme output.
        assert canonical_composition(["eu/a", "eu/a"]) == "eu/a,eu/a"


class TestDeriveToken:
    def test_shape_22_chars_base64url(self):
        token = derive_token(["eu/baron-kd"], secret=SECRET)
        assert len(token) == 22
        assert validate_token_shape(token)

    def test_deterministic(self):
        a = derive_token(["eu/baron-kd"], secret=SECRET)
        b = derive_token(["eu/baron-kd"], secret=SECRET)
        assert a == b

    def test_same_composition_same_token_across_order(self):
        solo = derive_token(["eu/baron-kd"], secret=SECRET)
        assert solo == derive_token(["eu/baron-kd"], secret=SECRET)
        group1 = derive_token(["eu/baron-kd", "eu/nk-exotic"], secret=SECRET)
        group2 = derive_token(["eu/nk-exotic", "eu/baron-kd"], secret=SECRET)
        assert group1 == group2
        assert group1 != solo  # komposition er identiteten

    def test_case_and_whitespace_do_not_change_token(self):
        assert derive_token(["EU/Baron-kd"], secret=SECRET) == derive_token(
            ["eu/baron-kd"], secret=SECRET
        )

    def test_secret_changes_token(self):
        a = derive_token(["eu/baron-kd"], secret=SECRET)
        b = derive_token(["eu/baron-kd"], secret="other-secret")
        assert a != b

    def test_no_secret_raises(self, monkeypatch):
        monkeypatch.delenv("LOOTPLANNER_PAGE_SECRET", raising=False)
        with pytest.raises(RuntimeError, match="LOOTPLANNER_PAGE_SECRET"):
            derive_token(["eu/baron-kd"])

    def test_distinct_compositions_distinct_tokens(self):
        base = derive_token(["eu/a"], secret=SECRET)
        others = [
            derive_token(["eu/b"], secret=SECRET),
            derive_token(["eu/a", "eu/b"], secret=SECRET),
            derive_token(["eu/a", "eu/b", "eu/c"], secret=SECRET),
            derive_token(["eu/aa"], secret=SECRET),
        ]
        assert len({base, *others}) == 5


class TestValidateTokenShape:
    @pytest.mark.parametrize(
        "token",
        [
            "9f2c47ab18d3e5AAAAAAAA",
            "aB-_0123456789abcdefgh",
        ],
    )
    def test_valid(self, token):
        assert validate_token_shape(token)

    @pytest.mark.parametrize(
        "token",
        [
            "",
            "too-short",
            "9f2c47ab18d3e5AAAAAAAAAAAA",  # 23 tegn
            "9f2c47ab18d3e5AAAAAAAAAA=",  # padding
            "9f2c47ab18d3e5AAAAAAAAAA/",  # ikke-base64url
            "æøå4567890123456789012",  # ikke-ASCII
        ],
    )
    def test_invalid(self, token):
        assert not validate_token_shape(token)
