"""
GameControl – Datenmodell für ein Wizard-Spiel.
Enthält: RoundResult, Player, GameControl
"""

from __future__ import annotations
import random
from dataclasses import dataclass, field
from datetime import datetime
from typing import List, Optional

# ---------------------------------------------------------------------------
# Game modes
# ---------------------------------------------------------------------------

GAME_MODE_STANDARD = "standard"
GAME_MODE_MULTIPLICATIVE = "multiplicative"
# Jubiläumsedition (25 Jahre): Standard-Wertung plus Sonderkarten. Für die
# Abrechnung relevant sind die Bombe (der Stich zählt für niemanden, also ein
# Stich weniger in der Runde) und die Wolke (der betroffene Spieler muss seine
# Ansage um ±1 ändern).
GAME_MODE_ANNIVERSARY = "anniversary"


# ---------------------------------------------------------------------------
# Game length
# ---------------------------------------------------------------------------

DECK_SIZE = 60
MIN_PLAYERS = 2


def default_total_rounds(num_players: int) -> int:
    """Rounds of a complete game: the deck is dealt out in the last one."""
    return DECK_SIZE // num_players if num_players > 0 else 0


# The helpers below work on serialised games (the "game" part of a save file),
# so save lists and uploads don't have to rebuild a full GameControl.


def planned_rounds(game_data: dict) -> int:
    """Number of rounds a serialised game is meant to last.

    Normally given by the number of players. A stored "total_rounds" overrides
    it: the group kept the original length after somebody had left.
    """
    override = game_data.get("total_rounds")
    if isinstance(override, int) and override > 0:
        return override
    return default_total_rounds(len(game_data.get("players") or []))


def is_finished(game_data: dict) -> bool:
    """True when a serialised game is over and must not be continued."""
    if not game_data.get("players"):
        return False
    return bool(game_data.get("ended_early")) or (
        (game_data.get("round_number") or 0) >= planned_rounds(game_data)
    )


def completion_percent(rounds_played: int, total_rounds: int) -> int:
    """Share of a game that was played, as a whole percentage (half rounds up).

    Integer arithmetic keeps the shown number identical on all platforms.
    """
    if total_rounds <= 0:
        return 100
    return min(100, (200 * rounds_played + total_rounds) // (2 * total_rounds))


# ---------------------------------------------------------------------------
# Value objects
# ---------------------------------------------------------------------------


@dataclass
class RoundResult:
    said: int
    achieved: int
    # Wolke (Jubiläumsedition): forced bid change of ±1 for this player.
    # 0 in every other mode / when the cloud wasn't in this player's tricks.
    cloud: int = 0

    @property
    def effective_said(self) -> int:
        """Bid that counts for scoring: announcement plus cloud adjustment."""
        return self.said + self.cloud

    @property
    def score_delta(self) -> int:
        if self.effective_said == self.achieved:
            return 20 + self.effective_said * 10
        return -10 * abs(self.effective_said - self.achieved)

    @property
    def is_perfect(self) -> bool:
        return self.effective_said == self.achieved

    def to_dict(self) -> dict:
        d = {"said": self.said, "achieved": self.achieved}
        if self.cloud:
            d["cloud"] = self.cloud
        return d

    @staticmethod
    def from_dict(d: dict) -> "RoundResult":
        return RoundResult(
            said=d["said"], achieved=d["achieved"], cloud=d.get("cloud", 0)
        )


# ---------------------------------------------------------------------------
# Player
# ---------------------------------------------------------------------------


@dataclass(init=False)
class Player:
    name: str
    avatar: str
    scores: List[int]
    round_results: List[RoundResult]

    def __init__(
        self, name: str, avatar: str = "🧙‍♂️", initial_score: int = 0
    ) -> None:
        self.name = name
        self.avatar = avatar
        self.scores = [initial_score]
        self.round_results = []

    # --- computed properties -------------------------------------------------

    @property
    def current_score(self) -> int:
        return self.scores[-1]

    @property
    def consecutive_perfect(self) -> int:
        """Number of consecutive perfect rounds at the end of history."""
        count = 0
        for r in reversed(self.round_results):
            if r.is_perfect:
                count += 1
            else:
                break
        return count

    @property
    def consecutive_losses(self) -> int:
        """Number of consecutive rounds with a negative score delta at the end of history."""
        count = 0
        for r in reversed(self.round_results):
            if r.score_delta < 0:
                count += 1
            else:
                break
        return count

    @property
    def revenge_triggered(self) -> bool:
        """True if the player gained points in the last 2 rounds after losing ≥2 rounds in a row before that."""
        if len(self.round_results) < 4:
            return False
        r = self.round_results
        return (
            r[-1].score_delta > 0  # current round: gain
            and r[-2].score_delta > 0  # previous round: gain (2nd consecutive)
            and r[-3].score_delta < 0  # before the gain streak: a loss
            and r[-4].score_delta < 0  # and the round before that also a loss (≥2)
        )

    # --- mutating methods ----------------------------------------------------

    def apply_round(self, result: RoundResult) -> None:
        self.round_results.append(result)
        self.scores.append(self.current_score + result.score_delta)

    def apply_round_multiplicative(self, result: RoundResult) -> None:
        """Apply a round result using multiplicative scoring (new game mode)."""
        self.round_results.append(result)
        current = self.current_score
        if result.said == result.achieved:
            new_score = current * (2 + result.achieved)
        else:
            new_score = current / (1 + abs(result.achieved - result.said))
        self.scores.append(round(new_score))

    def undo_round(self) -> None:
        if self.round_results:
            self.round_results.pop()
            self.scores.pop()

    # --- serialisation -------------------------------------------------------

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "avatar": self.avatar,
            "rounds": [r.to_dict() for r in self.round_results],
        }

    @classmethod
    def from_dict(cls, data: dict) -> "Player":
        p = cls(name=data["name"], avatar=data.get("avatar", "🧙‍♂️"))
        for rd in data["rounds"]:
            p.apply_round(RoundResult.from_dict(rd))
        return p


