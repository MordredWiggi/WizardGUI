# 🃏 Wizard – Score Tracker

A score tracker for the **Wizard** card game, available in two independent versions that share the same save file format.

| Version | Platform | Language | Location |
|---|---|---|---|
| **Desktop** | Windows / macOS / Linux | Python + PyQt6 | `wizard_desktop/` |
| **Android** | Android 8.0+ | Flutter / Dart | `wizard_flutter/` |
| **Leaderboard** | Web (hosted) | Python + FastAPI | `wizard_backend/` |

---

## Repository layout

```
Wizard/
│
├── wizard_desktop/          ─┐
│   ├── main.py               │
│   ├── main_window.py        │
│   ├── setup_view.py         │  Desktop app (Python/PyQt6)
│   ├── game_view.py          │
│   ├── game_control.py       │
│   ├── save_manager.py       │
│   ├── leaderboard_client.py │
│   ├── translations.py       │
│   ├── app_settings.py       │
│   ├── style.py              │
│   ├── dialogs.py            │
│   └── sounds/              ─┘
│
├── wizard_flutter/          ─┐
│   ├── lib/                  │
│   │   ├── main.dart         │
│   │   ├── domain/           │
│   │   ├── i18n/             │  Android app (Flutter/Dart)
│   │   ├── persistence/      │
│   │   ├── state/            │
│   │   ├── theme/            │
│   │   ├── screens/          │
│   │   └── widgets/          │
│   └── android/             ─┘
│
└── wizard_backend/          ─┐
    ├── main.py               │
    ├── database.py           │  Leaderboard server (FastAPI)
    ├── templates/            │
    └── requirements.txt     ─┘
```

---

## Desktop app (Python / PyQt6)

### Setup

```bash
cd wizard_desktop
pip install PyQt6 matplotlib numpy
python main.py
```

### Architecture

| File | Responsibility |
|---|---|
| `wizard_desktop/main.py` | Entry point |
| `wizard_desktop/game_control.py` | Game model — scoring, undo, serialisation (`RoundResult`, `Player`, `GameControl`, `RoundEvents`) |
| `wizard_desktop/save_manager.py` | JSON save / load / plot export |
| `wizard_desktop/translations.py` | All UI strings in de / en / fr / hi |
| `wizard_desktop/app_settings.py` | Language, theme, leaderboard URL (`~/.wizard_gui_settings.json`) |
| `wizard_desktop/main_window.py` | Main window, screen transitions, celebration logic |
| `wizard_desktop/setup_view.py` | Player setup screen |
| `wizard_desktop/game_view.py` | Gameplay screen — point entry, Matplotlib chart |
| `wizard_desktop/dialogs.py` | All dialog classes |
| `wizard_desktop/whats_new.py` | Window that lists the changes after an update |
| `wizard_desktop/tutorial.py` | First-run tour that highlights the real screens on demo copies |
| `wizard_desktop/style.py` | Central design system (colours, stylesheet) |

### Save location

```
~/.wizard_gui/games/*.json
```

---

## Android app (Flutter / Dart)

### Setup

