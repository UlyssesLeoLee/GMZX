import 'package:flutter_test/flutter_test.dart';
import 'package:echo_front/audio/audio_policy.dart';

/// Pure policy tests. These exercise only deterministic Dart functions:
/// no audio engine, no TTS, no widget binding and no wall clock.
void main() {
  const envelope = DuckingEnvelope(
    floorGain: 0.25,
    attackMs: 0,
    holdMs: 400,
    releaseMs: 800,
  );

  group('priority tiers', () {
    test('server priority maps to bounded tiers without inventing P0', () {
      expect(AudioPriority.fromLevel(0), AudioPriority.p0);
      expect(AudioPriority.fromLevel(1), AudioPriority.p1);
      expect(AudioPriority.fromLevel(2), AudioPriority.p2);
      expect(AudioPriority.fromLevel(3), AudioPriority.p3);
      expect(AudioPriority.fromLevel(99), AudioPriority.p2);
      expect(AudioPriority.fromLevel(-1), AudioPriority.p2);
      expect(AudioPriority.p0.isLow, isFalse);
      expect(AudioPriority.p1.isLow, isFalse);
      expect(AudioPriority.p2.isLow, isTrue);
      expect(AudioPriority.p3.isLow, isTrue);
    });
  });

  group('P0 preemption', () {
    test('emergency speech only defers normal/ambient cues', () {
      expect(
        arbitrateSpeechCue(
            speech: AudioPriority.p0, cue: AudioPriority.p3),
        AudioPreemption.deferCue,
      );
      expect(
        arbitrateSpeechCue(
            speech: AudioPriority.p0, cue: AudioPriority.p2),
        AudioPreemption.deferCue,
      );
      expect(
        arbitrateSpeechCue(
            speech: AudioPriority.p0, cue: AudioPriority.p1),
        AudioPreemption.keepCue,
      );
      expect(
        arbitrateSpeechCue(
            speech: AudioPriority.p0, cue: AudioPriority.p0),
        AudioPreemption.keepCue,
      );
    });

    test('P0 cues are never ducked by a P0 trigger', () {
      expect(envelope.gainFor(AudioPriority.p0, 0), 1.0);
      expect(envelope.gainFor(AudioPriority.p1, 100), 1.0);
      expect(envelope.gainFor(AudioPriority.p2, 0), closeTo(0.25, 1e-9));
    });
  });

  group('bounded ducking envelope', () {
    test('holds at floor then recovers linearly to unity', () {
      expect(envelope.totalMs, 1200);
      expect(envelope.gainFor(AudioPriority.p3, 0), closeTo(0.25, 1e-9));
      expect(envelope.gainFor(AudioPriority.p3, 399), closeTo(0.25, 1e-9));
      expect(envelope.gainFor(AudioPriority.p3, 400), closeTo(0.25, 1e-9));
      expect(envelope.gainFor(AudioPriority.p3, 800), closeTo(0.625, 1e-9));
      expect(envelope.gainFor(AudioPriority.p3, 1199), lessThan(1.0));
      expect(envelope.gainFor(AudioPriority.p3, 1200), 1.0);
      expect(envelope.gainFor(AudioPriority.p3, 99999), 1.0);
      expect(envelope.gainFor(AudioPriority.p3, -1), 1.0);
    });

    test('gain stays bounded and recovery is monotonic', () {
      var previous = 0.0;
      for (var t = 0; t <= envelope.totalMs; t += 40) {
        final gain = envelope.gainFor(AudioPriority.p2, t);
        expect(gain, greaterThanOrEqualTo(0.25));
        expect(gain, lessThanOrEqualTo(1.0));
        expect(gain, greaterThanOrEqualTo(previous));
        previous = gain;
      }
    });

    test('attack ramp is also bounded', () {
      const ramped = DuckingEnvelope(
        floorGain: 0.3,
        attackMs: 100,
        holdMs: 100,
        releaseMs: 100,
      );
      expect(ramped.gainFor(AudioPriority.p2, 0), closeTo(1.0, 1e-9));
      expect(ramped.gainFor(AudioPriority.p2, 50), closeTo(0.65, 1e-9));
      expect(ramped.gainFor(AudioPriority.p2, 100), closeTo(0.3, 1e-9));
      expect(ramped.gainFor(AudioPriority.p2, 300), 1.0);
    });
  });

  group('repeated error cue window', () {
    test('pure gate suppresses duplicates inside the window', () {
      expect(shouldEmitErrorCue(null, 10000), isTrue);
      expect(shouldEmitErrorCue(10000, 10699), isFalse);
      expect(shouldEmitErrorCue(10000, 10700), isTrue);
      expect(shouldEmitErrorCue(10000, 10000 - 1), isFalse);
      expect(shouldEmitErrorCue(0, 0, windowMs: 0), isTrue);
    });

    test('tracker keys are independent and bounded', () {
      final window = ErrorCueWindow(windowMs: 700, maxKeys: 2);
      expect(window.allow('cooldown', 1000), isTrue);
      expect(window.allow('cooldown', 1300), isFalse);
      expect(window.allow('blocked', 1300), isTrue);
      expect(window.allow('third', 1300), isTrue);
      // Exceeding maxKeys prunes state but never throws or emits a stale key.
      expect(window.allow('cooldown', 1600), isTrue);
    });
  });

  group('voice and cue do not falsely harm each other', () {
    test('ordinary speech keeps an emergency or critical cue', () {
      for (final cue in [AudioPriority.p0, AudioPriority.p1]) {
        expect(
          arbitrateSpeechCue(speech: AudioPriority.p2, cue: cue),
          AudioPreemption.keepCue,
        );
        expect(
          arbitrateSpeechCue(speech: AudioPriority.p3, cue: cue),
          AudioPreemption.keepCue,
        );
      }
    });

    test('emergency cue survives active emergency speech', () {
      expect(
        arbitrateSpeechCue(
            speech: AudioPriority.p0, cue: AudioPriority.p0),
        AudioPreemption.keepCue,
      );
      expect(
        envelope.gainFor(AudioPriority.p0, 10),
        1.0,
        reason: 'P0 cue must not be attenuated by the ducking layer',
      );
    });
  });
}
