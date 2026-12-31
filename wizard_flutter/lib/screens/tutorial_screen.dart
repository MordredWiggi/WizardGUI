import 'dart:math';

import 'package:flutter/material.dart';
import 'package:provider/provider.dart';

import '../domain/game_control.dart';
import '../domain/round_result.dart';
import '../i18n/translations.dart';
import '../persistence/app_settings.dart';
import '../persistence/save_manager.dart';
import '../state/game_notifier.dart';
import '../theme/app_theme.dart';
import '../widgets/tour_anchor.dart';
import 'game_screen.dart';
import 'setup_screen.dart';

const _demoPlayers = <Map<String, dynamic>>[
  {'name': 'Anna', 'avatar': '🧙‍♂️'},
  {'name': 'Ben', 'avatar': '🧙‍♀️'},
  {'name': 'Cleo', 'avatar': '🧚‍♂️'},
];

/// The sample game must leave no trace on the device.
class _DemoSaveManager extends SaveManager {
  @override
  Future<String> savePaused(
    Map<String, dynamic> gameData, {
    Map<String, dynamic>? group,
  }) async => '';

  @override
  void savePausedSync(
    Map<String, dynamic> gameData, {
    Map<String, dynamic>? group,
  }) {}

  @override
  Future<Map<String, dynamic>?> loadPaused() async => null;

  @override
  Future<bool> hasPaused() async => false;

  @override
  Future<void> clearPaused() async {}

  @override
  void clearPausedSync() {}

  @override
  Future<String> saveGame(
    Map<String, dynamic> gameData, {
    String? gameName,
    bool pendingSync = false,
    String? groupCode,
  }) async => '';

  @override
  Future<List<SavedGameMeta>> listSavedGames() async => const [];

  @override
  Future<List<PendingSyncGame>> listPendingSyncGames() async => const [];
}

GameControl _demoGame() {
  var game = GameControl(playerData: _demoPlayers, initialDealerIndex: 0);
  const rounds = [
    [(1, 1), (0, 0), (1, 0)],
    [(0, 1), (1, 1), (0, 0)],
    [(2, 2), (0, 0), (0, 1)],
  ];
  for (final round in rounds) {
    game = game.submitRound([
      for (final (bid, made) in round) RoundResult(said: bid, achieved: made),
    ]).game;
  }
  return game;
}

typedef _Step = ({String key, bool inGame, TourTarget? target});

const _steps = <_Step>[
  (key: 'welcome', inGame: false, target: null),
  (key: 'group', inGame: false, target: TourTarget.group),
  (key: 'players', inGame: false, target: TourTarget.players),
  (key: 'mode', inGame: false, target: TourTarget.mode),
  (key: 'start', inGame: false, target: TourTarget.start),
  (key: 'entry', inGame: true, target: TourTarget.entry),
  (key: 'complete', inGame: true, target: TourTarget.complete),
  (key: 'actions', inGame: true, target: TourTarget.actions),
  (key: 'done', inGame: false, target: null),
];

/// First-run tour that explains the app step by step.
///
/// It highlights the real screens, but as separate copies with sample players:
/// nothing the user has set up, paused or saved is touched. Only the tour
/// itself reacts to taps.
class TutorialScreen extends StatefulWidget {
  const TutorialScreen({super.key});

  /// Without a transition, so the tour seems to lie on top of the app.
  static Route<void> route() => PageRouteBuilder<void>(
    pageBuilder: (_, __, ___) => const TutorialScreen(),
    transitionDuration: Duration.zero,
    reverseTransitionDuration: Duration.zero,
  );

  @override
  State<TutorialScreen> createState() => _TutorialScreenState();
}

class _TutorialScreenState extends State<TutorialScreen> {
  final _keys = {for (final t in TourTarget.values) t: GlobalKey()};
  final _demo = GameNotifier(saveManager: _DemoSaveManager());
  int _index = 0;
  // The highlighted area, or null for steps without one.
  Rect? _hole;

