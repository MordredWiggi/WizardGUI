"""Shared fixtures: tests never touch the real home folder or the network."""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

# The save folder and the settings file are derived from the home folder at
# import time, so redirect it before any app module is loaded.
_HOME = tempfile.mkdtemp(prefix="wizard-test-home-")
os.environ["HOME"] = _HOME
os.environ["USERPROFILE"] = _HOME
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest  # noqa: E402
from PyQt6 import QtWidgets  # noqa: E402


@pytest.fixture(scope="session")
def qapp():
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    yield app


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    """The leaderboard URL is the live server, so cut the wire in every test."""
    import leaderboard_client

    monkeypatch.setattr(leaderboard_client, "_get_json", lambda *a, **k: None)
    monkeypatch.setattr(leaderboard_client, "_post_json", lambda *a, **k: None)
