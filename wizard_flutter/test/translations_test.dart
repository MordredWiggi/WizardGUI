import 'package:flutter_test/flutter_test.dart';
import 'package:wizard_flutter/i18n/translations.dart';

/// Every language must offer the same texts with the same placeholders.
void main() {
  Set<String> placeholders(String text) =>
      RegExp(r'\{(\w+)\}').allMatches(text).map((m) => m[1]!).toSet();

  for (final MapEntry(key: lang, value: texts) in kTranslations.entries) {
    test(lang, () {
      final english = kTranslations['en']!;
      expect(texts.keys.toSet(), english.keys.toSet());
      for (final entry in english.entries) {
        expect(
          placeholders(texts[entry.key]!),
          placeholders(entry.value),
          reason: entry.key,
        );
      }
    });
  }
}
