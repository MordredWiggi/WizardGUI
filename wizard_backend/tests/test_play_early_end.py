"""Website: ending a game early, as a user would do it."""

from __future__ import annotations

import pytest


def test_needs_a_completed_round_first(play):
    play.open()
    play.start("Anna", "Ben", "Cleo")
    play.page.click("#optionsBtn")
    assert play.page.is_disabled("#endEarlyBtn")
    assert play.page.is_visible("#endEarlyHint")


def test_cancel_keeps_the_game_running(play):
    play.open()
    play.start("Anna", "Ben", "Cleo")
    play.play_round()
    play.page.click("#optionsBtn")
    play.page.click("#endEarlyBtn")
    play.page.keyboard.press("Escape")
    assert play.page.is_visible("#gameView")
    assert "2/20" in play.round_label()
    play.play_round()
    assert "3/20" in play.round_label()


def test_result_and_scaled_elo(play, client):
    play.open()
    play.create_group()
    play.start("Anna", "Ben", "Cleo")
    for _ in range(4):
        play.play_round()
    play.page.click("#optionsBtn")
    play.page.click("#endEarlyBtn")
    text = play.confirm()
    assert "4 of 20 rounds" in text and "20%" in text
    assert "won't count" not in text  # nothing half-entered

    assert play.podium()[0] == ("Anna", "180 pts")
    note = play.page.inner_text("#podiumEarly")
    assert "4 of 20" in note and "20%" in note
    play.page.wait_for_selector(".elo-badge.up")

    history = client.get(
        "/api/leaderboard/group/1234/player/elo", params={"name": "Anna"}
    ).json()["history"]
    # The same standings sent as a complete game are worth five times as much.
    stored = play.page.evaluate("game")
    assert stored["endedEarly"] is True
    full = play.page.evaluate(
        "(g => { delete g.endedEarly; const p = buildSubmission(g, null); p.group_code = '9999'; return p; })"
        "(JSON.parse(JSON.stringify(game)))"
    )
    client.post("/api/groups", json={"name": "Other", "code": "9999"})
    full["game_hash"] = "other"
    full_delta = next(
        e["delta"] for e in client.post("/api/games", json=full).json()["elo"] if e["name"] == "Anna"
    )
    assert history[0]["delta"] == pytest.approx(full_delta / 5, abs=0.06)


def test_finished_game_is_never_offered_for_resuming(play):
    play.open()
    play.start("Anna", "Ben", "Cleo")
    play.play_round()
    play.page.click("#optionsBtn")
    play.page.click("#endEarlyBtn")
    play.confirm()
    play.podium()
    # Hiding the tab writes a snapshot of running games; not of this one.
    play.page.evaluate("window.dispatchEvent(new Event('pagehide'))")
    assert play.stored("wizardPlay.paused") is None
    play.open()
    assert play.page.is_hidden("#resumeBanner")


def test_half_entered_round_is_mentioned(play):
    play.open()
    play.start("Anna", "Ben", "Cleo")
    play.play_round()
    play.page.fill("#bid-1", "2")
    play.page.click("#optionsBtn")
    play.page.click("#endEarlyBtn")
    assert "round 2" in play.confirm()
    assert play.podium()[0] == ("Anna", "30 pts")


def test_offline_result_is_uploaded_later_with_the_same_scaling(play, client):
    play.open()
    play.create_group()
    play.start("Anna", "Ben", "Cleo")
    for _ in range(4):
        play.play_round()
    play.page.route("**/api/games", lambda route: route.abort())
    play.page.click("#optionsBtn")
    play.page.click("#endEarlyBtn")
    play.confirm()
    play.podium()
    assert play.stored("wizardPlay.pending")[0]["planned_rounds"] == 20

    play.page.unroute("**/api/games")
    play.open()
    play.page.click("#pendingBanner .btn.primary")
    play.page.wait_for_selector("#pendingBanner", state="hidden")
    history = client.get(
        "/api/leaderboard/group/1234/player/elo", params={"name": "Anna"}
    ).json()["history"]
    assert len(history) == 1 and 0 < history[0]["delta"] < 50


def test_short_games_with_the_same_results_both_count(play, client):
    """The server skips known hashes, so each game needs its own."""
    play.open()
    play.create_group()
    for games in (1, 2):
        play.start("Anna", "Ben", "Cleo")
        play.play_round()
        play.page.click("#optionsBtn")
        play.page.click("#endEarlyBtn")
        play.confirm()
        play.podium()
        play.page.wait_for_selector(".elo-badge.up")
        history = client.get(
            "/api/leaderboard/group/1234/player/elo", params={"name": "Anna"}
        ).json()["history"]
        assert len(history) == games
        # Sending the same game again must still not count twice.
        again = play.page.evaluate("buildSubmission(game, '1234')")
        assert client.post("/api/games", json=again).json()["status"] == "duplicate"
        play.page.click("#podiumView .btn.primary")


def test_complete_game_is_unchanged(play, client):
    play.open()
    play.create_group()
    play.start("A", "B", "C", "D", "E", "F")
    with play.page.expect_request("**/api/games") as sent:
        for _ in range(10):
            play.play_round()
    assert "planned_rounds" not in sent.value.post_data_json
    # The podium follows after the last animation; no changes until then.
    assert play.page.is_disabled("#undoBtn") and play.page.is_disabled("#optionsBtn")
    assert "10/10" in play.round_label()
    assert play.podium()[0][0] == "A"
    assert play.page.inner_text("#podiumEarly") == ""


@pytest.mark.parametrize("lang", ["de", "fr", "hi"])
def test_other_languages(play, lang):
    play.open(lang)
    play.start("Anna", "Ben", "Cleo")
    play.play_round()
    play.page.click("#optionsBtn")
    play.page.click("#endEarlyBtn")
    text = play.confirm()
    assert "{" not in text and "20" in text
    play.podium()
    assert "{" not in play.page.inner_text("#podiumEarly")
