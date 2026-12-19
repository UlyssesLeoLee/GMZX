#!/usr/bin/env python3
"""Static native-project checks for the WeChat mini-program under minigame/.

These mirror the documented native-project constraints. They are not a
substitute for the WorkBuddy native validator or a real device compile.
"""
from __future__ import annotations

import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
APP = ROOT / "minigame"


class NativeProjectTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app_json = json.loads((APP / "app.json").read_text(encoding="utf-8"))
        cls.project = json.loads((APP / "project.config.json").read_text(encoding="utf-8"))

    def test_strict_json_for_all_configs(self) -> None:
        for path in APP.rglob("*.json"):
            if "node_modules" in path.parts or ".workbuddy" in path.parts:
                continue
            text = path.read_text(encoding="utf-8")
            self.assertNotIn("//", text.replace("http://", "").replace("https://", ""), str(path))
            json.loads(text)

    def test_pages_non_empty_with_complete_files(self) -> None:
        pages = self.app_json.get("pages", [])
        self.assertTrue(pages)
        self.assertEqual(pages[0], "pages/index/index")
        for page in pages:
            for ext in (".wxml", ".js", ".wxss", ".json"):
                self.assertTrue((APP / (page + ext)).is_file(), page + ext)

    def test_lazy_code_loading_and_no_fixed_lib_version(self) -> None:
        self.assertEqual(self.app_json.get("lazyCodeLoading"), "requiredComponents")
        self.assertNotIn("libVersion", self.project)
        self.assertEqual(self.project.get("compileType"), "miniprogram")

    def test_miniprogram_root_contains_app_json(self) -> None:
        root = self.project.get("miniprogramRoot", "./")
        self.assertTrue((APP / root / "app.json").is_file())

    def test_local_js_requires_resolve(self) -> None:
        pattern = re.compile(r"require\(['\"]([^'\"]+)['\"]\)")
        for path in APP.rglob("*.js"):
            if "node_modules" in path.parts:
                continue
            for target in pattern.findall(path.read_text(encoding="utf-8")):
                if not target.startswith("."):
                    self.assertTrue((APP / "node_modules" / target).is_dir(), target)
                    continue
                resolved = (path.parent / target).resolve()
                self.assertTrue(
                    resolved.is_file() or (path.parent / (target + ".js")).is_file(),
                    "%s -> %s" % (path.name, target),
                )

    def test_no_browser_apis_in_wxml_or_js(self) -> None:
        forbidden = ["document.", "window.", "localStorage", "fetch(", "React", "<div", "<span", "<p>", "<a "]
        for path in list(APP.rglob("*.wxml")) + list(APP.rglob("*.js")):
            if "node_modules" in path.parts:
                continue
            text = path.read_text(encoding="utf-8")
            for token in forbidden:
                self.assertNotIn(token, text, "%s contains %s" % (path.name, token))

    def test_wxml_has_no_unsupported_expressions(self) -> None:
        for path in APP.rglob("*.wxml"):
            text = path.read_text(encoding="utf-8")
            self.assertNotIn("?.", text, str(path))
            self.assertNotIn("??", text, str(path))
            self.assertNotIn("=>", text, str(path))

    def test_wxss_avoids_local_background_image(self) -> None:
        for path in APP.rglob("*.wxss"):
            self.assertNotIn("background-image", path.read_text(encoding="utf-8"), str(path))

    def test_analytics_init_keeps_placeholder(self) -> None:
        text = (APP / "app.js").read_text(encoding="utf-8")
        self.assertIn("__WORKBUDDY_APPLICATION_ID__", text)
        self.assertIn("require('@tencent-ai/workbuddy-analytics')", text)
        self.assertTrue((APP / "node_modules" / "@tencent-ai" / "workbuddy-analytics").is_dir())

    def test_accessibility_labels_present(self) -> None:
        for name in ("index", "battle", "gallery"):
            wxml = (APP / "pages" / name / (name + ".wxml")).read_text(encoding="utf-8")
            self.assertIn("aria-label", wxml, name)

    def test_gateway_url_is_not_hardcoded(self) -> None:
        for path in APP.rglob("*.js"):
            if "node_modules" in path.parts:
                continue
            self.assertNotIn("ws://127.0.0.1", path.read_text(encoding="utf-8"), str(path))

    def test_wss_gate_is_documented_in_client(self) -> None:
        wxml = (APP / "pages" / "index" / "index.wxml").read_text(encoding="utf-8")
        self.assertIn("wss://", wxml)
        self.assertIn("合法域名", wxml)


if __name__ == "__main__":
    unittest.main()
