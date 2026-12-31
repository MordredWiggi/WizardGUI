import 'dart:convert';
import 'dart:io';
import 'dart:math';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:wizard_flutter/domain/game_control.dart';
import 'package:wizard_flutter/domain/game_mode.dart';
import 'package:wizard_flutter/domain/round_result.dart';
import 'package:wizard_flutter/screens/game_screen.dart';
import 'package:wizard_flutter/screens/remove_player_dialog.dart';
import 'package:wizard_flutter/services/leaderboard_service.dart';
import 'package:wizard_flutter/widgets/player_entry_card.dart';

import 'fakes.dart';

String _state(GameControl game) => jsonEncode(game.toJson());

GameControl _reload(GameControl game) =>
    GameControl.fromJson(jsonDecode(_state(game)) as Map<String, dynamic>);

void main() {
  setUpAll(loadAppFonts);

  group('model', () {
    test('the others keep their points and play a normal smaller game', () {
      final before = playRounds(newGame(['A', 'B', 'C', 'D']), 8);
      final game = before.removePlayer(1);
      expect(game.playerNames, ['A', 'C', 'D']);
      expect(game.totalRounds, 20);
      expect(game.roundNumber, 8);
      for (final p in game.players) {
        final old = before.players.firstWhere((o) => o.name == p.name);
        expect(p.currentScore, old.currentScore);
      }
    });

    test('keeping the length ends in full, not early', () {
      var game = playRounds(newGame(['A', 'B', 'C', 'D']), 8);
      game = playRounds(game.removePlayer(0, keepLength: true), 7);
      expect(game.totalRounds, 15);
      expect(game.isGameOver, isTrue);
      final data = _reload(game).toJson();
      expect(isFinishedGame(data), isTrue);
      final payload = buildGameSubmission(data);
      expect(payload.containsKey('planned_rounds'), isFalse);
      expect(payload['num_players'], 3);
    });

    test('early end after a removal uses the agreed length', () {
      var game = playRounds(newGame(['A', 'B', 'C', 'D']), 8);
      game = playRounds(game.removePlayer(3, keepLength: true), 4).endEarly();
      expect(game.completionPercent, 80);
      expect(buildGameSubmission(game.toJson())['planned_rounds'], 15);
    });

    test('two players must remain, and only in a running game', () {
      final two = newGame(['A', 'B']);
      expect(two.canRemovePlayer, isFalse);
      expect(two.removePlayer(0), same(two));
      final ended = playRounds(newGame(['A', 'B', 'C']), 3).endEarly();
      expect(ended.removePlayer(0), same(ended));
    });

    test('dealer order continues', () {
      const names = ['A', 'B', 'C', 'D'];
      for (var rounds = 0; rounds < 9; rounds++) {
        for (var seat = 0; seat < 4; seat++) {
          var game = playRounds(newGame(names, dealer: 2), rounds);
          final dealer = game.currentDealerIndex;
          final order = [
            for (var k = 0; k < 4; k++)
              if ((dealer + k) % 4 != seat) names[(dealer + k) % 4],
          ];
          game = game.removePlayer(seat);
          for (final expected in [...order, ...order]) {
            expect(game.currentDealer!.name, expected);
            game = playRounds(game, 1);
          }
        }
      }
    });

    test('random games can be undone and saved at any point', () {
      for (var seed = 0; seed < 120; seed++) {
        final rng = Random(seed);
        final mode = GameMode.values[seed % 3];
        final names = List.generate(3 + rng.nextInt(6), (i) => 'P$i');
        var game = newGame(names, mode: mode, dealer: rng.nextInt(3));
        final history = [_state(game)];
        for (var step = 0; step < 40; step++) {
          final action = rng.nextDouble();
          if (action < 0.2 && game.canUndo) {
            game = game.undo();
            history.removeLast();
          } else if (action < 0.35 && game.canRemovePlayer) {
            game = game.removePlayer(
              rng.nextInt(game.numPlayers),
              keepLength: rng.nextBool(),
            );
            history.add(_state(game));
          } else if (!game.isGameOver) {
            game = game.submitRound([
              for (var i = 0; i < game.numPlayers; i++)
                RoundResult(said: rng.nextInt(4), achieved: rng.nextInt(4)),
            ]).game;
            history.add(_state(game));
          }
          expect(_state(game), history.last, reason: 'seed $seed');
          expect(game.averages.length, game.roundNumber + 1);
          for (final (i, seat) in game.originalSeats.indexed) {
            expect(game.players[i].name, 'P$seat');
          }
          game = _reload(game);
          expect(_state(game), history.last, reason: 'reload, seed $seed');
        }
        while (game.canUndo) {
          game = game.undo();
          history.removeLast();
          expect(_state(game), history.last, reason: 'undo, seed $seed');
        }
        expect(history.length, 1);
      }
    });

    test('reads a save written by the desktop app', () {
      final file = File('../test_fixtures/removed_players.json');
      final fixture = jsonDecode(file.readAsStringSync()) as Map;
      final data = Map<String, dynamic>.from(fixture['game'] as Map);
      final expected = fixture['expected'] as Map;
      final game = GameControl.fromJson(data);
      expect(jsonDecode(_state(game)), data);
      expect(game.totalRounds, expected['total_rounds']);
      expect(game.currentDealer!.name, expected['dealer']);
      expect(game.originalSeats, expected['original_seats']);
      expect({
        for (final p in game.players) p.name: p.currentScore,
      }, expected['scores']);
      final payload = buildGameSubmission(data, playedAt: 'x')
        ..remove('game_hash');
      final submission = Map.of(expected['submission'] as Map);
      // The order of players is not part of the contract.
      int byName(dynamic a, dynamic b) =>
          (a['name'] as String).compareTo(b['name'] as String);
      (payload['players'] as List).sort(byName);
      submission['players'] = [...submission['players'] as List]..sort(byName);
      expect(payload, submission);
      expect(
        game.undo().undoBringsBack!.name,
        expected['undo_after_one_round'],
      );
    });
  });

  group('screen', () {
    Future<TestApp> openGame(
      WidgetTester tester,
      List<String> names, {
      int rounds = 0,
    }) async {
      usePhone(tester, height: 900);
      final app = await TestApp.create();
      app.notifier.startGame(playersNamed(names), 'standard');
      for (var i = 0; i < rounds; i++) {
        app.notifier.submitRound(validRound(app.notifier.game!));
      }
      await tester.pumpWidget(app.wrap(const GameScreen()));
      await tester.pump();
      return app;
    }

    Future<void> openDialog(WidgetTester tester) async {
      await tester.tap(find.byTooltip('Game options'));
      await tester.pumpAndSettle();
      await tester.tap(find.text('Remove a player'));
      await tester.pumpAndSettle();
    }

    PlayerEntryCard card(WidgetTester tester, String name) =>
        tester.widget<PlayerEntryCard>(
          find.byWidgetPredicate(
            (w) => w is PlayerEntryCard && w.player.name == name,
          ),
        );

    testWidgets('remove somebody and bring them back', (tester) async {
      final app = await openGame(tester, ['Anna', 'Ben', 'Cleo'], rounds: 2);
      card(tester, 'Cleo').onChanged(2, 0);
      await tester.pump();
      final colour = card(tester, 'Cleo').color;

      await openDialog(tester);
      final confirm = find.widgetWithText(TextButton, 'Remove a player');
      expect(tester.widget<TextButton>(confirm).onPressed, isNull);
      await tester.tap(find.textContaining('Anna').last);
      await tester.pump();
      await tester.tap(find.textContaining('Until round 20'));
      await tester.pump();
      await tester.tap(find.text('Remove Anna'));
      await tester.pumpAndSettle();

      expect(app.notifier.game!.playerNames, ['Ben', 'Cleo']);
      expect(app.notifier.game!.totalRounds, 20);
      expect(card(tester, 'Cleo').bid, 2);
      expect(card(tester, 'Cleo').color, colour);
      final paused = app.disk.paused!['game'] as Map;
      expect((paused['players'] as List).length, 2);

      await tester.tap(find.byIcon(Icons.undo));
      await tester.pumpAndSettle();
      expect(find.text('Bring Anna back into the game?'), findsOneWidget);
      await tester.tap(find.text(app.settings.t('undo')).last);
      await tester.pumpAndSettle();
      expect(app.notifier.game!.playerNames, ['Anna', 'Ben', 'Cleo']);
      expect(card(tester, 'Cleo').bid, 2);
      expect(card(tester, 'Anna').bid, 0);
      final restored = app.disk.paused!['game'] as Map;
      expect((restored['players'] as List).length, 3);
    });

    testWidgets('undoing a round is saved', (tester) async {
      final app = await openGame(tester, ['Anna', 'Ben', 'Cleo'], rounds: 2);
      await tester.tap(find.byIcon(Icons.undo));
      await tester.pumpAndSettle();
      await tester.tap(find.text(app.settings.t('undo')).last);
      await tester.pumpAndSettle();
      expect((app.disk.paused!['game'] as Map)['round_number'], 1);
    });

    testWidgets('explains why two players cannot become one', (tester) async {
      await openGame(tester, ['Anna', 'Ben']);
      await tester.tap(find.byTooltip('Game options'));
      await tester.pumpAndSettle();
      expect(find.textContaining('Not possible with 2'), findsOneWidget);
      await tester.tap(find.text('Remove a player'), warnIfMissed: false);
      await tester.pumpAndSettle();
      expect(find.byType(RemovePlayerDialog), findsNothing);
    });

    for (final language in ['de', 'en', 'fr', 'hi']) {
      testWidgets('dialog with eight players on a small phone ($language)', (
        tester,
      ) async {
        usePhone(tester, width: 320, height: 568);
        final app = await TestApp.create(language: language);
        await tester.pumpWidget(
          app.wrap(
            RemovePlayerDialog(
              game: newGame(List.generate(8, (i) => 'Player $i')),
            ),
          ),
        );
        expect(tester.takeException(), isNull);
        expect(find.textContaining('{'), findsNothing);
      });
    }
  });
}
