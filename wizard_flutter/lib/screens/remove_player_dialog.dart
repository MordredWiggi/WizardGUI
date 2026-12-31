import 'package:flutter/material.dart';
import 'package:provider/provider.dart';

import '../domain/game_control.dart';
import '../persistence/app_settings.dart';
import '../theme/app_theme.dart';

typedef RemovePlayerChoice = ({int seat, bool keepLength});

/// Asks who leaves the running game and how long the others play on. Pops with
/// a [RemovePlayerChoice], or null when cancelled.
class RemovePlayerDialog extends StatefulWidget {
  final GameControl game;
  const RemovePlayerDialog({super.key, required this.game});

  @override
  State<RemovePlayerDialog> createState() => _RemovePlayerDialogState();
}

class _RemovePlayerDialogState extends State<RemovePlayerDialog> {
  // Nobody is preselected: removing the wrong player by just confirming must
  // not be possible.
  int? _seat;
  bool _keepLength = false;

  @override
  Widget build(BuildContext context) {
    final t = context.watch<AppSettings>().t;
    final theme = Theme.of(context);
    final game = widget.game;
    final seat = _seat;
    final normal = game.totalRoundsAfterRemoval;

    return AlertDialog(
      title: Text(t('remove_title')),
      contentPadding: const EdgeInsets.fromLTRB(16, 12, 16, 0),
      content: SizedBox(
        width: double.maxFinite,
        child: SingleChildScrollView(
          child: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              RadioGroup<int>(
                groupValue: _seat,
                onChanged: (v) => setState(() => _seat = v),
                child: Column(
                  children: [
                    for (final (i, player) in game.players.indexed)
                      RadioListTile<int>(
                        value: i,
                        dense: true,
                        contentPadding: EdgeInsets.zero,
                        title: Text(
                          '${player.avatar} ${player.name} '
                          '(${player.currentScore})',
                        ),
                      ),
                  ],
                ),
              ),
              Text(t('remove_info'), style: theme.textTheme.bodySmall),
              // Both lengths are the same in very large rounds; then there is
              // no choice.
              if (normal != game.totalRounds) ...[
                const SizedBox(height: 16),
                Text(
                  t('remove_length_title'),
                  style: theme.textTheme.titleSmall,
                ),
                RadioGroup<bool>(
                  groupValue: _keepLength,
                  onChanged: (v) => setState(() => _keepLength = v ?? false),
                  child: Column(
                    children: [
                      RadioListTile<bool>(
                        value: false,
                        dense: true,
                        contentPadding: EdgeInsets.zero,
                        title: Text(
                          t('remove_length_full', {
                            'n': normal.toString(),
                            'players': (game.numPlayers - 1).toString(),
                          }),
                        ),
                      ),
                      RadioListTile<bool>(
                        value: true,
                        dense: true,
                        contentPadding: EdgeInsets.zero,
                        title: Text(
                          t('remove_length_keep', {
                            'n': game.totalRounds.toString(),
                          }),
                        ),
                      ),
                    ],
                  ),
                ),
              ],
              const SizedBox(height: 8),
              Text(t('remove_undo_hint'), style: theme.textTheme.bodySmall),
            ],
          ),
        ),
      ),
      actions: [
        TextButton(
          onPressed: () => Navigator.pop(context),
          child: Text(t('cancel')),
        ),
        TextButton(
          onPressed: seat == null
              ? null
              : () => Navigator.pop<RemovePlayerChoice>(context, (
                  seat: seat,
                  keepLength: _keepLength,
                )),
          style: TextButton.styleFrom(foregroundColor: kDanger),
          child: Text(
            seat == null
                ? t('remove_player')
                : t('remove_btn', {'name': game.players[seat].name}),
          ),
        ),
      ],
    );
  }
}
