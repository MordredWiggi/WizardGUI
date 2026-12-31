"""
leaderboard_client.py – HTTP client for the Wizard Leaderboard API.

Provides synchronous helpers and QThread workers so the UI never blocks.
Uses only urllib (stdlib) to avoid extra dependencies.
"""

from __future__ import annotations

import hashlib
import json
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime
from typing import Optional

from PyQt6 import QtCore

from game_control import planned_rounds

# ── Submission builder ───────────────────────────────────────────────────────


def compute_game_hash(game_data: dict) -> str:
    """Deterministic hash for deduplication (first 16 hex chars of SHA-256)."""
    canonical = {"mode": game_data.get("game_mode", "standard"), "players": []}
    for p in sorted(game_data.get("players", []), key=lambda x: x["name"]):
        rounds = []
        for r in p["rounds"]:
            rd = {"s": r["said"], "a": r["achieved"]}
            # Anniversary edition only: the cloud's ±1 bid change is part of
            # the game's identity. Omitted when 0 so hashes of classic-mode
            # games stay identical to those of older clients.
            if r.get("cloud"):
                rd["c"] = r["cloud"]
            rounds.append(rd)
        canonical["players"].append({"n": p["name"], "r": rounds})
    # Two games stopped after a round or two can easily have the same results.
    # The time they were ended keeps them apart; full games hash as before.
    if game_data.get("ended_early") and game_data.get("ended_early_at"):
        canonical["ended"] = game_data["ended_early_at"]
    raw = json.dumps(canonical, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode()).hexdigest()[:16]


def build_game_submission(
    game_data: dict,
    played_at: Optional[str] = None,
    group_code: Optional[str] = None,
) -> dict:
    """Convert a local game dict into the payload expected by POST /api/games."""
    players = game_data.get("players", [])
    num_players = len(players)
    game_mode = game_data.get("game_mode", "standard")

    player_results: list[dict] = []
    for p in players:
        rounds = p.get("rounds", [])
        # Recompute final score from rounds. Multiplicative scoring rounds
        # after *every* round (see GameControl.apply_round_multiplicative);
        # rounding only at the very end would yield a different final_score
        # than the player actually saw, skewing the stored score, the rank and
        # the points-per-round ELO bonus. Mirror the per-round rounding here.
        if game_mode == "multiplicative":
            score = 100
            for r in rounds:
                if r["said"] == r["achieved"]:
                    score = round(score * (2 + r["achieved"]))
                else:
                    score = round(score / (1 + abs(r["achieved"] - r["said"])))
        else:
            # Standard and anniversary scoring. In the anniversary edition the
            # cloud changes the bid by ±1 — the adjusted bid is what counts.
            score = 0
            for r in rounds:
                said = r["said"] + r.get("cloud", 0)
                if said == r["achieved"]:
                    score += 20 + said * 10
                else:
                    score += -10 * abs(said - r["achieved"])

        correct_bids = sum(
            1 for r in rounds if r["said"] + r.get("cloud", 0) == r["achieved"]
        )
        player_results.append(
            {
                "name": p["name"],
                "final_score": score,
                "correct_bids": correct_bids,
                "total_rounds": len(rounds),
            }
        )

    # Assign ranks by descending score, with tied scores sharing the same
    # rank ("competition" / 1224 ranking). Players tied for the lead all
    # get rank 1, so the server's ``COUNT(rank == 1)`` win statistic counts
    # the game as a win for every co-leader.
    sorted_results = sorted(
        player_results, key=lambda x: x["final_score"], reverse=True
    )
    last_score = None
    current_rank = 0
    for i, pr in enumerate(sorted_results, 1):
        if last_score is None or pr["final_score"] != last_score:
            current_rank = i
            last_score = pr["final_score"]
        pr["rank"] = current_rank

    payload: dict = {
        "game_hash": compute_game_hash(game_data),
        "game_mode": game_mode,
        "num_players": num_players,
        "played_at": played_at or datetime.now().isoformat(),
        "players": player_results,
    }
    if group_code:
        payload["group_code"] = group_code
    # The server scales the ELO changes to the share of rounds that was played.
    if game_data.get("ended_early"):
        payload["planned_rounds"] = planned_rounds(game_data)
    return payload


