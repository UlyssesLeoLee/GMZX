#!/usr/bin/env python3
"""Deterministic binaural audio prototype: ITD/ILD, distance and wall echo.

Standard library only; no samples, third-party packages or hardware HRTF data.
Angle convention: 0 deg = front, +90 deg = right, -90 deg = left, +/-180 deg = back.
Positive azimuth delays the LEFT channel; negative azimuth delays the RIGHT channel.
"""
import argparse
import math
import struct
import wave

RATE = 22050
PCM_MIN = -32767
PCM_MAX = 32767

_HEAD_RADIUS_M = 0.09
_SPEED_OF_SOUND_MPS = 343.0
_MAX_ITD_SECONDS = 0.0008
_DISTANCE_FLOOR = 0.06
_NEAR_FIELD_M = 0.15


def _safe_float(value, default=0.0):
    try:
        result = float(value)
    except (TypeError, ValueError):
        return default
    if math.isnan(result) or math.isinf(result):
        return default
    return result


def _clamp(value, low, high):
    return max(low, min(high, value))


def _normalized_angle(angle_deg):
    angle = _safe_float(angle_deg, 0.0) % 360.0
    if angle > 180.0:
        angle -= 360.0
    return angle


def _angle_sign(angle_deg):
    sine = math.sin(math.radians(angle_deg))
    if abs(sine) < 1e-9:
        return 0
    return 1 if sine > 0 else -1


def _pcm_list(values, limit=True):
    peak = 0.0
    for value in values:
        magnitude = abs(_safe_float(value, 0.0))
        if magnitude > peak:
            peak = magnitude
    scale = 1.0
    if limit and peak > PCM_MAX:
        scale = PCM_MAX / peak
    return [
        int(round(_clamp(_safe_float(value, 0.0) * scale, PCM_MIN, PCM_MAX)))
        for value in values
    ]


def itd_delay_samples(angle_deg, distance_m, rate=RATE):
    """Return the interaural delay magnitude in samples (0 at front/back)."""
    angle = _normalized_angle(angle_deg)
    sign = _angle_sign(angle)
    if sign == 0:
        return 0
    distance = max(0.0, _safe_float(distance_m, 0.0))
    sample_rate = max(1.0, _safe_float(rate, RATE))

    theta = math.radians(abs(angle))
    if theta <= math.pi / 2.0:
        factor = theta + math.sin(theta)
    else:
        complement = math.pi - theta
        factor = complement + math.sin(complement)

    near_field = 1.0 + _NEAR_FIELD_M / (distance + 0.5)
    seconds = (_HEAD_RADIUS_M / _SPEED_OF_SOUND_MPS) * near_field * factor
    seconds = min(seconds, _MAX_ITD_SECONDS)
    return int(round(sample_rate * seconds))


def ild_gains(angle_deg):
    """Return (left_gain, right_gain); positive azimuth favors the right ear."""
    angle = _normalized_angle(angle_deg)
    sine = math.sin(math.radians(angle))
    if abs(sine) < 1e-9:
        return (1.0, 1.0)
    far_gain = 1.0 - 0.45 * abs(sine)
    if sine > 0:
        return (far_gain, 1.0)
    return (1.0, far_gain)


def distance_attenuation(distance_m, floor=None, reference_m=1.0):
    """Monotonically decreasing gain with a positive asymptotic floor."""
    distance = max(0.0, _safe_float(distance_m, 0.0))
    reference = max(0.001, _safe_float(reference_m, 1.0))
    if floor is None:
        floor = _DISTANCE_FLOOR
    floor_gain = _clamp(_safe_float(floor, _DISTANCE_FLOOR), 0.0, 1.0)
    return floor_gain + (1.0 - floor_gain) * reference / (reference + distance)


def wall_reflection(samples, delay_ms, attenuation=0.35, lowpass=None, rate=RATE):
    """Return a delayed, attenuated echo; optional one-pole lowpass (0<coef<=1)."""
    sample_rate = max(1.0, _safe_float(rate, RATE))
    delay_samples = int(round(max(0.0, _safe_float(delay_ms, 0.0)) / 1000.0 * sample_rate))
    gain = _clamp(_safe_float(attenuation, 0.35), 0.0, 1.0)

    coefficient = 1.0
    if lowpass is not None:
        coefficient = _clamp(_safe_float(lowpass, 1.0), 0.0, 1.0)
    filtering = 0.0 < coefficient < 1.0

    reflected = []
    state = 0.0
    for index in range(len(samples)):
        source_index = index - delay_samples
        if source_index < 0:
            reflected.append(0.0)
            continue
        value = _safe_float(samples[source_index], 0.0) * gain
        if filtering:
            state += coefficient * (value - state)
            value = state
        reflected.append(value)
    return _pcm_list(reflected)


