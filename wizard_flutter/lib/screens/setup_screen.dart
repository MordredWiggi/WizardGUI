import 'dart:async';

import 'package:flutter/material.dart';
import 'package:provider/provider.dart';
import 'package:intl/intl.dart';
import 'package:url_launcher/url_launcher.dart';

import '../domain/game_control.dart' show isFinishedGame;
import '../persistence/app_settings.dart';
import '../persistence/save_manager.dart';
import '../services/leaderboard_service.dart';
import '../state/game_notifier.dart';
import '../theme/app_theme.dart';
import '../widgets/leaderboard_tabs.dart';
import '../widgets/tour_anchor.dart';
import 'game_screen.dart';
import 'settings_screen.dart';
import 'pending_sync_dialog.dart';
import 'tutorial_screen.dart';
import 'whats_new_dialog.dart';

const List<String> _kAvatars = [
  '🧙‍♂️',
  '🧙‍♀️',
  '🧚‍♂️',
  '🧚‍♀️',
  '🧞‍♂️',
  '🧞‍♀️',
  '🧝‍♂️',
  '🧝‍♀️',
  '🧛‍♂️',
  '🧛‍♀️',
];

class SetupScreen extends StatefulWidget {
  /// Sample players shown by the tutorial's own copy of this screen.
  final List<Map<String, dynamic>> demoPlayers;

  const SetupScreen({super.key, this.demoPlayers = const []});

  @override
  State<SetupScreen> createState() => _SetupScreenState();
}

class _SetupScreenState extends State<SetupScreen> {
  final _nameController = TextEditingController();
  final _nameFocus = FocusNode();
  int _avatarIndex = 0;
  final List<Map<String, dynamic>> _players = [];
  String _gameMode = 'standard';

  List<SavedGameMeta> _savedGames = [];
  bool _loadingSaved = false;

  // Paused-game banner state (mirrors desktop SetupView).
  bool _hasPaused = false;
  String _pausedPlayers = '';

  // Index of the active bottom tab: 0 = Saved Games, 1 = Groups LB, 2 = My Group LB
  int _bottomTab = 0;

  // ── Group state ──────────────────────────────────────────────────────────
  // No group = offline by default. The user can always start a game without
  // picking a group.
  Map<String, dynamic>? _selectedGroup;
  // Whether the name currently typed belongs to someone who has already played
  // in _selectedGroup. Answered by the server (see _runNameCheck) because
  // group membership is not something the app can know offline.
  bool _nameExistsInGroup = false;
  // Answers already received for the selected group, keyed by lowercased name,
  // so re-typing or backspacing over a name costs no extra request. Cleared
  // whenever the selected group changes.
  final Map<String, bool> _nameCheckCache = {};
  // Debounce for the per-keystroke lookup, mirroring the desktop's timer.
  Timer? _nameCheckDebounce;

  @override
  void initState() {
    super.initState();
    _players.addAll(widget.demoPlayers);
    _refreshSaved();
    _refreshResumeState();
    // Rebuild the name field whenever the text changes so its colour can
    // reflect whether the typed name already exists in the selected group.
    _nameController.addListener(_onNameChanged);
    WidgetsBinding.instance.addPostFrameCallback((_) => _runStartup());
  }

  /// Everything that may open a window by itself, one after the other: news
  /// after an update, the tour on a new device, then the offer to sync
  /// offline-queued games.
  /// The default state is intentionally "no group selected" — so the user can
  /// play offline immediately without a server round-trip.
  Future<void> _runStartup() async {
    if (!mounted || TourTargets.isActive(context)) return;
    await showNewsAfterUpdate(context);
    if (!mounted) return;
    if (!context.read<AppSettings>().tutorialDone) {
      await Navigator.of(context).push(TutorialScreen.route());
      if (!mounted) return;
    }
    await _checkPendingSync();
  }

  Future<void> _refreshResumeState() async {
    final notifier = context.read<GameNotifier>();
    final has = await notifier.hasPaused();
    if (!mounted) return;
    if (!has) {
      setState(() {
        _hasPaused = false;
        _pausedPlayers = '';
      });
      return;
    }
    final data = await notifier.peekPaused();
    if (!mounted) return;
    if (data == null) {
      setState(() {
        _hasPaused = false;
        _pausedPlayers = '';
      });
      return;
    }
    final game = data['game'] as Map?;
    final playersList = (game?['players'] as List?) ?? const [];
    // Defensive: never offer to resume a finished game — that snapshot
    // should have been cleared when the last round was submitted, but old
    // files (or a process killed mid-cleanup) can leave one behind.
    if (game != null && isFinishedGame(game)) {
      await notifier.clearPaused();
      if (!mounted) return;
      setState(() {
        _hasPaused = false;
        _pausedPlayers = '';
      });
      return;
    }
    final players = playersList
        .map((p) => (p as Map)['name'] as String? ?? '')
        .where((s) => s.isNotEmpty)
        .join(', ');
    setState(() {
      _hasPaused = true;
      _pausedPlayers = players;
    });
  }

  Future<void> _onResume() async {
    final notifier = context.read<GameNotifier>();
    final ok = await notifier.resumePaused();
    if (!mounted) return;
    if (!ok) {
      await _refreshResumeState();
      return;
    }
    // resumePaused() already restored both the game and the saved group
    // into the notifier. Mirror the group locally so the setup UI shows
    // the right banner if the user comes back here, and re-broadcast it
    // via setGroup() so leaderboard widgets that just mounted (e.g. the
    // "My group" tab on GameScreen) see it on their first build.
    final group = notifier.activeGroup;
    notifier.setGroup(group);
    setState(() {
      _selectedGroup = group;
    });
    Navigator.of(
      context,
    ).pushReplacement(MaterialPageRoute(builder: (_) => const GameScreen()));
  }

