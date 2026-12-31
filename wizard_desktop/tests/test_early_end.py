"""Ending a game early: model, saves, upload payload and the user flow."""

from __future__ import annotations

import json

import pytest
from PyQt6 import QtWidgets

import dialogs
import main_window
from game_control import GameControl, completion_percent, is_finished, planned_rounds
from game_view import GameView
from helpers import enter_round, new_game, play_rounds
from leaderboard_client import build_game_submission, compute_game_hash
from save_manager import SaveManager


# ── Model ───────────────────────────────────────────────────────────────────


def test_end_early_makes_the_game_final():
    game = new_game("A", "B", "C")
    play_rounds(game, 14)
    scores = [p.current_score for p in game.players]
    assert not game.is_game_over
    assert game.end_early()
    assert game.is_game_over
    assert game.current_round_display == 14
    assert game.completion_percent == 70
    assert not game.can_undo and not game.undo_round()
    assert not game.end_early()  # only once
    assert [p.current_score for p in game.players] == scores


def test_end_early_needs_a_completed_round():
    game = new_game("A", "B", "C")
    assert not game.can_end_early and not game.end_early()
    assert not game.is_game_over


def test_complete_game_cannot_be_ended_early():
    game = new_game("A", "B", "C")
    play_rounds(game, 20)
    assert game.is_game_over and not game.can_end_early and not game.end_early()
    assert "ended_early" not in game.to_dict()


@pytest.mark.parametrize(
    "played, total, percent", [(1, 30, 3), (10, 15, 67), (1, 8, 13), (14, 20, 70), (20, 20, 100)]
)
def test_completion_percent(played, total, percent):
    assert completion_percent(played, total) == percent


def test_save_round_trip_and_old_saves():
    game = new_game("A", "B", "C")
    play_rounds(game, 5)
    running = json.loads(json.dumps(game.to_dict()))
    assert "ended_early" not in running and not is_finished(running)
    assert not GameControl.from_dict(running).is_game_over  # like an old save

    game.end_early()
    ended = json.loads(json.dumps(game.to_dict()))
    assert is_finished(ended) and planned_rounds(ended) == 20
    restored = GameControl.from_dict(ended)
    assert restored.is_game_over and restored.round_number == 5


def test_submission_carries_the_planned_length_only_when_ended_early():
    game = new_game("A", "B", "C")
    play_rounds(game, 14)
    running_hash = compute_game_hash(game.to_dict())
    game.end_early()
    payload = build_game_submission(game.to_dict(), group_code="1234")
    assert payload["planned_rounds"] == 20
    assert {p["total_rounds"] for p in payload["players"]} == {14}
    assert payload["game_hash"] == running_hash

    full = new_game("A", "B", "C")
    play_rounds(full, 20)
    assert "planned_rounds" not in build_game_submission(full.to_dict())


# ── User flow ───────────────────────────────────────────────────────────────


class FakeDialogs:
    """Answers every WarningDialog and remembers what it said."""

    def __init__(self, monkeypatch, answer=True):
        self.answer = answer
        self.messages: list[str] = []
        self.buttons: list[str] = []
        outer = self

        def fake_exec(dialog):
            texts = [w.text() for w in dialog.findChildren(QtWidgets.QLabel)]
            outer.messages.append("\n".join(texts))
            outer.buttons.append(dialog.btn_ok.text())
            return outer.answer

        monkeypatch.setattr(dialogs.WarningDialog, "exec", fake_exec)


@pytest.fixture
def window(qapp, tmp_path, monkeypatch):
    """The real main window with its own save folder and no network."""
    monkeypatch.setattr(main_window, "SaveManager", lambda: SaveManager(tmp_path / "games"))
    monkeypatch.setattr(main_window.MainWindow, "_check_migration", lambda self: None)
    monkeypatch.setattr(main_window.MainWindow, "_retry_pending_sync", lambda self: None)
    win = main_window.MainWindow()
    win.submitted = []
    win.podiums = []

    class FakeWorker:
        def __init__(self, client, payload):
            win.submitted.append(payload)
            self.finished = self

        def connect(self, slot):
            self.slot = slot

        def start(self):
            pass

    monkeypatch.setattr("leaderboard_client.GameSubmitWorker", FakeWorker)

    def fake_podium(dialog):
        note = dialog.findChild(QtWidgets.QLabel, "podium_note")
        win.podiums.append(note.text() if note else "")
        return False  # closed with X: the finished game stays visible

    monkeypatch.setattr(dialogs.PodiumDialog, "exec", fake_podium)
    yield win
    win.close()
    win.deleteLater()


def _start(window, names=("A", "B", "C"), group={"name": "G", "code": "1234"}):
    window._on_start_game([{"name": n} for n in names], "standard", group)
    return window._game_view


