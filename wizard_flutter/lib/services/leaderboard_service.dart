import 'dart:convert';
import 'dart:io';
import 'package:crypto/crypto.dart';

import '../domain/game_control.dart' show plannedRounds;

/// HTTP client for the Wizard Leaderboard API.
/// Mirrors leaderboard_client.py from the desktop app.
class LeaderboardService {
  final String baseUrl;
  final Duration timeout;

  LeaderboardService(String url, {this.timeout = const Duration(seconds: 8)})
    : baseUrl = url.endsWith('/') ? url.substring(0, url.length - 1) : url;

  // ── Groups ──────────────────────────────────────────────────────────────

  Future<Map<String, dynamic>?> getGroupByCode(String code) async {
    try {
      final resp = await _get('/api/groups/$code');
      if (resp.statusCode == 200)
        return jsonDecode(resp.body) as Map<String, dynamic>;
      return null;
    } catch (_) {
      return null;
    }
  }

  Future<List<Map<String, dynamic>>?> listGroups({String search = ''}) async {
    try {
      final q = search.isNotEmpty
          ? '?search=${Uri.encodeComponent(search)}'
          : '';
      final resp = await _get('/api/groups$q');
      if (resp.statusCode == 200) {
        final decoded = jsonDecode(resp.body);
        if (decoded is List) {
          return decoded.cast<Map<String, dynamic>>();
        }
        return <Map<String, dynamic>>[];
      }
      return null;
    } catch (e) {
      // ignore: avoid_print
      print('listGroups failed: $e');
      return null;
    }
  }

  /// Create a group.  Returns:
  ///   • the new group on 201,
  ///   • CreateGroupResult.codeTaken on 409,
  ///   • CreateGroupResult.networkError for any connection/parse failure.
  Future<CreateGroupResult> createGroup({
    required String name,
    required String code,
    String visibility = 'public',
  }) async {
    try {
      final resp = await _post('/api/groups', {
        'name': name,
        'code': code,
        'visibility': visibility,
      });
      if (resp.statusCode == 201) {
        return CreateGroupResult.ok(
          jsonDecode(resp.body) as Map<String, dynamic>,
        );
      }
      if (resp.statusCode == 409) {
        return CreateGroupResult.codeTaken();
      }
      return CreateGroupResult.networkError(
        'HTTP ${resp.statusCode}: ${resp.body}',
      );
    } catch (e) {
      return CreateGroupResult.networkError(e.toString());
    }
  }

  /// Whether [name] has already played in the group with this [code].
  ///
  /// Mirrors `check_group_player` in the desktop's leaderboard_client.py and
  /// hits the same endpoint. Unlike the group leaderboard this is **not**
  /// scoped to a game mode, so a player who only ever played the
  /// Jubiläumsedition (or multiplicative) in this group still counts.
  ///
  /// Returns `null` on any network/server failure so callers can tell
  /// "definitely new" apart from "could not ask".
  Future<bool?> checkGroupPlayer(String code, String name) async {
    final trimmed = name.trim();
    if (trimmed.isEmpty) return null;
    try {
      final resp = await _get(
        '/api/groups/${Uri.encodeComponent(code)}/players/check'
        '?name=${Uri.encodeComponent(trimmed)}',
      );
      if (resp.statusCode == 200) {
        final body = jsonDecode(resp.body) as Map<String, dynamic>;
        return body['exists'] as bool? ?? false;
      }
      return null;
    } catch (_) {
      return null;
    }
  }

  // ── Leaderboards ────────────────────────────────────────────────────────

  Future<List<Map<String, dynamic>>?> getGlobalGroupsLeaderboard() async {
    try {
      final resp = await _get('/api/leaderboard/groups');
      if (resp.statusCode == 200) {
        return (jsonDecode(resp.body) as List).cast<Map<String, dynamic>>();
      }
      return null;
    } catch (_) {
      return null;
    }
  }