  Future<void> _onDiscardPaused() async {
    final settings = context.read<AppSettings>();
    final t = settings.t;
    final confirmed = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: Text(t('warning_title')),
        content: Text(t('resume_discard_confirm')),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(ctx, false),
            child: Text(t('cancel')),
          ),
          TextButton(
            onPressed: () => Navigator.pop(ctx, true),
            child: Text(t('resume_discard')),
          ),
        ],
      ),
    );
    if (confirmed == true && mounted) {
      await context.read<GameNotifier>().clearPaused();
      await _refreshResumeState();
    }
  }

  void _onNameChanged() {
    if (!mounted) return;
    _scheduleNameCheck();
  }

  /// Ask the server whether the typed name is already known in the selected
  /// group, debounced so holding a key down doesn't fire a request per frame.
  ///
  /// A cached answer is applied immediately (no flicker, no request); anything
  /// else waits out the debounce. Mirrors the desktop's _on_name_text_changed.
  void _scheduleNameCheck() {
    _nameCheckDebounce?.cancel();
    final name = _nameController.text.trim();
    final code = _selectedGroup?['code'] as String?;

    // Offline, or nothing to look up — the field is never green.
    if (name.isEmpty ||
        code == null ||
        context.read<AppSettings>().leaderboardUrl.isEmpty) {
      setState(() => _nameExistsInGroup = false);
      return;
    }

    final cached = _nameCheckCache[name.toLowerCase()];
    if (cached != null) {
      setState(() => _nameExistsInGroup = cached);
      return;
    }

    // Unknown name: drop the highlight until the answer arrives, so the colour
    // never lags behind on a name that turns out to be new.
    if (_nameExistsInGroup) setState(() => _nameExistsInGroup = false);
    _nameCheckDebounce = Timer(
      const Duration(milliseconds: 350),
      () => _runNameCheck(code, name),
    );
  }

  Future<void> _runNameCheck(String code, String name) async {
    final url = context.read<AppSettings>().leaderboardUrl;
    if (url.isEmpty) return;
    final exists = await LeaderboardService(url).checkGroupPlayer(code, name);
    if (!mounted) return;
    // Drop the answer if it is no longer about what the user is looking at —
    // the text moved on, or the group was cleared while the request was in
    // flight. Without this, out-of-order replies can colour the wrong name.
    if (_nameController.text.trim() != name) return;
    if ((_selectedGroup?['code'] as String?) != code) return;
    // `null` means the server could not be reached: leave the field neutral
    // rather than claiming the name is new.
    if (exists == null) return;
    _nameCheckCache[name.toLowerCase()] = exists;
    setState(() => _nameExistsInGroup = exists);
  }

  Future<void> _checkPendingSync() async {
    if (!mounted) return;
    final notifier = context.read<GameNotifier>();
    final settings = context.read<AppSettings>();
    final pending = await notifier.listPendingSyncGames();
    if (!mounted || pending.isEmpty) return;

    final url = settings.leaderboardUrl;
    if (url.isEmpty) return;

    final service = LeaderboardService(url);
    // Probe connectivity before prompting – if the server is unreachable we
    // just leave the games flagged and try again next launch.
    final probe = await service.listGroups(search: '');
    if (!mounted || probe == null) return;

    await showPendingSyncDialog(
      context: context,
      pending: pending,
      service: service,
    );
    if (mounted) _refreshSaved();
  }

  @override
  void dispose() {
    _nameCheckDebounce?.cancel();
    _nameController.removeListener(_onNameChanged);
    _nameController.dispose();
    _nameFocus.dispose();
    super.dispose();
  }

  LeaderboardService? _getService() {
    final url = context.read<AppSettings>().leaderboardUrl;
    if (url.isEmpty) return null;
    return LeaderboardService(url);
  }

  Future<void> _refreshSaved() async {
    setState(() => _loadingSaved = true);
    final notifier = context.read<GameNotifier>();
    final games = await notifier.listSavedGames();
    if (mounted)
      setState(() {
        _savedGames = games;
        _loadingSaved = false;
      });
  }

  // ── Group actions ──────────────────────────────────────────────────────────

  Future<void> _joinGroup() async {
    final svc = _getService();
    if (svc == null) {
      _showNoUrlSnackbar();
      return;
    }
    final group = await showDialog<Map<String, dynamic>>(
      context: context,
      builder: (_) => _GroupSelectDialog(service: svc),
    );
    if (group != null && mounted) {
      setState(() => _selectedGroup = group);
      context.read<GameNotifier>().setGroup(group);
      // Remember the group's code so the join dialog can autofill it the
      // next time the user picks the same group. The setup screen still
      // starts with no group selected on subsequent app launches.
      context.read<AppSettings>().addKnownGroup(group);
      _onGroupChanged();
    }
  }

  Future<void> _createGroup() async {
    final svc = _getService();
    if (svc == null) {
      _showNoUrlSnackbar();
      return;
    }
    final group = await showDialog<Map<String, dynamic>>(
      context: context,
      builder: (_) => _GroupCreateDialog(service: svc),
    );
    if (group != null && mounted) {
      setState(() => _selectedGroup = group);
      context.read<GameNotifier>().setGroup(group);
      // Same as joining: remember the code so it can autofill next time.
      context.read<AppSettings>().addKnownGroup(group);
      _onGroupChanged();
    }
  }

  /// Re-evaluate the typed name against the group that is now selected.
  /// Answers cached for the previous group say nothing about this one.
  void _onGroupChanged() {
    _nameCheckCache.clear();
    _scheduleNameCheck();
  }

  void _clearGroup() {
    // Return fully to the default offline state — no lingering group.
    _nameCheckDebounce?.cancel();
    setState(() {
      _selectedGroup = null;
      _nameExistsInGroup = false;
      _nameCheckCache.clear();
      // If the user was viewing the My-Group tab, bounce back to saved games.
      if (_bottomTab == 2) _bottomTab = 0;
    });
    context.read<GameNotifier>().clearGroup();
  }

  void _showNoUrlSnackbar() {
    final t = context.read<AppSettings>().t;
    ScaffoldMessenger.of(context).showSnackBar(
      SnackBar(
        content: Text(
          t('leaderboard_url_label') + ' – not configured in Settings',
        ),
      ),
    );
  }

  // ── Player actions ─────────────────────────────────────────────────────────

  void _addPlayer() {
    final name = _nameController.text.trim();
    if (name.isEmpty) return;
    // Like the leaderboard, treat "anna" and "Anna" as the same player.
    final key = name.toLowerCase();
    if (_players.any((p) => (p['name'] as String).toLowerCase() == key)) {
      final settings = context.read<AppSettings>();
      ScaffoldMessenger.of(context)
        ..clearSnackBars()
        ..showSnackBar(
          SnackBar(
            content: Text(settings.t('duplicate_name')),
            duration: settings.messageDuration,
          ),
        );
      _nameFocus.requestFocus();
      return;
    }
    if (_players.length >= kPlayerColors.length) return;
    setState(() {
      _players.add({'name': name, 'avatar': _kAvatars[_avatarIndex]});
      _avatarIndex = (_avatarIndex + 1) % _kAvatars.length;
      _nameController.clear();
    });
    _nameFocus.requestFocus();
  }

  void _removePlayer(String name) =>
      setState(() => _players.removeWhere((p) => p['name'] == name));

  // Reorder the entered players via drag and drop. The list order is the
  // seating order the game starts with, so this is all that needs to change.
  void _onReorderPlayers(int oldIndex, int newIndex) {
    setState(() {
      // ReorderableListView reports newIndex assuming the dragged item is
      // still present; adjust when moving an item further down the list.
      if (newIndex > oldIndex) newIndex -= 1;
      final moved = _players.removeAt(oldIndex);
      _players.insert(newIndex, moved);
    });
  }

  Future<void> _startGame() async {
    if (_players.length < 2) return;
    final notifier = context.read<GameNotifier>();
    // Warn before discarding a paused game silently.
    if (await notifier.hasPaused()) {
      if (!mounted) return;
      final settings = context.read<AppSettings>();
      final t = settings.t;
      final confirmed = await showDialog<bool>(
        context: context,
        builder: (ctx) => AlertDialog(
          title: Text(t('warning_title')),
          content: Text(t('start_overrides_pause')),
          actions: [
            TextButton(
              onPressed: () => Navigator.pop(ctx, false),
              child: Text(t('cancel')),
            ),
            TextButton(
              onPressed: () => Navigator.pop(ctx, true),
              child: Text(t('proceed')),
            ),
          ],
        ),
      );
      if (confirmed != true || !mounted) return;
      await notifier.clearPaused();
      if (!mounted) return;
      await _refreshResumeState();
      if (!mounted) return;
    }
    // No group selected is a valid, offline-by-default way to play.
    notifier.startGame(List.from(_players), _gameMode);
    Navigator.of(
      context,
    ).pushReplacement(MaterialPageRoute(builder: (_) => const GameScreen()));
  }

  Future<void> _loadGame(SavedGameMeta meta) async {
    try {
      await context.read<GameNotifier>().loadFromFile(meta.filePath);
      if (mounted) {
        Navigator.of(context).pushReplacement(
          MaterialPageRoute(builder: (_) => const GameScreen()),
        );
      }
    } catch (e) {
      if (mounted) {
        final settings = context.read<AppSettings>();
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(
            content: Text(settings.t('load_failed', {'error': e.toString()})),
            duration: settings.messageDuration,
          ),
        );
      }
    }
  }

  Widget _buildSavedGames(
    BuildContext context,
    String Function(String, [Map<String, String>]) t,
    ThemeData theme,
  ) {
    if (_loadingSaved) {
      return const Center(child: CircularProgressIndicator());
    }
    if (_savedGames.isEmpty) {
      return Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Align(
            alignment: Alignment.centerRight,
            child: IconButton(
              icon: const Icon(Icons.refresh, size: 20),
              tooltip: t('btn_refresh'),
              onPressed: _refreshSaved,
              visualDensity: VisualDensity.compact,
            ),
          ),
          Padding(
            padding: const EdgeInsets.symmetric(vertical: 16),
            child: Text(
              t('no_saved_games'),
              textAlign: TextAlign.center,
              style: theme.textTheme.bodySmall?.copyWith(
                fontStyle: FontStyle.italic,
              ),
            ),
          ),
        ],
      );
    }
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        Align(
          alignment: Alignment.centerRight,
          child: IconButton(
            icon: const Icon(Icons.refresh, size: 20),
            tooltip: t('btn_refresh'),
            onPressed: _refreshSaved,
            visualDensity: VisualDensity.compact,
          ),
        ),
        Expanded(
          child: ListView.separated(
            itemCount: _savedGames.length,
            separatorBuilder: (_, __) => const Divider(height: 1),
            itemBuilder: (_, i) {
              final g = _savedGames[i];
              String dateStr = '–';
              try {
                final dt = DateTime.parse(g.savedAt);
                dateStr = DateFormat('dd.MM.yyyy HH:mm').format(dt.toLocal());
              } catch (_) {}
              return ListTile(
                dense: true,
                title: Text(
                  g.name,
                  style: theme.textTheme.bodyMedium?.copyWith(
                    fontWeight: FontWeight.w600,
                  ),
                ),
                subtitle: Text(
                  '$dateStr  ·  ${g.players.join(', ')}  ·  ${t('saved_round')} ${g.rounds}',
                  style: theme.textTheme.bodySmall,
                ),
                trailing: Row(
                  mainAxisSize: MainAxisSize.min,
                  children: [
                    IconButton(
                      icon: const Icon(Icons.folder_open_outlined, size: 20),
                      tooltip: t('load'),
                      onPressed: () => _loadGame(g),
                    ),
                    IconButton(
                      icon: const Icon(Icons.delete_outline, size: 20),
                      tooltip: t('delete_game'),
                      onPressed: () => _deleteGame(g),
                    ),
                  ],
                ),
                onTap: () => _loadGame(g),
              );
            },
          ),
        ),
      ],
    );
  }

  Future<void> _deleteGame(SavedGameMeta meta) async {
    final settings = context.read<AppSettings>();
    final t = settings.t;
    final confirmed = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: Text(t('warning_title')),
        content: Text(t('delete_game_confirm')),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(ctx, false),
            child: Text(t('cancel')),
          ),
          TextButton(
            onPressed: () => Navigator.pop(ctx, true),
            child: Text(t('delete_game')),
          ),
        ],
      ),
    );
    if (confirmed == true) {
      await context.read<GameNotifier>().deleteSavedGame(meta.filePath);
      await _refreshSaved();
    }
  }

  @override
  Widget build(BuildContext context) {
    final settings = context.watch<AppSettings>();
    final t = settings.t;
    final theme = Theme.of(context);
    final canStart = _players.length >= 2;

    return Scaffold(
      appBar: AppBar(
        // Always the first screen; the tutorial shows it on top of another one.
        automaticallyImplyLeading: false,
        title: Text(
          t('app_title'),
          style: const TextStyle(fontSize: 22, letterSpacing: 3),
        ),
        centerTitle: true,
        actions: [
          IconButton(
            icon: const Icon(Icons.language),
            tooltip: 'Online Leaderboard',
            onPressed: () => launchUrl(Uri.parse('https://play-wizard.de')),
          ),
          IconButton(
            icon: const Icon(Icons.settings_outlined),
            tooltip: t('settings_title'),
            onPressed: () => Navigator.push(
              context,
              MaterialPageRoute(builder: (_) => const SettingsScreen()),
            ),
          ),
        ],
      ),
      body: SingleChildScrollView(
        padding: const EdgeInsets.symmetric(horizontal: 20, vertical: 24),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            // ── Subtitle ──────────────────────────────────────────────────
            Text(
              t('subtitle'),
              textAlign: TextAlign.center,
              style: theme.textTheme.bodyMedium?.copyWith(
                color: theme.colorScheme.onSurface.withOpacity(0.6),
                letterSpacing: 1.5,
              ),
            ),

            const SizedBox(height: 24),

            // ── Resume banner (only shown when a paused game exists) ──────
            if (_hasPaused) ...[
              Card(
                shape: RoundedRectangleBorder(
                  side: const BorderSide(color: kAccent, width: 2),
                  borderRadius: BorderRadius.circular(12),
                ),
                child: Padding(
                  padding: const EdgeInsets.all(14),
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Text(
                        t('resume_game'),
                        style: theme.textTheme.titleMedium?.copyWith(
                          color: kAccent,
                          fontWeight: FontWeight.w700,
                        ),
                      ),
                      if (_pausedPlayers.isNotEmpty) ...[
                        const SizedBox(height: 4),
                        Text(
                          t('resume_game_subtitle', {
                            'players': _pausedPlayers,
                          }),
                          style: theme.textTheme.bodySmall,
                        ),
                      ],
                      const SizedBox(height: 10),
                      Row(
                        children: [
                          Expanded(
                            child: ElevatedButton.icon(
                              onPressed: _onResume,
                              icon: const Icon(Icons.play_arrow, size: 18),
                              label: Text(t('resume_game')),
                            ),
                          ),
                          const SizedBox(width: 8),
                          OutlinedButton(
                            onPressed: _onDiscardPaused,
                            child: Text(t('resume_discard')),
                          ),
                        ],
                      ),
                    ],
                  ),
                ),
              ),
              const SizedBox(height: 16),
            ],

            // ── Step 1: Group ─────────────────────────────────────────────
            TourAnchor(
              target: TourTarget.group,
              child: _SectionCard(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    _SectionHeader(t('group_header')),
                    const SizedBox(height: 10),

                    // Current group status
                    if (_selectedGroup != null) ...[
                      Row(
                        children: [
                          const Icon(Icons.group, size: 18),
                          const SizedBox(width: 8),
                          Expanded(
                            child: Text(
                              t('group_selected', {
                                'name': _selectedGroup!['name'] as String,
                                'code': _selectedGroup!['code'] as String,
                              }),
                              style: theme.textTheme.bodyMedium?.copyWith(
                                color: kSuccess,
                                fontWeight: FontWeight.w600,
                              ),
                            ),
                          ),
                          IconButton(
                            icon: const Icon(Icons.close, size: 18),
                            onPressed: _clearGroup,
                            tooltip: 'Clear',
                            padding: EdgeInsets.zero,
                            visualDensity: VisualDensity.compact,
                          ),
                        ],
                      ),
                      const SizedBox(height: 8),
                    ] else ...[
                      Text(
                        t('group_not_selected'),
                        style: theme.textTheme.bodySmall?.copyWith(
                          fontStyle: FontStyle.italic,
                          color: theme.colorScheme.onSurface.withOpacity(0.6),
                        ),
                      ),
                      const SizedBox(height: 10),
                    ],

                    // Action buttons
                    Row(
                      children: [
                        Expanded(
                          child: OutlinedButton.icon(
                            onPressed: _joinGroup,
                            icon: const Icon(Icons.login, size: 18),
                            label: Text(t('group_select_label')),
                          ),
                        ),
                        const SizedBox(width: 8),
                        Expanded(
                          child: OutlinedButton.icon(
                            onPressed: _createGroup,
                            icon: const Icon(Icons.add, size: 18),
                            label: Text(t('group_create_btn')),
                          ),
                        ),
                      ],
                    ),
                  ],
                ),
              ),
            ),

            const SizedBox(height: 16),

            // ── Step 2: Add players ───────────────────────────────────────
            TourAnchor(
              target: TourTarget.players,
              child: _SectionCard(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    _SectionHeader(t('add_players_header')),
                    const SizedBox(height: 12),
                    Row(
                      children: [
                        // Avatar picker
                        GestureDetector(
                          onTap: () => setState(
                            () => _avatarIndex =
                                (_avatarIndex + 1) % _kAvatars.length,
                          ),
                          child: Container(
                            width: 48,
                            height: 48,
                            alignment: Alignment.center,
                            decoration: BoxDecoration(
                              color: theme.colorScheme.surface,
                              borderRadius: BorderRadius.circular(8),
                              border: Border.all(
                                color: theme.colorScheme.primary.withOpacity(0.5),
                              ),
                            ),
                            child: Text(
                              _kAvatars[_avatarIndex],
                              style: const TextStyle(fontSize: 24),
                            ),
                          ),
                        ),
                        const SizedBox(width: 8),
                        Expanded(
                          child: TextField(
                            controller: _nameController,
                            focusNode: _nameFocus,
                            decoration: InputDecoration(
                              hintText: t('player_name_placeholder'),
                            ),
                            onSubmitted: (_) => _addPlayer(),
                            textInputAction: TextInputAction.done,
                            style: _nameExistsInGroup
                                ? const TextStyle(
                                    color: kSuccess,
                                    fontWeight: FontWeight.w600,
                                  )
                                : null,
                          ),
                        ),
                        const SizedBox(width: 8),
                        IconButton.filled(
                          onPressed: _addPlayer,
                          tooltip: t('btn_add'),
                          icon: const Icon(Icons.add),
                        ),
                      ],
                    ),

                    // Player list — drag a row by its handle to change the
                    // seating order. This is the order the game is started with
                    // (see _startGame); it only becomes fixed once the game
                    // begins.
                    if (_players.isNotEmpty) ...[
                      const SizedBox(height: 12),
                      ReorderableListView.builder(
                        shrinkWrap: true,
                        physics: const NeverScrollableScrollPhysics(),
                        buildDefaultDragHandles: false,
                        itemCount: _players.length,
                        onReorder: _onReorderPlayers,
                        itemBuilder: (context, index) {
                          final p = _players[index];
                          final name = p['name'] as String;
                          final color =
                              kPlayerColors[index % kPlayerColors.length];
                          return _PlayerChip(
                            key: ValueKey(name),
                            index: index,
                            avatar: p['avatar'] as String,
                            name: name,
                            color: color,
                            onRemove: () => _removePlayer(name),
                          );
                        },
                      ),
                    ],

                    const SizedBox(height: 10),
                    Text(
                      _players.isEmpty
                          ? t('hint_min_players')
                          : t('hint_players_selected', {
                              'n': _players.length.toString(),
                            }),
                      style: theme.textTheme.bodySmall?.copyWith(
                        fontStyle: FontStyle.italic,
                      ),
                    ),
                  ],
                ),
              ),
            ),

            const SizedBox(height: 16),

            // ── Game mode + Start ─────────────────────────────────────────
            _SectionCard(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  TourAnchor(
                    target: TourTarget.mode,
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        _SectionHeader(t('game_mode_label')),
                        const SizedBox(height: 10),
                        Row(
                          children: [
                            Expanded(
                              child: RadioListTile<String>(
                                value: 'standard',
                                groupValue: _gameMode,
                                onChanged: (v) => setState(() => _gameMode = v!),
                                title: Text(t('game_mode_standard')),
                                dense: true,
                                contentPadding: EdgeInsets.zero,
                              ),
                            ),
                            Expanded(
                              child: RadioListTile<String>(
                                value: 'multiplicative',
                                groupValue: _gameMode,
                                onChanged: (v) => setState(() => _gameMode = v!),
                                title: Text(t('game_mode_multiplicative')),
                                dense: true,
                                contentPadding: EdgeInsets.zero,
                              ),
                            ),
                          ],
                        ),
                        RadioListTile<String>(
                          value: 'anniversary',
                          groupValue: _gameMode,
                          onChanged: (v) => setState(() => _gameMode = v!),
                          title: Text(t('game_mode_anniversary')),
                          dense: true,
                          contentPadding: EdgeInsets.zero,
                        ),
                      ],
                    ),
                  ),
                  const SizedBox(height: 8),
                  TourAnchor(
                    target: TourTarget.start,
                    child: SizedBox(
                      width: double.infinity,
                      child: ElevatedButton(
                        onPressed: canStart ? _startGame : null,
                        child: Text(t('start_game')),
                      ),
                    ),
                  ),
                ],
              ),
            ),

            const SizedBox(height: 16),

            // ── Bottom tabs: Saved games | Groups LB | My Group LB ────────
            _SectionCard(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Wrap(
                    spacing: 6,
                    runSpacing: 6,
                    children: [
                      _TabChip(
                        label: t('saved_games_header'),
                        selected: _bottomTab == 0,
                        onTap: () => setState(() => _bottomTab = 0),
                      ),
                      _TabChip(
                        label: t('tab_groups_lb'),
                        selected: _bottomTab == 1,
                        onTap: () => setState(() => _bottomTab = 1),
                      ),
                      _TabChip(
                        label: t('tab_group_lb'),
                        selected: _bottomTab == 2,
                        // Only enabled once a group is selected
                        onTap: _selectedGroup == null
                            ? null
                            : () => setState(() => _bottomTab = 2),
                      ),
                    ],
                  ),
                  const SizedBox(height: 12),
                  SizedBox(
                    height: 340,
                    child: IndexedStack(
                      index: _bottomTab,
                      children: [
                        _buildSavedGames(context, t, theme),
                        const GroupsLeaderboardTab(),
                        const MyGroupLeaderboardTab(),
                      ],
                    ),
                  ),
                ],
              ),
            ),
          ],
        ),
      ),
    );
  }
}

