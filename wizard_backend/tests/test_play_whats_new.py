"""Website: the window that lists what changed since the last visit."""

from __future__ import annotations

import json

import pytest

from changelog import APP_VERSION, CHANGELOG


def _store(play, **values):
    """Put values into the browser as an earlier version would have left them."""
    play.page.goto(f"{play.base_url}/privacy")
    for key, value in values.items():
        play.page.evaluate(
            "([k, v]) => localStorage.setItem('wizardPlay.' + k, v)", [key, json.dumps(value)]
        )


def test_first_visit_shows_only_the_tour(play):
    play.open(returning=False)
    assert play.page.is_hidden("#newsModal") and play.page.is_visible("#tour")
    assert play.stored("wizardPlay.lastSeenVersion") == APP_VERSION


@pytest.mark.parametrize("lang", ["de", "en", "fr", "hi"])
def test_after_an_update_news_come_first_and_only_once(play, lang):
    _store(play, knownGroups=[{"id": 1, "name": "G", "code": "1234"}])
    play.open(lang, returning=False)
    assert play.page.is_visible("#newsModal") and play.page.is_hidden("#tour")
    shown = play.page.locator("#newsList li").all_inner_texts()
    assert shown == [c[lang] for r in CHANGELOG for c in r["changes"]]
    play.page.reload()
    assert play.page.is_visible("#newsModal")  # not read yet
    play.page.click("#newsClose")
    assert play.page.is_visible("#tour")
    play.page.click("#tourSkip")
    play.page.reload()
    assert play.page.is_hidden("#newsModal") and play.page.is_hidden("#tour")


@pytest.mark.parametrize("how", ["escape", "backdrop"])
def test_every_way_of_closing_counts(play, how):
    _store(play, knownGroups=[], tutorialDone=True)
    play.open(returning=False)
    if how == "escape":
        play.page.keyboard.press("Escape")
    else:
        play.page.mouse.click(3, 300)
    assert play.page.is_hidden("#newsModal")
    assert play.stored("wizardPlay.lastSeenVersion") == APP_VERSION


def test_skipped_versions_are_all_listed(play):
    play.open()
    versions = play.page.evaluate(
        """() => {
        const all = ["1.10.0", "1.9.1", "1.9.0", "1.2.0", "1.1.0"].map(v => ({ version: v, changes: [v] }));
        const since = last => releasesSince(last, all).map(r => r.version).join(" ");
        return [since("1.10.0"), since("1.9.1"), since("1.2.0"), since(null), since("x"), since("2.0.0")];
    }"""
    )
    everything = "1.10.0 1.9.1 1.9.0 1.2.0 1.1.0"
    assert versions == ["", "1.10.0", "1.10.0 1.9.1 1.9.0", everything, everything, ""]


def test_can_be_opened_again(play):
    play.open()
    assert play.page.is_hidden("#newsModal")
    assert APP_VERSION in play.page.inner_text("#newsOpen")
    play.page.click("#newsOpen")
    assert play.page.locator("#newsList li").count() >= 3
    play.page.click("#newsClose")
    assert play.page.is_hidden("#tour")


def test_paused_game_is_still_offered_after_the_update(play):
    play.open()
    play.start("Anna", "Ben", "Cleo")
    play.play_round()
    paused = play.stored("wizardPlay.paused")
    context = play.page.context
    page = context.new_page()  # without the marks of a returning visitor
    page.goto(f"{play.base_url}/privacy")
    page.evaluate("localStorage.removeItem('wizardPlay.lastSeenVersion')")
    page.goto(f"{play.base_url}/play?lang=en")
    assert page.is_visible("#newsModal")
    page.click("#newsClose")
    page.click("#resumeBanner .btn.primary")
    assert page.inner_text("#roundLabel") == "Round 2/20"
    assert page.evaluate("LS.get('wizardPlay.paused').game.round") == paused["game"]["round"]
