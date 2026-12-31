"""Website: removing a player from the running game."""

from __future__ import annotations

import pytest


def _remove(play, name, length=None):
    play.page.click("#optionsBtn")
    play.page.click("#removeBtn")
    assert play.page.is_disabled("#confirmRemoveBtn")  # nobody preselected
    play.page.click(f"#removePlayers .pill:has-text('{name}')")
    if length is not None:
        play.page.click(f"#removeLengths .pill:has-text('round {length}')")
    assert play.page.inner_text("#confirmRemoveBtn") == f"Remove {name}"
    play.page.click("#confirmRemoveBtn")


def _dealer(play):
    return play.page.inner_text(".pcard.dealer .pname")


def test_normal_length_and_undo(play):
    play.open()
    play.start("Anna", "Ben", "Cleo", "Dora")
    for _ in range(2):
        play.play_round()
    colours = play.page.evaluate("[...document.querySelectorAll('.pcard')].map(c => c.style.color)")
    play.page.fill("#bid-2", "2")
    assert _dealer(play) == "Cleo"

    _remove(play, "Ben")
    assert play.names() == ["Anna", "Cleo", "Dora"]
    assert "3/20" in play.round_label()
    assert _dealer(play) == "Cleo"
    assert play.page.input_value("#bid-1") == "2"  # Cleo's number moved along
    assert (
        play.page.evaluate("[...document.querySelectorAll('.pcard')].map(c => c.style.color)")
        == colours[:1] + colours[2:]
    )

    play.page.click("#undoBtn")
    assert "Ben" in play.confirm()
    assert play.names() == ["Anna", "Ben", "Cleo", "Dora"]
    assert "3/15" in play.round_label() and _dealer(play) == "Cleo"
    assert play.page.input_value("#bid-2") == "2"
    play.page.click("#undoBtn")
    play.confirm()
    assert "2/15" in play.round_label()


def test_kept_length_survives_a_reload_and_counts_in_full(play, client):
    play.open()
    play.create_group()
    play.start("Anna", "Ben", "Cleo", "Dora", "Emil")
    for _ in range(3):
        play.play_round()
    _remove(play, "Emil", length=12)
    play.open()  # the browser discarded the tab
    play.page.click("#resumeBanner .btn.primary")
    assert play.names() == ["Anna", "Ben", "Cleo", "Dora"]
    assert "4/12" in play.round_label()

    with play.page.expect_response("**/api/games") as answer:
        for _ in range(9):
            play.play_round()
    sent = answer.value.request.post_data_json
    assert [p["name"] for p in sent["players"]].count("Emil") == 0
    assert sent["num_players"] == 4 and "planned_rounds" not in sent
    assert {p["total_rounds"] for p in sent["players"]} == {12}
    assert len(play.podium()) == 4
    board = client.get("/api/leaderboard/group/1234").json()
    assert sorted(row["name"] for row in board) == ["Anna", "Ben", "Cleo", "Dora"]


def test_two_players_must_remain(play):
    play.open()
    play.start("Anna", "Ben", "Cleo")
    _remove(play, "Anna")
    assert "1/30" in play.round_label()
    play.page.click("#optionsBtn")
    assert play.page.is_disabled("#removeBtn")
    assert play.page.is_visible("#removeHint")
    play.page.click("#optionsModal >> text=Close")
    # A mistake before the first round can be undone, too.
    play.page.click("#undoBtn")
    play.confirm()
    assert play.names() == ["Anna", "Ben", "Cleo"]
    assert play.page.is_disabled("#undoBtn")


def test_cancel_changes_nothing(play):
    play.open()
    play.start("Anna", "Ben", "Cleo")
    before = play.page.evaluate("JSON.stringify(game)")
    play.page.click("#optionsBtn")
    play.page.click("#removeBtn")
    play.page.click("#removePlayers .pill >> nth=0")
    play.page.keyboard.press("Escape")
    assert play.page.is_hidden("#removeModal")
    assert play.page.evaluate("JSON.stringify(game)") == before


