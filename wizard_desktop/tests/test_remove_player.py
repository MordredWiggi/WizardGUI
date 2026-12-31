"""Removing a player from the running game."""

from __future__ import annotations

import json
import random
from pathlib import Path

import pytest

import dialogs
from game_control import GameControl, RoundResult, is_finished, planned_rounds
from game_view import GameView
from helpers import enter_round, new_game, play_rounds
from leaderboard_client import build_game_submission
from window import FakeDialogs, start, window  # noqa: F401  (window is a fixture)

FIXTURE = Path(__file__).resolve().parents[2] / "test_fixtures" / "removed_players.json"


def _names(game):
    return [p.name for p in game.players]


def _dealer(game):
    return game.current_dealer.name


# ── Model ───────────────────────────────────────────────────────────────────


def test_leaver_is_gone_and_the_others_keep_their_points():
    game = new_game("A", "B", "C", "D")
    play_rounds(game, 8)
    scores = {p.name: p.current_score for p in game.players}
    assert game.remove_player(1)
    assert _names(game) == ["A", "C", "D"]
    assert {p.name: p.current_score for p in game.players} == {
        n: s for n, s in scores.items() if n != "B"
    }
    assert game.round_number == 8 and game.cards_this_round == 9
    payload = build_game_submission(game.to_dict())
    assert payload["num_players"] == 3
    assert [p["name"] for p in payload["players"]] == ["A", "C", "D"]


@pytest.mark.parametrize("keep, total", [(False, 20), (True, 15)])
def test_both_lengths(keep, total):
    game = new_game("A", "B", "C", "D")
    play_rounds(game, 8)
    game.remove_player(0, keep_length=keep)
    assert game.total_rounds == total
    play_rounds(game, total - 8 - 1)
    assert not game.is_game_over
    play_rounds(game, 1)
    assert game.is_game_over
    data = game.to_dict()
    assert is_finished(data) and planned_rounds(data) == total
    # Played to the agreed end, so it counts in full.
    assert "planned_rounds" not in build_game_submission(data)


def test_early_end_after_a_removal_uses_the_agreed_length():
    game = new_game("A", "B", "C", "D")
    play_rounds(game, 8)
    game.remove_player(3, keep_length=True)
    play_rounds(game, 4)
    assert game.completion_percent == 80
    game.end_early()
    assert build_game_submission(game.to_dict())["planned_rounds"] == 15


def test_two_players_must_remain():
    game = new_game("A", "B")
    assert not game.can_remove_player and not game.remove_player(0)
    game = new_game("A", "B", "C")
    assert game.remove_player(0) and not game.remove_player(0)
    assert _names(game) == ["B", "C"]


def test_not_possible_once_the_game_is_over():
    game = new_game("A", "B", "C")
    play_rounds(game, 5)
    game.end_early()
    assert not game.remove_player(0)


def test_before_the_first_round():
    game = new_game("A", "B", "C")
    assert game.remove_player(2)
    assert game.total_rounds == 30 and game.can_undo
    assert game.undo() and _names(game) == ["A", "B", "C"] and not game.can_undo


@pytest.mark.parametrize("rounds", range(9))
@pytest.mark.parametrize("seat", range(4))
def test_dealer_order_continues(rounds, seat):
    """Same dealer as before; if the dealer left, the next one in order."""
    names = ["A", "B", "C", "D"]
    game = new_game(*names, dealer=2)
    play_rounds(game, rounds)
    before = game.current_dealer_index
    order = [names[(before + k) % 4] for k in range(4) if (before + k) % 4 != seat]
    game.remove_player(seat)
    for expected in order + order:
        assert _dealer(game) == expected
        play_rounds(game, 1)


def test_very_large_group_has_only_one_length():
    game = new_game(*"ABCDEFGHIJ")
    assert game.total_rounds == game.total_rounds_after_removal == 6
    game.remove_player(0, keep_length=True)
    assert game.total_rounds_override is None


