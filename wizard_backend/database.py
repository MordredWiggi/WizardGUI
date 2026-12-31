"""
database.py – SQLite database layer for the Wizard Leaderboard.

Tables:
  - players:  unique player names (case-insensitive)
  - groups:   named groups with 4-digit code and visibility
  - games:    one row per completed game (deduplicated by hash)
  - results:  per-player results for each game
  - feedback: public feedback messages with upvote/downvote counters
"""

from __future__ import annotations

import json
import os
import sqlite3
from datetime import datetime, timezone
from typing import Optional

import elo

DB_PATH = os.environ.get("WIZARD_DB_PATH", "/data/leaderboard.db")


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _get_db() -> sqlite3.Connection:
    db = sqlite3.connect(DB_PATH)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA journal_mode=WAL")
    db.execute("PRAGMA foreign_keys=ON")
    return db


def init_db() -> None:
    """Create tables if they don't exist, and run idempotent migrations."""
    db = _get_db()
    db.executescript("""
        CREATE TABLE IF NOT EXISTS players (
            id   INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT    UNIQUE NOT NULL COLLATE NOCASE
        );
        CREATE TABLE IF NOT EXISTS groups (
            id         INTEGER PRIMARY KEY AUTOINCREMENT,
            name       TEXT    NOT NULL,
            code       TEXT    UNIQUE NOT NULL,
            visibility TEXT    NOT NULL DEFAULT 'public'
        );
        CREATE TABLE IF NOT EXISTS games (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            game_hash   TEXT    UNIQUE NOT NULL,
            game_mode   TEXT    NOT NULL,
            num_players INTEGER NOT NULL,
            played_at   TEXT    NOT NULL,
            group_id    INTEGER REFERENCES groups(id),
            -- Rounds the game was meant to last. Only set for games that were
            -- ended early; NULL = played to the end (counts in full).
            planned_rounds INTEGER
        );
        CREATE TABLE IF NOT EXISTS results (
            game_id      INTEGER NOT NULL REFERENCES games(id),
            player_id    INTEGER NOT NULL REFERENCES players(id),
            final_score  INTEGER NOT NULL,
            rank         INTEGER NOT NULL,
            correct_bids INTEGER NOT NULL,
            total_rounds INTEGER NOT NULL,
            PRIMARY KEY (game_id, player_id)
        );
        CREATE TABLE IF NOT EXISTS feedback (
            id         INTEGER PRIMARY KEY AUTOINCREMENT,
            message    TEXT    NOT NULL,
            upvotes    INTEGER NOT NULL DEFAULT 0,
            downvotes  INTEGER NOT NULL DEFAULT 0,
            created_at TEXT    NOT NULL DEFAULT (datetime('now'))
        );
        -- ELO: single editable configuration row (id is always 1).
        CREATE TABLE IF NOT EXISTS elo_config (
            id         INTEGER PRIMARY KEY CHECK (id = 1),
            params     TEXT    NOT NULL,
            version    INTEGER NOT NULL DEFAULT 1,
            updated_at TEXT    NOT NULL
        );
        -- ELO: current rating per (player, group, game_mode). No global pool.
        CREATE TABLE IF NOT EXISTS player_ratings (
            player_id  INTEGER NOT NULL REFERENCES players(id),
            group_id   INTEGER NOT NULL REFERENCES groups(id),
            game_mode  TEXT    NOT NULL,
            rating     REAL    NOT NULL,
            games      INTEGER NOT NULL DEFAULT 0,
            streak     INTEGER NOT NULL DEFAULT 0,
            updated_at TEXT    NOT NULL,
            PRIMARY KEY (player_id, group_id, game_mode)
        );
        -- ELO: per-game, per-player rating change (audit trail + app display).
        CREATE TABLE IF NOT EXISTS game_elo_deltas (
            game_id       INTEGER NOT NULL REFERENCES games(id),
            player_id     INTEGER NOT NULL REFERENCES players(id),
            rating_before REAL    NOT NULL,
            rating_after  REAL    NOT NULL,
            delta         REAL    NOT NULL,
            PRIMARY KEY (game_id, player_id)
        );
    """)
    # Idempotent migration: add group_id column to games if missing (for existing DBs)
    cols = {row[1] for row in db.execute("PRAGMA table_info(games)")}
    if "group_id" not in cols:
        db.execute(
            "ALTER TABLE games ADD COLUMN group_id INTEGER REFERENCES groups(id)"
        )
    # Idempotent migration: games that were ended early remember their length.
    if "planned_rounds" not in cols:
        db.execute("ALTER TABLE games ADD COLUMN planned_rounds INTEGER")
    # Seed the ELO config row with defaults on first run.
    if db.execute("SELECT 1 FROM elo_config WHERE id = 1").fetchone() is None:
        db.execute(
            "INSERT INTO elo_config (id, params, version, updated_at) "
            "VALUES (1, ?, 1, ?)",
            (json.dumps(elo.DEFAULT_CONFIG), _now_iso()),
        )
    db.commit()
    db.close()


