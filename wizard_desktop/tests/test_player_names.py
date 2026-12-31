"""Setup: the leaderboard treats "anna" and "Anna" as the same player."""

from __future__ import annotations

import pytest

import app_settings
from window import window  # noqa: F401  (window is a fixture)


def add(setup, *names):
    for name in names:
        setup._name_edit.setText(name)
        setup._add_player()


def names(setup):
    return [p["name"] for p in setup._players]


def test_names_that_differ_only_in_case_are_refused(window):
    setup = window._setup_view
    add(setup, "anna", "Anna")
    assert names(setup) == ["anna"]
    # It says why, and the text stays there to be corrected.
    assert setup._name_status.text() == app_settings.t("duplicate_name")
    assert setup._name_edit.text() == "Anna"

    setup._name_edit.setText("Anna K.")
    assert setup._name_status.text() == ""
    setup._add_player()
    add(setup, "ÄNNE", "änne", "Strauß", "Strauss")
    assert names(setup) == ["anna", "Anna K.", "ÄNNE", "Strauß", "Strauss"]


def test_late_answer_does_not_replace_the_message(window):
    setup = window._setup_view
    add(setup, "Anna", "anna")
    setup._selected_group = {"name": "G", "code": "1234"}
    setup._on_player_check_result("anna", True)
    assert setup._name_status.text() == app_settings.t("duplicate_name")


def test_removing_the_player_frees_the_name(window):
    setup = window._setup_view
    add(setup, "anna", "Anna")
    setup._remove_player("anna")
    assert setup._name_status.text() == ""
    setup._add_player()
    assert names(setup) == ["Anna"]


@pytest.mark.parametrize("language", ["de", "en", "fr", "hi"])
def test_message_fits_next_to_the_name(window, language):
    from translations import TRANSLATIONS

    setup = window._setup_view
    add(setup, "Anna", "anna")
    label = setup._name_status
    label.setText(TRANSLATIONS[language]["duplicate_name"])
    # It may use a second line (some fonts are wide), but the row stays as high.
    assert label.heightForWidth(label.maximumWidth()) <= setup._name_edit.minimumHeight()
