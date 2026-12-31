import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:wizard_flutter/screens/setup_screen.dart';

import 'fakes.dart';

/// The leaderboard treats "anna" and "Anna" as the same player.
void main() {
  setUpAll(loadAppFonts);

  const message = 'That name is already in the list.';

  Future<void> add(WidgetTester tester, String name) async {
    await tester.enterText(find.byType(TextField).first, name);
    await tester.testTextInput.receiveAction(TextInputAction.done);
    await tester.pump();
  }

  testWidgets('names that differ only in case are refused', (tester) async {
    usePhone(tester);
    final app = await TestApp.create(prefs: {'tutorial_done': true});
    await tester.pumpWidget(app.wrap(const SetupScreen()));
    await tester.pumpAndSettle();

    await add(tester, 'anna');
    await add(tester, 'Anna');
    // It says why, and the text stays there to be corrected.
    expect(find.text(message), findsOneWidget);
    expect(find.text('Anna'), findsOneWidget);

    // Trying again does not pile up messages.
    await add(tester, 'ANNA');
    await tester.pumpAndSettle();
    expect(find.text(message), findsOneWidget);
    await tester.pumpAndSettle(const Duration(seconds: 5));
    expect(find.text(message), findsNothing);

    await add(tester, 'Anna K.');
    await tester.pumpAndSettle();
    await tester.ensureVisible(find.text('🎮  Start Game'));
    await tester.tap(find.text('🎮  Start Game'));
    await tester.pumpAndSettle();
    expect(app.notifier.game!.playerNames, ['anna', 'Anna K.']);
  });
}
