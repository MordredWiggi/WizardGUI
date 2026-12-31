import 'dart:math';
import 'package:flutter/material.dart';
import 'package:provider/provider.dart';

import '../domain/game_control.dart';
import '../domain/game_mode.dart';
import '../domain/round_result.dart';
import '../domain/round_events.dart';
import '../persistence/app_settings.dart';
import '../services/leaderboard_service.dart';
import '../state/game_notifier.dart';
import '../theme/app_theme.dart';
import '../widgets/player_entry_card.dart';
import '../widgets/score_chart.dart';
import '../widgets/event_overlay.dart';
import '../widgets/leaderboard_tabs.dart';
import '../widgets/tour_anchor.dart';
import '../main.dart' show rootScaffoldMessengerKey;
import 'setup_screen.dart';
import 'podium_screen.dart';
import 'remove_player_dialog.dart';
import 'settings_screen.dart';

enum _GameAction { removePlayer, endEarly, newGame }

class GameScreen extends StatefulWidget {
  const GameScreen({super.key});

  @override
  State<GameScreen> createState() => _GameScreenState();
}

class _GameScreenState extends State<GameScreen>
    with SingleTickerProviderStateMixin, WidgetsBindingObserver {
  late TabController _tabController;
  // Per-player bid/made values, owned by the parent so they survive ListView
  // recycling as cards scroll off-screen.
  final List<int> _bids = [];
  final List<int> _mades = [];
  // Jubiläumsedition: per-player cloud state (−1/0/+1, at most one player
  // non-zero) and whether the bomb was played this round.
  final List<int> _clouds = [];
  bool _bombPlayed = false;
  // Whether the top-bar menu (action buttons + round/dealer label) is
  // collapsed to a slim row that only shows the tab icons. Defaults to
  // expanded so first-time users can still discover undo/save/home/etc.
  bool _menuCollapsed = false;
  // True while the podium is on its way after the last round. The result is
  // being uploaded by then, so nothing may change any more.
  bool _finishing = false;

  @override
  void initState() {
    super.initState();
    _tabController = TabController(length: 4, vsync: this);
    WidgetsBinding.instance.addObserver(this);
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    _tabController.dispose();
    super.dispose();
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    // Save on every backgrounding signal. `inactive` is the earliest hint
    // (before the app is even off-screen); `hidden`/`paused`/`detached`
    // follow as the OS escalates. Sync write so the data is on disk before
    // the OS kills the process — the async fire-and-forget version was
    // racing the killer.
    //
    // Skip when the round is the final one: submitRound() has already
    // cleared the paused file, and re-creating it now would offer the user
    // a "resume" of an already-finished game on next launch.
    if (state == AppLifecycleState.inactive ||
        state == AppLifecycleState.hidden ||
        state == AppLifecycleState.paused ||
        state == AppLifecycleState.detached) {
      final notifier = context.read<GameNotifier>();
      final game = notifier.game;
      if (game != null && !game.isGameOver) notifier.savePausedSync();
    }
  }

  void _ensureCapacity(int n) {
    while (_bids.length < n) {
      _bids.add(0);
    }
    while (_mades.length < n) {
      _mades.add(0);
    }
    while (_clouds.length < n) {
      _clouds.add(0);
    }
  }

  void _resetEntries() {
    for (var i = 0; i < _bids.length; i++) {
      _bids[i] = 0;
      _mades[i] = 0;
    }
    for (var i = 0; i < _clouds.length; i++) {
      _clouds[i] = 0;
    }
    _bombPlayed = false;
  }

  /// There is only one cloud card — setting it on one player clears everyone
  /// else. A −1 on a bid of 0 is rejected (effective bid must stay ≥ 0).
  void _setCloud(int index, int value) {
    if (value == -1 && _bids[index] == 0) value = 0;
    setState(() {
      _clouds[index] = value;
      if (value != 0) {
        for (var i = 0; i < _clouds.length; i++) {
          if (i != index) _clouds[i] = 0;
        }
      }
    });
  }

  // ── Actions ────────────────────────────────────────────────────────────────

  void _completeRound(GameControl game) {
    final settings = context.read<AppSettings>();
    final t = settings.t;
    // A finished game is read-only — submitting more rounds would push the
    // round counter past totalRounds and corrupt the leaderboard payload.
    if (game.isGameOver) return;
    _ensureCapacity(game.numPlayers);

    final isAnniversary = game.gameMode == GameMode.anniversary;
    final bombPlayed = isAnniversary && _bombPlayed;

    // Gather results
    final results = List<RoundResult>.generate(
      game.numPlayers,
      (i) => RoundResult(
        said: _bids[i],
        achieved: _mades[i],
        cloud: isAnniversary ? _clouds[i] : 0,
      ),
    );

    // Validate: sum of made == tricks actually distributed this round.
    // In the Jubiläumsedition the bomb destroys one trick.
    final expectedTot = game.cardsThisRound - (bombPlayed ? 1 : 0);
    final madeTot = results.fold(0, (s, r) => s + r.achieved);
    if (madeTot != expectedTot) {
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
          content: Text(
            t('made_tricks_warning', {
              'made': madeTot.toString(),
              'total': expectedTot.toString(),
            }),
          ),
          backgroundColor: kDanger,
          duration: settings.messageDuration,
        ),
      );
      return;
    }

    final notifier = context.read<GameNotifier>();
    final events = notifier.submitRound(results, bombPlayed: bombPlayed);
    notifier.autoSave();
    _resetEntries();
    _handleEvents(events);
  }

  void _handleEvents(RoundEvents events) {
    final settings = context.read<AppSettings>();
    final game = context.read<GameNotifier>().game!;

    // ── Evaluate Custom Rules (Highest Priority) ──
    final customPool = <(String, String, String, Color)>[];
    final deltas = game.lastDeltas();
    for (int i = 0; i < game.players.length; i++) {
      final p = game.players[i];
      final delta = deltas[i];
      for (final rule in settings.customRules) {
        bool matched = false;
        if (rule.type == 'points' && delta == rule.value) {
          matched = true;
        } else if (rule.type == 'win_streak' &&
            p.consecutivePerfect == rule.value) {
          matched = true;
        } else if (rule.type == 'loss_streak' &&
            p.consecutiveLosses == rule.value) {
          matched = true;
        }

        if (matched) {
          customPool.add((
            '✨',
            rule.message
                .replaceAll('{name}', p.name)
                .replaceAll('{value}', rule.value.toString()),
            '',
            Colors.purpleAccent,
          ));
        }
      }
    }

    if (customPool.isNotEmpty) {
      final pick = customPool[Random().nextInt(customPool.length)];
      EventOverlay.show(
        context,
        emoji: pick.$1,
        title: pick.$2,
        subtitle: pick.$3,
        color: pick.$4,
        duration: settings.messageDuration,
      );
      if (events.gameOver) _scheduleGameOver();
      return;
    }

    // Tobi easter egg
    if (_checkTobi(game)) return;

    // Huge loss (priority 2)
    if (events.hugeLossPlayer != null) {
      EventOverlay.show(
        context,
        emoji: '💥',
        title: settings.resolveEventMessage('huge_loss', {
          'name': events.hugeLossPlayer!.name,
          'delta': events.hugeLossDelta.abs().toString(),
        }),
        color: kDanger,
        duration: settings.messageDuration,
      );
      if (events.gameOver) _scheduleGameOver();
      return;
    }

    // Build random pool (priority 3)
    final pool = <(String, String, String, Color)>[];

    if (events.firePlayer != null) {
      pool.add((
        '🔥',
        settings.resolveEventMessage('fire', {'name': events.firePlayer!.name}),
        settings.t('fire_subtitle'),
        const Color(0xFFFF6B35),
      ));
    }
    if (events.newLeader != null) {
      pool.add((
        '👑',
        settings.resolveEventMessage('new_leader', {
          'name': events.newLeader!.name,
        }),
        settings.t('new_leader_subtitle', {
          'score': events.newLeader!.currentScore.toString(),
        }),
        kLeader,
      ));
    }
    if (events.bigScorer != null && events.bigScoreDelta >= 50) {
      pool.add((
        '🎯',
        settings.resolveEventMessage('big_scorer'),
        settings.t('big_scorer_subtitle', {
          'delta': events.bigScoreDelta.toString(),
          'name': events.bigScorer!.name,
        }),
        kSuccess,
      ));
    }
    for (final p in events.bowPlayers) {
      pool.add((
        '🏹',
        settings.resolveEventMessage('bow_stretched', {'name': p.name}),
        '',
        kDanger,
      ));
    }
    for (final p in events.revengePlayers) {
      pool.add((
        '⚡',
        settings.resolveEventMessage('revenge_lever', {'name': p.name}),
        '',
        const Color(0xFFFF9900),
      ));
    }

    if (pool.isNotEmpty) {
      final pick = pool[Random().nextInt(pool.length)];
      EventOverlay.show(
        context,
        emoji: pick.$1,
        title: pick.$2,
        subtitle: pick.$3,
        color: pick.$4,
        duration: settings.messageDuration,
      );
    }

    if (events.gameOver) _scheduleGameOver();
  }

  bool _checkTobi(GameControl game) {
    final roundsAt60 = (game.totalRounds * 0.6).toInt();
    if (game.roundNumber != roundsAt60) return false;

    final tobi = game.players
        .where((p) => p.name.toLowerCase() == 'tobi')
        .firstOrNull;
    if (tobi == null) return false;

    final sorted = [...game.players]
      ..sort((a, b) => b.currentScore.compareTo(a.currentScore));
    final pos = sorted.indexOf(tobi);
    if (pos < sorted.length - 2) return false;

    final settings = context.read<AppSettings>();
    EventOverlay.show(
      context,
      emoji: '💪',
      title: settings.resolveEventMessage('tobi_message', {'name': tobi.name}),
      color: const Color(0xFF4FC3F7),
      duration: settings.messageDuration,
    );
    return true;
  }

  void _scheduleGameOver() {
    setState(() => _finishing = true);
    // Kick off leaderboard submission in parallel with the podium delay —
    // mirrors the desktop flow where the QThread worker runs alongside the
    // UI transition. Result is surfaced via a global SnackBar so it still
    // appears after we've navigated to the podium screen.
    _submitToLeaderboard();

    Future.delayed(const Duration(milliseconds: 3200), _openPodium);
  }

  void _openPodium() {
    if (!mounted) return;
    final notifier = context.read<GameNotifier>();
    final game = notifier.game;
    if (game == null) return;
    final podium = [...game.players]
      ..sort((a, b) => b.currentScore.compareTo(a.currentScore));
    final entries = podium.map((p) => (p.name, p.currentScore)).toList();
    // When no group was bound, the podium shows the "game not uploaded"
    // reminder and offers to save locally.
    final noGroup = notifier.activeGroup == null;
    final note = _endedEarlyNote(game, withElo: !noGroup);
    Navigator.of(context).pushReplacement(
      MaterialPageRoute(
        builder: (_) => PodiumScreen(
          podium: entries,
          offlineReminder: noGroup,
          note: note,
        ),
      ),
    );
  }

  /// Explains an early end on the podium; null for complete games.
  String? _endedEarlyNote(GameControl game, {required bool withElo}) {
    if (!game.endedEarly) return null;
    final t = context.read<AppSettings>().t;
    final note = t('ended_early_note', {
      'n': game.roundNumber.toString(),
      'total': game.totalRounds.toString(),
    });
    if (!withElo) return note;
    final elo = t('ended_early_elo', {
      'pct': game.completionPercent.toString(),
    });
    return '$note\n$elo';
  }

  /// True when numbers were entered for a round that isn't completed.
  bool get _hasOpenEntries =>
      _bombPlayed ||
      _bids.any((v) => v != 0) ||
      _mades.any((v) => v != 0) ||
      _clouds.any((v) => v != 0);

  /// Stop before the last round: the current standings become the result.
  Future<void> _onEndEarly() async {
    final t = context.read<AppSettings>().t;
    final notifier = context.read<GameNotifier>();
    final game = notifier.game;
    if (game == null || !game.canEndEarly) return;

    var message = t('end_early_confirm', {
      'n': game.roundNumber.toString(),
      'total': game.totalRounds.toString(),
      'pct': game.completionPercent.toString(),
    });
    if (_hasOpenEntries) {
      final open = t('end_early_open_entries', {
        'n': (game.roundNumber + 1).toString(),
      });
      message = '$message\n\n$open';
    }
    final confirmed = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: Text(t('end_early_title')),
        content: SingleChildScrollView(child: Text(message)),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(ctx, false),
            child: Text(t('cancel')),
          ),
          TextButton(
            onPressed: () => Navigator.pop(ctx, true),
            style: TextButton.styleFrom(foregroundColor: kDanger),
            child: Text(t('end_early_btn')),
          ),
        ],
      ),
    );
    if (confirmed != true || !mounted || !notifier.endEarly()) return;
    notifier.autoSave();
    _resetEntries();
    _submitToLeaderboard();
    _openPodium();
  }

  /// Take somebody who has to leave out of the running game.
  Future<void> _onRemovePlayer() async {
    final settings = context.read<AppSettings>();
    final notifier = context.read<GameNotifier>();
    final game = notifier.game;
    if (game == null || !game.canRemovePlayer) return;
    final choice = await showDialog<RemovePlayerChoice>(
      context: context,
      builder: (_) => RemovePlayerDialog(game: game),
    );
    if (choice == null || !mounted) return;
    final name = game.players[choice.seat].name;
    if (!notifier.removePlayer(choice.seat, keepLength: choice.keepLength)) {
      return;
    }
    notifier.autoSave();
    // Everybody else keeps the numbers entered for the current round.
    setState(() {
      for (final entries in [_bids, _mades, _clouds]) {
        entries.removeAt(choice.seat);
      }
    });
    ScaffoldMessenger.of(context).showSnackBar(
      SnackBar(
        content: Text(
          settings.t('player_removed', {
            'name': name,
            'n': notifier.game!.totalRounds.toString(),
          }),
        ),
        duration: settings.messageDuration,
      ),
    );
  }

  void _onGameAction(_GameAction action) {
    switch (action) {
      case _GameAction.removePlayer:
        _onRemovePlayer();
      case _GameAction.endEarly:
        _onEndEarly();
      case _GameAction.newGame:
        _onNewGame();
    }
  }

  void _submitToLeaderboard() {
    final notifier = context.read<GameNotifier>();
    final settings = context.read<AppSettings>();
    final game = notifier.game;
    if (game == null || !game.isGameOver) return;

    final t = settings.t;

    // No group bound → the end-of-game offline reminder is shown on the
    // podium screen instead. Nothing to upload here.
    if (notifier.activeGroup == null) return;

    final url = settings.leaderboardUrl;
    if (url.isEmpty) return;

    final groupCode = notifier.activeGroup?['code'] as String?;
    final payload = buildGameSubmission(game.toJson(), groupCode: groupCode);

    // Persist offline-first, then submit, and only clear the pending flag on a
    // confirmed success — mirroring the desktop flow. Doing it the other way
    // round (save only in the failure callback) would lose the game entirely
    // if the app is closed or killed before the network call returns, so it
    // would never count into the players' ELO and never appear in the retry
    // queue. The server deduplicates by game_hash, so a redundant retry of an
    // already-stored game is harmless.
    () async {
      String? pendingPath;
      try {
        pendingPath = await notifier.savePendingGame(groupCode: groupCode);
      } catch (_) {
        /* ignore – still attempt the upload below */
      }

      final resp = await LeaderboardService(url).submitGame(payload);
      final success = resp != null;
      if (success) {
        // Upload accepted → drop the pending flag (the file remains as a
        // normal local save, exactly like the desktop app).
        if (pendingPath != null) {
          try {
            await notifier.markSynced(pendingPath);
          } catch (_) {
            /* ignore */
          }
        }
        // Surface the ELO change on the podium screen.
        final elo = resp['elo'];
        if (elo is List) {
          notifier.setEloDeltas(elo.cast<Map<String, dynamic>>());
        }
      }
      // On failure the pending-sync file is left in place; the next launch
      // retries it via the pending-sync dialog.
      final messenger = rootScaffoldMessengerKey.currentState;
      if (messenger == null) return;
      messenger.showSnackBar(
        SnackBar(
          content: Text(
            success ? t('leaderboard_submit_ok') : t('leaderboard_submit_fail'),
          ),
          duration: settings.messageDuration,
        ),
      );
    }();
  }

  Future<void> _onUndo() async {
    final settings = context.read<AppSettings>();
    final notifier = context.read<GameNotifier>();
    final back = notifier.game?.undoBringsBack;
    final confirmed = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: Text(settings.t('warning_title')),
        content: Text(
          back == null
              ? settings.t('undo_confirm')
              : settings.t('undo_remove_confirm', {'name': back.name}),
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(ctx, false),
            child: Text(settings.t('cancel')),
          ),
          TextButton(
            onPressed: () => Navigator.pop(ctx, true),
            child: Text(settings.t('undo')),
          ),
        ],
      ),
    );
    if (confirmed != true || !mounted || !notifier.undo()) return;
    notifier.autoSave();
    if (back == null) {
      _resetEntries();
      return;
    }
    // Same round as before, only with one more player: keep what the others
    // have entered already.
    final seat = notifier.game!.players.indexOf(back);
    setState(() {
      for (final entries in [_bids, _mades, _clouds]) {
        entries.insert(seat, 0);
      }
    });
  }

  Future<void> _onSave() async {
    final settings = context.read<AppSettings>();
    final notifier = context.read<GameNotifier>();
    final game = notifier.game;
    if (game == null) return;

    final nameCtrl = TextEditingController(text: game.playerNames.join('_'));
    final confirmed = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: Text(settings.t('save_game_title')),
        content: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(settings.t('save_game_label')),
            const SizedBox(height: 8),
            TextField(
              controller: nameCtrl,
              decoration: InputDecoration(
                hintText: settings.t('save_game_placeholder'),
              ),
              autofocus: true,
            ),
          ],
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(ctx, false),
            child: Text(settings.t('cancel')),
          ),
          TextButton(
            onPressed: () => Navigator.pop(ctx, true),
            child: Text(settings.t('save')),
          ),
        ],
      ),
    );
    if (confirmed == true && mounted) {
      try {
        final path = await notifier.saveGame(name: nameCtrl.text.trim());
        if (mounted) {
          ScaffoldMessenger.of(context).showSnackBar(
            SnackBar(
              content: Text('${settings.t('save')} ✓  ${path.split('/').last}'),
              duration: settings.messageDuration,
            ),
          );
        }
      } catch (e) {
        if (mounted) {
          ScaffoldMessenger.of(context).showSnackBar(
            SnackBar(
              content: Text('${settings.t('save')}: $e'),
              duration: settings.messageDuration,
            ),
          );
        }
      }
    }
  }

  Future<void> _onNewGame() async {
    final settings = context.read<AppSettings>();
    final confirmed = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: Text(settings.t('warning_title')),
        content: Text(settings.t('new_game_confirm')),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(ctx, false),
            child: Text(settings.t('cancel')),
          ),
          TextButton(
            onPressed: () => Navigator.pop(ctx, true),
            child: Text(settings.t('new')),
          ),
        ],
      ),
    );
    if (confirmed == true && mounted) {
      // Starting fresh discards any paused state — otherwise resume would
      // silently bring it back later.
      final notifier = context.read<GameNotifier>();
      await notifier.clearPaused();
      notifier.endGame();
      if (!mounted) return;
      Navigator.of(context).pushAndRemoveUntil(
        MaterialPageRoute(builder: (_) => const SetupScreen()),
        (_) => false,
      );
    }
  }

  Future<void> _onHome() async {
    final notifier = context.read<GameNotifier>();
    final game = notifier.game;
    if (game == null) return;
    try {
      // Finished games must never be resumeable. notifier.savePaused()
      // already guards against this, but skip explicitly so a stale paused
      // file from an earlier session is also cleared on the way out.
      if (game.isGameOver) {
        await notifier.clearPaused();
      } else {
        await notifier.savePaused();
      }
    } catch (_) {
      /* ignore – fall through to navigation */
    }
    notifier.endGame();
    if (!mounted) return;
    Navigator.of(context).pushAndRemoveUntil(
      MaterialPageRoute(builder: (_) => const SetupScreen()),
      (_) => false,
    );
  }

  // ── UI ─────────────────────────────────────────────────────────────────────

  @override
  Widget build(BuildContext context) {
    final settings = context.watch<AppSettings>();
    final t = settings.t;
    final notifier = context.watch<GameNotifier>();
    final game = notifier.game;

    if (game == null) {
      return Scaffold(body: Center(child: Text(t('no_saved_games'))));
    }

    _ensureCapacity(game.numPlayers);
    final deltas = game.lastDeltas();
    final leaderSet = game.leaders.map((p) => p.name).toSet();

    // Bid sum tracking for the bid-warning banner. In the Jubiläumsedition
    // equal bids stay allowed (the bomb/cloud can change the trick count),
    // so the warning never blocks there.
    final isAnniversary = game.gameMode == GameMode.anniversary;
    final bidSum = _bids.take(game.numPlayers).fold<int>(0, (s, b) => s + b);
    final bidWarning = bidSum == game.cardsThisRound && !isAnniversary;
    final effectiveTotal =
        game.cardsThisRound - (isAnniversary && _bombPlayed ? 1 : 0);

    final tabBar = TabBar(
      controller: _tabController,
      tabs: _menuCollapsed
          ? const [
              Tab(icon: Icon(Icons.people_outlined, size: 20)),
              Tab(icon: Icon(Icons.show_chart, size: 20)),
              Tab(icon: Icon(Icons.leaderboard, size: 20)),
              Tab(icon: Icon(Icons.group, size: 20)),
            ]
          : [
              Tab(
                icon: const Icon(Icons.people_outlined, size: 18),
                text: t('announced'),
              ),
              Tab(
                icon: const Icon(Icons.show_chart, size: 18),
                text: t('tab_chart'),
              ),
              Tab(
                icon: const Icon(Icons.leaderboard, size: 18),
                text: t('tab_groups_lb'),
              ),
              Tab(
                icon: const Icon(Icons.group, size: 18),
                text: t('tab_group_lb'),
              ),
            ],
      labelColor: kAccent,
      unselectedLabelColor: kTextDim,
      indicatorColor: kAccent,
      labelStyle: const TextStyle(fontSize: 11),
    );

    final toggleButton = IconButton(
      icon: Icon(
        _menuCollapsed ? Icons.expand_more : Icons.expand_less,
        size: 22,
      ),
      tooltip: _menuCollapsed ? t('expand_menu') : t('collapse_menu'),
      onPressed: () => setState(() => _menuCollapsed = !_menuCollapsed),
      visualDensity: VisualDensity.compact,
      padding: EdgeInsets.zero,
      constraints: const BoxConstraints(minWidth: 40, minHeight: 40),
    );

    return Scaffold(
      appBar: AppBar(
        automaticallyImplyLeading: false,
        // Collapsed mode hides the main toolbar entirely; the slim row
        // with toggle + tab icons lives in the bottom slot.
        toolbarHeight: _menuCollapsed ? 0 : kToolbarHeight,
        title: _menuCollapsed
            ? null
            : Align(alignment: Alignment.centerLeft, child: toggleButton),
        bottom: PreferredSize(
          preferredSize: const Size.fromHeight(48),
          child: _menuCollapsed
              ? Row(
                  children: [
                    toggleButton,
                    Expanded(child: tabBar),
                  ],
                )
              : tabBar,
        ),
        actions: _menuCollapsed
            ? null
            : [
                TourAnchor(
                  target: TourTarget.actions,
                  child: Row(
                    mainAxisSize: MainAxisSize.min,
                    children: [
                      IconButton(
                        icon: const Icon(Icons.undo, size: 22),
                        tooltip: t('undo'),
                        onPressed: game.canUndo && !_finishing ? _onUndo : null,
                      ),
                      IconButton(
                        icon: const Icon(Icons.save_outlined, size: 22),
                        tooltip: t('save'),
                        onPressed: _onSave,
                      ),
                      IconButton(
                        icon: const Icon(Icons.home_outlined, size: 22),
                        tooltip: t('tooltip_home'),
                        onPressed: _onHome,
                      ),
                      IconButton(
                        icon: const Icon(Icons.settings_outlined, size: 22),
                        tooltip: t('settings_title'),
                        onPressed: () => Navigator.push(
                          context,
                          MaterialPageRoute(builder: (_) => const SettingsScreen()),
                        ),
                      ),
                      // Labelled entries instead of more icons: these change or
                      // end the whole game, and the bar is full on small phones.
                      PopupMenuButton<_GameAction>(
                        tooltip: t('game_menu'),
                        enabled: !_finishing,
                        onSelected: _onGameAction,
                        itemBuilder: (_) => [
                          PopupMenuItem(
                            value: _GameAction.removePlayer,
                            enabled: game.canRemovePlayer,
                            child: _MenuEntry(
                              icon: Icons.person_remove_outlined,
                              label: t('remove_player'),
                              hint: game.numPlayers <= kMinPlayers
                                  ? t('remove_min_players')
                                  : null,
                            ),
                          ),
                          PopupMenuItem(
                            value: _GameAction.endEarly,
                            enabled: game.canEndEarly,
                            child: _MenuEntry(
                              icon: Icons.flag_outlined,
                              label: t('end_early'),
                              hint: game.roundNumber == 0
                                  ? t('end_early_need_round')
                                  : null,
                            ),
                          ),
                          PopupMenuItem(
                            value: _GameAction.newGame,
                            child: _MenuEntry(
                              icon: Icons.refresh,
                              label: t('new_game'),
                            ),
                          ),
                        ],
                      ),
                    ],
                  ),
                ),
              ],
      ),
      body: TabBarView(
        controller: _tabController,
        children: [
          // ── Tab 0: Player cards + submit ───────────────────────────────
          _Layer1(
            game: game,
            bids: _bids,
            mades: _mades,
            deltas: deltas,
            leaderSet: leaderSet,
            bidWarning: bidWarning,
            bidSum: bidSum,
            effectiveTotal: effectiveTotal,
            isAnniversary: isAnniversary,
            bombPlayed: _bombPlayed,
            clouds: _clouds,
            onBombChanged: (v) => setState(() => _bombPlayed = v),
            onCloudChanged: _setCloud,
            onAutoFill: () {
              setState(() {
                for (var i = 0; i < game.numPlayers; i++) {
                  _mades[i] = _bids[i];
                }
              });
            },
            onCompleteRound: () => _completeRound(game),
            onEntryChanged: (index, bid, made) {
              setState(() {
                _bids[index] = bid;
                _mades[index] = made;
                // A lowered bid can invalidate a −1 cloud (effective ≥ 0).
                if (_clouds[index] == -1 && bid == 0) _clouds[index] = 0;
              });
            },
            t: t,
          ),

          // ── Tab 1: Score chart ─────────────────────────────────────────
          ScoreChart(game: game),

          // ── Tab 2: Global groups leaderboard ───────────────────────────
          const GroupsLeaderboardTab(),

          // ── Tab 3: My group player leaderboard ─────────────────────────
          const MyGroupLeaderboardTab(),
        ],
      ),
    );
  }
}