// ── Group Select Dialog ────────────────────────────────────────────────────────

class _GroupSelectDialog extends StatefulWidget {
  final LeaderboardService service;
  const _GroupSelectDialog({required this.service});

  @override
  State<_GroupSelectDialog> createState() => _GroupSelectDialogState();
}

class _GroupSelectDialogState extends State<_GroupSelectDialog> {
  final _searchController = TextEditingController();
  final _codeController = TextEditingController();
  final _codeFocusNode = FocusNode();
  List<Map<String, dynamic>> _groups = [];
  bool _loading = false;
  bool _connectionFailed = false;
  String? _codeStatus; // null | 'checking' | 'ok' | 'error'
  // The group the user picked from the list. The user MUST pick a group
  // before typing a code — otherwise people could brute-force codes and
  // discover any group on the server. The entered code must match this
  // picked group, not just *some* group.
  Map<String, dynamic>? _pickedGroup;
  // The group the server returned for the entered code. Only meaningful
  // when its id matches _pickedGroup's id; otherwise the code is invalid.
  Map<String, dynamic>? _validatedGroup;
  Timer? _codeDebounce;
  int _codeRequestSeq = 0;

  @override
  void initState() {
    super.initState();
    _doSearch('');
    // Intentionally no autofill on open: the dialog starts blank so the
    // user can pick freely. The code field is only autofilled when they
    // tap a group they've already played in (see _onPickGroup).
  }

