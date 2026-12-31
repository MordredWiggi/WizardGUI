"""Every language must offer the same texts with the same placeholders."""

from __future__ import annotations

import re

import pytest

from translations import TRANSLATIONS


def _placeholders(text: str) -> set[str]:
    return set(re.findall(r"\{(\w+)\}", text))


@pytest.mark.parametrize("lang", sorted(TRANSLATIONS))
def test_same_keys_and_placeholders_as_english(lang):
    english = TRANSLATIONS["en"]
    other = TRANSLATIONS[lang]
    assert set(other) == set(english)
    for key, text in english.items():
        assert _placeholders(other[key]) == _placeholders(text), key