/// One line of the game menu; [hint] says why an entry is not available.
class _MenuEntry extends StatelessWidget {
  final IconData icon;
  final String label;
  final String? hint;

  const _MenuEntry({required this.icon, required this.label, this.hint});

  @override
  Widget build(BuildContext context) {
    return Row(
      children: [
        Icon(icon, size: 20),
        const SizedBox(width: 12),
        Expanded(
          child: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(label),
              if (hint != null)
                Text(hint!, style: const TextStyle(fontSize: 11)),
            ],
          ),
        ),
      ],
    );
  }
}

// ── Layer 1 widget ─────────────────────────────────────────────────────────────

class _Layer1 extends StatelessWidget {
  final GameControl game;
  final List<int> bids;
  final List<int> mades;
  final List<int> deltas;
  final Set<String> leaderSet;
  final bool bidWarning;
  final int bidSum;

  /// Tricks actually distributed this round (cards − 1 when the bomb toggle
  /// is on in the Jubiläumsedition).
  final int effectiveTotal;
  final bool isAnniversary;
  final bool bombPlayed;
  final List<int> clouds;
  final void Function(bool) onBombChanged;
  final void Function(int index, int cloud) onCloudChanged;
  final VoidCallback onAutoFill;
  final VoidCallback onCompleteRound;
  final void Function(int index, int bid, int made) onEntryChanged;
  final String Function(String, [Map<String, String>]) t;