# ---------------------------------------------------------------------------
# Game events (returned after each round so the UI can react)
# ---------------------------------------------------------------------------


@dataclass
class RoundEvents:
    new_leader: Optional[Player]  # None → no leadership change
    big_scorer: Optional[Player]  # gained ≥ 50 pts this round
    big_score_delta: int
    fire_player: Optional[Player]  # ≥ 3 consecutive perfect rounds
    negative_player: Optional[Player]  # took the biggest loss this round
    game_over: bool = False  # True when all rounds are played
    bow_players: List[Player] = field(default_factory=list)  # 3 consecutive losses
    revenge_players: List[Player] = field(
        default_factory=list
    )  # 2 gains after ≥2 losses
    huge_loss_player: Optional[Player] = None  # lost ≥ 40 pts this round
    huge_loss_delta: int = 0  # the actual loss (negative)


# ---------------------------------------------------------------------------
# Players who left
# ---------------------------------------------------------------------------


@dataclass
class RemovedPlayer:
    """A player who left mid-game, plus what is needed to undo that.

    Only kept for undo: removed players take no part in scores, results or ELO.
    """

    player: Player
    seat: int  # position in the player list at that moment
    after_round: int
    initial_dealer_index: int  # value before the removal
    total_rounds: Optional[int]  # length override before the removal

    def to_dict(self) -> dict:
        return {
            "player": self.player.to_dict(),
            "seat": self.seat,
            "after_round": self.after_round,
            "initial_dealer_index": self.initial_dealer_index,
            "total_rounds": self.total_rounds,
        }


# ---------------------------------------------------------------------------
# GameControl
# ---------------------------------------------------------------------------


