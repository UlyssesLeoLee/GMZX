#!/usr/bin/env python3
"""tools/economy_sim.py 的确定性单元测试（标准库 unittest）。"""
import contextlib
import csv
import io
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import economy_sim as sim  # noqa: E402


class EconomySimTest(unittest.TestCase):
    def test_purchase_costs_deduct_exactly(self):
        scene = sim.Scene(duration_s=30, last_hits=10, assists=0,
                          purchase_order=("blade", "armor", "sonar"),
                          initial_gold=210)
        report = sim.build_report(scene)
        purchases = report["summary"]["purchases"]
        self.assertEqual([p["kind"] for p in purchases], ["blade", "armor", "sonar"])
        self.assertEqual([p["cost"] for p in purchases], [60, 70, 80])
        expected = 210 + 10 * sim.CREEP_GOLD - (60 + 70 + 80)
        self.assertEqual(report["summary"]["final_gold"], expected)
        self.assertEqual([p["gold_after"] for p in purchases], [150, 80, 0])

    def test_three_rank_cap_rejects_fourth_purchase(self):
        order = tuple(kind for kind in ("blade", "armor", "sonar") for _ in range(4))
        report = sim.build_report(sim.Scene(duration_s=10, last_hits=0, assists=0,
                                            purchase_order=order, initial_gold=1000))
        summary = report["summary"]
        self.assertEqual(report["curve"][-1]["blade_level"], 3)
        self.assertEqual(report["curve"][-1]["armor_rank"], 3)
        self.assertEqual(report["curve"][-1]["sonar_rank"], 3)
        self.assertEqual(len(summary["capped_rejections"]), 3)
        self.assertEqual([x["kind"] for x in summary["capped_rejections"]],
                         ["blade", "armor", "sonar"])
        self.assertEqual(summary["final_gold"], 1000 - (60 * 3 + 70 * 3 + 80 * 3))

    def test_armor_reduction_formula(self):
        self.assertEqual([sim.mitigated_damage(100, rank) for rank in range(4)],
                         [100, 92, 84, 76])
        self.assertEqual(sim.mitigated_damage(13, 1), 12)
        self.assertEqual(sim.mitigated_damage(1, 3), 1)
        for rank in range(4):
            self.assertEqual(sim.damage_reduction_pct(rank), 8 * rank)

    def test_sonar_range_and_cooldown_buff(self):
        self.assertEqual([sim.sonar_metrics(r)[0] for r in range(4)],
                         [9, 10, 11, 12])
        self.assertEqual([sim.sonar_metrics(r)[1] for r in range(4)],
                         [2.4, 2.1, 1.8, 1.5])

    def test_assist_eligibility_same_team_alive_and_within_4m(self):
        self.assertTrue(sim.qualifies_assist("blue", "blue", True, 4.0))
        self.assertFalse(sim.qualifies_assist("red", "blue", True, 1.0))
        self.assertFalse(sim.qualifies_assist("blue", "blue", False, 1.0))
        self.assertFalse(sim.qualifies_assist("blue", "blue", True, 4.01))
        outside = sim.build_report(sim.Scene(duration_s=100, last_hits=0, assists=5,
                                             purchase_order=(), assist_distance_m=5.0))
        self.assertEqual(outside["summary"]["assists_credited"], 0)
        self.assertEqual(outside["summary"]["assists_rejected"], 5)
        self.assertEqual(outside["summary"]["final_gold"], 0)

    def test_deterministic_rerun_and_files(self):
        scene = sim.Scene(duration_s=120, last_hits=9, assists=4,
                          purchase_order=("blade", "armor", "sonar", "blade"))
        first = sim.build_report(scene)
        second = sim.build_report(scene)
        self.assertEqual(json.dumps(first, sort_keys=True),
                         json.dumps(second, sort_keys=True))
        with tempfile.TemporaryDirectory() as tmp_a, tempfile.TemporaryDirectory() as tmp_b:
            paths_a = sim.write_report(first, tmp_a)
            paths_b = sim.write_report(second, tmp_b)
            for key in paths_a:
                with open(paths_a[key], "rb") as handle_a, open(paths_b[key], "rb") as handle_b:
                    self.assertEqual(handle_a.read(), handle_b.read())
            with open(paths_a["json"], encoding="utf-8") as handle:
                self.assertEqual(json.load(handle)["summary"], first["summary"])
            with open(paths_a["curve_csv"], newline="", encoding="utf-8") as handle:
                rows = list(csv.DictReader(handle))
            self.assertEqual(len(rows), 121)
            self.assertEqual(rows[-1]["gold"], str(first["summary"]["final_gold"]))
            with open(paths_a["summary_csv"], newline="", encoding="utf-8") as handle:
                summary_rows = list(csv.DictReader(handle))
            self.assertIn("final_gold", [row["metric"] for row in summary_rows])

    def test_last_hit_and_assist_rewards_and_level_curve(self):
        scene = sim.Scene(duration_s=100, last_hits=2, assists=2,
                          purchase_order=(), assist_distance_m=1.0)
        report = sim.build_report(scene)
        summary = report["summary"]
        self.assertEqual(summary["total_gold_earned"], 2 * 14 + 2 * 5)
        self.assertEqual(summary["total_xp_earned"], 2 * 25 + 2 * 10)
        self.assertEqual(summary["final_gold"], 38)
        self.assertEqual(summary["final_level"], 2)
        self.assertEqual(summary["current_xp"], 0)
        self.assertEqual(len(report["curve"]), 101)

    def test_cli_writes_parseable_report(self):
        with tempfile.TemporaryDirectory() as tmp:
            buffer = io.StringIO()
            with contextlib.redirect_stdout(buffer):
                code = sim.main(["--duration", "60", "--last-hits", "4",
                                 "--assists", "2", "--buy", "blade,armor,sonar",
                                 "--out-dir", tmp])
            self.assertEqual(code, 0)
            stdout = json.loads(buffer.getvalue())
            with open(stdout["files"]["json"], encoding="utf-8") as handle:
                report = json.load(handle)
            self.assertEqual(report["summary"]["duration_s"], 60)
            self.assertEqual(len(report["curve"]), 61)


if __name__ == "__main__":
    unittest.main()