  @override
  void dispose() {
    _codeDebounce?.cancel();
    _searchController.dispose();
    _codeController.dispose();
    _codeFocusNode.dispose();
    super.dispose();
  }

  Future<void> _doSearch(String q) async {
    setState(() => _loading = true);
    final result = await widget.service.listGroups(search: q);
    if (mounted) {
      setState(() {
        _groups = result ?? [];
        _connectionFailed = result == null;
        _loading = false;
      });
    }
  }

  bool _sameGroup(Map<String, dynamic>? a, Map<String, dynamic>? b) {
    if (a == null || b == null) return false;
    final ai = a['id'];
    final bi = b['id'];
    if (ai != null && bi != null) return ai == bi;
    return (a['name'] as String?) == (b['name'] as String?);
  }

  /// Called when the user taps a group in the search results. If they have
  /// previously joined the same group (by id, falling back to name) and we
  /// remembered its code, autofill the 4-digit code field and validate it
  /// straight away. Otherwise just focus the field so they can type.
  void _onPickGroup(Map<String, dynamic> g) {
    setState(() {
      _pickedGroup = g;
      // Picking a different group invalidates any previous code state.
      _codeStatus = null;
      _validatedGroup = null;
    });

    final settings = context.read<AppSettings>();
    final known =
        settings.findKnownGroupById(g['id'] as int?) ??
        settings.findKnownGroupByName(g['name'] as String? ?? '');
    final savedCode = known?['code'] as String?;
    if (savedCode != null && savedCode.length == 4) {
      _codeController.text = savedCode;
      _onCodeChanged(savedCode);
    } else {
      _codeController.clear();
    }
    _codeFocusNode.requestFocus();
  }

