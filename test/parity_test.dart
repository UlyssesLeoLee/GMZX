// WBS-05: Flutter-side driver for tools/parity_vectors.json.
// CI 待验证: this machine has no Dart/Flutter SDK. Kept deliberately simple
// and compile-oriented; `flutter test` in CI is the source of truth.
import 'dart:convert';
import 'dart:io';
import 'dart:math' as math;

import 'package:flutter_test/flutter_test.dart';
import 'package:echo_front/game/acoustics.dart';
import 'package:echo_front/game/geometry.dart';
import 'package:echo_front/game/world.dart';

final Map<String, dynamic> _root =
    jsonDecode(File('tools/parity_vectors.json').readAsStringSync())
        as Map<String, dynamic>;

double _d(dynamic value) => (value as num).toDouble();
int _i(dynamic value) => (value as num).toInt();
double _eps(String key) => _d(_root['tolerance'][key]);

void _close(double actual, double expected, double tolerance, String reason) {
  expect((actual - expected).abs() <= tolerance, isTrue,
      reason: '$reason: expected $expected, got $actual');
}

// GameWorld intentionally owns no shop: lib/main.dart::_buy owns the offline
// blade rule. This helper mirrors that documented rule so the data-layer
// gold/bonus result is comparable with Arena's Buy{blade}; UI gating itself is
// out of scope (see docs/parity_regression.md).
bool _offlineBladePurchase(GameWorld world) {
  if (!world.playerAlive || world.finished) return false;
  if (world.player.pos.x > 4.4) return false;
  if (world.attackBonus >= 18) return false;
  if (world.gold < 60) return false;
  world.gold -= 60;
  world.attackBonus += 6;
  return true;
}

void _runVector(Map<String, dynamic> vector) {
  final String id = vector['id'] as String;
  final Map<String, dynamic> setup = vector['setup'] as Map<String, dynamic>;
  final GameWorld world = GameWorld();

  final Map<String, dynamic> player = setup['player'] as Map<String, dynamic>;
  world.player.pos = V2(_d(player['x']), _d(player['y']));
  world.heading = _d(player['heading']);
  final Map<String, dynamic> rival = setup['rival'] as Map<String, dynamic>;
  world.rival.pos = V2(_d(rival['x']), _d(rival['y']));
  if (rival.containsKey('hp')) world.rival.hp = _d(rival['hp']);
  world.gold = _i(setup['gold']);
  world.attackBonus = _d(setup['bonus']);

  Actor? creep;
  if (setup.containsKey('creep')) {
    final Map<String, dynamic> c = setup['creep'] as Map<String, dynamic>;
    creep = world.actors.firstWhere(
        (Actor a) => a.role == Role.creep && a.side == Side.red);
    creep.pos = V2(_d(c['x']), _d(c['y']));
    creep.hp = _d(c['hp']);
  }

  final List<bool> attempts = <bool>[];
  final Set<String> known = <String>{};
  bool blocked = false;
  List<EchoReturn>? echoes;

  for (final dynamic rawStep in vector['steps'] as List<dynamic>) {
    final Map<String, dynamic> step = rawStep as Map<String, dynamic>;
    final String op = step['op'] as String;
    switch (op) {
      case 'move':
        {
          blocked = world.move(_i(step['forward']), _i(step['strafe']))?.cue ==
              'blocked';
          break;
        }
      case 'rotate':
        {
          world.rotate(_i(step['steps']));
          break;
        }
      case 'scan':
        {
          final List<EchoReturn> hits = world.scan();
          echoes = hits;
          // Mirrors main.dart: every non-wall echo enters knownEnemies.
          for (final EchoReturn hit in hits) {
            if (hit.kind != 'wall') known.add(hit.id);
          }
          break;
        }
      case 'attack':
        {
          attempts.add(world.attack(known: known).succeeded);
          break;
        }
      case 'cast':
        {
          attempts.add(world.cast(_i(step['slot']), known: known).succeeded);
          break;
        }
      case 'tick':
        {
          final int ticks = _i(step['ticks']);
          final double dt = _d(step['dt']);
          for (int n = 0; n < ticks; n++) {
            world.tick(dt);
          }
          break;
        }
      case 'buy':
        {
          attempts.add(_offlineBladePurchase(world));
          break;
        }
      default:
        throw UnsupportedError('$id: unknown op $op');
    }
  }

  final Map<String, dynamic> expected = vector['expected'] as Map<String, dynamic>;
  if (expected.containsKey('player')) {
    final Map<String, dynamic> p = expected['player'] as Map<String, dynamic>;
    _close(world.player.pos.x, _d(p['x']), _eps('position'), '$id player.x');
    _close(world.player.pos.y, _d(p['y']), _eps('position'), '$id player.y');
    _close(world.heading, _d(p['heading']), _eps('heading'), '$id heading');
  }
  if (expected.containsKey('blocked')) {
    expect(blocked, expected['blocked'] as bool, reason: '$id blocked');
  }
  if (expected.containsKey('accepted')) {
    final List<bool> want = (expected['accepted'] as List<dynamic>)
        .map((dynamic value) => value as bool)
        .toList();
    expect(attempts, want, reason: '$id command acceptance');
  }
  if (expected.containsKey('rival_hp')) {
    expect(world.rival.hp, _d(expected['rival_hp']), reason: '$id rival hp');
  }
  if (expected.containsKey('gold')) {
    expect(world.gold, _i(expected['gold']), reason: '$id gold');
  }
  if (expected.containsKey('bonus')) {
    _close(world.attackBonus, _d(expected['bonus']), 1e-9, '$id bonus');
  }
  if (expected.containsKey('creep_alive')) {
    expect(creep?.alive ?? false, expected['creep_alive'] as bool,
        reason: '$id creep alive');
  }
  if (expected.containsKey('echo_filter')) {
    final String filter = expected['echo_filter'] as String;
    final List<EchoReturn> actual = (echoes ?? <EchoReturn>[])
        .where((EchoReturn echo) => echo.kind == filter)
        .toList();
    final List<dynamic> want = expected['echoes'] as List<dynamic>;
    expect(actual.length, want.length, reason: '$id echo count for $filter');
    for (int n = 0; n < want.length; n++) {
      final EchoReturn echo = actual[n];
      final Map<String, dynamic> w = want[n] as Map<String, dynamic>;
      expect(echo.kind, w['kind'] as String, reason: '$id echo kind');
      _close(echo.distance, _d(w['distance']), _eps('distance'), '$id echo distance');
      _close(echo.angle * 180.0 / math.pi, _d(w['angle_deg']), _eps('angle_deg'),
          '$id echo angle');
      _close(echo.delayMs.toDouble(), _d(w['delay_ms']), _eps('delay_ms'),
          '$id echo delay');
    }
  }
}

void main() {
  for (final dynamic raw in _root['vectors'] as List<dynamic>) {
    final Map<String, dynamic> vector = raw as Map<String, dynamic>;
    final Object? skipEngines = vector['skip_engines'];
    if (skipEngines is List<dynamic> && skipEngines.contains('dart')) {
      // Documented engine difference; see docs/parity_regression.md.
      continue;
    }
    test('parity ${vector['id']} (CI 待验证)', () {
      _runVector(vector);
    });
  }
}
