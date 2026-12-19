#!/usr/bin/env python3
"""Synthetic, resource-free unit tests for tools/spatial_audio.py."""
import math
import os
import struct
import tempfile
import unittest
import wave

import spatial_audio as sa


def energy(samples):
    return sum(float(value) * value for value in samples)


class SpatialAudioTest(unittest.TestCase):
    def test_deterministic_render(self):
        samples = [int(8000 * math.sin(i * 0.21)) for i in range(256)]
        first = sa.render_binaural(samples, 37.0, 1.4, rate=8000)
        second = sa.render_binaural(samples, 37.0, 1.4, rate=8000)
        self.assertEqual(first, second)

    def test_distance_attenuation_is_monotonic_with_floor(self):
        values = [sa.distance_attenuation(d) for d in (0.0, 0.5, 1.0, 2.0, 5.0, 20.0, 100.0)]
        for earlier, later in zip(values, values[1:]):
            self.assertGreater(earlier, later)
        self.assertGreaterEqual(values[-1], sa._DISTANCE_FLOOR)
        self.assertLess(values[-1], sa._DISTANCE_FLOOR + 0.02)

    def test_itd_delay_follows_angle_and_distance(self):
        self.assertEqual(sa.itd_delay_samples(0.0, 1.0, 22050), 0)
        right = sa.itd_delay_samples(60.0, 1.0, 22050)
        left = sa.itd_delay_samples(-60.0, 1.0, 22050)
        self.assertGreater(right, 0)
        self.assertEqual(right, left)
        self.assertGreater(sa.itd_delay_samples(90.0, 0.3, 22050),
                           sa.itd_delay_samples(90.0, 20.0, 22050))

    def test_ild_gains_favor_source_side(self):
        right = sa.ild_gains(45.0)
        left = sa.ild_gains(-45.0)
        self.assertGreater(right[1], right[0])
        self.assertGreater(left[0], left[1])
        self.assertEqual(sa.ild_gains(0.0), (1.0, 1.0))
        self.assertGreaterEqual(min(right + left), 0.0)

    def test_reflection_delay_attenuation_and_lowpass(self):
        impulse = [32767] + [0] * 31
        echo = sa.wall_reflection(impulse, 10.0, 0.25, None, 1000)
        self.assertEqual(echo[:10], [0] * 10)
        self.assertEqual(echo[10], int(round(32767 * 0.25)))
        self.assertEqual(echo[11:], [0] * 21)

        step = [0] * 4 + [1000] * 12
        filtered = sa.wall_reflection(step, 0.0, 1.0, 0.25, 1000)
        plain = sa.wall_reflection(step, 0.0, 1.0, None, 1000)
        self.assertLess(filtered[4], plain[4])
        self.assertGreater(filtered[5], filtered[4])

    def test_render_energy_follows_angle(self):
        rate = 8000
        samples = [int(9000 * math.sin(2.0 * math.pi * 220.0 * i / rate))
                   for i in range(rate // 4)]
        left, right = sa.render_binaural(samples, 45.0, 1.0, rate)
        self.assertGreater(energy(right), energy(left))
        left, right = sa.render_binaural(samples, -45.0, 1.0, rate)
        self.assertGreater(energy(left), energy(right))

    def test_render_applies_distance_attenuation(self):
        rate = 8000
        samples = [int(9000 * math.sin(2.0 * math.pi * 220.0 * i / rate))
                   for i in range(rate // 8)]
        near = sa.render_binaural(samples, 0.0, 0.25, rate)
        far = sa.render_binaural(samples, 0.0, 8.0, rate)
        self.assertGreater(energy(near[0]), energy(far[0]))
        self.assertGreater(energy(near[1]), energy(far[1]))

    def test_mono_fallback_at_center(self):
        mono = [1000, -2000, 3000, -4000]
        self.assertEqual(sa.render_binaural(mono, 0.0, 0.0, 44100), (mono, mono))

    def test_render_peak_never_clips_with_reflection(self):
        loud = [32767, -32767] * 32
        left, right = sa.render_binaural(
            loud, 0.0, 0.0, 8000, reflection_ms=1.0, reflection_attenuation=1.0
        )
        for value in left + right:
            self.assertGreaterEqual(value, -32767)
            self.assertLessEqual(value, 32767)

    def test_wav_helpers_roundtrip_without_assets(self):
        samples = [-1000, 0, 1000, 32767]
        with tempfile.TemporaryDirectory() as directory:
            source = os.path.join(directory, "cue.wav")
            destination = os.path.join(directory, "binaural.wav")
            with wave.open(source, "wb") as wav:
                wav.setnchannels(1)
                wav.setsampwidth(2)
                wav.setframerate(8000)
                wav.writeframes(struct.pack("<" + "h" * len(samples), *samples))

            got, rate = sa.read_mono_wav(source)
            self.assertEqual(got, samples)
            self.assertEqual(rate, 8000)

            left, right = sa.render_binaural(samples, 30.0, 1.0, rate)
            sa.write_stereo_wav(destination, left, right, rate)
            with wave.open(destination, "rb") as wav:
                self.assertEqual(wav.getnchannels(), 2)
                self.assertEqual(wav.getsampwidth(), 2)
                self.assertEqual(wav.getframerate(), 8000)
                payload = wav.readframes(wav.getnframes())
            frames = list(struct.unpack("<" + "h" * (len(payload) // 2), payload))
            expected = []
            for left_value, right_value in zip(left, right):
                expected.extend((left_value, right_value))
            self.assertEqual(frames, expected)


if __name__ == "__main__":
    unittest.main()
