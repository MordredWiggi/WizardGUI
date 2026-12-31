import 'dart:math';
import 'game_mode.dart';
import 'player.dart';
import 'round_result.dart';
import 'round_events.dart';

/// Number of cards in the deck; the last round deals (almost) all of them.
const int kDeckSize = 60;
const int kMinPlayers = 2;

/// Rounds of a complete game with [numPlayers] players.
int defaultTotalRounds(int numPlayers) =>
    numPlayers <= 0 ? 0 : kDeckSize ~/ numPlayers;

// The helpers below work on serialised games (the "game" part of a save file),
// so save lists and uploads don't have to rebuild a full GameControl.

/// Number of rounds a serialised game is meant to last.
///
/// Normally given by the number of players. A stored "total_rounds" overrides
/// it: the group kept the original length after somebody had left.
int plannedRounds(Map game) {
  final override = game['total_rounds'];
  if (override is int && override > 0) return override;
  return defaultTotalRounds((game['players'] as List? ?? const []).length);
}

/// True when a serialised game is over and must not be continued.
bool isFinishedGame(Map game) {
  if ((game['players'] as List? ?? const []).isEmpty) return false;
  return game['ended_early'] == true ||
      ((game['round_number'] as int?) ?? 0) >= plannedRounds(game);
}

/// Share of a game that was played, as a whole percentage (half rounds up).
/// Integer arithmetic keeps the shown number identical on all platforms.
int completionPercentOf(int roundsPlayed, int totalRounds) => totalRounds <= 0
    ? 100
    : min(100, (200 * roundsPlayed + totalRounds) ~/ (2 * totalRounds));

/// A player who left mid-game, plus what is needed to undo that.
///
/// Only kept for undo: removed players take no part in scores, results or ELO.
class RemovedPlayer {
  final Player player;

  /// Position in the player list at that moment.
  final int seat;
  final int afterRound;

  /// Values of the game before the removal.
  final int initialDealerIndex;
  final int? totalRounds;

  const RemovedPlayer({
    required this.player,
    required this.seat,
    required this.afterRound,
    required this.initialDealerIndex,
    required this.totalRounds,
  });

  Map<String, dynamic> toJson() => {
    'player': player.toJson(),
    'seat': seat,
    'after_round': afterRound,
    'initial_dealer_index': initialDealerIndex,
    'total_rounds': totalRounds,
  };

  factory RemovedPlayer.fromJson(
    Map<String, dynamic> json, {
    required GameMode gameMode,
  }) => RemovedPlayer(
    player: Player.fromJson(
      Map<String, dynamic>.from(json['player'] as Map),
      gameMode: gameMode,
    ),
    seat: json['seat'] as int,
    afterRound: json['after_round'] as int,
    initialDealerIndex: json['initial_dealer_index'] as int,
    totalRounds: json['total_rounds'] as int?,
  );
}

/// Central model holding the complete state of one game.
/// Mirrors Python GameControl class with immutable-style mutation.
class GameControl {
  final GameMode gameMode;
  final List<Player> players;
  final int roundNumber;
  final int initialDealerIndex;

  /// Jubiläumsedition: one entry per completed round — true when the bomb was
  /// played, i.e. one trick of that round counted for nobody. Empty in the
  /// classic modes.
  final List<bool> bombs;

  /// Set when the players stopped before the last round. The game is final
  /// from then on: no more rounds and no undo.
  final bool endedEarly;

  /// When that happened. Tells short games with the same results apart.
  final String? endedEarlyAt;

  /// Set when the group kept the original length after a player had left; null
  /// means the usual length for the number of players.
  final int? totalRoundsOverride;
  final List<RemovedPlayer> removedPlayers;

  GameControl({
    required List<Map<String, dynamic>> playerData,
    int? initialDealerIndex,
    this.gameMode = GameMode.standard,
  }) : roundNumber = 0,
       bombs = const [],
       endedEarly = false,
       endedEarlyAt = null,
       totalRoundsOverride = null,
       removedPlayers = const [],
       initialDealerIndex =
           initialDealerIndex ??
           (playerData.isEmpty ? 0 : Random().nextInt(playerData.length)),
       players = playerData
           .map(
             (p) => Player(
               name: p['name'] as String,
               avatar: (p['avatar'] as String?) ?? '🧙‍♂️',
               initialScore: gameMode == GameMode.multiplicative ? 100 : 0,
             ),
           )
           .toList();

  GameControl._raw({
    required this.gameMode,
    required this.players,
    required this.roundNumber,
    required this.initialDealerIndex,
    this.bombs = const [],
    this.endedEarly = false,
    this.endedEarlyAt,
    this.totalRoundsOverride,
    this.removedPlayers = const [],
  });

  // --- derived properties --------------------------------------------------

  int get numPlayers => players.length;
  List<String> get playerNames => players.map((p) => p.name).toList();

  /// Total rounds = 60 ÷ num_players (Wizard rule), unless the group kept the
  /// original length after somebody had left.
  int get totalRounds => totalRoundsOverride ?? defaultTotalRounds(numPlayers);

