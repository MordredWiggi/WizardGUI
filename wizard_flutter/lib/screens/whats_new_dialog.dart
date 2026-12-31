import 'dart:math';

import 'package:flutter/material.dart';
import 'package:provider/provider.dart';

import '../i18n/changelog.dart';
import '../persistence/app_settings.dart';
import '../theme/app_theme.dart';

/// Whether [version] is newer than [than]: "1.10.0" is newer than "1.9.0".
/// Anything unreadable, and null, counts as older than every version.
bool isNewerVersion(String? version, String? than) {
  List<int> parse(String? v) {
    final parts = (v ?? '').split('.').map(int.tryParse).toList();
    return parts.contains(null) ? const [] : parts.cast<int>();
  }

  final a = parse(version);
  final b = parse(than);
  for (var i = 0; i < max(a.length, b.length); i++) {
    final x = i < a.length ? a[i] : -1;
    final y = i < b.length ? b[i] : -1;
    if (x != y) return x > y;
  }
  return false;
}

/// Every release newer than [lastSeen], newest first. Null stands for versions
/// from before this window existed.
List<Release> releasesSince(
  String? lastSeen, [
  List<Release> releases = kChangelog,
]) => [
  for (final release in releases)
    if (isNewerVersion(release.version, lastSeen)) release,
];

/// Shows once after an update what has changed, across skipped versions.
Future<void> showNewsAfterUpdate(BuildContext context) async {
  final settings = context.read<AppSettings>();
  final news = releasesSince(settings.lastSeenVersion);
  if (news.isNotEmpty) await showWhatsNew(context, news);
  // Never go back after a downgrade.
  if (isNewerVersion(kAppVersion, settings.lastSeenVersion)) {
    await settings.setLastSeenVersion(kAppVersion);
  }
}

Future<void> showWhatsNew(BuildContext context, List<Release> releases) {
  final settings = context.read<AppSettings>();
  final t = settings.t;
  return showDialog<void>(
    context: context,
    builder: (ctx) {
      final style = Theme.of(ctx).textTheme.bodyMedium;
      return AlertDialog(
        title: Text(t('news_title')),
        content: SingleChildScrollView(
          child: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              for (final (i, release) in releases.indexed) ...[
                if (i > 0) const SizedBox(height: 16),
                Text(
                  t('news_version', {'v': release.version}),
                  style: style?.copyWith(
                    color: kAccent,
                    fontWeight: FontWeight.w700,
                  ),
                ),
                for (final change in release.changes)
                  Padding(
                    padding: const EdgeInsets.only(top: 6),
                    child: Row(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Text('•  ', style: style),
                        Expanded(
                          child: Text(
                            change[settings.language] ?? change['en']!,
                            style: style,
                          ),
                        ),
                      ],
                    ),
                  ),
              ],
            ],
          ),
        ),
        actions: [
          FilledButton(
            onPressed: () => Navigator.pop(ctx),
            child: Text(t('news_close')),
          ),
        ],
      );
    },
  );
}
