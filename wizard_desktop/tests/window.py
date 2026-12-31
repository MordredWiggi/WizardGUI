"""The real main window for tests: own save folder, no network, no modal waits."""

from __future__ import annotations

import pytest
from PyQt6 import QtWidgets

import dialogs
import main_window
from save_manager import SaveManager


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
    monkeypatch.setattr(main_window, "SaveManager", lambda: SaveManager(tmp_path / "games"))
    monkeypatch.setattr(main_window.MainWindow, "_check_migration", lambda self: None)
    monkeypatch.setattr(main_window.MainWindow, "_retry_pending_sync", lambda self: None)
    # Startup windows have their own tests.
    monkeypatch.setattr(main_window.MainWindow, "_run_startup", lambda self: None)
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


GROUP = {"name": "G", "code": "1234"}


def start(window, names=("A", "B", "C"), group=GROUP, mode="standard"):
    """Start a game through the main window; the first player deals first."""
    window._on_start_game([{"name": n} for n in names], mode, group)
    window._game.initial_dealer_index = 0
    window._game_view._refresh_scores()
    return window._game_view
