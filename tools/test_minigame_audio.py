#!/usr/bin/env python3
"""Regression guards for the WeChat mini-program audio package."""
from __future__ import annotations

import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CATALOG = ROOT / "tools" / "audio_catalog.json"
TARGET = ROOT / "minigame" / "audio"
CUES_JS = ROOT / "minigame" / "utils" / "cues.js"


class MiniGameAudioTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.catalog = json.loads(CATALOG.read_text(encoding="utf-8"))
        cls.ids = [entry["id"] for entry in cls.catalog]

    def test_catalog_is_52_unique_original_cues(self) -> None:
        self.assertEqual(len(self.catalog), 52)
        self.assertEqual(len(set(self.ids)), 52)
        for cue_id in self.ids:
            self.assertRegex(cue_id, r"^[a-z0-9_]+$")

    def test_every_cue_has_identical_packaged_wav(self) -> None:
        import hashlib
        for entry in self.catalog:
            cue_id = entry["id"]
            src = ROOT / "assets" / "audio" / ("%s.wav" % cue_id)
            dst = TARGET / ("%s.wav" % cue_id)
            self.assertTrue(src.is_file(), src)
            self.assertTrue(dst.is_file(), dst)
            self.assertEqual(
                hashlib.sha256(src.read_bytes()).hexdigest(),
                hashlib.sha256(dst.read_bytes()).hexdigest(),
                cue_id,
            )

    def test_no_extra_packaged_wav(self) -> None:
        expected = {"%s.wav" % cue_id for cue_id in self.ids}
        self.assertEqual({p.name for p in TARGET.glob("*.wav")}, expected)

    def test_cues_js_lists_every_cue_with_package_path(self) -> None:
        self.assertTrue(CUES_JS.is_file(), CUES_JS)
        text = CUES_JS.read_text(encoding="utf-8")
        self.assertIn("module.exports", text)
        for cue_id in self.ids:
            self.assertIn("id: \"%s\"" % cue_id, text)
            self.assertIn("asset: \"/audio/%s.wav\"" % cue_id, text)

    def test_cues_js_priority_and_bus_are_preserved(self) -> None:
        text = CUES_JS.read_text(encoding="utf-8")
        for entry in self.catalog:
            self.assertIn("priority: %d" % entry["priority"], text)
            self.assertIn("bus: \"%s\"" % entry["bus"], text)

    def test_package_stays_below_2mb_main_package_budget(self) -> None:
        total = sum((TARGET / ("%s.wav" % e["id"])).stat().st_size for e in self.catalog)
        self.assertLess(total, 2 * 1024 * 1024, "main-package budget exceeded: %d" % total)


if __name__ == "__main__":
    unittest.main()
