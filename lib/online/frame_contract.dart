/// Strict outbound field allowlist shared by the Flutter client (R1-06).
/// Mirrors tools/wire_contract.json and server/src/bin/server.rs::outbound.
/// Inbound server packets are projected before any UI, audio or map renderer
/// can read them, so unexpected internal fields never reach a player.

const List<String> frameFields = [
  'tick', 'phase', 'winner', 'finish_reason', 'scoreboard', 'me',
  'allies', 'enemies', 'units', 'altar', 'altar_team', 'altar_progress',
  'elapsed_seconds', 'players_connected', 'ready_count',
  'required_players', 'cooldowns', 'attack_cooldown', 'scan_cooldown',
];
const List<String> playerFields = [
  'id', 'name', 'team', 'hero', 'pos', 'facing', 'hp', 'max_hp',
  'level', 'gold', 'kills', 'deaths', 'ready', 'connected', 'bot',
  'bonus', 'armor_rank', 'sonar_rank',
];
const List<String> unitFields = ['id', 'kind', 'team', 'pos', 'hp', 'max_hp', 'lane'];
const List<String> lastSeenFields = [
  'id', 'name', 'hero', 'team', 'pos', 'hp', 'max_hp',
  'seen_at', 'expires_at',
];
const List<String> scoreFields = [
  'id', 'name', 'team', 'hero', 'kills', 'deaths', 'gold', 'level',
];
const List<String> eventFields = ['cue', 'text', 'priority'];
const List<String> echoFields = [
  'kind', 'label', 'distance', 'angle', 'delay_ms', 'target_id', 'team',
];
const List<String> welcomeFields = [
  'type', 'player_id', 'team', 'slot', 'room', 'resume_token',
  'protocol', 'last_seq', 'message',
];
const List<String> pointFields = ['x', 'y'];
const List<String> errorFields = ['type', 'message'];

Map<String, dynamic> pickFields(Object? source, List<String> fields) {
  if (source is! Map) return <String, dynamic>{};
  final out = <String, dynamic>{};
  for (final key in fields) {
    if (source.containsKey(key)) out[key] = source[key];
  }
  return out;
}

Map<String, dynamic> projectPoint(Object? source) {
  final point = pickFields(source, pointFields);
  if (point.containsKey('x')) point['x'] = (point['x'] as num?)?.toDouble() ?? 0.0;
  if (point.containsKey('y')) point['y'] = (point['y'] as num?)?.toDouble() ?? 0.0;
  return point;
}

Map<String, dynamic> projectPlayer(Object? source) {
  final player = pickFields(source, playerFields);
  if (player.containsKey('pos')) player['pos'] = projectPoint(player['pos']);
  return player;
}

Map<String, dynamic> projectUnit(Object? source) {
  final unit = pickFields(source, unitFields);
  if (unit.containsKey('pos')) unit['pos'] = projectPoint(unit['pos']);
  return unit;
}

Map<String, dynamic> projectLastSeen(Object? source) {
  final seen = pickFields(source, lastSeenFields);
  if (seen.containsKey('pos')) seen['pos'] = projectPoint(seen['pos']);
  return seen;
}

List<Map<String, dynamic>> projectList(
  Object? source,
  Map<String, dynamic> Function(Object?) project,
) => source is List ? source.map((e) => project(e)).toList() : <Map<String, dynamic>>[];

Map<String, dynamic> projectFrame(Object? source) {
  final frame = pickFields(source, frameFields);
  if (frame.containsKey('me')) frame['me'] = projectPlayer(frame['me']);
  if (frame.containsKey('allies')) {
    frame['allies'] = projectList(frame['allies'], projectPlayer);
  }
  if (frame.containsKey('enemies')) {
    frame['enemies'] = projectList(frame['enemies'], projectLastSeen);
  }
  if (frame.containsKey('units')) {
    frame['units'] = projectList(frame['units'], projectUnit);
  }
  if (frame.containsKey('scoreboard')) {
    frame['scoreboard'] = projectList(
      frame['scoreboard'],
      (row) => pickFields(row, scoreFields),
    );
  }
  if (frame.containsKey('altar')) frame['altar'] = projectPoint(frame['altar']);
  return frame;
}

Map<String, dynamic> projectEvent(Object? source) => pickFields(source, eventFields);
List<Map<String, dynamic>> projectEchoes(Object? source) =>
    projectList(source, (row) => pickFields(row, echoFields));
Map<String, dynamic> projectWelcome(Object? source) => pickFields(source, welcomeFields);

/// Project a decoded gateway packet onto its fixed wire contract.
Map<String, dynamic> projectPacket(Map<String, dynamic> packet) {
  switch (packet['type']) {
    case 'welcome':
      return projectWelcome(packet);
    case 'frame':
      return {'type': 'frame', 'data': projectFrame(packet['data'])};
    case 'event':
      return {'type': 'event', 'data': projectEvent(packet['data'])};
    case 'echoes':
      return {
        'type': 'echoes',
        'returns': projectEchoes(packet['returns']),
        'seq': packet['seq'],
      };
    case 'error':
      return pickFields(packet, errorFields);
    default:
      return <String, dynamic>{'type': packet['type']};
  }
}