def test_colours_stay_with_the_player():
    game = new_game("A", "B", "C", "D", "E")
    game.remove_player(1)
    game.remove_player(2)  # D
    assert _names(game) == ["A", "C", "E"]
    assert game.original_seats == [0, 2, 4]


def test_undo_goes_back_step_by_step():
    game = new_game("A", "B", "C", "D")
    play_rounds(game, 2)
    game.remove_player(1, keep_length=True)
    play_rounds(game, 1)
    assert game.undo_brings_back is None
    game.undo()
    assert game.round_number == 2 and game.undo_brings_back.name == "B"
    game.undo()
    assert _names(game) == ["A", "B", "C", "D"] and game.total_rounds == 15
    assert len(game.players[1].round_results) == 2
    game.undo()
    assert game.round_number == 1


@pytest.mark.parametrize("mode", ["standard", "multiplicative", "anniversary"])
@pytest.mark.parametrize("seed", range(40))
def test_random_games_can_be_undone_and_saved_at_any_point(mode, seed):
    """Every undo must lead back to exactly the state before that step."""
    rng = random.Random(seed)
    names = [f"P{i}" for i in range(rng.randint(3, 8))]
    game = new_game(*names, mode=mode, dealer=rng.randrange(len(names)))
    history = [json.dumps(game.to_dict())]
    for _ in range(40):
        action = rng.random()
        if action < 0.2 and game.can_undo:
            assert game.undo()
            history.pop()
        elif action < 0.35 and game.can_remove_player:
            assert game.remove_player(rng.randrange(game.num_players), rng.random() < 0.5)
            history.append(json.dumps(game.to_dict()))
        elif not game.is_game_over:
            cloud = 1 if mode == "anniversary" and rng.random() < 0.3 else 0
            results = [
                RoundResult(rng.randint(0, 3), rng.randint(0, 3), cloud if seat == 0 else 0)
                for seat in range(game.num_players)
            ]
            game.submit_round(results, bomb_played=mode == "anniversary" and rng.random() < 0.2)
            history.append(json.dumps(game.to_dict()))
        assert json.dumps(game.to_dict()) == history[-1]
        assert all(len(p.scores) == game.round_number + 1 for p in game.players)
        assert game.round_number <= game.total_rounds
        # Closing and resuming at this point changes nothing.
        game = GameControl.from_dict(json.loads(history[-1]))
        assert json.dumps(game.to_dict()) == history[-1]
        assert len(game.averages) == game.round_number + 1
    while game.can_undo:
        game.undo()
        history.pop()
        assert json.dumps(game.to_dict()) == history[-1]
    assert len(history) == 1 and _names(game) == names


def test_shared_save_file():
    """The same file is checked by the Android tests."""
    fixture = json.loads(FIXTURE.read_text(encoding="utf-8"))
    game = GameControl.from_dict(fixture["game"])
    expected = fixture["expected"]
    assert game.to_dict() == fixture["game"]
    assert game.total_rounds == expected["total_rounds"]
    assert _dealer(game) == expected["dealer"]
    assert game.original_seats == expected["original_seats"]
    assert {p.name: p.current_score for p in game.players} == expected["scores"]
    submission = build_game_submission(fixture["game"], played_at="x")
    submission.pop("game_hash")
    assert submission == expected["submission"]
    game.undo()
    assert game.undo_brings_back.name == expected["undo_after_one_round"]


# ── User flow ───────────────────────────────────────────────────────────────


def _answer(monkeypatch, seat, keep=False, accept=True):
    """Click through the real dialog instead of waiting for a user."""
    seen = []

    def fake_exec(dialog):
        assert not dialog.btn_ok.isEnabled()  # nobody chosen yet
        if seat is not None:
            dialog._player_group.button(seat).click()
        if keep:
            dialog._length_group.button(1).click()
        seen.append((dialog.btn_ok.isEnabled(), dialog.btn_ok.text()))
        return accept

    monkeypatch.setattr(dialogs.RemovePlayerDialog, "exec", fake_exec)
    return seen


