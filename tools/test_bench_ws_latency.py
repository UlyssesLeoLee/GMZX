#!/usr/bin/env python3
"""Server-free unit tests for the WBS-06 latency benchmark helpers."""
from __future__ import annotations

import contextlib
import io
import struct
import unittest

import bench_ws_latency as bench


class PercentileTests(unittest.TestCase):
    def test_nearest_rank(self) -> None:
        self.assertEqual(bench.percentile([5, 1, 3, 2], 0.5), 2.0)
        self.assertEqual(bench.percentile(list(range(1, 21)), 0.95), 19.0)
        self.assertEqual(bench.percentile(list(range(1, 21)), 0.5), 10.0)
        self.assertEqual(bench.percentile([7], 0.95), 7.0)
        self.assertEqual(bench.percentile([4, 1, 3, 2], 1.0), 4.0)

    def test_does_not_mutate_input(self) -> None:
        values = [3, 1, 2]
        bench.percentile(values, 0.5)
        self.assertEqual(values, [3, 1, 2])

    def test_invalid_inputs(self) -> None:
        with self.assertRaises(ValueError):
            bench.percentile([], 0.5)
        for quantile in (0.0, -0.1, 1.1, float("nan")):
            with self.subTest(quantile=quantile), self.assertRaises(ValueError):
                bench.percentile([1, 2], quantile)


class ValidationTests(unittest.TestCase):
    def test_default_values(self) -> None:
        self.assertEqual(bench.parse_args([]), {
            "host": "127.0.0.1", "port": 34011, "clients": 6,
            "requests": 20, "timeout": 5.0,
        })

    def test_override_values(self) -> None:
        params = bench.parse_args([
            "--port", "34021", "--clients", "12", "--requests", "3",
            "--timeout", "2.5", "--host", "localhost",
        ])
        self.assertEqual(params["port"], 34021)
        self.assertEqual(params["clients"], 12)
        self.assertEqual(params["requests"], 3)
        self.assertEqual(params["timeout"], 2.5)
        self.assertEqual(params["host"], "localhost")

    def test_validate_bounds(self) -> None:
        for kwargs in (
            {"port": 0}, {"port": 65536}, {"clients": 0}, {"clients": 7},
            {"requests": 0}, {"timeout": 0}, {"timeout": float("inf")},
            {"host": "   "},
        ):
            with self.subTest(**kwargs), self.assertRaises(ValueError):
                values = dict(host="127.0.0.1", port=34011, clients=6,
                              requests=20, timeout=5.0)
                values.update(kwargs)
                bench.validate_bench_params(**values)
        valid = bench.validate_bench_params("localhost", 34021, 1, 1, 0.25)
        self.assertEqual(valid["clients"], 1)
        self.assertEqual(valid["timeout"], 0.25)

    def test_cli_rejects_bad_values(self) -> None:
        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr):
            with self.assertRaises(SystemExit) as caught:
                bench.parse_args(["--port", "0"])
        self.assertEqual(caught.exception.code, 2)
        self.assertIn("--port", stderr.getvalue())


class FrameTests(unittest.TestCase):
    def test_masked_client_frame_short_and_extended_lengths(self) -> None:
        mask = bytes([1, 2, 3, 4])
        for payload in (b'{"a":1}', b"x" * 200):
            with self.subTest(length=len(payload)):
                frame = bench.build_client_text_frame(payload, mask)
                self.assertEqual(frame[0], 0x81)
                if len(payload) < 126:
                    self.assertEqual(frame[1], 0x80 | len(payload))
                    body = frame[6:]
                    mask_start = 2
                else:
                    self.assertEqual(frame[1], 0xFE)
                    self.assertEqual(struct.unpack("!H", frame[2:4])[0], len(payload))
                    body = frame[8:]
                    mask_start = 4
                self.assertEqual(frame[mask_start:mask_start + 4], mask)
                self.assertEqual(bytes(b ^ mask[i % 4] for i, b in enumerate(body)), payload)

    def test_bad_mask_rejected(self) -> None:
        with self.assertRaises(ValueError):
            bench.build_client_text_frame(b"x", b"abc")


if __name__ == "__main__":
    unittest.main()