# ── Player helpers ────────────────────────────────────────────────────────────


def player_exists(name: str) -> bool:
    """Check whether a player name is already registered (global).

    Kept for compatibility with clients still hitting the old endpoint.
    """
    db = _get_db()
    row = db.execute(
        "SELECT 1 FROM players WHERE name = ? COLLATE NOCASE", (name,)
    ).fetchone()
    db.close()
    return row is not None


def player_exists_in_group(name: str, code: str) -> Optional[bool]:
    """Check whether ``name`` has played at least one game in the group
    identified by ``code``.

    Returns ``None`` if the group itself does not exist, ``True`` if the
    player has a result in that group, ``False`` otherwise.
    """
    db = _get_db()
    try:
        group_row = db.execute(
            "SELECT id FROM groups WHERE code = ?", (code,)
        ).fetchone()
        if group_row is None:
            return None
        row = db.execute(
            """
            SELECT 1
            FROM results r
            JOIN players p ON p.id = r.player_id
            JOIN games   g ON g.id = r.game_id
            WHERE g.group_id = ? AND p.name = ? COLLATE NOCASE
            LIMIT 1
            """,
            (group_row["id"], name),
        ).fetchone()
        return row is not None
    finally:
        db.close()


def _get_or_create_player(db: sqlite3.Connection, name: str) -> int:
    row = db.execute(
        "SELECT id FROM players WHERE name = ? COLLATE NOCASE", (name,)
    ).fetchone()
    if row:
        return row["id"]
    cursor = db.execute("INSERT INTO players (name) VALUES (?)", (name,))
    return cursor.lastrowid


# ── Group helpers ─────────────────────────────────────────────────────────────


def create_group(name: str, code: str, visibility: str = "public") -> Optional[dict]:
    """Create a new group. Returns the created group dict, or None if code conflicts."""
    if len(code) != 4 or not code.isdigit():
        raise ValueError("Group code must be exactly 4 digits")
    db = _get_db()
    try:
        cursor = db.execute(
            "INSERT INTO groups (name, code, visibility) VALUES (?, ?, ?)",
            (name, code, visibility),
        )
        group_id = cursor.lastrowid
        db.commit()
        return {"id": group_id, "name": name, "code": code, "visibility": visibility}
    except sqlite3.IntegrityError:
        return None  # code already in use
    finally:
        db.close()


def get_group_by_code(code: str) -> Optional[dict]:
    """Fetch a group by its 4-digit code. Returns None if not found."""
    db = _get_db()
    row = db.execute(
        "SELECT id, name, code, visibility FROM groups WHERE code = ?", (code,)
    ).fetchone()
    db.close()
    if row is None:
        return None
    return dict(row)


def list_groups(search: str = "") -> list[dict]:
    """Return all groups (public + hidden), optionally filtered by name.

    The returned dicts intentionally omit the 4-digit ``code`` — it is a shared
    secret for joining and must never leak in public API responses.
    Each entry includes ``player_count`` (distinct players who played in the
    group) so clients can display group sizes instead of the code.
    """
    db = _get_db()
    base_sql = """
        SELECT gr.id,
               gr.name,
               gr.visibility,
               COUNT(DISTINCT r.player_id) AS player_count
        FROM groups gr
        LEFT JOIN games   g ON g.group_id = gr.id
        LEFT JOIN results r ON r.game_id  = g.id
    """
    if search:
        rows = db.execute(
            base_sql
            + " WHERE gr.name LIKE ? COLLATE NOCASE GROUP BY gr.id ORDER BY gr.name",
            (f"%{search}%",),
        ).fetchall()
    else:
        rows = db.execute(base_sql + " GROUP BY gr.id ORDER BY gr.name").fetchall()
    db.close()
    return [dict(r) for r in rows]


# ── ELO engine ──────────────────────────────────────────────────────────────
#
# Ratings are tracked per (player, group, game_mode). The actual maths lives in
# the dependency-free ``elo`` module so the backend and the Admin Tool share one
# implementation. The functions below are the thin DB layer around it.


