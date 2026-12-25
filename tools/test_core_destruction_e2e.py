#!/usr/bin/env python3
"""R3-08: six-client real WebSocket settlement by destroying the enemy core.

Unlike tools/test_ws_gateway.py (which settles via the 90s forfeit rule), this
scenario keeps all six clients online and drives three legal blue-side players
through public objectives: both red towers, then the vulnerable red core.
Every command goes through the real wire protocol with monotonic seq.
"""
from __future__ import annotations
import argparse
import json
import math
import threading
import time
import traceback
import urllib.request
from pathlib import Path

from test_ws_gateway import Client, check_deadline

BUDGET_SECONDS = 150
_deadline = None


def dist(a, b):
    return math.hypot(a["x"] - b["x"], a["y"] - b["y"])


def run_bot(port, seat, lane, stop_event, results, errors):
    """Drive one legal blue-side client using only publicly authorized fields."""
    client = seat["client"]
    seq = 1  # ready used seq=1
    last_tick = -10
    detour = 0
    detour_dir = -1 if lane == "day" else 1
    try:
        while not stop_event.is_set() and time.monotonic() < _deadline:
            check_deadline()
            packet = client.recv()
            typ = packet.get("type")
            if typ == "event":
                ev = packet.get("data", {})
                results["all_events"].append((seat["id"], ev.get("cue"), ev.get("text")))
                if ev.get("cue") in ("tower_down", "victory", "defeat", "base_under_attack"):
                    results["events"].append((seat["id"], ev.get("cue"), ev.get("text")))
                continue
            if typ == "error":
                if "障碍" in packet.get("message", ""):
                    detour = 8  # sidestep a wall or obstacle before retrying
                continue
            if typ != "frame":
                continue
            data = packet["data"]
            if data["phase"] == "finished":
                results["finished"][seat["id"]] = data
                # Victory event is queued with the settlement frame; drain it
                # before exiting so the blue-side P0 cue is actually observed.
                end_events = time.monotonic() + 2
                while time.monotonic() < end_events:
                    pkt = client.recv()
                    if pkt.get("type") != "event":
                        continue
                    ev = pkt["data"]
                    results["all_events"].append((seat["id"], ev.get("cue"), ev.get("text")))
                    if ev.get("cue") in ("victory", "defeat", "tower_down"):
                        results["events"].append((seat["id"], ev.get("cue"), ev.get("text")))
                    if ev.get("cue") == "victory":
                        break
                return
            if data["phase"] != "fighting":
                continue
            tick = data["tick"]
            if tick - last_tick < 4:  # one legal action per 0.2s
                continue
            me = data["me"]
            if me["hp"] <= 0:
                last_tick = tick
                continue
            pos = me["pos"]
            units = data["units"]
            red_towers = [u for u in units if u["team"] == "red" and u["kind"] == "tower_red"]
            red_core = [u for u in units if u["team"] == "red" and u["kind"] == "core"]
            # Core is public but only targetable once both red towers are down.
            if red_towers:
                target = min(red_towers, key=lambda u: dist(pos, u["pos"]))
            elif red_core:
                target = red_core[0]
            else:
                last_tick = tick
                continue
            d = dist(pos, target["pos"])
            if d <= 2.55:
                if data["attack_cooldown"] <= 0.05:
                    seq += 1
                    client.send({"type": "attack", "seq": seq, "target_id": target["id"]})
                    last_tick = tick
                    continue
                for slot, cd in enumerate(data["cooldowns"], start=1):
                    if cd <= 0.05 and (slot == 1 or slot == 3) and d <= 4.5:
                        seq += 1
                        client.send({"type": "skill", "seq": seq, "slot": slot})
                        last_tick = tick
                        break
                continue
            # Waypoints keep both lanes outside the two static wall rectangles.
            channel_y = 3.0 if lane == "day" else 9.0
            if len(red_towers) == 2:
                if pos["x"] < 10.2:
                    wp = {"x": 9.6, "y": channel_y}
                else:
                    wp = {"x": 14.2, "y": channel_y}
            else:
                if pos["x"] < 16.4:
                    wp = {"x": 17.0, "y": channel_y}
                else:
                    wp = {"x": 17.0, "y": 6.0}
            dy = wp["y"] - pos["y"]
            dx = wp["x"] - pos["x"]
            if detour > 0:
                detour -= 1
                seq += 1
                client.send({"type": "move", "seq": seq, "forward": 0,
                             "strafe": detour_dir})
            elif abs(dy) > 0.45 and (abs(dx) < 1.2 or pos["x"] < 10.2):
                seq += 1
                client.send({"type": "move", "seq": seq, "forward": 0,
                             "strafe": 1 if dy > 0 else -1})
            else:
                seq += 1
                client.send({"type": "move", "seq": seq, "forward": 1, "strafe": 0})
            last_tick = tick
    except Exception:  # noqa: BLE001 - surface the full traceback in the parent
        errors.append(traceback.format_exc())
    finally:
        stop_event.set()


