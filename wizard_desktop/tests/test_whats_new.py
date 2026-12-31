"""The window that lists what changed since the last version."""

from __future__ import annotations

import json

import pytest
from PyQt6 import QtWidgets

import app_settings
import main_window
import whats_new
from changelog import APP_VERSION, CHANGELOG
from save_manager import SaveManager
from whats_new import WhatsNewDialog, mark_as_seen, parse_version, releases_since


def _release(version, *texts):
    texts = texts or (f"Change in {version}",)
    return {"version": version, "changes": [dict.fromkeys(("de", "en", "fr", "hi"), x) for x in texts]}


HISTORY = [_release(v) for v in ("1.10.0", "1.9.1", "1.9.0", "1.2.0", "1.1.0")]


# ── Which versions ──────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "last_seen, expected",
    [
        ("1.10.0", []),
        ("1.9.1", ["1.10.0"]),  # not compared as text
        ("1.2.0", ["1.10.0", "1.9.1", "1.9.0"]),  # skipped versions are included
        ("1.0.8", ["1.10.0", "1.9.1", "1.9.0", "1.2.0", "1.1.0"]),
        (None, ["1.10.0", "1.9.1", "1.9.0", "1.2.0", "1.1.0"]),
        ("garbage", ["1.10.0", "1.9.1", "1.9.0", "1.2.0", "1.1.0"]),
        ("2.0.0", []),  # downgraded
    ],
)
def test_releases_since(last_seen, expected):
    assert [r["version"] for r in releases_since(last_seen, HISTORY)] == expected


def test_current_version_has_an_entry():
    assert CHANGELOG[0]["version"] == APP_VERSION
    assert releases_since(APP_VERSION) == []


# ── New device or update ────────────────────────────────────────────────────


@pytest.fixture
def device(tmp_path, monkeypatch):
    """Paths of a pretend device; starts without any trace of the app."""
    settings, data = tmp_path / "settings.json", tmp_path / "data"
    monkeypatch.setattr(app_settings, "_SETTINGS_FILE", settings)
    monkeypatch.setattr(app_settings, "_DATA_DIR", data)
    monkeypatch.setattr(
        app_settings, "_settings", {**app_settings._settings, "last_seen_version": None}
    )
    return settings, data


def test_new_device_is_not_told_about_old_news(device):
    app_settings.load_settings()
    assert releases_since(app_settings.get_last_seen_version()) == []
    assert json.loads(device[0].read_text())["last_seen_version"] == APP_VERSION


def test_update_with_a_settings_file(device):
    device[0].write_text(json.dumps({"language": "fr"}))
    app_settings.load_settings()
    assert releases_since(app_settings.get_last_seen_version()) == CHANGELOG


def test_update_of_somebody_who_never_changed_a_setting(device):
    device[1].mkdir()  # only saved games exist
    app_settings.load_settings()
    assert releases_since(app_settings.get_last_seen_version()) == CHANGELOG


def test_downgrade_does_not_reset(device):
    app_settings.set_last_seen_version("99.0.0")
    mark_as_seen()
    assert app_settings.get_last_seen_version() == "99.0.0"


# ── Startup ─────────────────────────────────────────────────────────────────


@pytest.fixture
def startup(qapp, tmp_path, device, monkeypatch):
    calls = []
    monkeypatch.setattr(main_window, "SaveManager", lambda: SaveManager(tmp_path / "games"))
    monkeypatch.setattr(main_window.MainWindow, "_check_saved_games", lambda s: calls.append("games"))
    monkeypatch.setattr(main_window.MainWindow, "start_tutorial", lambda s: calls.append("tour"))
    monkeypatch.setattr(
        WhatsNewDialog,
        "exec",
        lambda d: calls.append([w.text() for w in d.findChildren(QtWidgets.QLabel)]),
    )
    win = main_window.MainWindow()
    yield win, calls
    win.close()
    win.deleteLater()


def test_shown_exactly_once_after_an_update(startup, monkeypatch):
    win, calls = startup
    monkeypatch.setitem(app_settings._settings, "tutorial_done", True)
    win._run_startup()
    assert len(calls) == 2 and calls[1] == "games"
    assert CHANGELOG[0]["changes"][0][app_settings.get_language()] in calls[0]
    calls.clear()
    win._run_startup()
    assert calls == ["games"]


def test_not_shown_on_a_new_device(startup, monkeypatch):
    win, calls = startup
    monkeypatch.setitem(app_settings._settings, "tutorial_done", True)
    monkeypatch.setitem(app_settings._settings, "last_seen_version", APP_VERSION)
    win._run_startup()
    assert calls == ["games"]


# ── Dialog ──────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("lang", ["de", "en", "fr", "hi"])
def test_dialog_lists_everything_in_the_chosen_language(qapp, monkeypatch, lang):
    monkeypatch.setitem(app_settings._settings, "language", lang)
    dialog = WhatsNewDialog(None, CHANGELOG)
    texts = [w.text() for w in dialog.findChildren(QtWidgets.QLabel)]
    for release in CHANGELOG:
        assert app_settings.t("news_version", v=release["version"]) in texts
        for change in release["changes"]:
            assert change[lang] in texts


def test_many_skipped_versions_stay_scrollable(qapp):
    releases = [_release(f"1.{i}.0", "One change", "Another change") for i in range(40, 0, -1)]
    dialog = WhatsNewDialog(None, releases)
    dialog.show()
    qapp.processEvents()
    assert dialog.height() < 620
    scroll = dialog.findChild(QtWidgets.QScrollArea)
    assert scroll.verticalScrollBar().maximum() > 0
    dialog.close()


def test_parse_version():
    assert parse_version("1.10.0") > parse_version("1.9.9") > parse_version(None)
    assert whats_new.APP_VERSION == APP_VERSION
