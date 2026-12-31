"""A game that is ended early moves ratings only by the share that was played."""

from __future__ import annotations

import sqlite3
import sys

import pytest

import elo
from conftest import BACKEND_DIR


def _player(pid, rank, score, hits, rounds, rating=1000.0, games=10, streak=0):
    return {
        "player_id": pid,
        "rank": rank,
        "final_score": score,
        "correct_bids": hits,
        "total_rounds": rounds,
        "rating": rating,
        "games": games,
        "streak": streak,
    }


def _payload(game_hash, rounds, planned=None, code="1234", played_at="2026-01-01T20:00:00"):
    names = [("Anna", 1, 300, 9), ("Ben", 2, 120, 6), ("Cleo", 3, 40, 4)]
    payload = {
        "game_hash": game_hash,
        "game_mode": "standard",
        "num_players": 3,
        "played_at": played_at,
        "group_code": code,
        "players": [
            {
                "name": name,
                "rank": rank,
                "final_score": score,
                "correct_bids": hits,
                "total_rounds": rounds,
            }
            for name, rank, score, hits in names
        ],
    }
    if planned is not None:
        payload["planned_rounds"] = planned
    return payload


def _group(client, code="1234"):
    assert client.post("/api/groups", json={"name": "G" + code, "code": code}).status_code == 201


def _deltas(response):
    return {entry["name"]: entry["delta"] for entry in response.json()["elo"]}


# ── Pure maths ──────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "played, planned, expected",
    [
        (14, 20, 0.7),
        (1, 30, 1 / 30),
        (20, 20, 1.0),
        (15, None, 1.0),  # every game stored before this feature
        (15, 0, 1.0),
        (21, 20, 1.0),  # never more than a full game
        (0, 20, 0.0),
    ],
)
def test_completion_factor(played, planned, expected):
    assert elo.completion_factor(played, planned) == pytest.approx(expected)


def test_seventy_percent_played_gives_seventy_percent_elo():
    # Mixed ratings, a provisional player and a running streak, so every
    # summand of the formula takes part.
    players = [
        _player(1, 1, 300, 12, 14, rating=1100, streak=3),
        _player(2, 2, 200, 9, 14, rating=950, games=1),
        _player(3, 3, 10, 4, 14, rating=1300),
    ]
    full = elo.compute_game_deltas(players, elo.DEFAULT_CONFIG)
    short = elo.compute_game_deltas(players, elo.DEFAULT_CONFIG, 0.7)
    for a, b in zip(full, short):
        assert b["delta"] == pytest.approx(0.7 * a["delta"])
        assert b["rating_after"] == pytest.approx(b["rating_before"] + b["delta"])
        # The game itself counts in full: one more game, streak extended.
        assert b["games_after"] == a["games_after"]
        assert b["streak_after"] == a["streak_after"]


def test_floor_is_still_respected():
    players = [_player(1, 1, 100, 5, 5), _player(2, 2, -50, 0, 5, rating=3)]
    result = elo.compute_game_deltas(players, elo.DEFAULT_CONFIG, 0.5)[1]
    assert result["rating_after"] == 0
    assert result["delta"] == -3


# ── API ─────────────────────────────────────────────────────────────────────


def test_early_game_is_scaled_through_the_api(client):
    _group(client, "1111")
    _group(client, "2222")
    full = client.post("/api/games", json=_payload("full", 14, code="1111"))
    early = client.post("/api/games", json=_payload("early", 14, planned=20, code="2222"))
    assert full.status_code == early.status_code == 200
    for name, delta in _deltas(full).items():
        assert _deltas(early)[name] == pytest.approx(0.7 * delta, abs=0.06)


def test_resending_an_early_game_does_not_count_twice(client):
    _group(client)
    first = client.post("/api/games", json=_payload("early", 14, planned=20))
    second = client.post("/api/games", json=_payload("early", 14, planned=20))
    assert second.json()["status"] == "duplicate"
    assert _deltas(first) == _deltas(second)
    board = client.get("/api/leaderboard/group/1234").json()
    assert {row["games"] for row in board} == {1}


def test_scaling_survives_the_replay_caused_by_later_games(client):
    """Every submit replays the whole pool, so the factor must be stored."""
    _group(client)
    early = _deltas(client.post("/api/games", json=_payload("early", 14, planned=20)))
    client.post("/api/games", json=_payload("later", 20, played_at="2026-02-01T20:00:00"))
    history = client.get(
        "/api/leaderboard/group/1234/player/elo", params={"name": "Anna"}
    ).json()["history"]
    assert history[-1]["delta"] == early["Anna"]  # newest first