  void _onCodeChanged(String value) {
    _codeDebounce?.cancel();
    final code = value.trim();
    if (_pickedGroup == null) {
      // No group picked — never validate. The user has to choose a group
      // from the list first.
      setState(() {
        _codeStatus = null;
        _validatedGroup = null;
      });
      return;
    }
    if (code.isEmpty) {
      setState(() {
        _codeStatus = null;
        _validatedGroup = null;
      });
      return;
    }
    if (code.length != 4 || int.tryParse(code) == null) {
      // Not a complete valid code yet — show nothing while typing.
      setState(() {
        _codeStatus = null;
        _validatedGroup = null;
      });
      return;
    }
    // Debounce briefly so we don't hammer the server on every keystroke.
    _codeDebounce = Timer(const Duration(milliseconds: 250), () {
      _validateCode(code);
    });
  }

  Future<void> _validateCode(String code) async {
    final mySeq = ++_codeRequestSeq;
    final picked = _pickedGroup;
    if (picked == null) return;
    setState(() {
      _codeStatus = 'checking';
      _validatedGroup = null;
    });
    final group = await widget.service.getGroupByCode(code);
    if (!mounted || mySeq != _codeRequestSeq) return;
    // Only accept the code when it actually unlocks the picked group —
    // otherwise it's the same brute-force leak we're trying to close.
    final matches = _sameGroup(group, picked);
    setState(() {
      _validatedGroup = matches ? group : null;
      _codeStatus = matches ? 'ok' : 'error';
    });
  }