def run_scenario(port):
    global _deadline
    _deadline = time.monotonic() + BUDGET_SECONDS
    health = json.load(urllib.request.urlopen(
        "http://127.0.0.1:%d/health" % port, timeout=5))
    assert health["status"] == "ok", health
    clients = [Client(port) for _ in range(6)]
    stop_event = threading.Event()
    results = {"finished": {}, "events": [], "all_events": []}
    errors = []
    threads = []
    try:
        seats = []
        for index, client in enumerate(clients):
            client.send({"type": "join", "room": "quick",
                         "name": "摧毁结算%d" % index,
                         "hero": "lyra" if index % 2 == 0 else "guardian",
                         "resume_token": None})
            w = client.until("welcome")
            seats.append({"client": client, "id": w["player_id"],
                          "team": w["team"], "room": w["room"], "index": index})
        assert sorted(s["team"] for s in seats) == ["blue"] * 3 + ["red"] * 3, seats
        assert len({s["room"] for s in seats}) == 1 and seats[0]["room"].startswith("quick-")
        print("SEATS:", [(s["id"], s["team"]) for s in seats], flush=True)
        for s in seats:
            s["client"].send({"type": "ready", "seq": 1})
        for s in seats:
            s["client"].until("frame", lambda p: p["data"]["phase"] == "fighting", timeout=8)
        blues = [s for s in seats if s["team"] == "blue"]
        reds = [s for s in seats if s["team"] == "red"]
        lanes = ["day", "day", "moon"]  # two push day lane, one pushes moon lane
        for seat, lane in zip(blues, lanes):
            t = threading.Thread(target=run_bot,
                                 args=(port, seat, lane, stop_event, results, errors),
                                 daemon=True)
            t.start()
            threads.append(t)
        # Keep the red team connected and observe authoritative frames.
        settled = None
        end = time.monotonic() + BUDGET_SECONDS - 5
        while time.monotonic() < end and not stop_event.is_set():
            check_deadline()
            packet = reds[0]["client"].recv()
            if packet.get("type") == "event":
                ev = packet["data"]
                results["all_events"].append((0, ev.get("cue"), ev.get("text")))
                if ev.get("cue") in ("tower_down", "victory", "defeat", "base_under_attack"):
                    results["events"].append((0, ev.get("cue"), ev.get("text")))
                continue
            if packet.get("type") != "frame":
                continue
            data = packet["data"]
            assert data["players_connected"] == 6, "all six clients must stay online"
            if data["phase"] == "finished":
                settled = data
                break
        for t in threads:
            t.join(timeout=5)
        assert not errors, "bot thread failures:\n" + "\n".join(errors)
        assert settled is not None, "core was not destroyed within the E2E budget"
        assert settled["finish_reason"] == "core", settled
        assert settled["winner"] == "blue", settled
        assert settled["scoreboard"], "missing scoreboard"
        assert all({"id", "name", "team", "hero", "kills", "deaths"} <= set(row)
                   for row in settled["scoreboard"]), settled["scoreboard"]
        cues = [item[1] for item in results["events"]]
        assert cues.count("tower_down") >= 2, results["events"]
        # Settlement events are queued with the finished frame; red sees
        # defeat while blue sees victory. Keep draining both sides.
        red_settlement = any(item[0] == 0 and item[1] in ("victory", "defeat")
                             for item in results["events"])
        end_events = time.monotonic() + 6
        drained = []
        while not red_settlement and time.monotonic() < end_events:
            check_deadline()
            packet = reds[0]["client"].recv()
            payload = packet.get("data")
            drained.append((packet.get("type"),
                            payload.get("cue") if isinstance(payload, dict) else None))
            if packet.get("type") == "event" and \
                    packet["data"].get("cue") in ("victory", "defeat"):
                results["events"].append((0, packet["data"]["cue"], packet["data"].get("text")))
                red_settlement = True
        cues = [item[1] for item in results["events"]]
        assert "victory" in cues, "blue-side victory cue missing; drained=" + str(drained[:10])
        assert "defeat" in cues, "red-side defeat cue missing; drained=" + str(drained[:10])
        assert len(results["finished"]) >= 2, "settlement not observed by blue bots"
        assert len(results["finished"]) >= 2, "settlement not observed by blue bots"
        for data in results["finished"].values():
            assert data["finish_reason"] == "core" and data["winner"] == "blue", data
        for s in reds[1:] + blues:
            sf = s["client"].until("frame",
                lambda p: p["data"]["phase"] == "finished", timeout=8)
            assert sf["data"]["finish_reason"] == "core" and sf["data"]["winner"] == "blue"
        print("PASS: real six-client core destruction settlement (finish_reason=core, "
              "winner=blue, 2 towers down, 6 clients online)")
    finally:
        stop_event.set()
        for t in threads:
            t.join(timeout=2)
        for client in clients:
            try:
                client.close()
            except OSError:
                pass


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=34012)
    args = parser.parse_args()
    run_scenario(args.port)