def _get_elo_config(db: sqlite3.Connection) -> dict:
    """Read and normalise the active ELO configuration (defaults if absent)."""
    row = db.execute("SELECT params FROM elo_config WHERE id = 1").fetchone()
    raw = None
    if row and row["params"]:
        try:
            raw = json.loads(row["params"])
        except (ValueError, TypeError):
            raw = None
    return elo.normalize_config(raw)


def get_elo_config() -> dict:
    """Public helper: the active, normalised ELO configuration."""
    db = _get_db()
    try:
        return _get_elo_config(db)
    finally:
        db.close()


def set_elo_config(params: dict) -> dict:
    """Persist a new ELO configuration (forward-looking; no recompute).

    Returns the normalised config that was stored.
    """
    normalized = elo.normalize_config(params)
    db = _get_db()
    try:
        db.execute(
            "INSERT INTO elo_config (id, params, version, updated_at) "
            "VALUES (1, ?, 1, ?) "
            "ON CONFLICT(id) DO UPDATE SET "
            "params = excluded.params, "
            "version = elo_config.version + 1, "
            "updated_at = excluded.updated_at",
            (json.dumps(normalized), _now_iso()),
        )
        db.commit()
        return normalized
    finally:
        db.close()


def _fetch_pool_games(
    db: sqlite3.Connection, group_id: int, game_mode: str
) -> list[dict]:
    """All games of one pool (group + mode) with their results, chronological."""
    rows = db.execute(
        """
        SELECT g.id AS game_id, g.planned_rounds,
               r.player_id, r.rank, r.correct_bids, r.total_rounds, r.final_score
        FROM games   g
        JOIN results r ON r.game_id = g.id
        WHERE g.group_id = ? AND g.game_mode = ?
        ORDER BY g.played_at, g.id
        """,
        (group_id, game_mode),
    ).fetchall()

    games: dict[int, dict] = {}
    order: list[int] = []
    for row in rows:
        gid = row["game_id"]
        if gid not in games:
            games[gid] = {
                "game_id": gid,
                "planned_rounds": row["planned_rounds"],
                "players": [],
            }
            order.append(gid)
        games[gid]["players"].append(
            {
                "player_id": row["player_id"],
                "rank": row["rank"],
                "correct_bids": row["correct_bids"],
                "total_rounds": row["total_rounds"],
                "final_score": row["final_score"],
            }
        )
    return [games[gid] for gid in order]


def _recompute_pool(
    db: sqlite3.Connection, group_id: int, game_mode: str, config: dict
) -> None:
    """Replay one pool from scratch and rewrite its ratings + deltas.

    Runs inside the caller's transaction. Recomputing the whole pool on every
    submit keeps ratings exact even when games arrive out of chronological
    order (e.g. a pending-sync game uploaded days later).
    """
    games = _fetch_pool_games(db, group_id, game_mode)
    ratings, deltas = elo.replay_pool(games, config)
    now = _now_iso()

    db.execute(
        "DELETE FROM player_ratings WHERE group_id = ? AND game_mode = ?",
        (group_id, game_mode),
    )
    for player_id, state in ratings.items():
        db.execute(
            "INSERT INTO player_ratings "
            "(player_id, group_id, game_mode, rating, games, streak, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                player_id,
                group_id,
                game_mode,
                state["rating"],
                state["games"],
                state["streak"],
                now,
            ),
        )

    db.execute(
        "DELETE FROM game_elo_deltas WHERE game_id IN "
        "(SELECT id FROM games WHERE group_id = ? AND game_mode = ?)",
        (group_id, game_mode),
    )
    for d in deltas:
        db.execute(
            "INSERT INTO game_elo_deltas "
            "(game_id, player_id, rating_before, rating_after, delta) "
            "VALUES (?, ?, ?, ?, ?)",
            (
                d["game_id"],
                d["player_id"],
                d["rating_before"],
                d["rating_after"],
                d["delta"],
            ),
        )


def _game_elo_payload(db: sqlite3.Connection, game_id: int) -> list[dict]:
    """Per-player ELO result for one game, for the API response / app display."""
    rows = db.execute(
        """
        SELECT p.name, d.delta, d.rating_after AS rating, r.rank
        FROM game_elo_deltas d
        JOIN players p ON p.id = d.player_id
        JOIN results r ON r.game_id = d.game_id AND r.player_id = d.player_id
        WHERE d.game_id = ?
        ORDER BY r.rank
        """,
        (game_id,),
    ).fetchall()
    return [
        {
            "name": row["name"],
            "delta": round(row["delta"], 1),
            "rating": round(row["rating"]),
            "rank": row["rank"],
        }
        for row in rows
    ]