  Future<List<Map<String, dynamic>>?> getGroupPlayerLeaderboard(
    String code,
    String mode,
  ) async {
    try {
      final resp = await _get(
        '/api/leaderboard/group/$code?mode=${Uri.encodeComponent(mode)}',
      );
      if (resp.statusCode == 200) {
        return (jsonDecode(resp.body) as List).cast<Map<String, dynamic>>();
      }
      return null;
    } catch (_) {
      return null;
    }
  }

  Future<List<Map<String, dynamic>>?> getPlayerLeaderboard(String mode) async {
    try {
      final resp = await _get(
        '/api/leaderboard?mode=${Uri.encodeComponent(mode)}',
      );
      if (resp.statusCode == 200) {
        return (jsonDecode(resp.body) as List).cast<Map<String, dynamic>>();
      }
      return null;
    } catch (_) {
      return null;
    }
  }

  // ── Game submission ─────────────────────────────────────────────────────

  /// Submit a finished game. Returns the decoded server response on success
  /// (which contains the per-player `elo` deltas), or `null` on any failure so
  /// the caller can fall back to offline retry.
  ///
  /// Response shape:
  ///   `{"status": "created"|"duplicate", "elo": [{"name","delta","rating","rank"}, ...]}`
  Future<Map<String, dynamic>?> submitGame(Map<String, dynamic> payload) async {
    try {
      final resp = await _post('/api/games', payload);
      if (resp.statusCode != 200) return null;
      final decoded = jsonDecode(resp.body);
      return decoded is Map<String, dynamic> ? decoded : <String, dynamic>{};
    } catch (_) {
      return null;
    }
  }

  // ── HTTP helpers ────────────────────────────────────────────────────────

  Future<_Response> _get(String path) async {
    final client = HttpClient();
    client.connectionTimeout = timeout;
    try {
      final req = await client.getUrl(Uri.parse('$baseUrl$path'));
      final resp = await req.close().timeout(timeout);
      final body = await resp.transform(utf8.decoder).join();
      return _Response(resp.statusCode, body);
    } finally {
      client.close();
    }
  }

  Future<_Response> _post(String path, Map<String, dynamic> data) async {
    final client = HttpClient();
    client.connectionTimeout = timeout;
    try {
      final req = await client.postUrl(Uri.parse('$baseUrl$path'));
      req.headers.contentType = ContentType.json;
      req.write(jsonEncode(data));
      final resp = await req.close().timeout(timeout);
      final body = await resp.transform(utf8.decoder).join();
      return _Response(resp.statusCode, body);
    } finally {
      client.close();
    }
  }
}

class _Response {
  final int statusCode;
  final String body;
  _Response(this.statusCode, this.body);
}

/// Result of a createGroup call — distinguishes a real 409 (code taken) from
/// a network/server failure so the UI can show an accurate message.
class CreateGroupResult {
  final Map<String, dynamic>? group;
  final bool taken;
  final String? errorMessage;

  const CreateGroupResult._({
    this.group,
    this.taken = false,
    this.errorMessage,
  });

  factory CreateGroupResult.ok(Map<String, dynamic> group) =>
      CreateGroupResult._(group: group);
  factory CreateGroupResult.codeTaken() =>
      const CreateGroupResult._(taken: true);
  factory CreateGroupResult.networkError(String msg) =>
      CreateGroupResult._(errorMessage: msg);

  bool get isOk => group != null;
  bool get isNetworkError => errorMessage != null;
}

// ── Game submission builder ─────────────────────────────────────────────────