1. Install [Flutter](https://docs.flutter.dev/get-started/install/windows/mobile) (SDK 3.x)
2. Install [Android Studio](https://developer.android.com/studio) to get the Android SDK
3. Copy `wizard_flutter/android/local.properties.template` to `wizard_flutter/android/local.properties` and fill in your SDK paths
4. Accept SDK licenses: `flutter doctor --android-licenses`

```bash
cd wizard_flutter
flutter pub get
flutter run           # run on connected device / emulator
```

### Build

```bash
flutter build apk --release           # APK for sideloading
flutter build appbundle               # AAB for Play Store
```

Release APK output: `wizard_flutter/build/app/outputs/flutter-apk/app-release.apk`

### Architecture

| File / folder | Responsibility |
|---|---|
| `lib/main.dart` | Entry point, Provider wiring |
| `lib/domain/` | Game model — full Dart port of `game_control.py` |
| `lib/i18n/translations.dart` | All UI strings in de / en / fr / hi |
| `lib/persistence/app_settings.dart` | Language, theme, and leaderboard URL via `SharedPreferences` |
| `lib/persistence/save_manager.dart` | JSON save / load / delete, desktop-compatible schema |
| `lib/state/game_notifier.dart` | `ChangeNotifier` owning `GameControl` + active group, exposes all game actions |
| `lib/theme/app_theme.dart` | Dark and light `ThemeData`, colour palette |
| `lib/services/leaderboard_service.dart` | HTTP client for groups, leaderboards, and game submission |
| `lib/screens/setup_screen.dart` | Player setup — group selection/creation, player name entry |
| `lib/screens/game_screen.dart` | Gameplay — bids, chart, groups LB, my group LB via 4-tab `TabBarView` |
| `lib/screens/settings_screen.dart` | Language, theme, and leaderboard URL settings |
| `lib/screens/podium_screen.dart` | End-of-game podium |
| `lib/screens/remove_player_dialog.dart` | Who leaves the running game, and how long the others play on |
| `lib/screens/whats_new_dialog.dart` | Lists the changes after an update |
| `lib/screens/tutorial_screen.dart` | First-run tour; `lib/widgets/tour_anchor.dart` marks the places it points at |
| `lib/widgets/player_entry_card.dart` | Per-player card with bid / made spinners |
| `lib/widgets/score_chart.dart` | Score progression line chart (`fl_chart`) |
| `lib/widgets/event_overlay.dart` | Animated celebration toast |

### Minimum Android version

Android 8.0 (API 26). Covers ~98% of active Android devices.

---

## Leaderboard (Backend)

A central leaderboard server collects finished games from all clients. It runs as a FastAPI app with SQLite on an Oracle Cloud VM.

- **Live leaderboard:** https://play-wizard.de
- **API docs:** https://play-wizard.de/docs

### How it works

1. Before starting a game, players select or create a **group** (name + 4-digit code).
2. When a game finishes, results are automatically submitted to the server under the active group.
3. Games are deduplicated via SHA-256 hash so re-submitting the same game is safe.
4. On first launch after the update, the desktop app offers a one-time migration of all previously saved games.

### Groups

- Players create **groups** with a name and a unique 4-digit code.
- Groups can be **public** (visible in the global ranking) or **hidden** (accessible by code only).
- Each group has its own **player leaderboard** per game mode.
- A separate **global groups leaderboard** ranks all public groups by games played, average score, and hit rate.

### Player leaderboard criteria

Separate boards for **Standard**, **Multiplicative** and **25th Anniversary** game modes, sortable by:

| Criterion | Description |
|---|---|
| Wins | Total games won |
| Win rate | Wins / games played |
| Avg score | Average final score |
| Hit rate | Percentage of rounds where bid = made |
| Highest score | Best single-game score |
| Win streak | Longest consecutive win streak |

### Architecture

| File | Responsibility |
|---|---|
| `wizard_backend/main.py` | FastAPI app, all API endpoints, HTML leaderboard page |
| `wizard_backend/database.py` | SQLite layer — groups, games, player results, leaderboards |
| `wizard_backend/templates/leaderboard.html` | Responsive dark-themed web leaderboard |
| `wizard_desktop/leaderboard_client.py` | Desktop HTTP client, game hash, QThread workers |
| `wizard_flutter/lib/services/leaderboard_service.dart` | Flutter HTTP client, game hash, submission builder |

---

## Shared save format

Both versions read and write the same JSON schema (`1.3`), so saves are cross-compatible — a game saved on desktop can be loaded on mobile and vice versa.

```json
{
  "schema_version": "1.3",
  "meta": {
    "name": "Spieleabend_Freitag",
    "saved_at": "2025-04-12T20:15:30"
  },
  "game": {
    "round_number": 5,
    "game_mode": "standard",
    "initial_dealer_index": 2,
    "players": [
      {
        "name": "Alice",
        "avatar": "🧙‍♀️",
        "rounds": [
          { "said": 2, "achieved": 2 },
          { "said": 1, "achieved": 0 }
        ]
      }
    ]
  }
}
```

**Anniversary mode extras** (`game_mode: "anniversary"`, the 25-years Jubiläumsedition with special cards):

- Per-player round entries may carry `"cloud": 1` or `"cloud": -1` — the ☁️ cloud card forces that player's bid ±1; scoring and hit detection use `said + cloud`. The key is omitted when 0.
- The game object carries `"bombs": [false, true, ...]` — one flag per completed round; `true` means the 💣 bomb destroyed a trick, so that round distributed one trick fewer than cards were dealt.
- The other special cards (shapeshifter, dragon, fairy, werewolf, juggler) don't change the bookkeeping and need no entry.
- In anniversary mode the "total bids must not equal tricks" rule is informational only (not blocking), and the made-tricks validation checks against `cards − (bomb ? 1 : 0)`.

**Games that were ended early** carry `"ended_early": true` and `"ended_early_at"` (ISO time, part of the `game_hash` so that two very short games with the same results both count). Such a game is final: it can't be continued or undone, and it is uploaded with `planned_rounds` so the server can scale the ELO changes to the share of rounds that was played. Both keys are omitted for all other games.

**Games in which a player left** list only the remaining players under `players`. `"removed_players"` keeps what undo needs to bring somebody back (the player with their rounds, their seat, the round they left after, and the dealer and length before); they take no part in scores, results or ELO. `"total_rounds"` is only present when the group decided to keep the original length instead of switching to the usual length for fewer players.

Files with an older schema load unchanged (missing keys mean: no special cards, not ended early, nobody left).

Desktop save location: `~/.wizard_gui/games/`  
Android save location: `<app documents>/wizard_gui/games/`

---

## Releasing a new version

All three apps share one version number and one changelog. After an update, users see once what has changed since the version they used last, including all versions they skipped.

1. Add the new version at the top of `changelog.json`, with one short sentence per change in all four languages.
2. Set the same version in `wizard_flutter/pubspec.yaml` and raise the build number behind the `+`.
3. Run `python tools/sync_changelog.py`. It writes the copies for the three apps and complains if something doesn't match; the tests check the same.
4. Deploy the backend **before** releasing the apps, so the server understands what new apps send.

## Tests

```bash
python -m pytest wizard_desktop/tests     # needs the desktop requirements and pytest
python -m pytest wizard_backend/tests     # see wizard_backend/README.md
cd wizard_flutter && flutter test
```

GitHub runs all of them on every push (`.github/workflows/tests.yml`).

---

## Working on only one version

The two versions are fully independent codebases. They share no source files — only the save file format.

### If you are working on the desktop app only

The following files are **irrelevant** to you and should not be modified:

```
wizard_flutter/          ← entire folder, ignore it
```

### If you are working on the Android app only

The following files are **irrelevant** to you and should not be modified:

```
wizard_desktop/          ← entire folder, ignore it
```

### If you change the save format

Both versions must be updated together whenever the JSON schema changes. The schema version string lives in:
- Desktop: `wizard_desktop/save_manager.py` → `SCHEMA_VERSION`
- Android: `wizard_flutter/lib/persistence/save_manager.dart` → `_schemaVersion`

Bump both in the same commit and update the example above.

---

## Features

| Feature | Desktop | Android |
|---|---|---|
| Player setup with avatars | ✅ | ✅ |
| Standard scoring | ✅ | ✅ |
| Multiplicative scoring mode | ✅ | ✅ |
| Anniversary mode (special cards: bomb, cloud) | ✅ | ✅ |
| Bid / made entry per player | ✅ | ✅ |
| Bid-warning banner | ✅ | ✅ |
| Auto-fill made from bid | ✅ | ✅ |
| Score progression chart | ✅ Matplotlib | ✅ fl_chart |
| Undo last round | ✅ | ✅ |
| Save / load games (JSON) | ✅ | ✅ |
| Delete saved games | — | ✅ |
| Round event celebrations | ✅ | ✅ |
| Tobi easter egg | ✅ | ✅ |
| End-of-game podium | ✅ | ✅ |
| End a game early (ELO scaled to rounds played) | ✅ | ✅ |
| Remove a player from the running game | ✅ | ✅ |
| First-run tutorial (replay in the settings) | ✅ | ✅ |
| What's new after an update | ✅ | ✅ |
| Dark / light theme | ✅ | ✅ |
| 4 languages (de/en/fr/hi) | ✅ | ✅ |
| Plot image export | ✅ | — |
| Group selection / creation | ✅ | ✅ |
| Global groups leaderboard | ✅ | ✅ |
| Group player leaderboard | ✅ | ✅ |
| Game submission to backend | ✅ | ✅ |
| Legacy game migration | ✅ | — |
| Cross-compatible saves | ✅ | ✅ |
