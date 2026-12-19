#!/usr/bin/env python3
"""Static guards for the WeChat CloudRun deployment assets.

These check on-disk consistency only: they do not build the container, call
wx.cloud.connectContainer or deploy anything to the WeChat console.
"""
from __future__ import annotations

import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
APP = ROOT / "minigame"
SERVER = ROOT / "server"


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


class CloudRunDeploymentTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.config = json.loads(read(SERVER / "container.config.json"))
        cls.dockerfile = read(SERVER / "Dockerfile")
        cls.server = read(SERVER / "src" / "bin" / "server.rs")
        cls.net = read(APP / "utils" / "net.js")
        cls.app = read(APP / "app.js")
        cls.lobby_js = read(APP / "pages" / "index" / "index.js")
        cls.lobby_wxml = read(APP / "pages" / "index" / "index.wxml")
        cls.battle = read(APP / "pages" / "battle" / "battle.js")
        cls.doc = read(ROOT / "docs" / "cloudrun_deployment.md")
        cls.wbs = read(ROOT / "docs" / "WBS.md")

    def test_container_config_is_strict_and_cloudrun_shaped(self) -> None:
        self.assertIsInstance(self.config.get("containerPort"), int)
        self.assertEqual(self.config["containerPort"], 3000)
        self.assertEqual(self.config.get("dockerfilePath"), "Dockerfile")
        self.assertEqual(self.config.get("buildDir"), "")
        self.assertEqual(self.config.get("customLogs"), "stdout")
        params = self.config.get("envParams", {})
        self.assertEqual(params.get("ECHO_HOST"), "0.0.0.0")
        self.assertEqual(params.get("ECHO_PORT"), str(self.config["containerPort"]))
        self.assertEqual(self.config.get("minNum"), 0)
        self.assertLessEqual(self.config.get("maxNum", 0), 50)

    def test_dockerfile_port_matches_container_port(self) -> None:
        env_port = re.search(r"ENV ECHO_PORT=(\d+)", self.dockerfile)
        expose = re.search(r"EXPOSE (\d+)", self.dockerfile)
        self.assertIsNotNone(env_port)
        self.assertIsNotNone(expose)
        self.assertEqual(int(env_port.group(1)), self.config["containerPort"])
        self.assertEqual(int(expose.group(1)), self.config["containerPort"])
        self.assertIn("ENV ECHO_HOST=0.0.0.0", self.dockerfile)
        self.assertIn("COPY Cargo.toml Cargo.lock ./", self.dockerfile)
        self.assertIn("cargo build --release --locked", self.dockerfile)
        self.assertTrue((SERVER / "Cargo.lock").is_file())
        self.assertTrue((SERVER / ".dockerignore").is_file())

    def test_server_accepts_platform_port_and_private_link_headers(self) -> None:
        self.assertIn("fn resolve_port(", self.server)
        self.assertIn('std::env::var("PORT")', self.server)
        self.assertIn("fn wx_private_link(", self.server)
        self.assertIn('"x-wx-source"', self.server)
        self.assertIn('"x-wx-openid"', self.server)
        self.assertIn('route("/ws"', self.server)
        self.assertIn('route("/health"', self.server)

    def test_transport_layer_supports_cloudrun_and_wss_fallback(self) -> None:
        self.assertIn("wx.cloud.connectContainer", self.net)
        self.assertIn("config: { env: cloud.env }", self.net)
        self.assertIn("service: cloud.service", self.net)
        self.assertIn("path: cloud.path", self.net)
        self.assertIn("res.socketTask", self.net)
        self.assertIn("wx.connectSocket", self.net)
        self.assertIn("normalizeCloud", self.net)
        self.assertIn("transport === 'cloudrun'", self.net)
        self.assertIn("DEFAULT_CLOUD = { service: 'echo-front', path: '/ws' }", self.net)
        self.assertNotIn("success: function", self.net)

    def test_app_initializes_wx_cloud(self) -> None:
        self.assertIn("wx.cloud.init({ traceUser: true })", self.app)
        self.assertIn("transport: 'cloudrun'", self.app)
        self.assertIn("__WORKBUDDY_APPLICATION_ID__", self.app)

    def test_lobby_and_battle_wire_cloud_parameters(self) -> None:
        self.assertIn("net.normalizeCloud(", self.lobby_js)
        self.assertIn("echo_cloud_env", self.lobby_js)
        self.assertIn("transport=cloudrun", self.lobby_js)
        self.assertIn("chooseTransport", self.lobby_js)
        self.assertIn("mode === 'cloudrun'", self.lobby_wxml)
        self.assertIn('data-field="cloudEnv"', self.lobby_wxml)
        self.assertIn("wss://", self.lobby_wxml)
        self.assertIn("合法域名", self.lobby_wxml)
        self.assertIn("options.transport", self.battle)
        self.assertIn("cloud: cloud", self.battle)
        self.assertIn("transport: transport", self.battle)

    def test_deployment_doc_and_wbs_entry_exist(self) -> None:
        for token in ("connectContainer", "containerPort", "环境 ID", "APP 备案", "新建版本", "分配流量"):
            self.assertIn(token, self.doc, token)
        self.assertIn("WBS-35", self.wbs)

    def test_single_source_cloud_config_is_wired(self) -> None:
        config = read(APP / "utils" / "cloud_config.js")
        self.assertIn("module.exports", config)
        self.assertRegex(config, r"env: '[^']*'")
        self.assertIn("service: 'echo-front'", config)
        self.assertIn("path: '/ws'", config)
        self.assertIn("utils/cloud_config.js", self.app)
        self.assertIn("cloudConfig.env", self.app)
        self.assertIn("utils/cloud_config.js", self.lobby_js)
        self.assertIn("readStorage('echo_cloud_env', cloudConfig.env)", self.lobby_js)

    def test_cli_deploy_script_is_complete_and_safe(self) -> None:
        script = read(ROOT / "tools" / "cloudrun_deploy.py")
        for token in ("wxcloud login", "env:list", "service:create", "run:deploy",
                      "--releaseType=FULL", "--noConfirm",
                      "--containerPort=", "--serviceName=",
                      "make_upload_zip", "WXCLOUD_PRIVATE_KEY", "def redact(",
                      "--check", "--dry-run"):
            self.assertIn(token, script, token)
        # credentials must never be persisted by the script
        self.assertNotIn("write_text(key", script)
        self.assertIn("dist/", read(ROOT / ".gitignore"))
        for token in ("wxcloud run:deploy", "--releaseType", "cloud_config.js",
                      "CLI 密钥", "npm install -g @wxcloud/cli"):
            self.assertIn(token, self.doc, token)


if __name__ == "__main__":
    unittest.main()
