#!/usr/bin/env python3
"""Cross-engine outbound field contract guards (R1-06).

The shared wire contract is checked against the Rust gateway projection,
the mini-program contract, the Flutter contract, and the fields actually
consumed by the mini-program battle renderer.
"""
from __future__ import annotations
import json
import re
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONTRACT = json.loads((ROOT / "tools" / "wire_contract.json").read_text(encoding="utf-8"))

RUST_TO_CONTRACT = {
    "FRAME_FIELDS": "frame",
    "PLAYER_FIELDS": "player",
    "UNIT_FIELDS": "unit",
    "LAST_SEEN_FIELDS": "last_seen",
    "SCORE_FIELDS": "score",
    "EVENT_FIELDS": "event",
    "ECHO_FIELDS": "echo",
}
DART_TO_CONTRACT = {
    "frameFields": "frame",
    "playerFields": "player",
    "unitFields": "unit",
    "lastSeenFields": "last_seen",
    "scoreFields": "score",
    "eventFields": "event",
    "echoFields": "echo",
    "welcomeFields": "welcome",
    "pointFields": "point",
    "errorFields": "error",
}


def rust_fields(source: str, name: str) -> list[str]:
    match = re.search(rf"pub const {name}: &\[&str\] = &\[(.*?)\];", source, re.S)
    assert match, f"missing Rust allowlist {name}"
    return re.findall(r'"([a-z_]+)"', match.group(1))


def dart_fields(source: str, name: str) -> list[str]:
    match = re.search(rf"const List<String> {name} = \[(.*?)\];", source, re.S)
    assert match, f"missing Dart allowlist {name}"
    return re.findall(r"'([a-z_]+)'", match.group(1))


def run_node(script: str) -> str:
    result = subprocess.run(
        ["node", "-e", script], cwd=ROOT, capture_output=True, text=True, check=False
    )
    assert result.returncode == 0, result.stderr or result.stdout
    return result.stdout.strip()


class FieldContractTest(unittest.TestCase):
    def test_rust_gateway_allowlist_matches_shared_contract(self):
        source = (ROOT / "server" / "src" / "bin" / "server.rs").read_text(encoding="utf-8")
        for name, key in RUST_TO_CONTRACT.items():
            self.assertEqual(rust_fields(source, name), CONTRACT[key], name)
        self.assertIn("outbound::frame(&frame)", source)
        self.assertIn("outbound::event(&event)", source)
        self.assertIn("outbound::echoes(&echoes)", source)

    def test_dart_client_allowlist_matches_shared_contract(self):
        source = (ROOT / "lib" / "online" / "frame_contract.dart").read_text(encoding="utf-8")
        for name, key in DART_TO_CONTRACT.items():
            self.assertEqual(dart_fields(source, name), CONTRACT[key], name)
        battle = (ROOT / "lib" / "online" / "online_battle.dart").read_text(encoding="utf-8")
        self.assertIn("packet=projectPacket(packet);", battle)

    def test_minigame_contract_matches_shared_contract(self):
        script = (
            "const c=require('./minigame/utils/frame_contract.js').CONTRACT;"
            "console.log(JSON.stringify({"
            + ",".join(f'"{k}":c.{k}' for k in CONTRACT if k not in ("protocol",))
            + "}));"
        )
        actual = json.loads(run_node(script))
        self.assertEqual(actual, {k: CONTRACT[k] for k in actual})
        net = (ROOT / "minigame" / "utils" / "net.js").read_text(encoding="utf-8")
        for call in ("contract.projectWelcome", "contract.projectFrame",
                     "contract.projectEvent", "contract.projectEchoes",
                     "contract.projectError"):
            self.assertIn(call, net)

    def test_minigame_projection_drops_unexpected_fields(self):
        script = r"""
const c = require('./minigame/utils/frame_contract.js');
const cst = c.CONTRACT;
const eq = (a, b) => JSON.stringify([...a].sort()) === JSON.stringify([...b].sort());
const skeleton = (fields) => {
  const o = {};
  fields.forEach((k) => { o[k] = null; });
  return o;
};
const frame = skeleton(cst.frame);
frame.tick = 12;
frame.me = skeleton(cst.player);
frame.me.pos = { x: 2, y: 3, z: 99, secret: 'me' };
frame.me.secret = 'token-me';
frame.allies = [skeleton(cst.player)];
frame.enemies = [skeleton(cst.last_seen)];
frame.units = [skeleton(cst.unit)];
frame.scoreboard = [skeleton(cst.score)];
frame.altar = { x: 10, y: 6, secret: 'altar' };
const cleanFrame = c.projectFrame({ ...frame, hidden_enemies: [{ id: 99 }] });
if (!eq(Object.keys(cleanFrame), cst.frame)) throw new Error('frame keys');
if (!eq(Object.keys(cleanFrame.me), cst.player)) throw new Error('player keys');
if (!eq(Object.keys(cleanFrame.me.pos), cst.point)) throw new Error('point keys');
if (!eq(Object.keys(cleanFrame.allies[0]), cst.player)) throw new Error('ally keys');
if (!eq(Object.keys(cleanFrame.enemies[0]), cst.last_seen)) throw new Error('enemy keys');
if (!eq(Object.keys(cleanFrame.units[0]), cst.unit)) throw new Error('unit keys');
if (!eq(Object.keys(cleanFrame.scoreboard[0]), cst.score)) throw new Error('score keys');
if (JSON.stringify(cleanFrame).includes('token') || JSON.stringify(cleanFrame).includes('hidden')) throw new Error('leak');
const echo = c.projectEchoes([{ ...skeleton(cst.echo), secret: 'leak' }])[0];
if (!eq(Object.keys(echo), cst.echo)) throw new Error('echo keys');
const event = c.projectEvent({ ...skeleton(cst.event), secret: 'leak' });
if (!eq(Object.keys(event), cst.event)) throw new Error('event keys');
const welcome = c.projectWelcome({ ...skeleton(cst.welcome), secret: 'leak' });
if (!eq(Object.keys(welcome), cst.welcome)) throw new Error('welcome keys');
console.log('OK');
"""
        self.assertEqual(run_node(script), "OK")

    def test_minigame_renderers_only_read_allowlisted_fields(self):
        checks = [
            ("minigame/pages/battle/battle.js", r"frame\.([a-z_]+)\b", "frame"),
            ("minigame/utils/render.js", r"frame\.([a-z_]+)\b", "frame"),
            ("minigame/pages/battle/battle.js", r"\bme\.([a-z_]+)\b", "player"),
            ("minigame/pages/battle/battle.js", r"\becho\.([a-z_]+)\b", "echo"),
            ("minigame/pages/battle/battle.js", r"\bevent\.([a-z_]+)\b", "event"),
        ]
        for path, pattern, key in checks:
            text = (ROOT / path).read_text(encoding="utf-8")
            for field in set(re.findall(pattern, text)):
                self.assertIn(field, CONTRACT[key], f"{path}: frame.{field}")


if __name__ == "__main__":
    unittest.main()