/// Compute SHA-256 hash (first 16 hex chars) of a canonical game representation.
String computeGameHash(Map<String, dynamic> gameData) {
  final canonical = {
    // Two games stopped after a round or two can easily have the same results.
    // The time they were ended keeps them apart; full games hash as before.
    if (gameData['ended_early'] == true && gameData['ended_early_at'] != null)
      'ended': gameData['ended_early_at'],
    'mode': gameData['game_mode'] ?? 'standard',
    'players':
        (gameData['players'] as List? ?? [])
            .map(
              (p) => {
                'n': p['name'],
                'r': (p['rounds'] as List? ?? [])
                    .map(
                      (r) => {
                        's': r['said'],
                        'a': r['achieved'],
                        // Anniversary edition only: the cloud's ±1 bid change
                        // is part of the game's identity. Omitted when 0 so
                        // classic-mode hashes stay unchanged.
                        if ((r['cloud'] ?? 0) != 0) 'c': r['cloud'],
                      },
                    )
                    .toList(),
              },
            )
            .toList()
          ..sort((a, b) => (a['n'] as String).compareTo(b['n'] as String)),
  };
  final raw = jsonEncode(canonical);
  final digest = sha256.convert(utf8.encode(raw));
  return digest.toString().substring(0, 16);
}

/// Build the POST /api/games payload from local game data.
Map<String, dynamic> buildGameSubmission(
  Map<String, dynamic> gameData, {
  String? playedAt,
  String? groupCode,
}) {
  final players = (gameData['players'] as List? ?? []);
  final numPlayers = players.length;
  final gameMode = gameData['game_mode'] ?? 'standard';

  final playerResults = players.map<Map<String, dynamic>>((p) {
    final rounds = (p['rounds'] as List? ?? []);
    int score;
    if (gameMode == 'multiplicative') {
      // Multiplicative scoring rounds after *every* round (see
      // Player.applyRoundMultiplicative). Rounding only at the very end would
      // produce a different final_score than the player actually saw, skewing
      // the stored score, the rank and the points-per-round ELO bonus. Mirror
      // the per-round rounding here.
      int s = 100;
      for (final r in rounds) {
        final double next;
        if (r['said'] == r['achieved']) {
          next = s * (2 + (r['achieved'] as int)).toDouble();
        } else {
          next = s / (1 + ((r['achieved'] as int) - (r['said'] as int)).abs());
        }
        s = next.round();
      }
      score = s;
    } else {
      // Standard and anniversary scoring. In the anniversary edition the
      // cloud changes the bid by ±1 — the adjusted bid is what counts.
      score = 0;
      for (final r in rounds) {
        final said = (r['said'] as int) + ((r['cloud'] as int?) ?? 0);
        if (said == r['achieved']) {
          score += 20 + said * 10;
        } else {
          score += -10 * (said - (r['achieved'] as int)).abs();
        }
      }
    }
    final correctBids = rounds
        .where(
          (r) =>
              (r['said'] as int) + ((r['cloud'] as int?) ?? 0) == r['achieved'],
        )
        .length;
    return {
      'name': p['name'],
      'final_score': score,
      'correct_bids': correctBids,
      'total_rounds': rounds.length,
    };
  }).toList();

  // Assign ranks (descending score). Players with the same score share the
  // same rank — competition (or "1224") ranking — so a tied first place
  // counts as a win for every tied player on the server's leaderboards
  // (which credit a win whenever rank == 1).
  playerResults.sort(
    (a, b) => (b['final_score'] as int) - (a['final_score'] as int),
  );
  int currentRank = 1;
  int? lastScore;
  for (int i = 0; i < playerResults.length; i++) {
    final score = playerResults[i]['final_score'] as int;
    if (lastScore == null || score != lastScore) {
      currentRank = i + 1;
      lastScore = score;
    }
    playerResults[i]['rank'] = currentRank;
  }

  final payload = <String, dynamic>{
    'game_hash': computeGameHash(gameData),
    'game_mode': gameMode,
    'num_players': numPlayers,
    'played_at': playedAt ?? DateTime.now().toIso8601String(),
    'players': playerResults,
  };
  if (groupCode != null) payload['group_code'] = groupCode;
  // The server scales the ELO changes to the share of rounds that was played.
  if (gameData['ended_early'] == true) {
    payload['planned_rounds'] = plannedRounds(gameData);
  }
  return payload;
}