  @override
  void initState() {
    super.initState();
    _demo.loadGame(_demoGame());
  }

  @override
  void dispose() {
    _demo.dispose();
    super.dispose();
  }

  void _goTo(int index) {
    if (index < 0) return;
    if (index >= _steps.length) {
      _finish();
      return;
    }
    setState(() => _index = index);
    final target = _steps[index].target;
    if (target == null) return;
    WidgetsBinding.instance.addPostFrameCallback((_) {
      final targetContext = _keys[target]!.currentContext;
      if (!mounted || targetContext == null || _steps[_index].inGame) return;
      // Near the top, which leaves room for the explanation below.
      Scrollable.ensureVisible(targetContext, alignment: 0.1);
      setState(() {});
    });
  }

  void _finish() {
    context.read<AppSettings>().setTutorialDone();
    Navigator.of(context).pop();
  }

  /// Follow the target wherever layout, rotation or font size put it.
  void _measure() {
    if (!mounted) return;
    final target = _steps[_index].target;
    final own = context.findRenderObject() as RenderBox?;
    final box = target == null
        ? null
        : _keys[target]!.currentContext?.findRenderObject() as RenderBox?;
    Rect? hole;
    if (box != null && box.hasSize && own != null) {
      hole = (box.localToGlobal(Offset.zero, ancestor: own) & box.size)
          .inflate(6)
          .intersect(Offset.zero & own.size);
    }
    if (hole != _hole) setState(() => _hole = hole);
  }

  @override
  Widget build(BuildContext context) {
    WidgetsBinding.instance.addPostFrameCallback((_) => _measure());
    final step = _steps[_index];
    return PopScope(
      // The system back button goes one step back, and never leaves the tour
      // half-finished by accident.
      canPop: false,
      onPopInvokedWithResult: (didPop, _) {
        if (!didPop) _goTo(_index - 1);
      },
      child: Stack(
        children: [
          Positioned.fill(
            child: ExcludeSemantics(
              child: ExcludeFocus(
                child: AbsorbPointer(
                  child: ChangeNotifierProvider<GameNotifier>.value(
                    value: _demo,
                    child: TourTargets(
                      keys: _keys,
                      child: IndexedStack(
                        index: step.inGame ? 1 : 0,
                        sizing: StackFit.expand,
                        children: const [
                          SetupScreen(demoPlayers: _demoPlayers),
                          GameScreen(),
                        ],
                      ),
                    ),
                  ),
                ),
              ),
            ),
          ),
          Positioned.fill(
            child: CustomPaint(painter: _SpotlightPainter(_hole)),
          ),
          Positioned.fill(
            child: CustomSingleChildLayout(
              delegate: _BubbleLayout(_hole, MediaQuery.paddingOf(context)),
              child: _Bubble(
                step: step.key,
                index: _index,
                onBack: () => _goTo(_index - 1),
                onNext: () => _goTo(_index + 1),
                onSkip: _finish,
              ),
            ),
          ),
        ],
      ),
    );
  }
}

/// Puts the bubble next to the highlighted area, wherever there is room.
class _BubbleLayout extends SingleChildLayoutDelegate {
  static const _gap = 12.0;
  final Rect? hole;
  final EdgeInsets padding;

  _BubbleLayout(this.hole, this.padding);

  @override
  BoxConstraints getConstraintsForChild(BoxConstraints constraints) =>
      BoxConstraints(
        maxWidth: min(400, constraints.maxWidth - 2 * _gap),
        maxHeight: constraints.maxHeight - padding.vertical - 2 * _gap,
      );