def test_early_end_after_somebody_left(play):
    play.open()
    play.start("Anna", "Ben", "Cleo", "Dora")
    play.play_round()
    _remove(play, "Dora", length=15)
    for _ in range(2):
        play.play_round()
    play.page.click("#optionsBtn")
    play.page.click("#endEarlyBtn")
    assert "3 of 15 rounds" in play.confirm()
    assert [name for name, _ in play.podium()] == ["Anna", "Ben", "Cleo"]


def test_names_are_never_interpreted_as_html(play):
    play.open()
    play.start("<b>x</b>", "Ben", "Cleo")
    play.page.click("#optionsBtn")
    play.page.click("#removeBtn")
    assert play.page.locator("#removePlayers b").count() == 0
    play.page.click("#removePlayers .pill >> nth=0")
    assert "<b>x</b>" in play.page.inner_text("#confirmRemoveBtn")


def test_random_games_undo_to_exactly_the_earlier_state(play):
    """The same stress test as on the desktop, against the page's own code."""
    play.open()
    failures = play.page.evaluate(
        """() => {
        const problems = [];
        for (let seed = 1; seed <= 200; seed++) {
            let x = seed * 7919;
            const rnd = n => { x = (x * 1103515245 + 12345) % 2147483648; return Math.floor(x / 65536) % n; };
            const n = 3 + rnd(6);
            const g = { mode: "standard", round: 0, dealer0: rnd(n), bombs: [], totalRounds: null, removed: [],
                        players: Array.from({ length: n }, (_, i) => ({ name: "P" + i, avatar: "", rounds: [] })) };
            const states = [JSON.stringify(g)];
            const undo = () => {
                if (undoBringsBack(g)) undoRemoval(g);
                else { g.players.forEach(p => p.rounds.pop()); g.bombs.pop(); g.round -= 1; }
                states.pop();
            };
            for (let step = 0; step < 40; step++) {
                const action = rnd(100);
                if (action < 20) { if (states.length > 1) undo(); }
                else if (action < 35 && canRemovePlayer(g)) {
                    const dealer = g.players[dealerIndex(g)].name, seat = rnd(g.players.length);
                    const next = g.players[(dealerIndex(g) + 1) % g.players.length].name;
                    const leaver = g.players[seat].name;
                    removePlayerFromGame(g, seat, rnd(2) === 1);
                    if (g.players[dealerIndex(g)].name !== (leaver === dealer ? next : dealer)) problems.push("dealer " + seed);
                    originalSeats(g).forEach((s, i) => { if (g.players[i].name !== "P" + s) problems.push("seat " + seed); });
                    states.push(JSON.stringify(g));
                } else if (!isGameOver(g)) {
                    g.players.forEach(p => p.rounds.push({ said: rnd(4), achieved: rnd(4) }));
                    g.bombs.push(false); g.round += 1;
                    states.push(JSON.stringify(g));
                }
                if (JSON.stringify(g) !== states[states.length - 1]) problems.push("state " + seed);
            }
            while (states.length > 1) { undo(); if (JSON.stringify(g) !== states[states.length - 1]) problems.push("undo " + seed); }
        }
        return problems;
    }"""
    )
    assert failures == []


@pytest.mark.parametrize("lang", ["de", "fr", "hi"])
def test_other_languages(play, lang):
    play.open(lang)
    play.start("Anna", "Ben", "Cleo")
    play.page.click("#optionsBtn")
    play.page.click("#removeBtn")
    play.page.click("#removePlayers .pill >> nth=1")
    assert "{" not in play.page.inner_text("#removeModal")
    assert "Ben" in play.page.inner_text("#confirmRemoveBtn")
    play.page.click("#confirmRemoveBtn")
    assert "{" not in play.page.inner_text("#toast")
