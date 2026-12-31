"""Website: places on the podium when players have the same score."""

from __future__ import annotations

import pytest


@pytest.mark.parametrize(
    "scores, places",
    [
        ([50, 40, 30, 20], ["🥇", "🥈", "🥉", "4."]),
        ([50, 50, 30, 20], ["🥇", "🥇", "🥉", "4."]),
        ([50, 40, 40, 20], ["🥇", "🥈", "🥈", "4."]),
        ([50, 40, 30, 30], ["🥇", "🥈", "🥉", "🥉"]),
        ([50, 40, 30, 20, 20], ["🥇", "🥈", "🥉", "4.", "4."]),
        ([-10, -10, -10], ["🥇", "🥇", "🥇"]),
    ],
)
def test_equal_scores_share_a_place(play, scores, places):
    play.open()
    rows = [{"name": f"P{i}", "avatar": "", "score": s} for i, s in enumerate(scores)]
    play.page.evaluate(
        "rows => { podiumData = { mode: 'standard', groupCode: null, note: '', rows }; renderPodium(); }",
        rows,
    )
    medals = play.page.locator("#podiumList .medal").all_text_contents()
    assert medals == places
    # Every winner is highlighted, and nobody else.
    assert play.page.locator("#podiumList .podium-row.gold").count() == places.count("🥇")


def test_shared_place_after_a_real_game(play):
    play.open()
    play.start("Anna", "Ben", "Cleo")
    play.play_round()
    play.page.click("#optionsBtn")
    play.page.click("#endEarlyBtn")
    play.confirm()
    assert [points for _, points in play.podium()] == ["30 pts", "-10 pts", "-10 pts"]
    assert play.page.locator("#podiumList .medal").all_text_contents() == ["🥇", "🥈", "🥈"]


def test_names_that_differ_only_in_case_are_refused(play):
    play.open()
    play.add_players("anna", "Anna", "ANNA ", "Ben")
    assert play.page.evaluate("setupPlayers.map(p => p.name)") == ["anna", "Ben"]