class GameControl:
    """Central model holding the complete state of one game."""

    def __init__(
        self,
        player_data: List[dict],
        initial_dealer_index: Optional[int] = None,
        game_mode: str = GAME_MODE_STANDARD,
    ) -> None:
        self.game_mode = game_mode
        initial_score = 100 if game_mode == GAME_MODE_MULTIPLICATIVE else 0
        self.players: List[Player] = [
            Player(
                name=p["name"],
                avatar=p.get("avatar", "🧙‍♂️"),
                initial_score=initial_score,
            )
            for p in player_data
        ]
        self.round_number: int = 0
        # Set when the players stopped before the last round. The game is final
        # from then on: no more rounds and no undo.
        self.ended_early: bool = False
        # When that happened. Tells short games with the same results apart.
        self.ended_early_at: Optional[str] = None
        # Set when the group kept the original length after a player had left;
        # None means the usual length for the number of players.
        self.total_rounds_override: Optional[int] = None
        self.removed_players: List[RemovedPlayer] = []
        # Jubiläumsedition: one entry per completed round — True when the bomb
        # was played, i.e. one trick of that round counted for nobody.
        self.bombs: List[bool] = []
        self.initial_dealer_index: int = (
            initial_dealer_index
            if initial_dealer_index is not None
            else random.randrange(len(player_data)) if player_data else 0
        )

    # --- derived properties --------------------------------------------------

    @property
    def num_players(self) -> int:
        return len(self.players)

    @property
    def player_names(self) -> List[str]:
        return [p.name for p in self.players]

    @property
    def total_rounds(self) -> int:
        """Total number of rounds in the game (round 0 doesn't count)."""
        return self.total_rounds_override or default_total_rounds(self.num_players)

    @property
    def is_game_over(self) -> bool:
        """True when all rounds have been played or the game was ended early."""
        return self.ended_early or self.round_number >= self.total_rounds

    @property
    def current_round_display(self) -> int:
        """Round shown in the header: the running one, or the last one played."""
        return self.round_number if self.is_game_over else self.round_number + 1

    @property
    def can_end_early(self) -> bool:
        """At least one round is needed for a result."""
        return self.round_number > 0 and not self.is_game_over

    @property
    def can_undo(self) -> bool:
        return not self.ended_early and (
            self.round_number > 0 or self.undo_brings_back is not None
        )

    @property
    def undo_brings_back(self) -> Optional[Player]:
        """The player that the next undo returns to the game, if any.

        Undo goes back step by step: a removal is undone before the rounds that
        were played before it.
        """
        if not self.removed_players or self.ended_early:
            return None
        last = self.removed_players[-1]
        return last.player if last.after_round == self.round_number else None

    @property
    def can_remove_player(self) -> bool:
        return self.num_players > MIN_PLAYERS and not self.is_game_over

    @property
    def total_rounds_after_removal(self) -> int:
        """Length of a normal game with one player less."""
        return default_total_rounds(self.num_players - 1)

    @property
    def original_seats(self) -> List[int]:
        """Seat of every player at the start of the game.

        Colours are assigned by this, so nobody changes colour (in the chart or
        on the cards) when somebody else leaves.
        """
        seats = list(range(self.num_players + len(self.removed_players)))
        for removed in self.removed_players:
            seats.pop(removed.seat)
        return seats

    @property
    def completion_percent(self) -> int:
        return completion_percent(self.round_number, self.total_rounds)

    @property
    def current_dealer_index(self) -> int:
        """Index of the player who deals in the current (next) round."""
        if not self.players:
            return 0
        return (self.initial_dealer_index + self.round_number) % self.num_players

    @property
    def current_dealer(self) -> Optional[Player]:
        """Player who deals in the current (next) round."""
        if not self.players:
            return None
        return self.players[self.current_dealer_index]

    @property
    def cards_this_round(self) -> int:
        """Number of cards to deal in the current (next) round."""
        return self.round_number + 1

    @property
    def round_indices(self) -> List[int]:
        return list(range(self.round_number + 1))

    @property
    def all_scores(self) -> List[List[int]]:
        return [p.scores for p in self.players]

    @property
    def averages(self) -> List[float]:
        return [
            sum(p.scores[r] for p in self.players) / self.num_players
            for r in range(self.round_number + 1)
        ]

    @property
    def leader(self) -> Optional[Player]:
        if not self.players:
            return None
        return max(self.players, key=lambda p: p.current_score)

    @property
    def leaders(self) -> List[Player]:
        """All players tied for the highest score."""
        if not self.players:
            return []
        max_score = max(p.current_score for p in self.players)
        return [p for p in self.players if p.current_score == max_score]

    def last_deltas(self) -> List[int]:
        if self.round_number == 0:
            return [0] * self.num_players
        return [p.scores[-1] - p.scores[-2] for p in self.players]

    # --- game actions --------------------------------------------------------

    def submit_round(
        self, results: List[RoundResult], bomb_played: bool = False
    ) -> RoundEvents:
        """Apply round results; returns event info so the UI can show effects.

        ``bomb_played`` (Jubiläumsedition only): the bomb destroyed one trick
        this round, so one trick fewer was distributed among the players.
        """
        old_leader = self.leader

        for player, result in zip(self.players, results):
            if self.game_mode == GAME_MODE_MULTIPLICATIVE:
                player.apply_round_multiplicative(result)
            else:
                player.apply_round(result)
        self.bombs.append(bool(bomb_played))
        self.round_number += 1

        new_leader = self.leader
        deltas = self.last_deltas()

        max_delta = max(deltas)
        min_delta = min(deltas)
        max_player = self.players[deltas.index(max_delta)]
        min_player = self.players[deltas.index(min_delta)]

        # Determine the player who lost the most this round (≥40 pts loss)
        huge_loss_player = min_player if min_delta <= -40 else None

        return RoundEvents(
            new_leader=new_leader if new_leader is not old_leader else None,
            big_scorer=max_player if max_delta >= 50 else None,
            big_score_delta=max_delta,
            fire_player=next(
                (p for p in self.players if p.consecutive_perfect >= 3), None
            ),
            negative_player=min_player if min_delta < 0 else None,
            game_over=self.is_game_over,
            bow_players=[p for p in self.players if p.consecutive_losses == 3],
            revenge_players=[p for p in self.players if p.revenge_triggered],
            huge_loss_player=huge_loss_player,
            huge_loss_delta=min_delta if huge_loss_player else 0,
        )

    def end_early(self) -> bool:
        """Finish the game with the current standings. This is final."""
        if not self.can_end_early:
            return False
        self.ended_early = True
        self.ended_early_at = datetime.now().isoformat()
        return True

    def remove_player(self, seat: int, keep_length: bool = False) -> bool:
        """Take a player out of the running game.

        The others keep their scores and play on, either to the end of a normal
        game with one player less or, with ``keep_length``, for as many rounds
        as planned before.
        """
        if not self.can_remove_player or not 0 <= seat < self.num_players:
            return False
        dealer = self.current_dealer_index
        length = self.total_rounds
        self.removed_players.append(
            RemovedPlayer(
                player=self.players[seat],
                seat=seat,
                after_round=self.round_number,
                initial_dealer_index=self.initial_dealer_index,
                total_rounds=self.total_rounds_override,
            )
        )
        self.players.pop(seat)
        # The dealer stays the same person. If the dealer left, the next player
        # in seating order takes over, who now sits at the same index.
        if seat < dealer:
            dealer -= 1
        self.initial_dealer_index = (dealer - self.round_number) % self.num_players
        normal = default_total_rounds(self.num_players)
        self.total_rounds_override = (
            length if keep_length and length != normal else None
        )
        return True

    def undo(self) -> bool:
        """Take back the last step: a removed player or the last round."""
        if self.undo_brings_back is None:
            return self.undo_round()
        last = self.removed_players.pop()
        self.players.insert(last.seat, last.player)
        self.initial_dealer_index = last.initial_dealer_index
        self.total_rounds_override = last.total_rounds
        return True

    def undo_round(self) -> bool:
        if self.can_undo and self.round_number > 0:
            for player in self.players:
                player.undo_round()
            if self.bombs:
                self.bombs.pop()
            self.round_number -= 1
            return True
        return False

    # --- serialisation -------------------------------------------------------

    def to_dict(self) -> dict:
        d = {
            "players": [p.to_dict() for p in self.players],
            "round_number": self.round_number,
            "initial_dealer_index": self.initial_dealer_index,
            "game_mode": self.game_mode,
        }
        if self.game_mode == GAME_MODE_ANNIVERSARY:
            d["bombs"] = list(self.bombs)
        if self.ended_early:
            d["ended_early"] = True
            if self.ended_early_at:
                d["ended_early_at"] = self.ended_early_at
        if self.total_rounds_override:
            d["total_rounds"] = self.total_rounds_override
        if self.removed_players:
            d["removed_players"] = [r.to_dict() for r in self.removed_players]
        return d

    @staticmethod
    def _replay_rounds(player: Player, rounds: List[dict], game_mode: str) -> None:
        for rd in rounds:
            result = RoundResult.from_dict(rd)
            if game_mode == GAME_MODE_MULTIPLICATIVE:
                player.apply_round_multiplicative(result)
            else:
                player.apply_round(result)

    @classmethod
    def from_dict(cls, data: dict) -> "GameControl":
        game_mode = data.get("game_mode", GAME_MODE_STANDARD)
        player_data = [
            {"name": p["name"], "avatar": p.get("avatar", "🧙‍♂️")}
            for p in data["players"]
        ]
        game = cls(
            player_data,
            initial_dealer_index=data.get("initial_dealer_index"),
            game_mode=game_mode,
        )
        # Players are freshly created; rebuild from saved rounds
        for player, pd in zip(game.players, data["players"]):
            cls._replay_rounds(player, pd["rounds"], game_mode)
        game.round_number = data["round_number"]
        game.bombs = [bool(b) for b in data.get("bombs", [])]
        game.ended_early = bool(data.get("ended_early", False))
        game.ended_early_at = data.get("ended_early_at")
        if data.get("total_rounds"):
            game.total_rounds_override = planned_rounds(data)
        for entry in data.get("removed_players") or []:
            pd = entry["player"]
            player = Player(
                name=pd["name"],
                avatar=pd.get("avatar", "🧙‍♂️"),
                initial_score=100 if game_mode == GAME_MODE_MULTIPLICATIVE else 0,
            )
            cls._replay_rounds(player, pd["rounds"], game_mode)
            game.removed_players.append(
                RemovedPlayer(
                    player=player,
                    seat=entry["seat"],
                    after_round=entry["after_round"],
                    initial_dealer_index=entry["initial_dealer_index"],
                    total_rounds=entry.get("total_rounds"),
                )
            )
        return game