def recompute_all_elo() -> int:
    """Recompute every pool from scratch. Returns the number of pools processed.

    Used for the very first introduction of the ELO system (or a deliberate
    reset). The Admin Tool offers this as an explicit button.
    """
    db = _get_db()
    try:
        config = _get_elo_config(db)
        pools = db.execute(
            "SELECT DISTINCT group_id, game_mode FROM games "
            "WHERE group_id IS NOT NULL"
        ).fetchall()
        for pool in pools:
            _recompute_pool(db, pool["group_id"], pool["game_mode"], config)
        db.commit()
        return len(pools)
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


# ── Game submission ────────────────────────────────────────────────────────────


def submit_game(
    game_hash: str,
    game_mode: str,
    num_players: int,
    played_at: str,
    player_results: list[dict],
    group_id: Optional[int] = None,
    planned_rounds: Optional[int] = None,
) -> dict:
    """Insert a completed game and update the ELO ratings of its pool.

    ``planned_rounds`` is given for games that were ended early: their rating
    changes are scaled down to the share of rounds that was played.

    Returns ``{"created": bool, "elo": [...]}``. ``created`` is False when the
    game_hash already exists (duplicate); in that case the previously computed
    ELO deltas are still returned so a re-submitting client can show them.
    ``elo`` is an empty list for games without a group (no rating pool).
    """
    db = _get_db()
    try:
        existing = db.execute(
            "SELECT id FROM games WHERE game_hash = ?", (game_hash,)
        ).fetchone()
        if existing:
            payload = _game_elo_payload(db, existing["id"])
            return {"created": False, "elo": payload}

        cursor = db.execute(
            "INSERT INTO games (game_hash, game_mode, num_players, played_at, "
            "group_id, planned_rounds) VALUES (?, ?, ?, ?, ?, ?)",
            (game_hash, game_mode, num_players, played_at, group_id, planned_rounds),
        )
        game_id = cursor.lastrowid

        for pr in player_results:
            player_id = _get_or_create_player(db, pr["name"])
            db.execute(
                "INSERT INTO results "
                "(game_id, player_id, final_score, rank, correct_bids, total_rounds) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (
                    game_id,
                    player_id,
                    pr["final_score"],
                    pr["rank"],
                    pr["correct_bids"],
                    pr["total_rounds"],
                ),
            )

        # Only grouped games have a rating pool. Recompute the whole pool so the
        # result is correct even if this game was played before others already
        # uploaded for the same group/mode.
        elo_payload: list[dict] = []
        if group_id is not None:
            config = _get_elo_config(db)
            _recompute_pool(db, group_id, game_mode, config)
            elo_payload = _game_elo_payload(db, game_id)

        db.commit()
        return {"created": True, "elo": elo_payload}
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


# ── Player leaderboard ────────────────────────────────────────────────────────


def get_leaderboard(game_mode: str) -> list[dict]:
    """Return all player stats for a game mode (global, across all groups).
    Sorting is done client-side."""
    db = _get_db()

    rows = db.execute(
        """
        SELECT p.name,
               p.id                                                       AS player_id,
               SUM(CASE WHEN r.rank = 1 THEN 1 ELSE 0 END)               AS wins,
               COUNT(*)                                                    AS games,
               ROUND(AVG(r.final_score), 1)                               AS avg_score,
               ROUND(
                   CAST(SUM(r.correct_bids) AS REAL)
                   / NULLIF(SUM(r.total_rounds), 0) * 100, 1
               )                                                           AS hit_rate,
               MAX(r.final_score)                                          AS highest_score
        FROM results r
        JOIN players p ON r.player_id = p.id
        JOIN games   g ON r.game_id  = g.id
        WHERE g.game_mode = ?
        GROUP BY p.id
        """,
        (game_mode,),
    ).fetchall()

    result = _build_player_stats(db, rows, game_mode)
    db.close()
    return result


