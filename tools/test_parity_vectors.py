"""Local, dependency-free validation of the shared WBS-05 parity vectors.

Run with: python -m unittest discover -s tools -p 'test_*.py'
This test only checks the JSON contract; the rules themselves are exercised by
the Rust (cargo test) and Dart (flutter test, CI) drivers.
"""
from __future__ import annotations

import json
import math
import unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
ROOT = TOOLS.parent
VECTOR_FILE = TOOLS / "parity_vectors.json"
RUST_FILE = ROOT / "server" / "src" / "online.rs"
DART_FILE = ROOT / "test" / "parity_test.dart"

CATEGORIES = {"movement", "sonar", "cooldown", "economy"}
OPS = {"move", "rotate", "scan", "attack", "cast", "tick", "buy"}
ATTEMPTS = {"attack", "cast", "buy"}
MAP_W, MAP_H = 20.0, 12.0


def load() -> dict:
    return json.loads(VECTOR_FILE.read_text(encoding="utf-8"))


def number(value, label: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise AssertionError(f"{label} must be a number, got {value!r}")
    result = float(value)
    if not math.isfinite(result):
        raise AssertionError(f"{label} must be finite")
    return result


def wrap(angle: float) -> float:
    while angle <= -math.pi:
        angle += 2 * math.pi
    while angle > math.pi:
        angle -= 2 * math.pi
    return angle


class ParityVectorContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.data = load()
        cls.vectors = cls.data["vectors"]
        cls.by_id = {v["id"]: v for v in cls.vectors}

    def test_schema_and_unique_ids(self) -> None:
        self.assertEqual(self.data["schema_version"], 1)
        self.assertIsInstance(self.vectors, list)
        self.assertGreater(len(self.vectors), 0)
        ids = [v["id"] for v in self.vectors]
        self.assertEqual(len(ids), len(set(ids)), "vector ids must be unique")
        self.assertTrue(all(isinstance(i, str) and i.strip() for i in ids))
        pairs = [(v["category"], v["id"]) for v in self.vectors]
        self.assertEqual(len(pairs), len(set(pairs)))
        self.assertTrue(set(ids).issuperset({
            "move-forward", "sonar-clear-line",
            "cooldown-attack", "economy-buy-blade",
        }))

    def test_engine_skips_are_declared(self) -> None:
        for v in self.vectors:
            if "skip_engines" not in v:
                continue
            skips = v["skip_engines"]
            self.assertIsInstance(skips, list)
            self.assertTrue(skips, f"{v['id']}: empty skip_engines")
            self.assertTrue(set(skips).issubset({"dart", "rust"}))
            self.assertEqual(len(skips), len(set(skips)))

    def test_setup_fields_and_ranges(self) -> None:
        for v in self.vectors:
            setup = v["setup"]
            for key in ("player", "rival", "gold", "bonus"):
                self.assertIn(key, setup, f"{v['id']}: setup.{key}")
            number(setup["player"]["heading"], f"{v['id']}: player.heading")
            for actor in ("player", "rival"):
                point = setup[actor]
                for axis in ("x", "y"):
                    number(point[axis], f"{v['id']}: {actor}.{axis}")
                self.assertTrue(0.0 <= point["x"] <= MAP_W)
                self.assertTrue(0.0 <= point["y"] <= MAP_H)
                if "hp" in point:
                    self.assertGreater(number(point["hp"], f"{v['id']}: {actor}.hp"), 0)
            self.assertGreaterEqual(number(setup["gold"], f"{v['id']}: gold"), 0)
            self.assertGreaterEqual(number(setup["bonus"], f"{v['id']}: bonus"), 0)
            if "creep" in setup:
                creep = setup["creep"]
                self.assertEqual(creep["side"], "red")
                for axis in ("x", "y"):
                    number(creep[axis], f"{v['id']}: creep.{axis}")
                self.assertGreater(number(creep["hp"], f"{v['id']}: creep.hp"), 0)

    def test_categories_and_expected_fields(self) -> None:
        for v in self.vectors:
            category = v["category"]
            self.assertIn(category, CATEGORIES, v["id"])
            expected = v["expected"]
            self.assertIsInstance(expected, dict)
            if category == "movement":
                for axis in ("x", "y", "heading"):
                    number(expected["player"][axis], f"{v['id']}: expected.{axis}")
                self.assertIsInstance(expected["blocked"], bool)
            elif category == "sonar":
                self.assertEqual(expected["echo_filter"], "enemy")
                self.assertIsInstance(expected["echoes"], list)
                for echo in expected["echoes"]:
                    self.assertEqual(echo["kind"], "enemy")
                    number(echo["distance"], f"{v['id']}: echo.distance")
                    number(echo["angle_deg"], f"{v['id']}: echo.angle_deg")
                    number(echo["delay_ms"], f"{v['id']}: echo.delay_ms")
            elif category == "cooldown":
                self.assertIsInstance(expected["accepted"], list)
                self.assertTrue(all(isinstance(x, bool) for x in expected["accepted"]))
            else:
                self.assertIsInstance(expected["accepted"], list)
                self.assertTrue(all(isinstance(x, bool) for x in expected["accepted"]))
                self.assertIn("gold", expected)
                self.assertIn("bonus", expected)
                self.assertGreaterEqual(number(expected["gold"], f"{v['id']}: gold"), 0)
                self.assertGreaterEqual(number(expected["bonus"], f"{v['id']}: bonus"), 0)

    def test_steps_shape_and_attempt_alignment(self) -> None:
        for v in self.vectors:
            steps = v["steps"]
            self.assertIsInstance(steps, list)
            self.assertGreater(len(steps), 0, v["id"])
            attempts = 0
            moves = 0
            scans = 0
            for step in steps:
                op = step["op"]
                self.assertIn(op, OPS, f"{v['id']}: unknown op {op}")
                if op in ATTEMPTS:
                    attempts += 1
                if op == "move":
                    moves += 1
                    for axis in ("forward", "strafe"):
                        self.assertIn(number(step[axis], f"{v['id']}: {axis}"),
                                      (-1.0, 0.0, 1.0))
                    self.assertEqual(abs(step["forward"]) + abs(step["strafe"]) <= 1, True)
                    self.assertEqual(step["forward"] == 0 or step["strafe"] == 0, True,
                                     "Dart move() has no combined forward+strafe")
                elif op == "rotate":
                    self.assertIn(number(step["steps"], f"{v['id']}: rotate"), (-1.0, 1.0))
                elif op == "cast":
                    self.assertIn(int(step["slot"]), (1, 2, 3))
                elif op == "buy":
                    self.assertEqual(step["kind"], "blade")
                elif op == "tick":
                    ticks = step["ticks"]
                    self.assertIsInstance(ticks, int)
                    self.assertGreater(ticks, 0)
                    dt = number(step["dt"], f"{v['id']}: dt")
                    self.assertGreater(dt, 0.0)
                    self.assertLessEqual(dt, 0.2)
                elif op == "scan":
                    scans += 1
            if "accepted" in v["expected"]:
                self.assertEqual(len(v["expected"]["accepted"]), attempts,
                                 f"{v['id']}: accepted must align with attempt ops")
            if v["category"] == "movement":
                self.assertGreaterEqual(moves, 1)
            if v["category"] == "sonar":
                self.assertEqual(scans, 1, f"{v['id']}: sonar needs exactly one scan")

    def test_echo_delay_matches_shared_rule(self) -> None:
        tolerance = self.data["tolerance"]["delay_ms"]
        for v in self.vectors:
            if v["category"] != "sonar":
                continue
            for echo in v["expected"]["echoes"]:
                expected_delay = round(echo["distance"] * 62)
                self.assertLessEqual(abs(echo["delay_ms"] - expected_delay), tolerance,
                                     f"{v['id']}: delay/distance mismatch")

    def test_movement_expected_matches_step_math(self) -> None:
        tolerance = self.data["tolerance"]["position"]
        for v in self.vectors:
            if v["category"] != "movement":
                continue
            setup = v["setup"]["player"]
            x, y = number(setup["x"], "x"), number(setup["y"], "y")
            heading = number(setup["heading"], "heading")
            blocked = False
            for step in v["steps"]:
                if step["op"] == "rotate":
                    heading = wrap(heading + step["steps"] * math.pi / 6)
                elif step["op"] == "move":
                    forward, strafe = step["forward"], step["strafe"]
                    blocked = bool(v["expected"]["blocked"])
                    if not blocked:
                        if strafe == 0:
                            angle, sign = heading, forward
                        else:
                            angle, sign = heading + math.pi / 2, strafe
                        x += math.cos(angle) * 0.65 * sign
                        y += math.sin(angle) * 0.65 * sign
            expected = v["expected"]["player"]
            self.assertAlmostEqual(x, expected["x"], delta=tolerance, msg=v["id"])
            self.assertAlmostEqual(y, expected["y"], delta=tolerance, msg=v["id"])
            self.assertAlmostEqual(heading, expected["heading"],
                                   delta=self.data["tolerance"]["heading"], msg=v["id"])

    def test_shared_paths_are_wired(self) -> None:
        self.assertTrue(VECTOR_FILE.is_file())
        self.assertIn('include_str!("../../tools/parity_vectors.json")',
                      RUST_FILE.read_text(encoding="utf-8"))
        self.assertIn("tools/parity_vectors.json",
                      DART_FILE.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