  /// True when all rounds have been played or the game was ended early.
  bool get isGameOver => endedEarly || roundNumber >= totalRounds;

  /// At least one round is needed for a result.
  bool get canEndEarly => roundNumber > 0 && !isGameOver;

  bool get canUndo =>
      !endedEarly && (roundNumber > 0 || undoBringsBack != null);

  /// The player that the next undo returns to the game, if any. Undo goes back
  /// step by step: a removal is undone before the rounds played before it.
  Player? get undoBringsBack {
    if (removedPlayers.isEmpty || endedEarly) return null;
    final last = removedPlayers.last;
    return last.afterRound == roundNumber ? last.player : null;
  }

  bool get canRemovePlayer => numPlayers > kMinPlayers && !isGameOver;

  /// Length of a normal game with one player less.
  int get totalRoundsAfterRemoval => defaultTotalRounds(numPlayers - 1);

  /// Seat of every player at the start of the game. Colours are assigned by
  /// this, so nobody changes colour when somebody else leaves.
  List<int> get originalSeats {
    final seats = List.generate(numPlayers + removedPlayers.length, (i) => i);
    for (final removed in removedPlayers) {
      seats.removeAt(removed.seat);
    }
    return seats;
  }

  int get completionPercent => completionPercentOf(roundNumber, totalRounds);

  int get currentDealerIndex =>
      numPlayers == 0 ? 0 : (initialDealerIndex + roundNumber) % numPlayers;

  Player? get currentDealer =>
      players.isEmpty ? null : players[currentDealerIndex];

  /// Cards dealt this round = round number + 1 (1-indexed).
  int get cardsThisRound => roundNumber + 1;

  /// 1-indexed number of the round currently being played.
  /// Equals `roundNumber + 1` while the game is active (players are entering
  /// bids for the next round), and the last round that was played once the game
  /// is over — so the UI never shows a round that will not take place.
  int get currentRoundDisplay => isGameOver ? roundNumber : roundNumber + 1;

  List<int> get roundIndices => List.generate(roundNumber + 1, (i) => i);

  List<List<int>> get allScores => players.map((p) => p.scores).toList();

  List<double> get averages => List.generate(roundNumber + 1, (r) {
    final total = players.fold(0, (sum, p) => sum + p.scores[r]);
    return total / numPlayers;
  });

  Player? get leader => players.isEmpty
      ? null
      : players.reduce((a, b) => a.currentScore >= b.currentScore ? a : b);

  List<Player> get leaders {
    if (players.isEmpty) return [];
    final maxScore = players.map((p) => p.currentScore).reduce(max);
    return players.where((p) => p.currentScore == maxScore).toList();
  }

  List<int> lastDeltas() {
    if (roundNumber == 0) return List.filled(numPlayers, 0);
    return players
        .map((p) => p.scores.last - p.scores[p.scores.length - 2])
        .toList();
  }

  // --- game actions --------------------------------------------------------

  /// Apply round results; returns event info so the UI can show effects.
  ///
  /// [bombPlayed] (Jubiläumsedition only): the bomb destroyed one trick this
  /// round, so one trick fewer was distributed among the players.
  ({GameControl game, RoundEvents events}) submitRound(
    List<RoundResult> results, {
    bool bombPlayed = false,
  }) {
    final oldLeader = leader;

    var newPlayers = <Player>[];
    for (var i = 0; i < players.length; i++) {
      final result = results[i];
      newPlayers.add(
        gameMode == GameMode.multiplicative
            ? players[i].applyRoundMultiplicative(result)
            : players[i].applyRound(result),
      );
    }

    final updated = GameControl._raw(
      gameMode: gameMode,
      players: newPlayers,
      roundNumber: roundNumber + 1,
      initialDealerIndex: initialDealerIndex,
      bombs: [...bombs, bombPlayed],
      totalRoundsOverride: totalRoundsOverride,
      removedPlayers: removedPlayers,
    );

    final newLeader = updated.leader;
    final deltas = updated.lastDeltas();

    final maxDelta = deltas.reduce(max);
    final minDelta = deltas.reduce(min);
    final maxPlayer = newPlayers[deltas.indexOf(maxDelta)];
    final minPlayer = newPlayers[deltas.indexOf(minDelta)];

    final hugeLossPlayer = minDelta <= -40 ? minPlayer : null;

    final events = RoundEvents(
      newLeader: newLeader != oldLeader ? newLeader : null,
      bigScorer: maxDelta >= 50 ? maxPlayer : null,
      bigScoreDelta: maxDelta,
      firePlayer: newPlayers
          .where((p) => p.consecutivePerfect >= 3)
          .firstOrNull,
      negativePlayer: minDelta < 0 ? minPlayer : null,
      gameOver: updated.isGameOver,
      bowPlayers: newPlayers.where((p) => p.consecutiveLosses == 3).toList(),
      revengePlayers: newPlayers.where((p) => p.revengeTriggered).toList(),
      hugeLossPlayer: hugeLossPlayer,
      hugeLossDelta: hugeLossPlayer != null ? minDelta : 0,
    );

    return (game: updated, events: events);
  }

