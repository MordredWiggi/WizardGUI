import 'package:flutter_test/flutter_test.dart';

import 'fakes.dart';

void main() {
  test('a new game does not overwrite the save loaded before', () async {
    final app = await TestApp.create();
    app.disk.saves['friday'] = playRounds(
      newGame(['Anna', 'Ben', 'Cleo']),
      5,
    ).toJson();
    await app.notifier.loadFromFile('friday');
    app.notifier.submitRound(validRound(app.notifier.game!));
    await app.notifier.autoSave();
    expect(app.disk.saves['friday']!['round_number'], 6);

    app.notifier.startGame(playersNamed(['Dora', 'Emil']), 'standard');
    app.notifier.submitRound(validRound(app.notifier.game!));
    await app.notifier.autoSave();
    expect(app.disk.saves['friday']!['round_number'], 6);
    expect((app.disk.saves['friday']!['players'] as List).length, 3);
  });
}
