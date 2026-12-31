import 'package:flutter/foundation.dart';
import '../domain/game_control.dart';
import '../domain/game_mode.dart';
import '../domain/round_result.dart';
import '../domain/round_events.dart';
import '../persistence/save_manager.dart';

/// Central Provider notifier – owns the active GameControl, the active group,
/// and exposes all mutations the UI needs.
/// Mirrors the role of MainWindow._game in the Python desktop app.
class GameNotifier extends ChangeNotifier {
  GameControl? _game;
  final SaveManager _saveManager;

  /// The currently selected group dict (id, name, code, visibility), or null.
  Map<String, dynamic>? _activeGroup;

  /// Name of the active save slot — set on manual save or load, used by autoSave.
  String? _currentSaveName;

  /// Per-player ELO change for the just-finished game, as returned by the
  /// leaderboard server: `[{name, delta, rating, rank}, ...]`. Null until a
  /// game with a group has been submitted; cleared at the start of each game.
  List<Map<String, dynamic>>? _lastEloDeltas;

  /// The latest snapshot write, so ending a game can wait for it before the
  /// snapshot is removed for good.
  Future<void>? _pausedWrite;

  GameNotifier({SaveManager? saveManager})
    : _saveManager = saveManager ?? SaveManager();

  GameControl? get game => _game;
  bool get hasGame => _game != null;
  Map<String, dynamic>? get activeGroup => _activeGroup;
  List<Map<String, dynamic>>? get lastEloDeltas => _lastEloDeltas;

  /// Store (or clear) the ELO deltas of the latest finished game and notify
  /// listeners so the podium can render them.
  void setEloDeltas(List<Map<String, dynamic>>? deltas) {
    _lastEloDeltas = deltas;
    notifyListeners();
  }

  // ── Group management ────────────────────────────────────────────────────────

  void setGroup(Map<String, dynamic>? group) {
    _activeGroup = group;
    notifyListeners();
  }

  void clearGroup() {
    _activeGroup = null;
    notifyListeners();
  }

  // ── Game lifecycle ─────────────────────────────────────────────────────────

  void startGame(List<Map<String, dynamic>> playerData, String gameMode) {
    _game = GameControl(
      playerData: playerData,
      gameMode: GameMode.fromJson(gameMode),
    );
    _lastEloDeltas = null; // don't let the previous game's ELO leak in
    // A new game has no save slot yet. Keeping the old one would make autoSave
    // overwrite the save that was loaded before.
    _currentSaveName = null;
    notifyListeners();
    // Persist immediately so the game is recoverable even if the app is
    // killed before the first round completes — no lifecycle event needed.
    savePaused();
  }

  void loadGame(GameControl game) {
    _game = game;
    _lastEloDeltas = null;
    notifyListeners();
  }

  void endGame() {
    _game = null;
    notifyListeners();
  }

  // ── Round actions ──────────────────────────────────────────────────────────

  /// Submit results; returns RoundEvents for the UI to react to.
  /// [bombPlayed] (Jubiläumsedition): one trick was destroyed this round.
  RoundEvents submitRound(List<RoundResult> results, {bool bombPlayed = false}) {
    assert(_game != null);
    final (:game, :events) = _game!.submitRound(
      results,
      bombPlayed: bombPlayed,
    );
    _game = game;
    notifyListeners();
    // Keep the paused snapshot current after every round so a force-kill
    // never loses more than the current unsubmitted round's bids.
    //
    // On the *final* round we clear synchronously so the file is gone
    // before this function returns. Otherwise a process kill during the
    // post-game UI delay would leave a paused snapshot of a finished game,
    // and the next launch would offer to resume it.
    if (_game!.isGameOver) {
      _saveManager.clearPausedSync();
    } else {
      savePaused();
    }
    return events;
  }

  /// Finish the game with the current standings (see [GameControl.endEarly]).
  /// Returns false when there is nothing to end.
  bool endEarly() {
    final game = _game;
    if (game == null || !game.canEndEarly) return false;
    _game = game.endEarly();
    notifyListeners();
    // Same as after the last round: the snapshot must be gone at once. A write
    // from the round before may still be running and would bring it back, so
    // clear again when that is done.
    _saveManager.clearPausedSync();
    _pausedWrite?.whenComplete(_saveManager.clearPaused);
    return true;
  }