  /// Returns updated game with last round reversed, or same game if no rounds.
  GameControl undoRound() {
    if (!canUndo || roundNumber == 0) return this;
    return GameControl._raw(
      gameMode: gameMode,
      players: players.map((p) => p.undoRound()).toList(),
      roundNumber: roundNumber - 1,
      initialDealerIndex: initialDealerIndex,
      bombs: bombs.isEmpty ? bombs : bombs.sublist(0, bombs.length - 1),
      totalRoundsOverride: totalRoundsOverride,
      removedPlayers: removedPlayers,
    );
  }

  /// Take a player out of the running game. The others keep their scores and
  /// play on, either to the end of a normal game with one player less or, with
  /// [keepLength], for as many rounds as planned before. Returns the same game
  /// when that is not possible.
  GameControl removePlayer(int seat, {bool keepLength = false}) {
    if (!canRemovePlayer || seat < 0 || seat >= numPlayers) return this;
    final remaining = [...players]..removeAt(seat);
    // The dealer stays the same person. If the dealer left, the next player in
    // seating order takes over, who now sits at the same index.
    var dealer = currentDealerIndex;
    if (seat < dealer) dealer--;
    final normal = defaultTotalRounds(remaining.length);
    return GameControl._raw(
      gameMode: gameMode,
      players: remaining,
      roundNumber: roundNumber,
      initialDealerIndex: (dealer - roundNumber) % remaining.length,
      bombs: bombs,
      totalRoundsOverride: keepLength && totalRounds != normal
          ? totalRounds
          : null,
      removedPlayers: [
        ...removedPlayers,
        RemovedPlayer(
          player: players[seat],
          seat: seat,
          afterRound: roundNumber,
          initialDealerIndex: initialDealerIndex,
          totalRounds: totalRoundsOverride,
        ),
      ],
    );
  }

  /// Take back the last step: a removed player or the last round.
  GameControl undo() {
    if (undoBringsBack == null) return undoRound();
    final last = removedPlayers.last;
    return GameControl._raw(
      gameMode: gameMode,
      players: [...players]..insert(last.seat, last.player),
      roundNumber: roundNumber,
      initialDealerIndex: last.initialDealerIndex,
      bombs: bombs,
      totalRoundsOverride: last.totalRounds,
      removedPlayers: removedPlayers.sublist(0, removedPlayers.length - 1),
    );
  }

  /// Finish the game with the current standings. This is final. Returns the
  /// same game when there is nothing to end.
  GameControl endEarly() {
    if (!canEndEarly) return this;
    return GameControl._raw(
      gameMode: gameMode,
      players: players,
      roundNumber: roundNumber,
      initialDealerIndex: initialDealerIndex,
      bombs: bombs,
      endedEarly: true,
      endedEarlyAt: DateTime.now().toIso8601String(),
      totalRoundsOverride: totalRoundsOverride,
      removedPlayers: removedPlayers,
    );
  }

  // --- serialisation -------------------------------------------------------

  Map<String, dynamic> toJson() => {
    'players': players.map((p) => p.toJson()).toList(),
    'round_number': roundNumber,
    'initial_dealer_index': initialDealerIndex,
    'game_mode': gameMode.toJson(),
    if (gameMode == GameMode.anniversary) 'bombs': bombs,
    if (endedEarly) 'ended_early': true,
    if (endedEarly && endedEarlyAt != null) 'ended_early_at': endedEarlyAt,
    if (totalRoundsOverride != null) 'total_rounds': totalRoundsOverride,
    if (removedPlayers.isNotEmpty)
      'removed_players': removedPlayers.map((r) => r.toJson()).toList(),
  };

  factory GameControl.fromJson(Map<String, dynamic> json) {
    final gameMode = GameMode.fromJson(
      (json['game_mode'] as String?) ?? 'standard',
    );
    final playersJson = json['players'] as List;

    final loadedPlayers = playersJson
        .map(
          (p) => Player.fromJson(p as Map<String, dynamic>, gameMode: gameMode),
        )
        .toList();

    return GameControl._raw(
      gameMode: gameMode,
      players: loadedPlayers,
      roundNumber: json['round_number'] as int,
      initialDealerIndex: json['initial_dealer_index'] as int,
      bombs: ((json['bombs'] as List?) ?? const [])
          .map((b) => b == true)
          .toList(),
      endedEarly: json['ended_early'] == true,
      endedEarlyAt: json['ended_early_at'] as String?,
      totalRoundsOverride: json['total_rounds'] == null
          ? null
          : plannedRounds(json),
      removedPlayers: ((json['removed_players'] as List?) ?? const [])
          .map(
            (r) => RemovedPlayer.fromJson(
              Map<String, dynamic>.from(r as Map),
              gameMode: gameMode,
            ),
          )
          .toList(),
    );
  }
}