  @override
  Widget build(BuildContext context) {
    final settings = context.read<AppSettings>();
    final t = settings.t;
    final theme = Theme.of(context);

    return AlertDialog(
      title: Text(t('group_select_label')),
      content: SizedBox(
        width: 380,
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            // Search
            TextField(
              controller: _searchController,
              decoration: InputDecoration(
                hintText: t('group_search_placeholder'),
              ),
              onChanged: (v) => _doSearch(v),
            ),
            const SizedBox(height: 8),

            // Groups list
            if (_loading)
              const LinearProgressIndicator()
            else if (_connectionFailed)
              Padding(
                padding: const EdgeInsets.symmetric(vertical: 8),
                child: Text(
                  t('group_connection_error'),
                  style: theme.textTheme.bodySmall?.copyWith(color: kDanger),
                ),
              )
            else if (_groups.isEmpty)
              Padding(
                padding: const EdgeInsets.symmetric(vertical: 8),
                child: Text(
                  t('no_groups'),
                  style: theme.textTheme.bodySmall?.copyWith(
                    fontStyle: FontStyle.italic,
                  ),
                ),
              )
            else
              SizedBox(
                height: 140,
                child: ListView.builder(
                  itemCount: _groups.length,
                  itemBuilder: (_, i) {
                    final g = _groups[i];
                    final n = (g['player_count'] as num?)?.toInt() ?? 0;
                    final isPicked = _sameGroup(g, _pickedGroup);
                    return ListTile(
                      dense: true,
                      selected: isPicked,
                      selectedTileColor: theme.colorScheme.primary.withOpacity(
                        0.12,
                      ),
                      leading: Icon(
                        isPicked ? Icons.check_circle : Icons.group_outlined,
                        size: 20,
                        color: isPicked ? kSuccess : null,
                      ),
                      title: Text(
                        g['name'] as String,
                        style: isPicked
                            ? const TextStyle(fontWeight: FontWeight.w700)
                            : null,
                      ),
                      subtitle: Text(
                        t('group_players_count', {'n': n.toString()}),
                        style: theme.textTheme.bodySmall,
                      ),
                      onTap: () => _onPickGroup(g),
                    );
                  },
                ),
              ),

            const Divider(),

            // Code validation
            Text(
              t('group_code_label'),
              style: theme.textTheme.bodySmall?.copyWith(
                fontWeight: FontWeight.w600,
              ),
            ),
            if (_pickedGroup == null) ...[
              const SizedBox(height: 4),
              Text(
                t('group_pick_first'),
                style: theme.textTheme.bodySmall?.copyWith(
                  fontStyle: FontStyle.italic,
                  color: theme.colorScheme.onSurface.withOpacity(0.6),
                ),
              ),
            ],
            const SizedBox(height: 6),
            Row(
              crossAxisAlignment: CrossAxisAlignment.center,
              children: [
                Expanded(
                  child: TextField(
                    controller: _codeController,
                    focusNode: _codeFocusNode,
                    enabled: _pickedGroup != null,
                    decoration: InputDecoration(
                      hintText: t('group_code_placeholder'),
                      counterText: '',
                    ),
                    keyboardType: TextInputType.number,
                    maxLength: 4,
                    onChanged: _onCodeChanged,
                  ),
                ),
                const SizedBox(width: 8),
                Expanded(
                  child: _codeStatus == 'checking'
                      ? const SizedBox(
                          width: 16,
                          height: 16,
                          child: CircularProgressIndicator(strokeWidth: 2),
                        )
                      : _codeStatus == 'ok'
                      ? Row(
                          mainAxisSize: MainAxisSize.min,
                          children: [
                            const Icon(
                              Icons.check_circle,
                              color: kSuccess,
                              size: 18,
                            ),
                            const SizedBox(width: 4),
                            Flexible(
                              child: Text(
                                _validatedGroup?['name'] as String? ?? '',
                                overflow: TextOverflow.ellipsis,
                                style: theme.textTheme.bodySmall?.copyWith(
                                  color: kSuccess,
                                ),
                              ),
                            ),
                          ],
                        )
                      : _codeStatus == 'error'
                      ? Row(
                          mainAxisSize: MainAxisSize.min,
                          children: [
                            const Icon(Icons.cancel, color: kDanger, size: 18),
                            const SizedBox(width: 4),
                            Flexible(
                              child: Text(
                                t('group_code_invalid_short'),
                                overflow: TextOverflow.ellipsis,
                                style: theme.textTheme.bodySmall?.copyWith(
                                  color: kDanger,
                                ),
                              ),
                            ),
                          ],
                        )
                      : const SizedBox.shrink(),
                ),
              ],
            ),
          ],
        ),
      ),
      actions: [
        TextButton(
          onPressed: () => Navigator.pop(context),
          child: Text(t('cancel')),
        ),
        ElevatedButton(
          onPressed: _validatedGroup != null
              ? () => Navigator.pop(context, _validatedGroup)
              : null,
          child: Text(t('load')),
        ),
      ],
    );
  }
}