  @override
  Offset getPositionForChild(Size size, Size child) {
    final hole = this.hole;
    final lowest = size.height - padding.bottom - _gap - child.height;
    final highest = padding.top + _gap;
    final double y;
    if (hole == null) {
      y = (size.height - child.height) / 2;
    } else {
      final below = hole.bottom + _gap;
      final above = hole.top - _gap - child.height;
      y = below <= lowest || above < highest ? below : above;
    }
    return Offset(
      (size.width - child.width) / 2,
      max(highest, min(y, lowest)),
    );
  }

  @override
  bool shouldRelayout(_BubbleLayout old) =>
      hole != old.hole || padding != old.padding;
}

class _SpotlightPainter extends CustomPainter {
  final Rect? hole;
  const _SpotlightPainter(this.hole);

  @override
  void paint(Canvas canvas, Size size) {
    final dim = Paint()..color = const Color(0xC8060612);
    final screen = Path()..addRect(Offset.zero & size);
    final hole = this.hole;
    if (hole == null || hole.isEmpty) {
      canvas.drawPath(screen, dim);
      return;
    }
    final shape = RRect.fromRectAndRadius(hole, const Radius.circular(12));
    canvas.drawPath(
      Path.combine(PathOperation.difference, screen, Path()..addRRect(shape)),
      dim,
    );
    canvas.drawRRect(
      shape,
      Paint()
        ..color = kAccent
        ..style = PaintingStyle.stroke
        ..strokeWidth = 2,
    );
  }

  @override
  bool shouldRepaint(_SpotlightPainter old) => hole != old.hole;
}

class _Bubble extends StatelessWidget {
  final String step;
  final int index;
  final VoidCallback onBack;
  final VoidCallback onNext;
  final VoidCallback onSkip;

  const _Bubble({
    required this.step,
    required this.index,
    required this.onBack,
    required this.onNext,
    required this.onSkip,
  });

  @override
  Widget build(BuildContext context) {
    final settings = context.watch<AppSettings>();
    final t = settings.t;
    final theme = Theme.of(context);
    final first = index == 0;
    final last = index == _steps.length - 1;

    return Material(
      key: const ValueKey('tour_bubble'),
      color: theme.colorScheme.surface,
      shape: RoundedRectangleBorder(
        side: const BorderSide(color: kAccent, width: 2),
        borderRadius: BorderRadius.circular(12),
      ),
      child: SingleChildScrollView(
        padding: const EdgeInsets.fromLTRB(18, 16, 18, 10),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Row(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Expanded(
                  child: Text(
                    t('tour_${step}_title'),
                    style: theme.textTheme.titleMedium?.copyWith(
                      color: kAccent,
                      fontWeight: FontWeight.w700,
                    ),
                  ),
                ),
                const SizedBox(width: 8),
                Text(
                  '${index + 1}/${_steps.length}',
                  style: theme.textTheme.bodySmall,
                ),
              ],
            ),
            const SizedBox(height: 8),
            Text(t('tour_${step}_text'), style: theme.textTheme.bodyMedium),
            // The app starts in German, and a tour is useless in a language the
            // user can't read.
            if (first) ...[
              const SizedBox(height: 10),
              Wrap(
                spacing: 6,
                children: [
                  for (final MapEntry(key: code, value: name)
                      in kLanguageNames.entries)
                    ChoiceChip(
                      label: Text(name),
                      selected: settings.language == code,
                      showCheckmark: false,
                      onSelected: (_) => settings.setLanguage(code),
                    ),
                ],
              ),
            ],
            const SizedBox(height: 10),
            OverflowBar(
              alignment: MainAxisAlignment.end,
              overflowAlignment: OverflowBarAlignment.end,
              spacing: 4,
              children: [
                if (!last)
                  TextButton(onPressed: onSkip, child: Text(t('tour_skip'))),
                if (!first)
                  TextButton(onPressed: onBack, child: Text(t('tour_back'))),
                FilledButton(
                  onPressed: onNext,
                  child: Text(t(last ? 'tour_finish' : 'tour_next')),
                ),
              ],
            ),
          ],
        ),
      ),
    );
  }
}