def test_full_flow(window, monkeypatch):  # noqa: F811
    view = start(window, ("Anna", "Ben", "Cleo", "Dora"))
    for _ in range(3):
        enter_round(view)
    view._player_cards[2]._spin_said.setValue(2)  # already typed for this round
    view._player_cards[1]._spin_said.setValue(3)  # the leaver's number
    colours = {c.player_name: c.color for c in view._player_cards}

    seen = _answer(monkeypatch, seat=1, keep=True)
    view.btn_remove.click()
    assert seen[0][0] and "Ben" in seen[0][1]
    assert [c.player_name for c in view._player_cards] == ["Anna", "Cleo", "Dora"]
    assert [c.get_current_bid() for c in view._player_cards] == [0, 2, 0]
    assert all(colours[c.player_name] == c.color for c in view._player_cards)
    assert "4/15" in view.lbl_round_header.text()

    # The snapshot is current, so a crash right now would not bring Ben back.
    window._on_home()
    window._on_resume_game()
    view = window._game_view
    assert [c.player_name for c in view._player_cards] == ["Anna", "Cleo", "Dora"]
    for _ in range(12):
        enter_round(view)
    assert window._game.is_game_over
    sent = window.submitted[0]
    assert [p["name"] for p in sent["players"]] == ["Anna", "Cleo", "Dora"]
    assert sent["num_players"] == 3 and "planned_rounds" not in sent


def test_cancel_changes_nothing(window, monkeypatch):  # noqa: F811
    view = start(window, ("A", "B", "C"))
    before = window._game.to_dict()
    _answer(monkeypatch, seat=0, accept=False)
    view.btn_remove.click()
    assert window._game.to_dict() == before


def test_wrong_player_can_be_brought_back(window, monkeypatch):  # noqa: F811
    view = start(window, ("Anna", "Ben", "Cleo"))
    enter_round(view)
    _answer(monkeypatch, seat=0)
    view.btn_remove.click()
    assert not view.btn_remove.isEnabled()  # only two left
    view._player_cards[0]._spin_said.setValue(2)

    asked = FakeDialogs(monkeypatch)
    view.btn_undo.click()
    assert "Anna" in asked.messages[0]
    assert [c.player_name for c in view._player_cards] == ["Anna", "Ben", "Cleo"]
    assert [c.get_current_bid() for c in view._player_cards] == [0, 2, 0]
    assert view.btn_remove.isEnabled()
    paused = window._save_manager.load_paused()["game"]
    assert len(paused["players"]) == 3 and "removed_players" not in paused


def test_undone_round_is_saved(window, monkeypatch):  # noqa: F811
    view = start(window)
    enter_round(view)
    enter_round(view)
    FakeDialogs(monkeypatch)
    view.btn_undo.click()
    assert window._save_manager.load_paused()["game"]["round_number"] == 1


def test_anniversary_inputs_survive(window, monkeypatch):  # noqa: F811
    view = start(window, ("A", "B", "C"), mode="anniversary")
    view.chk_bomb.setChecked(True)
    view._player_cards[2]._spin_said.setValue(1)
    view._player_cards[2].set_cloud(-1)
    _answer(monkeypatch, seat=0)
    view.btn_remove.click()
    assert view.chk_bomb.isChecked()
    assert view._player_cards[1].get_cloud() == -1
    # Only one player can hold the cloud, also on the rebuilt cards.
    view._player_cards[0].set_cloud(1)
    assert view._player_cards[1].get_cloud() == 0


def test_dialog_in_every_language(qapp, monkeypatch):
    import app_settings
    from PyQt6 import QtWidgets

    for lang in ("de", "en", "fr", "hi"):
        monkeypatch.setitem(app_settings._settings, "language", lang)
        game = new_game("A", "B", "C")
        view = GameView(game)
        dialog = dialogs.RemovePlayerDialog(view, game)
        dialog._player_group.button(1).click()
        texts = [
            w.text()
            for kind in (QtWidgets.QLabel, QtWidgets.QAbstractButton)
            for w in dialog.findChildren(kind)
        ]
        assert not any("{" in text for text in texts)
        view.deleteLater()