// ── Group Create Dialog ────────────────────────────────────────────────────────

class _GroupCreateDialog extends StatefulWidget {
  final LeaderboardService service;
  const _GroupCreateDialog({required this.service});

  @override
  State<_GroupCreateDialog> createState() => _GroupCreateDialogState();
}

class _GroupCreateDialogState extends State<_GroupCreateDialog> {
  final _nameController = TextEditingController();
  final _codeController = TextEditingController();
  String _visibility = 'public';
  String? _statusMsg;
  bool _isError = false;
  bool _creating = false;

  @override
  void dispose() {
    _nameController.dispose();
    _codeController.dispose();
    super.dispose();
  }

  Future<void> _create() async {
    final t = context.read<AppSettings>().t;
    final name = _nameController.text.trim();
    final code = _codeController.text.trim();
    if (name.isEmpty) {
      setState(() {
        _statusMsg = t('group_name_placeholder') + ' required';
        _isError = true;
      });
      return;
    }
    if (code.length != 4 || int.tryParse(code) == null) {
      setState(() {
        _statusMsg = t('group_code_invalid');
        _isError = true;
      });
      return;
    }
    setState(() => _creating = true);
    final result = await widget.service.createGroup(
      name: name,
      code: code,
      visibility: _visibility,
    );
    if (!mounted) return;
    setState(() => _creating = false);
    if (result.isOk) {
      setState(() {
        _statusMsg = t('group_created_ok', {'name': name, 'code': code});
        _isError = false;
      });
      await Future.delayed(const Duration(milliseconds: 800));
      if (mounted) Navigator.pop(context, result.group);
    } else if (result.taken) {
      setState(() {
        _statusMsg = t('group_code_taken', {'code': code});
        _isError = true;
      });
    } else {
      setState(() {
        _statusMsg = t('group_connection_error');
        _isError = true;
      });
    }
  }

