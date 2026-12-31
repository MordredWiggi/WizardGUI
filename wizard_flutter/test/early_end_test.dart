import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:wizard_flutter/domain/game_control.dart';
import 'package:wizard_flutter/screens/game_screen.dart';
import 'package:wizard_flutter/screens/podium_screen.dart';
import 'package:wizard_flutter/services/leaderboard_service.dart';

import 'fakes.dart';

Map<String, dynamic> _json(GameControl game) =>
    jsonDecode(jsonEncode(game.toJson())) as Map<String, dynamic>;

void main() {
  setUpAll(loadAppFonts);

  group('model', () {
    test('ending early makes the game final', () {
      final running = playRounds(newGame(['A', 'B', 'C']), 14);
      final game = running.endEarly();
      expect(game.isGameOver, isTrue);
      expect(game.currentRoundDisplay, 14);
      expect(game.completionPercent, 70);
      expect(game.canUndo, isFalse);
      expect(game.undoRound().roundNumber, 14);
      expect(game.endEarly(), same(game));
      expect(
        game.players.map((p) => p.currentScore),
        running.players.map((p) => p.currentScore),
      );
    });

    test('needs a completed round, and does not apply to complete games', () {
      final fresh = newGame(['A', 'B', 'C']);
      expect(fresh.canEndEarly, isFalse);
      expect(fresh.endEarly().isGameOver, isFalse);

      final complete = playRounds(fresh, 20);
      expect(complete.canEndEarly, isFalse);
      expect(complete.endEarly().toJson().containsKey('ended_early'), isFalse);
    });

    test('shown percentage matches the other platforms', () {
      expect(completionPercentOf(1, 30), 3);
      expect(completionPercentOf(10, 15), 67);
      expect(completionPercentOf(1, 8), 13);
      expect(completionPercentOf(14, 20), 70);
      expect(completionPercentOf(20, 20), 100);
    });

    test('save round trip, and older saves without the new key', () {
      final running = playRounds(newGame(['A', 'B', 'C']), 5);
      final old = _json(running);
      expect(old.containsKey('ended_early'), isFalse);
      expect(isFinishedGame(old), isFalse);
      expect(GameControl.fromJson(old).isGameOver, isFalse);

      final ended = _json(running.endEarly());
      expect(isFinishedGame(ended), isTrue);
      final restored = GameControl.fromJson(ended);
      expect(restored.isGameOver, isTrue);
      expect(restored.roundNumber, 5);
    });

    test('upload carries the planned length only when ended early', () {
      final running = playRounds(newGame(['A', 'B', 'C']), 14);
      final payload = buildGameSubmission(_json(running.endEarly()));
      expect(payload['planned_rounds'], 20);
      for (final p in payload['players'] as List) {
        expect(p['total_rounds'], 14);
      }
      final full = playRounds(running, 6);
      expect(
        buildGameSubmission(_json(full)).containsKey('planned_rounds'),
        isFalse,
      );
    });

    test('short games with the same results both count', () async {
      // The server skips known hashes, so each game needs its own.
      final running = playRounds(newGame(['A', 'B', 'C']), 1);
      final first = _json(running.endEarly());
      await Future<void>.delayed(const Duration(milliseconds: 5));
      final second = _json(running.endEarly());
      expect(computeGameHash(first), isNot(computeGameHash(second)));
      // Uploading the same game again, even after loading it, stays a duplicate.
      expect(
        computeGameHash(_json(GameControl.fromJson(first))),
        computeGameHash(first),
      );
      first.remove('ended_early_at');
      expect(computeGameHash(first), computeGameHash(_json(running)));
    });
  });

  group('notifier', () {
    test('a slow snapshot write cannot bring the game back', () async {
      final app = await TestApp.create();
      app.notifier.startGame(playersNamed(['A', 'B', 'C']), 'standard');
      app.notifier.submitRound(validRound(app.notifier.game!));
      expect(app.notifier.endEarly(), isTrue);
      await pumpEventQueue();
      expect(app.disk.paused, isNull);
      // Backgrounding the app must not create a snapshot either.
      app.notifier.savePausedSync();
      expect(app.disk.paused, isNull);
      expect(app.notifier.endEarly(), isFalse);
    });

    test('old ELO badges do not leak into a resumed game', () async {
      final app = await TestApp.create();
      app.notifier.startGame(playersNamed(['A', 'B']), 'standard');
      app.notifier.setEloDeltas([
        {'name': 'A', 'delta': 50},
      ]);
      await pumpEventQueue();
      expect(await app.notifier.resumePaused(), isTrue);
      expect(app.notifier.lastEloDeltas, isNull);
    });
  });

  group('screen', () {
    Future<TestApp> openGame(
      WidgetTester tester, {
      int rounds = 0,
      Map<String, dynamic>? group,
      String language = 'en',
    }) async {
      usePhone(tester);
      final app = await TestApp.create(language: language);
      app.notifier.setGroup(group);
      app.notifier.startGame(playersNamed(['Anna', 'Ben', 'Cleo']), 'standard');
      for (var i = 0; i < rounds; i++) {
        app.notifier.submitRound(validRound(app.notifier.game!));
      }
      await tester.pumpWidget(app.wrap(const GameScreen()));
      await tester.pump();
      return app;
    }

    Future<void> openMenu(WidgetTester tester) async {
      await tester.tap(find.byTooltip('Game options'));
      await tester.pumpAndSettle();
    }

    testWidgets('explains why it is not available yet', (tester) async {
      await openGame(tester);
      await openMenu(tester);
      expect(find.text('Complete at least one round first.'), findsOneWidget);
      await tester.tap(find.text('End game early'), warnIfMissed: false);
      await tester.pumpAndSettle();
      expect(find.byType(AlertDialog), findsNothing);
    });

    testWidgets('cancel keeps the game running', (tester) async {
      final app = await openGame(tester, rounds: 4);
      await openMenu(tester);
      await tester.tap(find.text('End game early'));
      await tester.pumpAndSettle();
      await tester.tap(find.text('Cancel'));
      await tester.pumpAndSettle();
      expect(app.notifier.game!.isGameOver, isFalse);
      expect(app.disk.paused, isNotNull);
      expect(find.byType(GameScreen), findsOneWidget);
    });

    testWidgets('shows the podium and queues the scaled game', (tester) async {
      final app = await openGame(
        tester,
        rounds: 4,
        group: {'id': 1, 'name': 'G', 'code': '1234'},
      );
      await openMenu(tester);
      await tester.tap(find.text('End game early'));
      await tester.pumpAndSettle();
      expect(find.textContaining('4 of 20 rounds'), findsOneWidget);
      expect(find.textContaining('20%'), findsOneWidget);
      expect(find.textContaining("won't count"), findsNothing);

      await tester.tap(find.text('End game'));
      await tester.pumpAndSettle();
      expect(find.byType(PodiumScreen), findsOneWidget);
      expect(
        find.textContaining('Ended early after 4 of 20 rounds'),
        findsOneWidget,
      );
      expect(app.disk.paused, isNull);
      // The test network refuses everything, so the game waits for a retry.
      final retry = buildGameSubmission(app.disk.pending.single.game);
      expect(retry['planned_rounds'], 20);
      expect(app.disk.pending.single.groupCode, '1234');
    });

    testWidgets('mentions a half-entered round', (tester) async {
      await openGame(tester, rounds: 4);
      await tester.tap(find.byIcon(Icons.add).first);
      await tester.pump();
      await openMenu(tester);
      await tester.tap(find.text('End game early'));
      await tester.pumpAndSettle();
      expect(find.textContaining('entered for round 5'), findsOneWidget);
    });

    testWidgets('a loaded finished game is read-only', (tester) async {
      final app = await TestApp.create();
      usePhone(tester);
      app.notifier.loadGame(
        playRounds(newGame(['Anna', 'Ben', 'Cleo']), 5).endEarly(),
      );
      await tester.pumpWidget(app.wrap(const GameScreen()));
      await tester.pump();
      final button = tester.widget<ElevatedButton>(
        find.widgetWithText(ElevatedButton, 'Game finished'),
      );
      expect(button.onPressed, isNull);
      final undo = tester.widget<IconButton>(
        find.widgetWithIcon(IconButton, Icons.undo),
      );
      expect(undo.onPressed, isNull);
    });

    for (final width in [320.0, 360.0]) {
      testWidgets('toolbar fits a ${width.toInt()} px phone', (tester) async {
        final app = await TestApp.create(language: 'de');
        usePhone(tester, width: width);
        app.notifier.startGame(playersNamed(['Anna', 'Ben']), 'standard');
        await tester.pumpWidget(app.wrap(const GameScreen()));
        await tester.pump();
        expect(tester.takeException(), isNull);
      });
    }

    testWidgets('podium with eight players scrolls on a small phone', (
      tester,
    ) async {
      final app = await TestApp.create(language: 'de');
      usePhone(tester, width: 320, height: 568);
      await tester.pumpWidget(
        app.wrap(
          PodiumScreen(
            podium: [for (var i = 0; i < 8; i++) ('Player $i', 100 - i)],
            note: 'Ended early after 3 of 7 rounds\nELO changes count 43%',
          ),
        ),
      );
      expect(tester.takeException(), isNull);
      await tester.scrollUntilVisible(
        find.text(app.settings.t('podium_close')),
        100,
      );
    });
  });
}