def get_group_player_leaderboard(code: str, game_mode: str) -> Optional[list[dict]]:
    """Return player stats for a specific group identified by code.
    Returns None if the group does not exist."""
    db = _get_db()
    group_row = db.execute("SELECT id FROM groups WHERE code = ?", (code,)).fetchone()
    if group_row is None:
        db.close()
        return None

    group_id = group_row["id"]
    rows = db.execute(
        """
        SELECT p.name,
               p.id                                                       AS player_id,
               SUM(CASE WHEN r.rank = 1 THEN 1 ELSE 0 END)               AS wins,
               COUNT(*)                                                    AS games,
               ROUND(AVG(r.final_score), 1)                               AS avg_score,
               ROUND(
                   CAST(SUM(r.correct_bids) AS REAL)
                   / NULLIF(SUM(r.total_rounds), 0) * 100, 1
               )                                                           AS hit_rate,
               MAX(r.final_score)                                          AS highest_score,
               CAST(ROUND(MAX(pr.rating)) AS INTEGER)                      AS elo
        FROM results r
        JOIN players p ON r.player_id = p.id
        JOIN games   g ON r.game_id  = g.id
        LEFT JOIN player_ratings pr
               ON pr.player_id = p.id
              AND pr.group_id  = g.group_id
              AND pr.game_mode = g.game_mode
        WHERE g.game_mode = ? AND g.group_id = ?
        GROUP BY p.id
        """,
        (game_mode, group_id),
    ).fetchall()

    result = _build_player_stats(db, rows, game_mode, group_id=group_id)
    db.close()
    return result


def _build_player_stats(
    db: sqlite3.Connection,
    rows,
    game_mode: str,
    group_id: Optional[int] = None,
) -> list[dict]:
    """Convert raw DB rows into player stat dicts with win streaks."""
    result: list[dict] = []
    for row in rows:
        streak_query = """
            SELECT CASE WHEN r.rank = 1 THEN 1 ELSE 0 END AS won
            FROM results r
            JOIN games g ON r.game_id = g.id
            WHERE r.player_id = ? AND g.game_mode = ?
        """
        params: list = [row["player_id"], game_mode]
        if group_id is not None:
            streak_query += " AND g.group_id = ?"
            params.append(group_id)
        streak_query += " ORDER BY g.played_at"

        streak_rows = db.execute(streak_query, params).fetchall()

        max_streak = current_streak = 0
        for sr in streak_rows:
            if sr["won"]:
                current_streak += 1
                max_streak = max(max_streak, current_streak)
            else:
                current_streak = 0

        games = row["games"] or 1
        stats = {
            "name": row["name"],
            "wins": row["wins"] or 0,
            "games": games,
            "win_rate": round((row["wins"] or 0) / games * 100, 1),
            "avg_score": row["avg_score"] or 0,
            "hit_rate": row["hit_rate"] or 0,
            "highest_score": row["highest_score"] or 0,
            "win_streak": max_streak,
        }
        # ELO is only present in group-scoped leaderboards (per-group pools).
        if "elo" in row.keys():
            stats["elo"] = row["elo"]
        result.append(stats)
    return result


def get_player_elo_history(
    code: str, name: str, game_mode: str
) -> Optional[dict]:
    """Return one player's ELO timeline within a group, for a given mode.

    This is the data behind the website's per-player ELO history view (and is
    the public counterpart of the Admin Tool's ELO-history dialog). The shape:

        {
            "name": "<canonical player name>",
            "mode": "standard",
            "current": {"rating": 1102, "games": 12, "streak": 2} | None,
            "history": [
                {"game_id": 7, "played_at": "...", "rank": 2,
                 "rating_before": 1000.0, "delta": 12.3, "rating_after": 1012.3},
                ...
            ],  # chronological, oldest first
        }

    Returns ``None`` only when the group code itself is unknown, so the caller
    can answer 404. An existing group with no rated games for the player yields
    ``current = None`` and an empty ``history`` list (a valid, empty timeline).
    """
    db = _get_db()
    try:
        group_row = db.execute(
            "SELECT id FROM groups WHERE code = ?", (code,)
        ).fetchone()
        if group_row is None:
            return None
        group_id = group_row["id"]

        # Player names are globally unique (case-insensitive); resolve to an id.
        # An unknown name simply has no rated games in this pool.
        player_row = db.execute(
            "SELECT id, name FROM players WHERE name = ? COLLATE NOCASE", (name,)
        ).fetchone()
        if player_row is None:
            return {"name": name, "mode": game_mode, "current": None, "history": []}
        player_id = player_row["id"]

        current_row = db.execute(
            """
            SELECT CAST(ROUND(rating) AS INTEGER) AS rating, games, streak
            FROM player_ratings
            WHERE player_id = ? AND group_id = ? AND game_mode = ?
            """,
            (player_id, group_id, game_mode),
        ).fetchone()

        history_rows = db.execute(
            """
            SELECT g.id        AS game_id,
                   g.played_at AS played_at,
                   r.rank      AS rank,
                   d.rating_before,
                   d.delta,
                   d.rating_after
            FROM game_elo_deltas d
            JOIN games   g ON g.id = d.game_id
            JOIN results r ON r.game_id = d.game_id AND r.player_id = d.player_id
            WHERE d.player_id = ? AND g.group_id = ? AND g.game_mode = ?
            ORDER BY g.played_at DESC, g.id DESC
            """,
            (player_id, group_id, game_mode),
        ).fetchall()

        current = None
        if current_row is not None:
            current = {
                "rating": current_row["rating"],
                "games": current_row["games"],
                "streak": current_row["streak"],
            }
        history = [
            {
                "game_id": row["game_id"],
                "played_at": row["played_at"],
                "rank": row["rank"],
                "rating_before": round(row["rating_before"], 1),
                "delta": round(row["delta"], 1),
                "rating_after": round(row["rating_after"], 1),
            }
            for row in history_rows
        ]
        return {
            "name": player_row["name"],
            "mode": game_mode,
            "current": current,
            "history": history,
        }
    finally:
        db.close()


