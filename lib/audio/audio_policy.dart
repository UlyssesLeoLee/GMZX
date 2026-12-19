/// Pure, deterministic audio arbitration policy.
///
/// No Flutter / SoLoud / TTS imports. Every time value is an integer
/// millisecond supplied by the caller: there is no wall clock, no timer,
/// no randomness and no platform channel here. The integration layer
/// (GameAudio / online battle) owns when to read the clock.
///
/// The goal is to keep emergency prompts audible without hard-muting the
/// rest of the mix: low-priority cues are bounded-ducked, not deleted.

/// Priority tiers. Lower [level] means more important.
/// P0 emergency, P1 critical, P2 normal, P3 ambient.
enum AudioPriority {
  p0(0),
  p1(1),
  p2(2),
  p3(3);

  final int level;
  const AudioPriority(this.level);

  /// Maps a server-side numeric priority onto the bounded enum.
  /// Unknown / negative values fall back to the normal tier, never to P0.
  static AudioPriority fromLevel(int level) {
    if (level == AudioPriority.p0.level) return AudioPriority.p0;
    if (level == AudioPriority.p1.level) return AudioPriority.p1;
    if (level == AudioPriority.p2.level) return AudioPriority.p2;
    if (level == AudioPriority.p3.level) return AudioPriority.p3;
    return AudioPriority.p2;
  }

  /// Ambient and normal cues are the only ones allowed to duck.
  bool get isLow => level >= AudioPriority.p2.level;
}

/// Bounded ducking envelope applied to P2/P3 cues after a P0 trigger.
///
/// Shape: immediate (or very short) attack down to [floorGain], a [holdMs]
/// plateau, then a linear release back to unity. Both the gain and the
/// duration are bounded, so a stuck P0 state can never silence the game.
class DuckingEnvelope {
  final double floorGain;
  final int attackMs;
  final int holdMs;
  final int releaseMs;

  const DuckingEnvelope({
    this.floorGain = 0.22,
    this.attackMs = 0,
    this.holdMs = 500,
    this.releaseMs = 900,
  })  : assert(floorGain > 0 && floorGain <= 1),
        assert(attackMs >= 0),
        assert(holdMs >= 0),
        assert(releaseMs >= 0);

  int get totalMs => attackMs + holdMs + releaseMs;

  /// Gain multiplier for [priority] [elapsedMs] after a P0 trigger.
  /// P0/P1 cues are never ducked; the result is always in [floorGain, 1.0].
  double gainFor(AudioPriority priority, int elapsedMs) {
    if (!priority.isLow) return 1.0;
    if (elapsedMs < 0 || elapsedMs >= totalMs) return 1.0;

    if (attackMs > 0 && elapsedMs < attackMs) {
      final progress = elapsedMs / attackMs;
      return (1.0 + (floorGain - 1.0) * progress)
          .clamp(floorGain, 1.0)
          .toDouble();
    }

    final afterAttack = elapsedMs - attackMs;
    if (afterAttack < holdMs) return floorGain;
    if (releaseMs == 0) return 1.0;

    final progress = (afterAttack - holdMs) / releaseMs;
    return (floorGain + (1.0 - floorGain) * progress)
        .clamp(floorGain, 1.0)
        .toDouble();
  }
}

/// Result of arbitrating an in-flight cue against an incoming announcement.
enum AudioPreemption {
  /// Keep the cue; emergency/critical material must survive.
  keepCue,

  /// The low-priority cue yields to emergency/critical speech.
  deferCue,
}

/// Decides whether speech of [speech] priority may defer a cue of [cue]
/// priority. Ordinary speech never hard-cancels P0/P1 cues, and emergency
/// speech only defers normal/ambient cues. This is why voice and sound
/// effects do not falsely harm each other.
AudioPreemption arbitrateSpeechCue({
  required AudioPriority speech,
  required AudioPriority cue,
}) {
  if (speech.level <= AudioPriority.p1.level &&
      cue.level >= AudioPriority.p2.level) {
    return AudioPreemption.deferCue;
  }
  return AudioPreemption.keepCue;
}

/// Pure form of the repeated-error cue window. Returns true when a cue
/// keyed by the caller may be emitted at [nowMs]. [lastMs] is the previous
/// accepted time for the same key (null when never emitted).
bool shouldEmitErrorCue(int? lastMs, int nowMs, {int windowMs = 700}) {
  if (windowMs <= 0) return true;
  if (lastMs == null) return true;
  return nowMs - lastMs >= windowMs;
}

/// Small bounded tracker around [shouldEmitErrorCue]. Deterministic for a
/// given call sequence; the key map is capped so long sessions cannot grow
/// without limit.
class ErrorCueWindow {
  final int windowMs;
  final int maxKeys;
  ErrorCueWindow({this.windowMs = 700, this.maxKeys = 48});

  final Map<String, int> _last = <String, int>{};

  bool allow(String key, int nowMs) {
    if (!shouldEmitErrorCue(_last[key], nowMs, windowMs: windowMs)) {
      return false;
    }
    _last[key] = nowMs;
    if (_last.length > maxKeys) _last.clear();
    return true;
  }
}