def render_binaural(
    mono_samples,
    angle_deg,
    distance_m,
    rate=RATE,
    reflection_ms=0.0,
    reflection_attenuation=0.0,
    reflection_lowpass=None,
):
    """Render int16 stereo samples. Reflection is opt-in and defaults to off."""
    angle = _normalized_angle(angle_deg)
    attenuation = distance_attenuation(distance_m)
    left_gain, right_gain = ild_gains(angle)
    delay = itd_delay_samples(angle, distance_m, rate)
    right_side = _angle_sign(angle)
    left_delay = delay if right_side > 0 else 0
    right_delay = delay if right_side < 0 else 0

    source = [_clamp(_safe_float(s, 0.0), PCM_MIN, PCM_MAX) for s in mono_samples]

    echo = None
    if _safe_float(reflection_ms, 0.0) > 0.0 and _safe_float(reflection_attenuation, 0.0) > 0.0:
        raw_echo = wall_reflection(
            source, reflection_ms, reflection_attenuation, reflection_lowpass, rate
        )
        echo = [_safe_float(value, 0.0) * attenuation for value in raw_echo]

    left = []
    right = []
    for index, sample in enumerate(source):
        left_value = sample * attenuation * left_gain if index >= left_delay else 0.0
        right_value = sample * attenuation * right_gain if index >= right_delay else 0.0
        if echo is not None:
            left_value += echo[index]
            right_value += echo[index]
        left.append(left_value)
        right.append(right_value)
    return (_pcm_list(left), _pcm_list(right))


def read_mono_wav(path):
    """Read 16-bit mono PCM WAV as (samples, rate); rejects non-mono input."""
    with wave.open(path, "rb") as wav:
        if wav.getnchannels() != 1:
            raise ValueError("expected mono WAV: " + str(path))
        if wav.getsampwidth() != 2:
            raise ValueError("expected 16-bit WAV: " + str(path))
        rate = wav.getframerate()
        payload = wav.readframes(wav.getnframes())
    samples = list(struct.unpack("<" + "h" * (len(payload) // 2), payload))
    return (samples, rate)


def write_stereo_wav(path, left, right, rate=RATE):
    """Write interleaved 16-bit stereo PCM WAV."""
    if len(left) != len(right):
        raise ValueError("stereo channels must have equal length")
    frames = []
    for left_sample, right_sample in zip(left, right):
        frames.append(left_sample)
        frames.append(right_sample)
    with wave.open(path, "wb") as wav:
        wav.setnchannels(2)
        wav.setsampwidth(2)
        wav.setframerate(int(max(1.0, _safe_float(rate, RATE))))
        wav.writeframes(struct.pack("<" + "h" * len(frames), *frames))


def _self_test():
    rate = 1000
    tone = [int(9000 * math.sin(2.0 * math.pi * 220.0 * i / rate)) for i in range(256)]

    assert distance_attenuation(0.5) > distance_attenuation(2.0)
    assert distance_attenuation(1000.0) >= _DISTANCE_FLOOR
    assert itd_delay_samples(60.0, 1.0, rate) > 0
    assert ild_gains(45.0)[1] > ild_gains(45.0)[0]

    left, right = render_binaural(tone, 45.0, 1.0, rate)
    assert sum(s * s for s in right) > sum(s * s for s in left)

    impulse = [32767] + [0] * 31
    echo = wall_reflection(impulse, 10.0, 0.25, None, rate)
    assert echo[:10] == [0] * 10
    assert echo[10] > 0

    mono = [1000, -1000, 2000, -2000]
    assert render_binaural(mono, 0.0, 0.0, rate) == (mono, mono)

    loud = render_binaural(
        [32767] * 32, 0.0, 0.0, rate, reflection_ms=1.0, reflection_attenuation=1.0
    )
    assert all(-32767 <= value <= 32767 for channel in loud for value in channel)
    print("PASS: spatial audio prototype self-test")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("-i", "--input", help="source mono 16-bit WAV, e.g. assets/audio/pulse.wav")
    parser.add_argument("-o", "--output", help="destination stereo 16-bit WAV")
    parser.add_argument("--angle", type=float, default=0.0, help="azimuth in degrees: +right, -left")
    parser.add_argument("--distance", type=float, default=1.0, help="distance in meters")
    parser.add_argument("--reflection-ms", type=float, default=0.0, help="optional wall echo delay")
    parser.add_argument("--reflection-attenuation", type=float, default=0.0, help="optional wall echo gain")
    parser.add_argument("--reflection-lowpass", type=float, default=None, help="one-pole coefficient (0,1]")
    parser.add_argument("--self-test", action="store_true", help="run built-in deterministic checks")
    args = parser.parse_args(argv)

    if args.self_test:
        _self_test()
        return 0
    if not args.input or not args.output:
        parser.error("--input and --output are required unless --self-test is used")

    samples, rate = read_mono_wav(args.input)
    left, right = render_binaural(
        samples,
        args.angle,
        args.distance,
        rate=rate,
        reflection_ms=args.reflection_ms,
        reflection_attenuation=args.reflection_attenuation,
        reflection_lowpass=args.reflection_lowpass,
    )
    write_stereo_wav(args.output, left, right, rate)
    print("Wrote stereo WAV: " + str(args.output))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