def test_cancelling_the_confirmation_changes_nothing(window, monkeypatch):
    view = _start(window)
    enter_round(view)
    FakeDialogs(monkeypatch, answer=False)
    view.btn_end_early.click()
    assert not window._game.is_game_over
    assert window._save_manager.has_paused()
    assert window.submitted == []


def test_full_flow_submits_scaled_game_and_locks_it(window, monkeypatch):
    view = _start(window)
    assert not view.btn_end_early.isEnabled()  # nothing to rate yet
    for _ in range(3):
        enter_round(view)
    assert window._save_manager.has_paused()

    asked = FakeDialogs(monkeypatch)
    view.btn_end_early.click()
    assert "3" in asked.messages[0] and "20" in asked.messages[0] and "15" in asked.messages[0]

    assert len(window.submitted) == 1
    assert window.submitted[0]["planned_rounds"] == 20
    assert window.podiums and "3" in window.podiums[0] and "15" in window.podiums[0]
    # Never offered for resuming, and nothing left that could change it.
    assert not window._save_manager.has_paused()
    assert not window._setup_view._resume_panel.isVisibleTo(window._setup_view)
    for button in (view.btn_round_done, view.btn_undo, view.btn_end_early):
        assert not button.isEnabled()
    view._on_round_done()
    view._on_end_early()
    window._on_home()
    assert window._game.round_number == 3
    assert len(window.submitted) == 1
    assert not window._save_manager.has_paused()


def test_open_entries_are_mentioned(window, monkeypatch):
    view = _start(window)
    enter_round(view)
    asked = FakeDialogs(monkeypatch, answer=False)
    view._on_end_early()
    view._player_cards[1]._spin_said.setValue(2)
    view._on_end_early()
    from app_settings import t

    hint = t("end_early_open_entries", n=2)
    assert hint not in asked.messages[0]
    assert hint in asked.messages[1]


def test_failed_upload_is_retried_with_the_same_scaling(window, monkeypatch):
    view = _start(window)
    enter_round(view)
    FakeDialogs(monkeypatch)
    view._on_end_early()
    window._on_submit_result(None)  # server unreachable

    pending = window._save_manager.list_pending_sync_games()
    assert len(pending) == 1
    retry = build_game_submission(pending[0]["game"], group_code=pending[0]["group_code"])
    assert retry["planned_rounds"] == 20
    assert retry["game_hash"] == window.submitted[0]["game_hash"]


def test_game_without_group_is_kept_for_later(window, monkeypatch):
    view = _start(window, group=None)
    enter_round(view)
    FakeDialogs(monkeypatch)
    monkeypatch.setattr(main_window.OfflineGameReminderDialog, "exec", lambda self: True)
    view._on_end_early()
    assert window.submitted == []
    pending = window._save_manager.list_pending_sync_games()
    assert is_finished(pending[0]["game"])
    assert "%" not in window.podiums[0]  # no ELO without a group


def test_loaded_early_ended_game_is_read_only(window, monkeypatch, tmp_path):
    game = new_game("A", "B", "C")
    play_rounds(game, 5)
    game.end_early()
    path = window._save_manager.save_game(game.to_dict(), "ended")
    window._on_load_game_from_path(path)
    view = window._game_view
    assert not view.btn_round_done.isEnabled()
    assert not view.btn_undo.isEnabled()
    enter_round(view)
    assert window._game.round_number == 5 and window.submitted == []


def test_old_elo_badges_do_not_leak_into_a_resumed_game(window):
    _start(window)
    window._last_elo_deltas = [{"name": "A", "delta": 50}]
    window._on_home()
    window._on_resume_game()
    assert window._last_elo_deltas == []


def test_normal_game_still_ends_on_its_own(window, qapp):
    view = _start(window, names=("A", "B", "C", "D", "E", "F"))
    for _ in range(10):
        enter_round(view)
    qapp.processEvents()
    assert window._game.is_game_over and not window._game.ended_early
    assert len(window.submitted) == 1 and "planned_rounds" not in window.submitted[0]
    assert window.podiums == [""]
    assert not view.btn_round_done.isEnabled()


def test_early_end_in_every_language_and_theme(qapp, monkeypatch):
    """No missing placeholder and no crash in any language."""
    import app_settings

    asked = FakeDialogs(monkeypatch, answer=False)
    for lang in ("de", "en", "fr", "hi"):
        monkeypatch.setitem(app_settings._settings, "language", lang)
        game = new_game("A", "B")
        play_rounds(game, 1)
        view = GameView(game)
        view.retranslate_ui()
        view._on_end_early()
        assert "{" not in asked.messages[-1]
        view.deleteLater()
    assert len(set(asked.buttons)) == 4
