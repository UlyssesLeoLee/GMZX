// Strict outbound field allowlist shared by the mini-program client (R1-06).
// Mirrors tools/wire_contract.json and server/src/bin/server.rs::outbound.
// Even if a gateway sends unexpected fields, the renderer never consumes them.

var CONTRACT = {
  frame: [
    'tick', 'phase', 'winner', 'finish_reason', 'scoreboard', 'me',
    'allies', 'enemies', 'units', 'altar', 'altar_team', 'altar_progress',
    'elapsed_seconds', 'players_connected', 'ready_count',
    'required_players', 'cooldowns', 'attack_cooldown', 'scan_cooldown'
  ],
  player: [
    'id', 'name', 'team', 'hero', 'pos', 'facing', 'hp', 'max_hp',
    'level', 'gold', 'kills', 'deaths', 'ready', 'connected', 'bot',
    'bonus', 'armor_rank', 'sonar_rank'
  ],
  unit: ['id', 'kind', 'team', 'pos', 'hp', 'max_hp', 'lane'],
  last_seen: [
    'id', 'name', 'hero', 'team', 'pos', 'hp', 'max_hp',
    'seen_at', 'expires_at'
  ],
  score: ['id', 'name', 'team', 'hero', 'kills', 'deaths', 'gold', 'level'],
  event: ['cue', 'text', 'priority'],
  echo: ['kind', 'label', 'distance', 'angle', 'delay_ms', 'target_id', 'team'],
  welcome: [
    'type', 'player_id', 'team', 'slot', 'room', 'resume_token',
    'protocol', 'last_seq', 'message'
  ],
  point: ['x', 'y'],
  error: ['type', 'message']
};

function pick(source, fields) {
  var out = {};
  if (!source || typeof source !== 'object') return out;
  for (var i = 0; i < fields.length; i += 1) {
    var key = fields[i];
    if (Object.prototype.hasOwnProperty.call(source, key)) out[key] = source[key];
  }
  return out;
}

function projectPoint(point) {
  var p = pick(point, CONTRACT.point);
  if (Object.prototype.hasOwnProperty.call(p, 'x')) p.x = Number(p.x) || 0;
  if (Object.prototype.hasOwnProperty.call(p, 'y')) p.y = Number(p.y) || 0;
  return p;
}

function projectPlayer(player) {
  var p = pick(player, CONTRACT.player);
  if (p.pos) p.pos = projectPoint(p.pos);
  return p;
}

function projectUnit(unit) {
  var u = pick(unit, CONTRACT.unit);
  if (u.pos) u.pos = projectPoint(u.pos);
  return u;
}

function projectLastSeen(seen) {
  var s = pick(seen, CONTRACT.last_seen);
  if (s.pos) s.pos = projectPoint(s.pos);
  return s;
}

function projectFrame(frame) {
  var f = pick(frame, CONTRACT.frame);
  if (f.me) f.me = projectPlayer(f.me);
  if (Array.isArray(f.allies)) f.allies = f.allies.map(projectPlayer);
  if (Array.isArray(f.enemies)) f.enemies = f.enemies.map(projectLastSeen);
  if (Array.isArray(f.units)) f.units = f.units.map(projectUnit);
  if (Array.isArray(f.scoreboard)) {
    f.scoreboard = f.scoreboard.map(function (row) { return pick(row, CONTRACT.score); });
  }
  if (f.altar) f.altar = projectPoint(f.altar);
  return f;
}

function projectEvent(event) { return pick(event, CONTRACT.event); }
function projectEchoes(list) {
  return (Array.isArray(list) ? list : []).map(function (row) {
    return pick(row, CONTRACT.echo);
  });
}
function projectWelcome(packet) { return pick(packet, CONTRACT.welcome); }
function projectError(packet) { return pick(packet, CONTRACT.error); }

module.exports = {
  CONTRACT: CONTRACT,
  projectPoint: projectPoint,
  projectPlayer: projectPlayer,
  projectUnit: projectUnit,
  projectLastSeen: projectLastSeen,
  projectFrame: projectFrame,
  projectEvent: projectEvent,
  projectEchoes: projectEchoes,
  projectWelcome: projectWelcome,
  projectError: projectError,
};
