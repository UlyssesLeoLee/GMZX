#!/usr/bin/env python3
"""Dependency-free WebSocket handshake and real two-player room integration test."""
from __future__ import annotations
import argparse
import base64
import hashlib
import json
import os
import socket
import struct
import time
import urllib.request

# Hard self-imposed budget: the runner wraps this script in `timeout 180s`,
# so fail loudly before that instead of silently skipping any scenario.
# The slowest scenario is the 90s full-team-forfeit settlement.
DEADLINE_SECONDS = 170
_DEADLINE = None

def check_deadline():
    if _DEADLINE is not None and time.monotonic() >= _DEADLINE:
        raise TimeoutError("E2E 总时限 %ds 已耗尽：明确失败，不跳过" % DEADLINE_SECONDS)

class Client:
    def __init__(self, port: int):
        self.s = socket.create_connection(("127.0.0.1", port), timeout=5)
        self.s.settimeout(8)
        key = base64.b64encode(os.urandom(16)).decode()
        request = (
            "GET /ws HTTP/1.1\r\nHost: 127.0.0.1:%d\r\n"
            "Upgrade: websocket\r\nConnection: Upgrade\r\n"
            "Sec-WebSocket-Version: 13\r\nSec-WebSocket-Key: %s\r\n\r\n"
            % (port, key)
        )
        self.s.sendall(request.encode("ascii"))
        self.reader = self.s.makefile("rb")
        status = self.reader.readline().decode()
        assert "101" in status, status
        headers = {}
        while True:
            line = self.reader.readline().decode("latin-1").strip()
            if not line:
                break
            k, _, v = line.partition(":")
            headers[k.lower()] = v.strip()
        expected = base64.b64encode(hashlib.sha1(
            (key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode()
        ).digest()).decode()
        assert headers.get("sec-websocket-accept") == expected
    def _send_frame(self, opcode: int, data: bytes):
        """Send one masked client frame with the given opcode and raw payload."""
        mask = os.urandom(4)
        header = bytearray([opcode])
        if len(data) < 126:
            header.append(len(data) | 0x80)
        elif len(data) <= 65535:
            header.extend((0xFE, *struct.pack("!H", len(data))))
        else:
            header.append(0xFF)
            header.extend(struct.pack("!Q", len(data)))
        header.extend(mask)
        self.s.sendall(bytes(header) + bytes(v ^ mask[i % 4]
                            for i, v in enumerate(data)))
    def send(self, payload: dict):
        self._send_frame(0x81, json.dumps(payload, ensure_ascii=False).encode())
    def send_text(self, text: str):
        """Send an arbitrary (possibly malformed) UTF-8 text frame."""
        self._send_frame(0x81, text.encode("utf-8"))
    def send_binary(self, data=b'ignored'):
        assert len(data) < 126
        self._send_frame(0x82, data)
    def recv(self):
        first, second = self.reader.read(2)
        opcode = first & 0x0F
        n = second & 0x7F
        if n == 126:
            n = struct.unpack("!H", self.reader.read(2))[0]
        elif n == 127:
            n = struct.unpack("!Q", self.reader.read(8))[0]
        if second & 0x80:
            mask = self.reader.read(4)
            body = bytes(x ^ mask[i % 4]
                         for i, x in enumerate(self.reader.read(n)))
        else:
            body = self.reader.read(n)
        if opcode == 8:
            raise ConnectionError("server closed connection")
        if opcode != 1:
            return {}
        return json.loads(body)
    def until(self, typ: str, cond=lambda p: True, timeout=7):
        check_deadline()
        if _DEADLINE is not None:
            timeout = min(timeout, max(0.05, _DEADLINE - time.monotonic()))
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            check_deadline()
            packet = self.recv()
            if packet.get("type") == "error":
                raise AssertionError("unexpected server error: " + str(packet))
            if packet.get("type") == typ and cond(packet):
                return packet
        raise TimeoutError(typ)
    def close(self):
        try:
            self.s.sendall(bytes([0x88, 0x80, 0, 0, 0, 0]))
        except OSError:
            pass
        self.reader.close()
        self.s.close()

def resume_client(port, seat, name, hero):
    """用服务器在 welcome 中签发的令牌，在同一房间恢复原 player_id。"""
    check_deadline()
    client = Client(port)
    client.send({"type": "join", "room": seat["room"], "name": name,
                 "hero": hero, "resume_token": seat["token"]})
    w = client.until("welcome")
    assert w["player_id"] == seat["id"], w
    assert w["resume_token"] == seat["token"], w
    assert w["team"] == seat["team"] and w["slot"] == seat["slot"], w
    assert w["room"] == seat["room"], w
    return client, w

def scenario_reconnect_and_outage(port):
    """六客户端真实开局；单人断线重连；短暂全队断线不触发立即弃权。"""
    check_deadline()
    clients = [Client(port) for _ in range(6)]
    seats = []
    try:
        for index, client in enumerate(clients):
            hero = "lyra" if index % 2 == 0 else "guardian"
            name = "重连测试%d" % index
            client.send({"type": "join", "room": "quick", "name": name,
                         "hero": hero, "resume_token": None})
            w = client.until("welcome")
            seats.append({"index": index, "id": w["player_id"],
                          "token": w["resume_token"], "room": w["room"],
                          "team": w["team"], "slot": w["slot"],
                          "client": client, "name": name, "hero": hero})
        assert len({s["room"] for s in seats}) == 1, seats
        assert sorted(s["team"] for s in seats) == ["blue"]*3+["red"]*3
        for seat in seats:
            seat["client"].send({"type": "ready", "seq": 1})
        for seat in seats:
            seat["client"].until("frame", lambda p: p["data"]["phase"] == "fighting")
        print("PASS: 六客户端快速房间开局，3v3 全员准备后进入战斗")

        victim, peer = seats[0], seats[1]
        # 敌方英雄真实坐标只从敌方自己的权威帧采集，用于隐藏信息交叉校验。
        enemy_positions = {}
        for seat in seats:
            if seat["team"] != "red":
                continue
            me = seat["client"].until("frame")["data"]["me"]
            enemy_positions[me["id"]] = (me["pos"]["x"], me["pos"]["y"])
        old_facing = victim["client"].until("frame")["data"]["me"]["facing"]
        base_tick = peer["client"].until("frame")["data"]["tick"]
        victim["client"].close()
        time.sleep(.4)
        # 断线期间其他客户端仍收到权威帧，在线人数降为 5。
        observed = []
        end = time.monotonic() + 5
        while time.monotonic() < end:
            check_deadline()
            frame = peer["client"].until("frame", timeout=2)
            observed.append(frame)
            if (frame["data"]["players_connected"] == 5 and
                    frame["data"]["tick"] >= base_tick + 10):
                break
        offline = [f for f in observed if f["data"]["players_connected"] == 5]
        assert offline, observed[-1]
        assert offline[-1]["data"]["tick"] >= base_tick + 10, offline[-1]
        assert all(f["data"]["phase"] == "fighting" for f in offline)
        print("PASS: 对局中断线，其余客户端持续收到 5 人在线的权威帧")

        revived, welcome = resume_client(port, victim, victim["name"], victim["hero"])
        seats[0]["client"] = revived
        clients[0] = revived
        snap = revived.until("frame")
        assert snap["data"]["me"]["id"] == victim["id"]
        assert snap["data"]["enemies"] == [], snap["data"]["enemies"]
        for seen in snap["data"]["enemies"]:
            assert seen["id"] not in enemy_positions
            assert (seen["pos"]["x"], seen["pos"]["y"]) not in set(enemy_positions.values())
        # 恢复后指令仍被接受，并反映在自己的权威状态帧上。
        revived.send({"type": "rotate", "seq": welcome["last_seq"] + 1, "steps": 1})
        moved = revived.until("frame",
            lambda p: p["data"]["me"]["facing"] != old_facing, timeout=5)
        assert moved["data"]["me"]["id"] == victim["id"]
        peer["client"].until("frame",
            lambda p: p["data"]["players_connected"] == 6, timeout=5)
        print("PASS: 同房间同令牌恢复身份，指令生效，快照无未侦测敌军坐标")

        # 有对手在线时，蓝队短暂全队断线不得立即结束比赛。
        blues = [s for s in seats if s["team"] == "blue"]
        reds = [s for s in seats if s["team"] == "red"]
        for seat in blues:
            seat["client"].close()
        time.sleep(.4)
        base = reds[0]["client"].until("frame")["data"]["tick"]
        outage = []
        end = time.monotonic() + 4
        while time.monotonic() < end:
            check_deadline()
            frame = reds[0]["client"].until("frame", timeout=2)
            outage.append(frame)
            if (frame["data"]["players_connected"] == 3 and
                    frame["data"]["tick"] >= base + 20):
                break
        offline = [f for f in outage if f["data"]["players_connected"] == 3]
        assert offline, outage[-1]
        assert offline[-1]["data"]["tick"] >= base + 20, offline[-1]
        assert all(f["data"]["phase"] == "fighting" and
                   f["data"]["finish_reason"] is None for f in offline), offline[-1]
        for seat in reds[1:]:
            frame = seat["client"].until("frame", timeout=2)
            assert frame["data"]["phase"] == "fighting"
            assert frame["data"]["finish_reason"] is None
        print("PASS: 对手在线时蓝队短暂全队断线未立即结束比赛"
              "（90s 全队弃权由 Rust UT disconnected_entire_team_forfeits_after_90_seconds_not_before 覆盖）")

        for seat in blues:
            resumed, _ = resume_client(port, seat, seat["name"], seat["hero"])
            seats[seat["index"]]["client"] = resumed
            clients[seat["index"]] = resumed
        reds[0]["client"].until("frame",
            lambda p: p["data"]["players_connected"] == 6, timeout=5)
        assert reds[0]["client"].until("frame")["data"]["phase"] == "fighting"
        print("PASS: 全队恢复后比赛继续，6 人在线")
    finally:
        for client in clients:
            try:
                client.close()
            except OSError:
                pass

def scenario_replay_and_fake_target(port):
    """重放已消费 seq 并改变指令必须被拒；未侦测敌人时伪造 target_id 不得成为免费雷达。"""
    check_deadline()
    a = Client(port)
    b = Client(port)
    try:
        a.send({"type": "join", "room": "replay-fake", "name": "重放甲",
                "hero": "lyra", "resume_token": None})
        wa = a.until("welcome")
        b.send({"type": "join", "room": "replay-fake", "name": "重放乙",
                "hero": "guardian", "resume_token": None})
        wb = b.until("welcome")
        assert wa["team"] != wb["team"], (wa, wb)
        a.send({"type": "ready", "seq": 1})
        b.send({"type": "ready", "seq": 1})
        a.until("frame", lambda p: p["data"]["phase"] == "fighting", timeout=8)
        b.until("frame", lambda p: p["data"]["phase"] == "fighting", timeout=8)

        # --- 重放：消费 seq=2 后，用同一个 seq 发送不同指令 ---
        before = a.until("frame")["data"]["me"]["facing"]
        a.send({"type": "rotate", "seq": 2, "steps": 1})
        changed = a.until("frame", lambda p: p["data"]["me"]["facing"] != before,
                          timeout=5)["data"]["me"]["facing"]
        assert changed != before, (before, changed)
        a.send({"type": "attack", "seq": 2})  # 同一 seq，换成攻击指令
        err = None
        end = time.monotonic() + 5
        while time.monotonic() < end and err is None:
            check_deadline()
            packet = a.recv()
            if packet.get("type") == "error":
                err = packet
        assert err and ("重复" in err["message"] or "过期" in err["message"]), err
        assert a.until("frame", timeout=5)["data"]["me"]["facing"] == changed, \
            "重放指令篡改了权威朝向状态"
        print("PASS: 重放已消费 seq 并改变指令被拒绝，权威朝向状态未被篡改")

        # --- 伪造目标：双方远距、未侦测敌人 ---
        if wa["team"] == "blue":
            attacker, victim, victim_id = a, b, wb["player_id"]
        else:
            attacker, victim, victim_id = b, a, wa["player_id"]
        pre = attacker.until("frame")["data"]
        assert pre["enemies"] == [], "前置条件失败：已提前侦测到敌人"
        victim_hp = victim.until("frame")["data"]["me"]["hp"]
        attacker.send({"type": "attack", "seq": 3, "target_id": victim_id})
        miss = attacker.until("event", lambda p: p["data"]["cue"] == "miss",
                              timeout=5)
        assert "锁定目标不在合法攻击范围" in miss["data"]["text"], miss
        seen = attacker.until("frame")["data"]
        assert all(e["id"] != victim_id for e in seen["enemies"]), \
            "伪造 target_id 泄漏了敌人坐标（免费雷达）"
        assert victim.until("frame")["data"]["me"]["hp"] == victim_hp, \
            "伪造 target_id 改变了目标的权威血量"
        print("PASS: 伪造 target_id 被判 miss，无免费雷达且目标权威血量不变")
    finally:
        for client in (a, b):
            try:
                client.close()
            except OSError:
                pass


def scenario_adversarial_frames(port):
    """malformed JSON / Binary 帧突发被拒绝或限流，且服务不崩溃。"""
    check_deadline()
    # 1) malformed JSON 突发：解析失败必须被明确拒绝。
    bad = Client(port)
    try:
        bad.send({"type": "join", "room": "malformed-json", "name": "畸形帧",
                  "hero": "lyra", "resume_token": None})
        bad.until("welcome")
        for _ in range(30):  # 突发：截断的非法 JSON
            bad.send_text('{"type": "scan", "seq": ')
        rejected = False
        end = time.monotonic() + 6
        while time.monotonic() < end and not rejected:
            check_deadline()
            packet = bad.recv()
            if (packet.get("type") == "error" and
                    "解析失败" in packet.get("message", "")):
                rejected = True
        assert rejected, "malformed JSON 突发未被服务器拒绝"
        print("PASS: malformed JSON 突发被服务器明确拒绝")
    finally:
        try:
            bad.close()
        except OSError:
            pass

    # 2) Binary 帧突发：超过每连接 24/s 预算，必须触发限流/拒绝。
    flood = Client(port)
    try:
        flood.send({"type": "join", "room": "binary-flood", "name": "二进制洪泛",
                    "hero": "guardian", "resume_token": None})
        flood.until("welcome")
        for _ in range(30):
            flood.send_binary(b'\x01\x02\x03')
        limited = False
        end = time.monotonic() + 6
        while time.monotonic() < end and not limited:
            check_deadline()
            try:
                packet = flood.recv()
            except (ConnectionError, OSError):
                limited = True  # 过量滥用直接断链，同样是拒绝
                break
            if (packet.get("type") == "error" and
                    "频率过高" in packet.get("message", "")):
                limited = True
        assert limited, "Binary 帧突发绕过了每连接限流"
        print("PASS: Binary 帧突发触发限流/拒绝")
    finally:
        try:
            flood.close()
        except OSError:
            pass

    # 3) 攻击后服务仍健康：/health 正常且新客户端可加入。
    health = json.load(urllib.request.urlopen(
        "http://127.0.0.1:%d/health" % port, timeout=5))
    assert health["status"] == "ok", health
    probe = Client(port)
    try:
        probe.send({"type": "join", "room": "flood-probe", "name": "存活探针",
                    "hero": "lyra", "resume_token": None})
        probe.until("welcome", timeout=5)
        print("PASS: 帧突发后服务健康且新连接可正常加入")
    finally:
        probe.close()


def scenario_full_match_to_settlement(port):
    """六客户端 quick 房间完整开局，执行动作后经服务器 90s 全队弃权规则产生胜负/结算。"""
    check_deadline()
    clients = [Client(port) for _ in range(6)]
    seats = []
    try:
        for index, client in enumerate(clients):
            hero = "lyra" if index % 2 == 0 else "guardian"
            client.send({"type": "join", "room": "quick",
                         "name": "结算%d" % index, "hero": hero,
                         "resume_token": None})
            w = client.until("welcome")
            seats.append({"client": client, "id": w["player_id"],
                          "team": w["team"]})
        assert len({s["team"] for s in seats}) == 2, seats
        assert sorted(s["team"] for s in seats) == ["blue"]*3 + ["red"]*3
        for s in seats:
            s["client"].send({"type": "ready", "seq": 1})
        for s in seats:
            s["client"].until("frame", lambda p: p["data"]["phase"] == "fighting",
                              timeout=8)
        # 执行真实动作：全员转向 + 一次声呐探测，确认权威状态推进。
        for s in seats:
            s["client"].send({"type": "rotate", "seq": 2, "steps": 1})
        seats[0]["client"].send({"type": "scan", "seq": 3})
        seats[0]["client"].until("echoes", timeout=5)
        started = seats[0]["client"].until("frame",
            lambda p: p["data"]["tick"] >= 10, timeout=5)
        assert started["data"]["phase"] == "fighting"
        print("PASS: 六客户端 quick 房间 ready 开局并执行真实动作")

        # 服务器既有规则加速：蓝队全部断线、红队保持在线，等待 90s 全队弃权结算。
        blues = [s for s in seats if s["team"] == "blue"]
        reds = [s for s in seats if s["team"] == "red"]
        for s in blues:
            s["client"].close()
        still = reds[0]["client"].until("frame", timeout=5)
        assert still["data"]["phase"] == "fighting", "短暂断线不应立即结算"
        settled = None
        end = time.monotonic() + 110
        while time.monotonic() < end:
            check_deadline()
            frame = reds[0]["client"].until("frame", timeout=6)
            if frame["data"]["phase"] == "finished":
                settled = frame
                break
        assert settled is not None, "全队断线 90s 后未产生结算"
        data = settled["data"]
        assert data["finish_reason"] == "forfeit", data
        assert data["winner"] == "red", data
        assert data["scoreboard"], "结算缺少 scoreboard"
        assert all({"id", "name", "team", "hero", "kills", "deaths"} <= set(row)
                   for row in data["scoreboard"]), data["scoreboard"]
        for s in reds[1:]:
            sf = s["client"].until("frame",
                lambda p: p["data"]["phase"] == "finished", timeout=8)
            assert sf["data"]["winner"] == "red" and \
                   sf["data"]["finish_reason"] == "forfeit", sf
        print("PASS: 六客户端完整对局产生 winner=red、finish_reason=forfeit 与结算字段")
    finally:
        for client in clients:
            try:
                client.close()
            except OSError:
                pass


def scenario_wire_field_contract(port):
    """R1-06: every live WS packet obeys the cross-engine outbound allowlist."""
    import pathlib
    check_deadline()
    contract = json.loads(pathlib.Path(__file__).with_name(
        "wire_contract.json").read_text(encoding="utf-8"))
    hidden = ("secret", "next_move", "next_attack", "next_scan",
              "next_ping", "revive_at", "disconnected_at", "hidden_")

    def assert_keys(obj, expected, label):
        assert set(obj) == set(expected), (label, sorted(obj), sorted(expected))

    def check_frame(data):
        assert_keys(data, contract["frame"], "frame")
        assert_keys(data["me"], contract["player"], "frame.me")
        assert_keys(data["altar"], contract["point"], "frame.altar")
        for key, fields in (("allies", "player"), ("enemies", "last_seen"),
                            ("units", "unit"), ("scoreboard", "score")):
            for row in data[key]:
                assert_keys(row, contract[fields], "frame." + key)
                if "pos" in row:
                    assert_keys(row["pos"], contract["point"], "frame." + key + ".pos")

    a = Client(port)
    b = Client(port)
    try:
        a.send({"type": "join", "room": "wire-contract", "name": "契约甲",
                "hero": "lyra", "resume_token": None})
        wa = a.until("welcome")
        assert_keys(wa, contract["welcome"], "welcome")
        b.send({"type": "join", "room": "wire-contract", "name": "契约乙",
                "hero": "guardian", "resume_token": None})
        wb = b.until("welcome")
        assert_keys(wb, contract["welcome"], "welcome")
        a.send({"type": "ready", "seq": 1})
        b.send({"type": "ready", "seq": 1})
        for c in (a, b):
            c.until("frame", lambda p: p["data"]["phase"] == "fighting")
        a.send({"type": "scan", "seq": 2})
        a.send({"type": "ping", "seq": 3, "call": "help"})
        a.send({"type": "rotate", "seq": 4, "steps": 1})
        a.send({"type": "attack", "seq": 5})
        counts = {"frame": 0, "event": 0, "echoes": 0}
        end = time.monotonic() + 5
        while time.monotonic() < end and (counts["frame"] < 5 or
                                          counts["event"] < 2 or counts["echoes"] < 1):
            check_deadline()
            packet = a.recv()
            typ = packet.get("type")
            if typ == "frame":
                check_frame(packet["data"])
            elif typ == "event":
                assert_keys(packet["data"], contract["event"], "event")
            elif typ == "echoes":
                assert_keys(packet, {"type", "seq", "returns"}, "echoes")
                for row in packet["returns"]:
                    assert_keys(row, contract["echo"], "echoes.returns")
            elif typ == "error":
                assert_keys(packet, contract["error"], "error")
            else:
                raise AssertionError("unexpected packet type: " + str(typ))
            raw = json.dumps(packet, ensure_ascii=False)
            for token in hidden:
                assert token not in raw, "internal field exposed: " + token
            if typ in counts:
                counts[typ] += 1
        assert counts["frame"] >= 5 and counts["event"] >= 2 and counts["echoes"] >= 1, counts
        print("PASS: live WS frame/event/echoes strictly match the shared field allowlist")
    finally:
        for c in (a, b):
            try:
                c.close()
            except OSError:
                pass


def main(port):
    global _DEADLINE
    _DEADLINE = time.monotonic() + DEADLINE_SECONDS
    health = json.load(urllib.request.urlopen(
        "http://127.0.0.1:%d/health" % port, timeout=5))
    assert health["status"] == "ok"
    a = Client(port)
    b = Client(port)
    try:
        a.send({"type": "join", "name": "测试甲", "room": "integration-42",
                "hero": "lyra", "resume_token": None})
        w1 = a.until("welcome")
        b.send({"type": "join", "name": "测试乙", "room": "integration-42",
                "hero": "guardian", "resume_token": None})
        w2 = b.until("welcome")
        assert w1["team"] != w2["team"]
        assert w1["player_id"] != w2["player_id"]
        f = a.until("frame")
        assert f["data"]["enemies"] == [], "live enemy positions leaked without scan"
        a.send({"type": "ready", "seq": 1})
        b.send({"type": "ready", "seq": 1})
        a.until("frame", lambda p: p["data"]["phase"] == "fighting")
        b.until("frame", lambda p: p["data"]["phase"] == "fighting")
        # Turn into an empty forward scan. Empty returns must still be acknowledged.
        for seq in (2, 3, 4):
            a.send({"type": "rotate", "seq": seq, "steps": -1})
        a.send({"type": "scan", "seq": 5})
        empty = a.until("echoes")
        assert empty["seq"] == 5
        assert empty["returns"] == [], "empty sonar must be an explicit acknowledgment"
        # Same seq is not replayable, even though message type differs.
        a.send({"type": "attack", "seq": 5})
        err = None
        for _ in range(8):
            check_deadline()
            p = a.recv()
            if p.get("type") == "error":
                err = p
                break
        assert err and ("重复" in err["message"]), err
        old_id = w1["player_id"]
        token = w1["resume_token"]
        a.close()
        time.sleep(.4)
        a2 = Client(port)
        try:
            a2.send({"type": "join", "name": "测试甲", "room": "integration-42",
                     "hero": "lyra", "resume_token": token})
            new = a2.until("welcome")
            assert new["player_id"] == old_id
            assert new["resume_token"] == token
            assert new["last_seq"] >= 5
            a2.until("frame")
        finally:
            a2.close()
        # Full six-player queue is a separate match, never starts prematurely.
        quick = [Client(port) for _ in range(6)]
        try:
            joins = []
            for index, client in enumerate(quick):
                client.send({"type": "join", "room": "quick",
                    "name": "快速玩家"+str(index), "hero": "lyra",
                    "resume_token": None})
                joins.append(client.until("welcome"))
            assert len({item["room"] for item in joins}) == 1, joins
            assert joins[0]["room"].startswith("quick-"), joins
            assert sorted(x["team"] for x in joins) == ["blue"]*3+["red"]*3
            for client in quick[:-1]:
                client.send({"type": "ready", "seq": 1})
            waiting = quick[0].until("frame",lambda p:p["data"]["ready_count"]==5)
            assert waiting["data"]["phase"] == "waiting"
            assert waiting["data"]["required_players"] == 6
            quick[-1].send({"type": "ready", "seq": 1})
            for client in quick:
                client.until("frame",lambda p:p["data"]["phase"]=="fighting")
            quick[0].send({"type": "scan", "seq": 2})
            quick[0].until("echoes")
            print("PASS: actual six-player quick queue, two teams, all-ready gate, battle sonar")
        finally:
            for client in quick:
                try:
                    client.close()
                except OSError:
                    pass
        # WBS-07: real cross-client disconnect / resume / bounded team outage.
        scenario_reconnect_and_outage(port)
        # Solo practice is a real 3v3 with five deterministic server AI seats.
        practice=Client(port)
        try:
            practice.send({"type":"join","room":"practice",
                "name":"练习真人","hero":"harmonia","resume_token":None})
            welcome=practice.until("welcome")
            assert welcome["room"].startswith("practice-"), welcome
            waiting=practice.until("frame",
                lambda packet: packet["data"]["ready_count"]==5)
            data=waiting["data"]
            assert data["required_players"]==6
            assert data["players_connected"]==1
            assert len(data["allies"])==2
            assert all(p["bot"] for p in data["allies"])
            assert data["enemies"]==[], "AI enemy coordinates must not leak"
            initial={x["id"]:(x["pos"]["x"],x["pos"]["y"])
                     for x in data["allies"]}
            practice.send({"type":"ready","seq":1})
            started=practice.until("frame",
                lambda packet: packet["data"]["phase"]=="fighting")
            moved=practice.until("frame",
                lambda packet: packet["data"]["tick"]>=25 and
                any((p["pos"]["x"],p["pos"]["y"])!=initial[p["id"]]
                    for p in packet["data"]["allies"]),timeout=8)
            assert moved["data"]["players_connected"]==1
            practice.send({"type":"scan","seq":2})
            practice.until("echoes")
            print("PASS: solo practice is a real match with 5 autonomous AI and hidden opponents")
        finally:
            practice.close()
        # Malformed command types must count against the socket's rate budget.
        malicious=Client(port)
        try:
            malicious.send({"type":"join","room":"malformed-test",
                "name":"恶意客户端","hero":"lyra","resume_token":None})
            malicious.until("welcome")
            for i in range(27):
                malicious.send({"type":"__not_a_valid_command__","seq":i+1})
            throttled=False
            for _ in range(60):
                check_deadline()
                message=malicious.recv()
                if message.get("type")=="error" and "频率过高" in message.get("message",""):
                    throttled=True
                    break
            assert throttled,"invalid protocol messages bypassed socket rate limit"
        finally:
            malicious.close()
        binary=Client(port)
        try:
            binary.send({"type":"join","room":"binary-limit",
                "name":"二进制攻击","hero":"lyra","resume_token":None})
            binary.until("welcome")
            for _ in range(27):
                binary.send_binary(b'abuse')
            limited=False
            for _ in range(45):
                check_deadline()
                message=binary.recv()
                if message.get("type")=="error" and "频率过高" in message.get("message",""):
                    limited=True
                    break
            assert limited,"binary frames bypassed per-socket throttle"
        finally:
            binary.close()
        print("PASS: rejected-sequence replay, invalid-protocol throttling, reconnect and 6-player match")
        # WBS-26: 对抗式 E2E —— 重放、伪造目标、畸形帧突发、完整对局结算。
        scenario_wire_field_contract(port)
        scenario_replay_and_fake_target(port)
        scenario_adversarial_frames(port)
        scenario_full_match_to_settlement(port)
        print("PASS: WebSocket handshake, teams, ready, battle, sonar, replay rejection, reconnect")
    finally:
        try:
            b.close()
        except OSError:
            pass

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=34011)
    args = parser.parse_args()
    main(args.port)
