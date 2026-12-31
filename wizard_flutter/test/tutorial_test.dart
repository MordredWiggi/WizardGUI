import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:wizard_flutter/persistence/app_settings.dart';
import 'package:wizard_flutter/screens/game_screen.dart';
import 'package:wizard_flutter/screens/settings_screen.dart';
import 'package:wizard_flutter/screens/setup_screen.dart';
import 'package:wizard_flutter/screens/tutorial_screen.dart';

import 'fakes.dart';

const _steps = 9;
final _bubble = find.byKey(const ValueKey('tour_bubble'));

Rect? _hole(WidgetTester tester) {
  for (final paint in tester.widgetList<CustomPaint>(find.byType(CustomPaint))) {
    final painter = paint.painter;
    if (painter.runtimeType.toString() == '_SpotlightPainter') {
      return (painter as dynamic).hole as Rect?;
    }
  }
  fail('no spotlight');
}

void main() {
  setUpAll(loadAppFonts);

  Future<void> next(WidgetTester tester) async {
    await tester.tap(
      find.descendant(of: _bubble, matching: find.byType(FilledButton)),
    );
    await tester.pumpAndSettle();
  }

  for (final language in ['de', 'en', 'fr', 'hi']) {
    for (final size in const [
      Size(320, 568),
      Size(360, 640),
      Size(412, 915),
      Size(800, 1280),
    ]) {
      testWidgets(
        'every step points at something ($language, ${size.width.toInt()})',
        (tester) async {
          usePhone(tester, width: size.width, height: size.height);
          final app = await TestApp.create(language: language);
          await tester.pumpWidget(app.wrap(const TutorialScreen()));
          await tester.pumpAndSettle();
          final screen = Offset.zero & size;
          for (var i = 0; i < _steps; i++) {
            expect(tester.takeException(), isNull, reason: 'step $i');
            expect(find.text('${i + 1}/$_steps'), findsOneWidget);
            final bubble = tester.getRect(_bubble);
            expect(screen.contains(bubble.topLeft), isTrue, reason: 'step $i');
            expect(bubble.bottom, lessThanOrEqualTo(size.height));
            final hole = _hole(tester);
            if (i == 0 || i == _steps - 1) {
              expect(hole, isNull);
            } else {
              expect(hole!.width, greaterThan(40), reason: 'step $i');
              expect(hole.height, greaterThan(30), reason: 'step $i');
              expect(screen.overlaps(hole), isTrue, reason: 'step $i');
              // On large screens nothing may be covered.
              if (size.width > 400) {
                expect(
                  hole.intersect(bubble).height,
                  lessThanOrEqualTo(0),
                  reason: 'step $i',
                );
              }
            }
            if (i < _steps - 1) await next(tester);
          }
        },
      );
    }
  }

  testWidgets('first start shows it once, before everything else', (
    tester,
  ) async {
    usePhone(tester);
    final app = await TestApp.create();
    await tester.pumpWidget(app.wrap(const SetupScreen()));
    await tester.pumpAndSettle();
    expect(find.byType(TutorialScreen), findsOneWidget);
    for (var i = 0; i < _steps; i++) {
      await next(tester);
    }
    expect(find.byType(TutorialScreen), findsNothing);
    // The sample players and the sample game stay in the tour.
    expect(find.text('Anna'), findsNothing);
    expect(app.notifier.hasGame, isFalse);
    expect(app.disk.paused, isNull);
    expect(app.disk.saves, isEmpty);

    // Next launch, also of a newer version: read from the device again.
    final prefs = await SharedPreferences.getInstance();
    expect(prefs.getBool('tutorial_done'), isTrue);
    final later = AppSettings();
    await later.load();
    expect(later.tutorialDone, isTrue);
  });

  testWidgets('is not shown again', (tester) async {
    usePhone(tester);
    final app = await TestApp.create(prefs: {'tutorial_done': true});
    await tester.pumpWidget(app.wrap(const SetupScreen()));
    await tester.pumpAndSettle();
    expect(find.byType(TutorialScreen), findsNothing);
  });

  testWidgets('skipping counts as done', (tester) async {
    usePhone(tester);
    final app = await TestApp.create();
    await tester.pumpWidget(app.wrap(const SetupScreen()));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Skip tour'));
    await tester.pumpAndSettle();
    expect(find.byType(TutorialScreen), findsNothing);
    expect(app.settings.tutorialDone, isTrue);
  });

  testWidgets('system back goes one step back and never leaves', (
    tester,
  ) async {
    usePhone(tester);
    final app = await TestApp.create();
    await tester.pumpWidget(app.wrap(const SetupScreen()));
    await tester.pumpAndSettle();
    await next(tester);
    await next(tester);
    for (final expected in ['2/9', '1/9', '1/9']) {
      await tester.binding.handlePopRoute();
      await tester.pumpAndSettle();
      expect(find.text(expected), findsOneWidget);
    }
  });

  testWidgets('the app below does not react to taps', (tester) async {
    usePhone(tester, height: 915);
    final app = await TestApp.create();
    await tester.pumpWidget(app.wrap(const TutorialScreen()));
    await tester.pumpAndSettle();
    await next(tester);
    await tester.tapAt(_hole(tester)!.center);
    await tester.tapAt(const Offset(4, 4));
    await tester.pumpAndSettle();
    expect(find.byType(AlertDialog), findsNothing);
    expect(find.text('2/9'), findsOneWidget);
  });

  testWidgets('language can be chosen on the first step', (tester) async {
    usePhone(tester);
    final app = await TestApp.create(language: 'de');
    await tester.pumpWidget(app.wrap(const TutorialScreen()));
    await tester.pumpAndSettle();
    await tester.tap(find.text('English'));
    await tester.pumpAndSettle();
    expect(app.settings.language, 'en');
    expect(find.text('Welcome to Wizard!'), findsOneWidget);
  });

  testWidgets('replay from the settings leaves a running game alone', (
    tester,
  ) async {
    usePhone(tester, height: 915);
    final app = await TestApp.create(prefs: {'tutorial_done': true});
    app.notifier.startGame(playersNamed(['Xaver', 'Yvonne', 'Zoe']), 'standard');
    app.notifier.submitRound(validRound(app.notifier.game!));
    await tester.pumpWidget(app.wrap(const GameScreen()));
    await tester.pumpAndSettle();
    final paused = app.disk.paused;

    await tester.tap(find.byIcon(Icons.settings_outlined));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Show tutorial'));
    await tester.pumpAndSettle();
    for (var i = 0; i < 6; i++) {
      await next(tester);
    }
    // Switching to another app while the sample game is visible.
    for (final state in [
      AppLifecycleState.inactive,
      AppLifecycleState.hidden,
      AppLifecycleState.paused,
      AppLifecycleState.hidden,
      AppLifecycleState.inactive,
      AppLifecycleState.resumed,
    ]) {
      tester.binding.handleAppLifecycleStateChanged(state);
    }
    await tester.pumpAndSettle();
    await tester.tap(find.text('Skip tour'));
    await tester.pumpAndSettle();
    expect(find.byType(SettingsScreen), findsOneWidget);
    expect(app.notifier.game!.playerNames, ['Xaver', 'Yvonne', 'Zoe']);
    expect(app.disk.paused, paused);
  });
}
