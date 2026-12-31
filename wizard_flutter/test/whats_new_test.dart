import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:wizard_flutter/i18n/changelog.dart';
import 'package:wizard_flutter/persistence/app_settings.dart';
import 'package:wizard_flutter/screens/settings_screen.dart';
import 'package:wizard_flutter/screens/setup_screen.dart';
import 'package:wizard_flutter/screens/tutorial_screen.dart';
import 'package:wizard_flutter/screens/whats_new_dialog.dart';

import 'fakes.dart';

Release _release(String version) => (
  version: version,
  changes: [
    {
      for (final lang in ['de', 'en', 'fr', 'hi']) lang: 'Change in $version',
    },
  ],
);

void main() {
  setUpAll(loadAppFonts);

  test('lists every skipped version, newest first', () {
    final all = [
      '1.10.0',
      '1.9.1',
      '1.9.0',
      '1.2.0',
      '1.1.0',
    ].map(_release).toList();
    List<String> since(String? last) => [
      for (final r in releasesSince(last, all)) r.version,
    ];
    expect(since('1.10.0'), isEmpty);
    expect(since('1.9.1'), ['1.10.0']); // not compared as text
    expect(since('1.2.0'), ['1.10.0', '1.9.1', '1.9.0']);
    expect(since('1.0.8'), hasLength(5));
    expect(since(null), hasLength(5));
    expect(since('garbage'), hasLength(5));
    expect(since('2.0.0'), isEmpty);
    expect(kChangelog.first.version, kAppVersion);
  });

  group('new device or update', () {
    Future<AppSettings> start(
      Map<String, Object> prefs, {
      bool usedBefore = false,
    }) async {
      SharedPreferences.setMockInitialValues(prefs);
      final settings = AppSettings();
      await settings.load(usedBefore: () async => usedBefore);
      return settings;
    }

    test('a new device is not told about old news', () async {
      final settings = await start({});
      expect(settings.lastSeenVersion, kAppVersion);
      final prefs = await SharedPreferences.getInstance();
      expect(prefs.getString('last_seen_version'), kAppVersion);
    });

    test('an older version left a setting', () async {
      final settings = await start({'language': 'fr'});
      expect(releasesSince(settings.lastSeenVersion), kChangelog);
    });

    test('an older version left only the save folder', () async {
      final settings = await start({}, usedBefore: true);
      expect(releasesSince(settings.lastSeenVersion), kChangelog);
    });
  });

  Future<TestApp> updated(
    WidgetTester tester, {
    bool tutorialDone = true,
    String language = 'en',
  }) async {
    usePhone(tester);
    final app = await TestApp.create(
      language: language,
      prefs: {'last_seen_version': '1.0.8', 'tutorial_done': tutorialDone},
    );
    await tester.pumpWidget(app.wrap(const SetupScreen()));
    await tester.pumpAndSettle();
    return app;
  }

  testWidgets('shown exactly once after an update', (tester) async {
    final app = await updated(tester);
    expect(find.text(kChangelog.first.changes.first['en']!), findsOneWidget);
    await tester.tap(find.text('Got it'));
    await tester.pumpAndSettle();
    expect(find.byType(AlertDialog), findsNothing);
    expect(app.settings.lastSeenVersion, kAppVersion);

    await tester.pumpWidget(const SizedBox());
    await tester.pumpWidget(app.wrap(const SetupScreen()));
    await tester.pumpAndSettle();
    expect(find.byType(AlertDialog), findsNothing);
  });

  testWidgets('closing it by tapping beside it counts, too', (tester) async {
    final app = await updated(tester);
    await tester.tapAt(const Offset(5, 5));
    await tester.pumpAndSettle();
    expect(find.byType(AlertDialog), findsNothing);
    expect(app.settings.lastSeenVersion, kAppVersion);
  });

  testWidgets('news come before the tour', (tester) async {
    await updated(tester, tutorialDone: false);
    expect(find.byType(AlertDialog), findsOneWidget);
    expect(find.byType(TutorialScreen), findsNothing);
    await tester.tap(find.text('Got it'));
    await tester.pumpAndSettle();
    expect(find.byType(TutorialScreen), findsOneWidget);
  });

  testWidgets('a downgrade does not reset it', (tester) async {
    final app = await TestApp.create(
      prefs: {'last_seen_version': '99.0.0', 'tutorial_done': true},
    );
    usePhone(tester);
    await tester.pumpWidget(app.wrap(const SetupScreen()));
    await tester.pumpAndSettle();
    expect(find.byType(AlertDialog), findsNothing);
    expect(app.settings.lastSeenVersion, '99.0.0');
  });

  for (final language in ['de', 'en', 'fr', 'hi']) {
    testWidgets('many versions fit a small phone ($language)', (tester) async {
      usePhone(tester, width: 320, height: 568);
      final app = await TestApp.create(language: language);
      await tester.pumpWidget(app.wrap(const SettingsScreen()));
      await tester.pumpAndSettle();
      expect(tester.takeException(), isNull);
      showWhatsNew(tester.element(find.byType(SettingsScreen)), [
        ...kChangelog,
        for (var i = 40; i > 0; i--) _release('0.$i.0'),
      ]);
      await tester.pumpAndSettle();
      expect(tester.takeException(), isNull);
      expect(
        find.text(kChangelog.first.changes.first[language]!),
        findsOneWidget,
      );
      expect(find.text(app.settings.t('news_close')), findsOneWidget);
    });
  }

  testWidgets('can be opened again from the settings', (tester) async {
    usePhone(tester, height: 915);
    final app = await TestApp.create();
    await tester.pumpWidget(app.wrap(const SettingsScreen()));
    await tester.pumpAndSettle();
    expect(find.text('Version $kAppVersion'), findsOneWidget);
    await tester.tap(find.text("What's new"));
    await tester.pumpAndSettle();
    expect(find.byType(AlertDialog), findsOneWidget);
  });
}
