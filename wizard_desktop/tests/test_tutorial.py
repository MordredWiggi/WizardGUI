"""The first-run tour: shown once, harmless, and usable by keyboard."""

from __future__ import annotations

import json

import pytest
from PyQt6 import QtCore, QtTest, QtWidgets

import app_settings
import main_window
from changelog import APP_VERSION
from helpers import enter_round
from save_manager import SaveManager
from window import start, window  # noqa: F401  (window is a fixture)

Key = QtCore.Qt.Key


@pytest.fixture(autouse=True)
def settings_file(tmp_path, monkeypatch):
    path = tmp_path / "settings.json"
    monkeypatch.setattr(app_settings, "_SETTINGS_FILE", path)
    monkeypatch.setitem(app_settings._settings, "tutorial_done", False)
    monkeypatch.setitem(app_settings._settings, "last_seen_version", APP_VERSION)
    monkeypatch.setitem(app_settings._settings, "language", "en")
    return path


def _steps(window):  # noqa: F811
    return window._tutorial.overlay


def test_highlights_every_important_place_in_order(window, qapp):  # noqa: F811
    window.resize(1000, 700)
    window.start_tutorial()
    overlay = _steps(window)
    seen = []
    while window._tutorial is not None:
        qapp.processEvents()
        step = overlay.step
        seen.append(step.key)
        bubble, area = overlay._bubble.geometry(), overlay.rect()
        assert area.contains(bubble), step.key
        if step.targets():
            assert not overlay._hole.isEmpty(), step.key
            assert not overlay._hole.intersects(bubble), step.key
            for widget in step.targets():
                assert widget.isVisible() and widget.height() > 10, step.key
        else:
            assert overlay._hole.isEmpty()
        overlay.next()
    assert seen == [
        "welcome", "group", "players", "mode", "start", "entry", "complete", "actions", "done",
    ]


def test_leaves_no_trace_and_is_remembered(window, qapp, settings_file):  # noqa: F811
    before = window._stack.count()
    window.start_tutorial()
    assert window._stack.count() == before + 2
    while window._tutorial is not None:
        _steps(window).next()
    assert window._stack.count() == before
    assert window._stack.currentWidget() is window._setup_view
    assert window._setup_view._players == []  # sample players stay in the demo
    assert not window._save_manager.has_paused()
    assert window._save_manager.list_saved_games() == []
    assert window.submitted == []
    assert json.loads(settings_file.read_text())["tutorial_done"] is True


def test_keyboard(window, qapp):  # noqa: F811
    window.start_tutorial()
    overlay = _steps(window)
    QtTest.QTest.keyClick(overlay, Key.Key_Right)
    assert overlay.step.key == "group"
    QtTest.QTest.keyClick(overlay, Key.Key_Left)
    QtTest.QTest.keyClick(overlay, Key.Key_Left)  # already at the start
    assert overlay.step.key == "welcome"
    QtTest.QTest.keyClick(overlay, Key.Key_Escape)
    assert window._tutorial is None
    assert app_settings.is_tutorial_done()


def test_running_game_is_untouched(window, qapp):  # noqa: F811
    view = start(window)
    enter_round(view)
    view._player_cards[1]._spin_said.setValue(1)
    game = json.dumps(window._game.to_dict())
    paused = window._save_manager.load_paused()

    view.tutorial_requested.emit()
    while window._tutorial is not None:
        _steps(window).next()
    assert window._stack.currentWidget() is view
    assert json.dumps(window._game.to_dict()) == game
    assert window._save_manager.load_paused() == paused
    assert view._player_cards[1].get_current_bid() == 1


def test_language_can_be_changed_on_the_first_step(window, qapp):  # noqa: F811
    window.start_tutorial()
    overlay = _steps(window)
    overlay._language_buttons["fr"].click()
    assert app_settings.get_language() == "fr"
    assert overlay._title.text() == app_settings.t("tour_welcome_title")
    assert window._setup_view._btn_start.text() == app_settings.t("start_game")
    assert window._tutorial._setup._btn_start.text() == app_settings.t("start_game")
    overlay.next()
    assert not overlay._languages.isVisible()
    overlay.finish()


def test_starting_twice_opens_one_tour(window):  # noqa: F811
    window.start_tutorial()
    first = window._tutorial
    window.start_tutorial()
    assert window._tutorial is first
    first.overlay.finish()


def test_settings_offer_a_replay(window, monkeypatch):  # noqa: F811
    import dialogs

    monkeypatch.setitem(app_settings._settings, "tutorial_done", True)

    def click_tutorial(dialog):
        dialog.btn_tutorial.click()
        return True

    monkeypatch.setattr(dialogs.SettingsDialog, "exec", click_tutorial)
    window._setup_view._on_settings()
    assert window._tutorial is not None
    window._tutorial.overlay.finish()


# ── Startup ─────────────────────────────────────────────────────────────────


@pytest.fixture
def startup(qapp, tmp_path, monkeypatch):
    """A main window whose startup steps are only recorded."""
    calls = []
    monkeypatch.setattr(main_window, "SaveManager", lambda: SaveManager(tmp_path / "games"))
    monkeypatch.setattr(main_window.MainWindow, "_check_migration", lambda s: calls.append("migration"))
    monkeypatch.setattr(main_window.MainWindow, "_retry_pending_sync", lambda s: calls.append("sync"))
    win = main_window.MainWindow()
    yield win, calls
    win.close()
    win.deleteLater()


def test_first_start_shows_the_tour_before_other_windows(startup):
    win, calls = startup
    QtTest.QTest.qWait(700)  # the window starts it by itself
    assert win._tutorial is not None and calls == []
    win._tutorial.overlay.finish()
    assert calls == ["migration"]
    QtTest.QTest.qWait(1100)
    assert calls == ["migration", "sync"]


def test_later_starts_do_not_show_it_again(startup, settings_file):
    win, calls = startup
    win._run_startup()
    win._tutorial.overlay.finish()
    # Next launch, also of a newer version: the settings file is read again.
    app_settings._settings["tutorial_done"] = False
    app_settings.load_settings()
    win._run_startup()
    assert win._tutorial is None
    assert calls == ["migration", "migration"]


def test_every_language_fits(window, qapp, monkeypatch):  # noqa: F811
    window.resize(1000, 650)
    for lang in ("de", "en", "fr", "hi"):
        monkeypatch.setitem(app_settings._settings, "language", lang)
        window.start_tutorial()
        overlay = _steps(window)
        while window._tutorial is not None:
            qapp.processEvents()
            assert overlay.rect().contains(overlay._bubble.geometry())
            for label in overlay._bubble.findChildren(QtWidgets.QPushButton):
                if label.isVisible():
                    assert label.width() >= label.fontMetrics().horizontalAdvance(label.text())
            overlay.next()