  const _Layer1({
    required this.game,
    required this.bids,
    required this.mades,
    required this.deltas,
    required this.leaderSet,
    required this.bidWarning,
    required this.bidSum,
    required this.effectiveTotal,
    required this.isAnniversary,
    required this.bombPlayed,
    required this.clouds,
    required this.onBombChanged,
    required this.onCloudChanged,
    required this.onAutoFill,
    required this.onCompleteRound,
    required this.onEntryChanged,
    required this.t,
  });

  @override
  Widget build(BuildContext context) {
    // Colours follow the seat at the start, so they survive a player leaving.
    final seats = game.originalSeats;
    return Column(
      children: [
        // Bid counter banner
        Container(
          color: bidWarning
              ? kDanger.withValues(alpha: 0.15)
              : Colors.transparent,
          padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 6),
          child: Row(
            children: [
              Expanded(
                child: Text(
                  bidWarning
                      ? t('bid_warning')
                      : t('bid_total', {
                          'bid': bidSum.toString(),
                          'total': effectiveTotal.toString(),
                        }),
                  style: TextStyle(
                    fontSize: 13,
                    color: bidWarning ? kDanger : kTextDim,
                    fontWeight: bidWarning
                        ? FontWeight.bold
                        : FontWeight.normal,
                  ),
                ),
              ),
              TextButton.icon(
                onPressed: onAutoFill,
                icon: const Icon(Icons.auto_fix_high, size: 16),
                label: Text(
                  t('auto_fill'),
                  style: const TextStyle(fontSize: 12),
                ),
                style: TextButton.styleFrom(
                  padding: const EdgeInsets.symmetric(horizontal: 8),
                  visualDensity: VisualDensity.compact,
                ),
              ),
            ],
          ),
        ),

        // Bomb toggle (Jubiläumsedition): the bomb destroys one trick, so the
        // round distributes one trick fewer than cards were dealt.
        if (isAnniversary)
          Container(
            padding: const EdgeInsets.symmetric(horizontal: 16),
            child: Row(
              children: [
                Expanded(
                  child: Text(
                    t('bomb_played'),
                    style: const TextStyle(fontSize: 13, color: kTextDim),
                  ),
                ),
                Switch(
                  value: bombPlayed,
                  onChanged: game.isGameOver ? null : onBombChanged,
                ),
              ],
            ),
          ),

        // Player cards
        Expanded(
          child: ListView.builder(
            padding: const EdgeInsets.symmetric(vertical: 8),
            itemCount: game.numPlayers,
            itemBuilder: (_, i) {
              final p = game.players[i];
              final card = PlayerEntryCard(
                player: p,
                color: kPlayerColors[seats[i] % kPlayerColors.length],
                playerIndex: i,
                maxBid: game.cardsThisRound,
                isDealer: game.currentDealerIndex == i,
                isLeader: leaderSet.contains(p.name),
                scoreDelta: game.roundNumber > 0 ? deltas[i] : 0,
                bid: bids[i],
                made: mades[i],
                showCloud: isAnniversary,
                cloud: clouds[i],
                onCloudChanged: (c) => onCloudChanged(i, c),
                onChanged: (b, m) => onEntryChanged(i, b, m),
              );
              return i == 0
                  ? TourAnchor(target: TourTarget.entry, child: card)
                  : card;
            },
          ),
        ),

        // Complete round button — disabled once the game has ended so a
        // loaded finished game can't be played past its final round.
        SafeArea(
          child: Padding(
            padding: const EdgeInsets.fromLTRB(16, 8, 16, 16),
            child: TourAnchor(
              target: TourTarget.complete,
              child: SizedBox(
                width: double.infinity,
                child: ElevatedButton(
                  onPressed: (bidWarning || game.isGameOver)
                      ? null
                      : onCompleteRound,
                  style: ElevatedButton.styleFrom(
                    backgroundColor: bidWarning
                        ? kDanger.withValues(alpha: 0.3)
                        : null,
                  ),
                  child: Text(
                    t(game.isGameOver ? 'game_finished' : 'complete_round'),
                    style: const TextStyle(fontSize: 16),
                  ),
                ),
              ),
            ),
          ),
        ),
      ],
    );
  }
}