# ── Global groups leaderboard ─────────────────────────────────────────────────


def get_groups_leaderboard() -> list[dict]:
    """Return aggregated stats per public group (global groups leaderboard).

    Metrics per group:
      - total_games: number of completed games
      - avg_score:   average final score across all players/games
      - avg_hit_rate: average bid hit rate across all players/games
    Hidden groups are excluded.
    """
    db = _get_db()
    rows = db.execute("""
        SELECT
            gr.id,
            gr.name,
            COUNT(DISTINCT g.id)                                            AS total_games,
            COUNT(DISTINCT r.player_id)                                     AS player_count,
            ROUND(AVG(r.final_score), 1)                                    AS avg_score,
            ROUND(
                CAST(SUM(r.correct_bids) AS REAL)
                / NULLIF(SUM(r.total_rounds), 0) * 100, 1
            )                                                               AS avg_hit_rate
        FROM groups gr
        JOIN games   g ON g.group_id  = gr.id
        JOIN results r ON r.game_id   = g.id
        WHERE gr.visibility = 'public'
        GROUP BY gr.id
        """).fetchall()
    db.close()
    return [
        {
            "id": r["id"],
            "name": r["name"],
            "total_games": r["total_games"] or 0,
            "player_count": r["player_count"] or 0,
            "avg_score": r["avg_score"] or 0.0,
            "avg_hit_rate": r["avg_hit_rate"] or 0.0,
        }
        for r in rows
    ]


# ── Feedback ──────────────────────────────────────────────────────────────────

FEEDBACK_MAX_LEN = 2000


def create_feedback(message: str) -> dict:
    """Insert a new feedback message and return the created row."""
    db = _get_db()
    try:
        cursor = db.execute("INSERT INTO feedback (message) VALUES (?)", (message,))
        feedback_id = cursor.lastrowid
        db.commit()
        row = db.execute(
            "SELECT id, message, upvotes, downvotes, created_at "
            "FROM feedback WHERE id = ?",
            (feedback_id,),
        ).fetchone()
        return dict(row)
    finally:
        db.close()


def list_feedback() -> list[dict]:
    """Return all feedback ordered by net votes (desc) then newest first."""
    db = _get_db()
    rows = db.execute("""
        SELECT id, message, upvotes, downvotes, created_at,
               (upvotes - downvotes) AS net_votes
        FROM feedback
        ORDER BY net_votes DESC, created_at DESC
        """).fetchall()
    db.close()
    return [dict(r) for r in rows]


def vote_feedback(feedback_id: int, vote_type: str) -> Optional[dict]:
    """Increment upvotes or downvotes on a feedback row. Returns the updated row,
    or None if no such feedback exists."""
    if vote_type not in ("up", "down"):
        raise ValueError("vote_type must be 'up' or 'down'")
    column = "upvotes" if vote_type == "up" else "downvotes"
    db = _get_db()
    try:
        cursor = db.execute(
            f"UPDATE feedback SET {column} = {column} + 1 WHERE id = ?",
            (feedback_id,),
        )
        if cursor.rowcount == 0:
            return None
        db.commit()
        row = db.execute(
            "SELECT id, message, upvotes, downvotes, created_at "
            "FROM feedback WHERE id = ?",
            (feedback_id,),
        ).fetchone()
        return dict(row)
    finally:
        db.close()
