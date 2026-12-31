"""Small helpers shared by the desktop tests."""

from __future__ import annotations

from game_control import GameControl, RoundResult


def new_game(*names: str, mode: str = "standard", dealer: int = 0) -> GameControl:
    return GameControl(
        [{"name": name} for name in names], initial_dealer_index=dealer, game_mode=mode
    )


def play_rounds(game: GameControl, count: int) -> None:
    """Play ``count`` valid rounds with different scores for every player.

    The first player takes every trick as announced, the others take none and
    are right or wrong depending on their seat and the round.
    """
    for _ in range(count):
        cards = game.cards_this_round
        results = [RoundResult(said=cards, achieved=cards)]
        for seat in range(1, game.num_players):
            results.append(RoundResult(said=(seat + game.round_number) % 2, achieved=0))
        game.submit_round(results)


def enter_round(view) -> None:
    """Type a valid round into a GameView and complete it."""
    cards = view.game.cards_this_round
    for seat, card in enumerate(view._player_cards):
        card._spin_said.setValue(cards if seat == 0 else 1)
        card._spin_achieved.setValue(cards if seat == 0 else 0)
    view._on_round_done()