# ── Synchronous HTTP helpers ─────────────────────────────────────────────────


def _post_json(url: str, payload: dict, timeout: int = 10) -> Optional[dict]:
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=data,
        method="POST",
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read())
    except Exception:
        return None


def _get_json(url: str, timeout: int = 5):
    req = urllib.request.Request(url, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read())
    except Exception:
        return None


class LeaderboardClient:
    """Thin wrapper around the leaderboard REST API."""

    def __init__(self, base_url: str) -> None:
        self.base_url = base_url.rstrip("/")

    def check_player(self, name: str) -> Optional[bool]:
        """Returns True if name exists, False if new, None on error."""
        url = f"{self.base_url}/api/players/check?name={urllib.parse.quote(name)}"
        data = _get_json(url, timeout=3)
        if data is None:
            return None
        return data.get("exists", False)

    def submit_game(self, payload: dict) -> Optional[dict]:
        """Submit a finished game. Returns the parsed server response on
        success (which contains the per-player ``elo`` deltas), or ``None`` on
        any network/parse failure so the caller can fall back to offline retry.

        Response shape::

            {"status": "created"|"duplicate",
             "elo": [{"name", "delta", "rating", "rank"}, ...]}
        """
        url = f"{self.base_url}/api/games"
        return _post_json(url, payload)

    def get_leaderboard(self, mode: str = "standard") -> Optional[list]:
        """Fetch global player leaderboard data. Returns list of dicts or None on error."""
        url = f"{self.base_url}/api/leaderboard?mode={urllib.parse.quote(mode)}"
        data = _get_json(url, timeout=5)
        if data is None:
            return None
        return data

    # ── Group methods ────────────────────────────────────────────────────────

    def create_group(
        self, name: str, code: str, visibility: str = "public"
    ) -> Optional[dict]:
        """Create a new group. Returns group dict on success, None on failure."""
        url = f"{self.base_url}/api/groups"
        result = _post_json(url, {"name": name, "code": code, "visibility": visibility})
        return result

    def get_group_by_code(self, code: str) -> Optional[dict]:
        """Fetch group by 4-digit code. Returns dict or None if not found/error."""
        url = f"{self.base_url}/api/groups/{urllib.parse.quote(code)}"
        return _get_json(url, timeout=5)

    def list_groups(self, search: str = "") -> Optional[list]:
        """Fetch public groups, optionally filtered by name."""
        qs = f"?search={urllib.parse.quote(search)}" if search else ""
        url = f"{self.base_url}/api/groups{qs}"
        return _get_json(url, timeout=5)

    def get_groups_leaderboard(self) -> Optional[list]:
        """Fetch the global groups leaderboard."""
        url = f"{self.base_url}/api/leaderboard/groups"
        return _get_json(url, timeout=5)

    def get_group_player_leaderboard(
        self, code: str, mode: str = "standard"
    ) -> Optional[list]:
        """Fetch player leaderboard for a specific group."""
        url = (
            f"{self.base_url}/api/leaderboard/group/{urllib.parse.quote(code)}"
            f"?mode={urllib.parse.quote(mode)}"
        )
        return _get_json(url, timeout=5)

    def check_group_player(self, code: str, name: str) -> Optional[bool]:
        """Check whether a player name exists within the specified group.

        Returns True if the player has played at least one game in that
        group, False if not, and None on error.
        """
        url = (
            f"{self.base_url}/api/groups/{urllib.parse.quote(code)}"
            f"/players/check?name={urllib.parse.quote(name)}"
        )
        data = _get_json(url, timeout=3)
        if data is None:
            return None
        return data.get("exists", False)


# ── QThread workers (keep UI responsive) ─────────────────────────────────────