  @override
  Widget build(BuildContext context) {
    final settings = context.read<AppSettings>();
    final t = settings.t;
    final theme = Theme.of(context);

    return AlertDialog(
      title: Text(t('group_create_label')),
      content: SizedBox(
        width: 340,
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            TextField(
              controller: _nameController,
              decoration: InputDecoration(
                hintText: t('group_name_placeholder'),
              ),
            ),
            const SizedBox(height: 10),
            TextField(
              controller: _codeController,
              decoration: InputDecoration(
                hintText: t('group_code_placeholder'),
              ),
              keyboardType: TextInputType.number,
              maxLength: 4,
            ),
            const SizedBox(height: 6),
            // Visibility
            Row(
              children: [
                Expanded(
                  child: RadioListTile<String>(
                    value: 'public',
                    groupValue: _visibility,
                    onChanged: (v) => setState(() => _visibility = v!),
                    title: Text(
                      t('group_visibility_public'),
                      style: const TextStyle(fontSize: 13),
                    ),
                    dense: true,
                    contentPadding: EdgeInsets.zero,
                  ),
                ),
                Expanded(
                  child: RadioListTile<String>(
                    value: 'hidden',
                    groupValue: _visibility,
                    onChanged: (v) => setState(() => _visibility = v!),
                    title: Text(
                      t('group_visibility_hidden'),
                      style: const TextStyle(fontSize: 13),
                    ),
                    dense: true,
                    contentPadding: EdgeInsets.zero,
                  ),
                ),
              ],
            ),
            if (_statusMsg != null)
              Padding(
                padding: const EdgeInsets.only(top: 6),
                child: Text(
                  _statusMsg!,
                  style: theme.textTheme.bodySmall?.copyWith(
                    color: _isError ? kDanger : kSuccess,
                  ),
                ),
              ),
            if (_creating) const LinearProgressIndicator(),
          ],
        ),
      ),
      actions: [
        TextButton(
          onPressed: () => Navigator.pop(context),
          child: Text(t('cancel')),
        ),
        ElevatedButton(
          onPressed: _creating ? null : _create,
          child: Text(t('group_create_btn')),
        ),
      ],
    );
  }
}

// ── Shared sub-widgets ─────────────────────────────────────────────────────────

class _SectionCard extends StatelessWidget {
  final Widget child;
  const _SectionCard({required this.child});

  @override
  Widget build(BuildContext context) => Card(
    child: Padding(padding: const EdgeInsets.all(16), child: child),
  );
}

class _SectionHeader extends StatelessWidget {
  final String text;
  const _SectionHeader(this.text);

  @override
  Widget build(BuildContext context) => Text(
    text,
    style: Theme.of(context).textTheme.labelSmall?.copyWith(
      letterSpacing: 1.5,
      fontWeight: FontWeight.bold,
      color: Theme.of(context).colorScheme.primary,
    ),
  );
}

class _TabChip extends StatelessWidget {
  final String label;
  final bool selected;
  final VoidCallback? onTap;
  const _TabChip({
    required this.label,
    required this.selected,
    required this.onTap,
  });

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final enabled = onTap != null;
    final color = !enabled
        ? theme.colorScheme.onSurface.withOpacity(0.3)
        : selected
        ? theme.colorScheme.onPrimary
        : theme.colorScheme.onSurface.withOpacity(0.7);
    final bg = selected ? theme.colorScheme.primary : theme.colorScheme.surface;
    final borderColor = !enabled
        ? theme.dividerColor
        : selected
        ? theme.colorScheme.primary
        : theme.colorScheme.onSurface.withOpacity(0.2);
    return Material(
      color: Colors.transparent,
      child: InkWell(
        borderRadius: BorderRadius.circular(6),
        onTap: onTap,
        child: Container(
          padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 6),
          decoration: BoxDecoration(
            color: bg,
            border: Border.all(color: borderColor, width: 1),
            borderRadius: BorderRadius.circular(6),
          ),
          child: Text(
            label,
            style: TextStyle(
              fontSize: 12,
              fontWeight: selected ? FontWeight.w700 : FontWeight.w500,
              color: color,
            ),
          ),
        ),
      ),
    );
  }
}

class _PlayerChip extends StatelessWidget {
  final int index;
  final String avatar;
  final String name;
  final Color color;
  final VoidCallback onRemove;

  const _PlayerChip({
    super.key,
    required this.index,
    required this.avatar,
    required this.name,
    required this.color,
    required this.onRemove,
  });

  @override
  Widget build(BuildContext context) => Container(
    margin: const EdgeInsets.only(bottom: 8),
    decoration: BoxDecoration(
      border: Border.all(color: color),
      borderRadius: BorderRadius.circular(20),
    ),
    padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 6),
    child: Row(
      children: [
        // Drag handle — the affordance for reordering players.
        ReorderableDragStartListener(
          index: index,
          child: Icon(
            Icons.drag_indicator,
            size: 20,
            color: color.withOpacity(0.7),
          ),
        ),
        const SizedBox(width: 8),
        Text(avatar, style: const TextStyle(fontSize: 16)),
        const SizedBox(width: 6),
        Expanded(
          child: Text(
            name,
            style: TextStyle(
              color: color,
              fontWeight: FontWeight.w600,
              fontSize: 14,
            ),
          ),
        ),
        const SizedBox(width: 4),
        GestureDetector(
          onTap: onRemove,
          child: Icon(Icons.close, size: 16, color: color),
        ),
      ],
    ),
  );
}