  /// Take back the last step: a removed player or the last round.
  bool undo() {
    if (_game == null || !_game!.canUndo) return false;
    _game = _game!.undo();
    notifyListeners();
    // Otherwise a killed app would resume with the step still in place.
    savePaused();
    return true;
  }

  /// Take a player out of the running game (see [GameControl.removePlayer]).
  bool removePlayer(int seat, {required bool keepLength}) {
    final game = _game;
    if (game == null || !game.canRemovePlayer) return false;
    _game = game.removePlayer(seat, keepLength: keepLength);
    notifyListeners();
    savePaused();
    return true;
  }

  // ── Persistence ────────────────────────────────────────────────────────────

  Future<String> saveGame({String? name}) async {
    assert(_game != null);
    final path = await _saveManager.saveGame(_game!.toJson(), gameName: name);
    _currentSaveName = name ?? path.split('/').last.replaceAll('.json', '');
    return path;
  }

  Future<void> autoSave() async {
    if (_currentSaveName == null) return;
    await saveGame(name: _currentSaveName);
  }

  /// Persist the current finished game with pending_sync=true so it can be
  /// uploaded on a later launch (mirrors desktop SaveManager.save_game).
  Future<String> savePendingGame({String? groupCode}) async {
    assert(_game != null);
    return _saveManager.saveGame(
      _game!.toJson(),
      pendingSync: true,
      groupCode: groupCode,
    );
  }

  Future<void> loadFromFile(String filePath) async {
    final data = await _saveManager.loadGame(filePath);
    _game = GameControl.fromJson(data);
    _lastEloDeltas = null;
    _currentSaveName = filePath.split('/').last.replaceAll('.json', '');
    notifyListeners();
  }

  Future<List<SavedGameMeta>> listSavedGames() => _saveManager.listSavedGames();

  Future<List<PendingSyncGame>> listPendingSyncGames() =>
      _saveManager.listPendingSyncGames();

  Future<void> markSynced(String filePath) => _saveManager.markSynced(filePath);

  Future<void> updatePendingGroupCode(String filePath, String? groupCode) =>
      _saveManager.updatePendingGroupCode(filePath, groupCode);

  Future<void> deleteSavedGame(String filePath) =>
      _saveManager.deleteGame(filePath);

  // ── Paused-game (Home button) ──────────────────────────────────────────────

  Future<void> savePaused() async {
    if (_game == null) return;
    // A finished game is never resumeable — make sure no caller (e.g. the
    // Home button after the last round) can accidentally write a paused
    // snapshot for one. Clear instead, so any stale file is also removed.
    if (_game!.isGameOver) {
      await _saveManager.clearPaused();
      return;
    }
    final write = _saveManager.savePaused(_game!.toJson(), group: _activeGroup);
    _pausedWrite = write;
    await write;
  }

  /// Synchronous backup save for app-lifecycle callbacks. Writes atomically
  /// and blocks until flushed so the data survives an immediate process kill.
  void savePausedSync() {
    if (_game == null) return;
    if (_game!.isGameOver) {
      _saveManager.clearPausedSync();
      return;
    }
    _saveManager.savePausedSync(_game!.toJson(), group: _activeGroup);
  }

  Future<bool> hasPaused() => _saveManager.hasPaused();

  /// Returns the raw paused payload (`{'game': ..., 'group': ...}`) without
  /// restoring it — used by the UI to render the resume banner.
  Future<Map<String, dynamic>?> peekPaused() => _saveManager.loadPaused();

  /// Restore a paused game; on success the game + group are re-bound and the
  /// paused file is cleared. Returns true when a paused game was loaded.
  Future<bool> resumePaused() async {
    final data = await _saveManager.loadPaused();
    if (data == null) return false;
    try {
      _game = GameControl.fromJson(
        Map<String, dynamic>.from(data['game'] as Map),
      );
    } catch (_) {
      await _saveManager.clearPaused();
      return false;
    }
    _lastEloDeltas = null;
    final group = data['group'];
    _activeGroup = group is Map ? Map<String, dynamic>.from(group) : null;
    await _saveManager.clearPaused();
    notifyListeners();
    return true;
  }

  Future<void> clearPaused() => _saveManager.clearPaused();
}
