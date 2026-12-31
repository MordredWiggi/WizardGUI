import 'dart:io';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:provider/provider.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:wizard_flutter/domain/game_control.dart';
import 'package:wizard_flutter/domain/game_mode.dart';
import 'package:wizard_flutter/domain/round_result.dart';
import 'package:wizard_flutter/i18n/changelog.dart';
import 'package:wizard_flutter/persistence/app_settings.dart';
import 'package:wizard_flutter/persistence/save_manager.dart';
import 'package:wizard_flutter/state/game_notifier.dart';

/// Keeps everything in memory, so tests see exactly what would be on disk.
class MemorySaveManager extends SaveManager {
  Map<String, dynamic>? paused;
  final Map<String, Map<String, dynamic>> saves = {};
  final List<PendingSyncGame> pending = [];

  @override
  Future<String> savePaused(
    Map<String, dynamic> gameData, {
    Map<String, dynamic>? group,
  }) async {
    paused = {'game': gameData, 'group': group};
    return 'paused';
  }

  @override
  void savePausedSync(
    Map<String, dynamic> gameData, {
    Map<String, dynamic>? group,
  }) => paused = {'game': gameData, 'group': group};

  @override
  Future<Map<String, dynamic>?> loadPaused() async => paused;

  @override
  Future<bool> hasPaused() async => paused != null;

  @override
  Future<void> clearPaused() async => paused = null;

  @override
  void clearPausedSync() => paused = null;

  @override
  Future<String> saveGame(
    Map<String, dynamic> gameData, {
    String? gameName,
    bool pendingSync = false,
    String? groupCode,
  }) async {
    final name = gameName ?? 'auto_${saves.length}';
    saves[name] = gameData;
    if (pendingSync) {
      pending.add(
        PendingSyncGame(
          filePath: name,
          name: name,
          savedAt: '',
          groupCode: groupCode,
          game: gameData,
        ),
      );
    }
    return name;
  }

  @override
  Future<Map<String, dynamic>> loadGame(String filePath) async =>
      saves[filePath]!;

  @override
  Future<List<SavedGameMeta>> listSavedGames() async => const [];

  @override
  Future<List<PendingSyncGame>> listPendingSyncGames() async => const [];

  @override
  Future<void> markSynced(String filePath) async =>
      pending.removeWhere((p) => p.filePath == filePath);
}

List<Map<String, dynamic>> playersNamed(List<String> names) => [
  for (final name in names) {'name': name},
];

GameControl newGame(
  List<String> names, {
  int dealer = 0,
  GameMode mode = GameMode.standard,
}) => GameControl(
  playerData: playersNamed(names),
  initialDealerIndex: dealer,
  gameMode: mode,
);

/// A valid round: the first player takes every trick as announced, the others
/// take none and are right or wrong depending on their seat and the round.
List<RoundResult> validRound(GameControl game) => [
  RoundResult(said: game.cardsThisRound, achieved: game.cardsThisRound),
  for (var seat = 1; seat < game.numPlayers; seat++)
    RoundResult(said: (seat + game.roundNumber) % 2, achieved: 0),
];

GameControl playRounds(GameControl game, int count) {
  for (var i = 0; i < count; i++) {
    game = game.submitRound(validRound(game)).game;
  }
  return game;
}

/// Everything a screen needs, with fresh settings and an in-memory disk.
class TestApp {
  final MemorySaveManager disk;
  final GameNotifier notifier;
  final AppSettings settings;

  TestApp._(this.disk, this.notifier, this.settings);

  static Future<TestApp> create({
    String language = 'en',
    Map<String, Object> prefs = const {},
  }) async {
    SharedPreferences.setMockInitialValues({
      'language': language,
      'last_seen_version': kAppVersion,
      ...prefs,
    });
    final settings = AppSettings();
    await settings.load();
    final disk = MemorySaveManager();
    return TestApp._(disk, GameNotifier(saveManager: disk), settings);
  }

  Widget wrap(Widget home) => MultiProvider(
    providers: [
      ChangeNotifierProvider.value(value: settings),
      ChangeNotifierProvider.value(value: notifier),
    ],
    child: MaterialApp(home: home),
  );
}

/// Shows [app] on a phone of the given logical size.
void usePhone(WidgetTester tester, {double width = 360, double height = 760}) {
  tester.view.devicePixelRatio = 1;
  tester.view.physicalSize = Size(width, height);
  addTearDown(tester.view.reset);
}

/// Use the fonts of the real app. The default test font draws every letter as
/// a wide square, which reports overflows that no user would ever see.
Future<void> loadAppFonts() async {
  final fonts = Directory(
    '${Platform.environment['FLUTTER_ROOT']}/bin/cache/artifacts/material_fonts',
  );
  for (final (family, files) in [
    ('Roboto', ['Roboto-Regular', 'Roboto-Medium', 'Roboto-Bold']),
    ('MaterialIcons', ['MaterialIcons-Regular']),
  ]) {
    final loader = FontLoader(family);
    for (final name in files) {
      final file = fonts.listSync().whereType<File>().firstWhere(
        (f) => f.uri.pathSegments.last.startsWith('$name.'),
      );
      final bytes = await file.readAsBytes();
      loader.addFont(Future.value(ByteData.sublistView(bytes)));
    }
    await loader.load();
  }
}