def test_early_game_counts_in_the_statistics(client):
    _group(client)
    client.post("/api/games", json=_payload("early", 14, planned=20))
    anna = next(
        row for row in client.get("/api/leaderboard/group/1234").json() if row["name"] == "Anna"
    )
    assert (anna["games"], anna["wins"], anna["highest_score"]) == (1, 1, 300)


@pytest.mark.parametrize("planned", [0, -5, 61, "many"])
def test_invalid_planned_rounds_are_rejected(client, planned):
    _group(client)
    assert client.post("/api/games", json=_payload("x", 5, planned=planned)).status_code == 422


# ── Migration ───────────────────────────────────────────────────────────────


OLD_GAMES_TABLE = """
CREATE TABLE players (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT UNIQUE NOT NULL COLLATE NOCASE);
CREATE TABLE groups (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL,
                     code TEXT UNIQUE NOT NULL, visibility TEXT NOT NULL DEFAULT 'public');
CREATE TABLE games (id INTEGER PRIMARY KEY AUTOINCREMENT, game_hash TEXT UNIQUE NOT NULL,
                    game_mode TEXT NOT NULL, num_players INTEGER NOT NULL, played_at TEXT NOT NULL,
                    group_id INTEGER REFERENCES groups(id));
CREATE TABLE results (game_id INTEGER NOT NULL, player_id INTEGER NOT NULL, final_score INTEGER NOT NULL,
                      rank INTEGER NOT NULL, correct_bids INTEGER NOT NULL, total_rounds INTEGER NOT NULL,
                      PRIMARY KEY (game_id, player_id));
INSERT INTO players (name) VALUES ('Anna'), ('Ben');
INSERT INTO groups (name, code) VALUES ('Old', '1234');
INSERT INTO games (game_hash, game_mode, num_players, played_at, group_id)
     VALUES ('old', 'standard', 2, '2025-01-01T20:00:00', 1);
INSERT INTO results VALUES (1, 1, 500, 1, 20, 30), (1, 2, 300, 2, 15, 30);
"""


def test_existing_database_is_migrated_and_old_games_keep_full_elo(tmp_path, monkeypatch):
    import database

    path = tmp_path / "old.db"
    with sqlite3.connect(path) as conn:
        conn.executescript(OLD_GAMES_TABLE)
    monkeypatch.setattr(database, "DB_PATH", str(path))
    database.init_db()
    database.init_db()  # a restart must not migrate twice
    database.recompute_all_elo()
    history = database.get_player_elo_history("1234", "Anna", "standard")["history"]

    players = [_player(1, 1, 500, 20, 30, games=0), _player(2, 2, 300, 15, 30, games=0)]
    expected = elo.compute_game_deltas(players, elo.DEFAULT_CONFIG)[0]["delta"]
    assert history[0]["delta"] == pytest.approx(expected, abs=0.06)


# ── Admin tool ──────────────────────────────────────────────────────────────


def test_admin_recompute_agrees_with_the_server(client, db, monkeypatch):
    """The admin tool replays all games on its own; both must agree."""
    QtWidgets = pytest.importorskip("PyQt6.QtWidgets")
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setattr(sys, "path", [str(BACKEND_DIR / "admin_tool"), *sys.path])
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])  # noqa: F841
    from db_backend import LocalBackend
    from elo_view import EloView

    _group(client)
    client.post("/api/games", json=_payload("a", 14, planned=20))
    client.post("/api/games", json=_payload("b", 20, played_at="2026-02-01T20:00:00"))
    sql = "SELECT player_id, rating, games, streak FROM player_ratings ORDER BY player_id"
    backend = LocalBackend(db.DB_PATH)
    before = backend.query(sql)

    box = QtWidgets.QMessageBox
    monkeypatch.setattr(box, "question", lambda *a, **k: box.StandardButton.Yes)
    monkeypatch.setattr(box, "information", lambda *a, **k: None)
    EloView(backend)._on_recompute()
    after = backend.query(sql)

    assert len(before) == len(after) == 3
    for a, b in zip(before, after):
        assert b == pytest.approx(a)


def test_admin_tool_upgrades_an_older_database(tmp_path, monkeypatch):
    pytest.importorskip("PyQt6.QtWidgets")
    monkeypatch.setattr(sys, "path", [str(BACKEND_DIR / "admin_tool"), *sys.path])
    from db_backend import LocalBackend
    from elo_view import ensure_elo_schema

    path = tmp_path / "old.db"
    with sqlite3.connect(path) as conn:
        conn.executescript(OLD_GAMES_TABLE)
    backend = LocalBackend(str(path))
    ensure_elo_schema(backend)
    ensure_elo_schema(backend)
    assert backend.query("SELECT planned_rounds FROM games") == [{"planned_rounds": None}]
