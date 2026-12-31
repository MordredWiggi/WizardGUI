"""Shared fixtures: every test gets its own empty database."""

from __future__ import annotations

import importlib
import os
import sys
from pathlib import Path

import pytest

BACKEND_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND_DIR))
# Jinja loads templates relative to the working directory.
os.chdir(BACKEND_DIR)
# database.py reads this at import time; the fixtures point it elsewhere.
os.environ.setdefault("WIZARD_DB_PATH", os.devnull)


@pytest.fixture
def db(tmp_path, monkeypatch):
    """The database module, bound to a fresh file with the current schema."""
    database = importlib.import_module("database")
    monkeypatch.setattr(database, "DB_PATH", str(tmp_path / "test.db"))
    database.init_db()
    return database


@pytest.fixture
def client(db):
    """HTTP client against the real FastAPI app."""
    from fastapi.testclient import TestClient

    main = importlib.import_module("main")
    with TestClient(main.app) as test_client:
        yield test_client


from browser import chromium, play, server  # noqa: E402,F401  (fixtures)