class PlayerCheckWorker(QtCore.QThread):
    """Check player name availability in the background."""

    result = QtCore.pyqtSignal(str, object)  # (name, exists_or_None)

    def __init__(self, client: LeaderboardClient, name: str) -> None:
        super().__init__()
        self._client = client
        self._name = name

    def run(self) -> None:
        exists = self._client.check_player(self._name)
        self.result.emit(self._name, exists)


class GroupPlayerCheckWorker(QtCore.QThread):
    """Check if a player name exists within a given group, in the background."""

    result = QtCore.pyqtSignal(str, object)  # (name, exists_or_None)

    def __init__(self, client: LeaderboardClient, code: str, name: str) -> None:
        super().__init__()
        self._client = client
        self._code = code
        self._name = name

    def run(self) -> None:
        exists = self._client.check_group_player(self._code, self._name)
        self.result.emit(self._name, exists)


class GameSubmitWorker(QtCore.QThread):
    """Submit a completed game in the background.

    The ``finished`` signal carries the parsed server response (a ``dict`` with
    ``status`` and ``elo``) on success, or ``None`` on any failure.
    """

    finished = QtCore.pyqtSignal(object)

    def __init__(self, client: LeaderboardClient, payload: dict) -> None:
        super().__init__()
        self._client = client
        self._payload = payload

    def run(self) -> None:
        result = self._client.submit_game(self._payload)
        self.finished.emit(result)


class LeaderboardFetchWorker(QtCore.QThread):
    """Fetch player leaderboard data in the background."""

    result = QtCore.pyqtSignal(object)  # list[dict] or None

    def __init__(self, client: LeaderboardClient, mode: str) -> None:
        super().__init__()
        self._client = client
        self._mode = mode

    def run(self) -> None:
        data = self._client.get_leaderboard(self._mode)
        self.result.emit(data)


class GroupCodeCheckWorker(QtCore.QThread):
    """Validate a group code in the background."""

    result = QtCore.pyqtSignal(object)  # dict (group) or None

    def __init__(self, client: LeaderboardClient, code: str) -> None:
        super().__init__()
        self._client = client
        self._code = code

    def run(self) -> None:
        group = self._client.get_group_by_code(self._code)
        self.result.emit(group)


class GroupsListWorker(QtCore.QThread):
    """Fetch public groups list in the background."""

    result = QtCore.pyqtSignal(object)  # list[dict] or None

    def __init__(self, client: LeaderboardClient, search: str = "") -> None:
        super().__init__()
        self._client = client
        self._search = search

    def run(self) -> None:
        groups = self._client.list_groups(self._search)
        self.result.emit(groups)


class GroupsLeaderboardFetchWorker(QtCore.QThread):
    """Fetch global groups leaderboard in the background."""

    result = QtCore.pyqtSignal(object)  # list[dict] or None

    def __init__(self, client: LeaderboardClient) -> None:
        super().__init__()
        self._client = client

    def run(self) -> None:
        data = self._client.get_groups_leaderboard()
        self.result.emit(data)


class GroupPlayerLeaderboardWorker(QtCore.QThread):
    """Fetch player leaderboard for a specific group in the background."""

    result = QtCore.pyqtSignal(object)  # list[dict] or None

    def __init__(self, client: LeaderboardClient, code: str, mode: str) -> None:
        super().__init__()
        self._client = client
        self._code = code
        self._mode = mode

    def run(self) -> None:
        data = self._client.get_group_player_leaderboard(self._code, self._mode)
        self.result.emit(data)


class GroupCreateWorker(QtCore.QThread):
    """Create a new group in the background."""

    result = QtCore.pyqtSignal(object)  # dict (group) or None

    def __init__(
        self, client: LeaderboardClient, name: str, code: str, visibility: str
    ) -> None:
        super().__init__()
        self._client = client
        self._name = name
        self._code = code
        self._visibility = visibility

    def run(self) -> None:
        group = self._client.create_group(self._name, self._code, self._visibility)
        self.result.emit(group)
