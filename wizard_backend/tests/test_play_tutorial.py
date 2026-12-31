"""Website: the first-run tour."""

from __future__ import annotations

import pytest

STEPS = 9


def _next(play):
    play.page.click("#tourNext")


def _geometry(play):
    return play.page.evaluate(
        """() => {
        const box = el => { const r = el.getBoundingClientRect(); return [r.left, r.top, r.right, r.bottom]; };
        const target = tourTarget();
        return { bubble: box(document.getElementById("tourBubble")), target: target && box(target),
                 width: document.documentElement.clientWidth, height: window.innerHeight };
    }"""
    )


@pytest.mark.parametrize("lang", ["en", "de", "fr", "hi"])
@pytest.mark.parametrize("size", [(320, 568), (375, 740), (1280, 800)])
def test_every_step_is_readable_and_points_at_something(play, lang, size):
    play.page.set_viewport_size({"width": size[0], "height": size[1]})
    play.open(lang, returning=False)
    for index in range(STEPS):
        assert play.page.inner_text("#tourProgress") == f"{index + 1}/{STEPS}"
        g = _geometry(play)
        left, top, right, bottom = g["bubble"]
        assert left >= 0 and top >= 0 and right <= g["width"] and bottom <= g["height"]
        if index in (0, STEPS - 1):
            assert g["target"] is None
        else:
            tl, tt, tr, tb = g["target"]
            assert tr - tl > 20 and tb - tt > 20
            # The bubble may only cover the target if both can't fit.
            overlap = min(bottom, tb) - max(top, tt)
            fits = (bottom - top) + (tb - tt) + 40 <= g["height"]
            assert overlap <= 0 or not fits, (index, g)
        _next(play)
    assert play.page.is_hidden("#tour") and play.page.is_visible("#setupView")


def test_shown_once_and_can_be_replayed(play):
    play.open(returning=False)
    assert play.page.is_visible("#tour")
    play.page.reload()
    assert play.page.is_visible("#tour")  # not finished yet
    for _ in range(STEPS):
        _next(play)
    play.page.reload()
    assert play.page.is_hidden("#tour")
    play.page.click("#tourReplay")
    assert play.page.is_visible("#tour")


def test_skipping_counts_as_done(play):
    play.open(returning=False)
    play.page.click("#tourSkip")
    assert play.page.is_hidden("#tour")
    assert play.names() == [] and play.page.locator(".player-chip").count() == 0
    play.page.reload()
    assert play.page.is_hidden("#tour")


def test_page_below_does_not_react(play):
    play.open(returning=False)
    _next(play)
    play.page.mouse.click(5, 5)
    box = play.page.locator("#groupPanel button").first.bounding_box()
    play.page.mouse.click(box["x"] + 5, box["y"] + 5)
    assert play.page.is_hidden("#joinModal")
    assert play.page.is_visible("#tour")


def test_sample_game_never_reaches_the_storage(play):
    play.open(returning=False)
    for _ in range(6):
        _next(play)
    assert play.page.is_visible("#gameView")
    play.page.evaluate("window.dispatchEvent(new Event('pagehide'))")
    assert play.stored("wizardPlay.paused") is None


def test_paused_game_and_typed_players_survive_a_replay(play):
    play.open()
    play.start("Xaver", "Yvonne", "Zoe")
    play.play_round()
    play.page.click("#gameActions button >> nth=1")  # menu, pauses the game
    paused = play.stored("wizardPlay.paused")
    players = play.page.locator("#playerList .pname").all_inner_texts()

    play.page.click("#tourReplay")
    for _ in range(6):
        _next(play)
    play.page.evaluate("window.dispatchEvent(new Event('pagehide'))")
    play.page.click("#tourSkip")
    assert play.stored("wizardPlay.paused") == paused
    assert play.page.locator("#playerList .pname").all_inner_texts() == players
    play.page.click("#resumeBanner .btn.primary")
    assert play.names() == ["Xaver", "Yvonne", "Zoe"]
    assert "2/20" in play.round_label()


def test_keyboard(play):
    play.open(returning=False)
    play.page.keyboard.press("ArrowRight")
    play.page.keyboard.press("Enter")  # "Next" has the focus
    assert play.page.inner_text("#tourProgress") == f"3/{STEPS}"
    play.page.keyboard.press("ArrowLeft")
    for _ in range(12):
        play.page.keyboard.press("Tab")
        assert play.page.evaluate("document.activeElement.closest('#tourBubble') !== null")
    play.page.keyboard.press("Escape")
    assert play.page.is_hidden("#tour")


def test_language_choice(play):
    play.open("en", returning=False)
    play.page.click("#tourLangs >> text=Deutsch")
    play.page.wait_for_url("**/play?lang=de")
    assert play.page.inner_text("#tourTitle") == "Willkommen bei Wizard!"


def test_play_a_real_game_right_after_the_tour(play):
    play.open(returning=False)
    for _ in range(STEPS):
        _next(play)
    play.start("Anna", "Ben", "Cleo")
    play.play_round()
    assert play.stored("wizardPlay.paused")["game"]["round"] == 1
    play.page.reload()
    assert play.page.is_visible("#resumeBanner")
