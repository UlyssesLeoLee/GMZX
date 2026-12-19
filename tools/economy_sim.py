#!/usr/bin/env python3
"""可复跑的经济与装备平衡模拟（纯 Python 标准库，确定性）。

数值来源：docs/V0.5_design_review.md。
代码对齐所需的补足项（英雄基础伤害、普攻间隔、等级需求）取自
server/src/online.rs，并在 docs/economy_balance.md 中明示，不是文档公式。

本工具只生成开发工具预设数值的报告，不构成真实玩家平衡结论。
"""
import argparse
import csv
import json
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Sequence, Tuple

# 与 docs/V0.5_design_review.md 一致的开发预设
MAX_RANK = 3
COSTS = {"blade": 60, "armor": 70, "sonar": 80}
BLADE_DAMAGE_PER_RANK = 6
ARMOR_REDUCTION_PER_RANK = 8
SONAR_RANGE_BASE_M = 9
SONAR_RANGE_PER_RANK = 1
SONAR_CD_TICKS_BASE = 48
SONAR_CD_TICKS_PER_RANK = 6
TICKS_PER_SECOND = 20
CREEP_GOLD = 14
CREEP_XP = 25
ASSIST_GOLD = 5
ASSIST_XP = 10
ASSIST_RADIUS_M = 4.0

# 文档未规定、从 server/src/online.rs 读取的补足项（见差异说明）
HERO_BASE_DAMAGE = {"guardian": 12, "harmonia": 9, "lyra": 14}
ATTACK_INTERVAL_TICKS = 16
LEVEL_XP_PER_LEVEL = 70
MAX_LEVEL = 12


def normalized_hero(hero: str) -> str:
    """与 server/src/online.rs:normalized_hero 相同的回退规则。"""
    name = str(hero).strip().lower()
    return name if name in HERO_BASE_DAMAGE else "lyra"


def blade_damage(hero: str, blade_level: int) -> int:
    """普攻伤害 = hero_base_damage + 6 * blade_level。"""
    level = int(blade_level)
    if level < 0 or level > MAX_RANK:
        raise ValueError("blade_level 必须在 0..3")
    return HERO_BASE_DAMAGE[normalized_hero(hero)] + BLADE_DAMAGE_PER_RANK * level


def dps(hero: str, blade_level: int, attack_interval_s: float = 0.8) -> float:
    """把普攻伤害按固定攻击间隔折算为 DPS（间隔来自代码，不是文档公式）。"""
    interval = float(attack_interval_s)
    if not math.isfinite(interval) or interval <= 0:
        raise ValueError("attack_interval_s 必须为正的有限数")
    return round(blade_damage(hero, blade_level) / interval, 4)


def mitigated_damage(damage: int, armor_rank: int) -> int:
    """max(1, round(D * (100 - 8 * armor_rank) / 100))。

    文档未定义 round 的舍入方式；服务器使用 (D*(100-8r)+50)/100 的
    四舍五入（half-up），本模拟沿用服务器语义，且最低伤害为 1。
    """
    rank = int(armor_rank)
    if rank < 0 or rank > MAX_RANK:
        raise ValueError("armor_rank 必须在 0..3")
    raw = int(damage)
    return max(1, (raw * (100 - ARMOR_REDUCTION_PER_RANK * rank) + 50) // 100)


def damage_reduction_pct(armor_rank: int) -> int:
    rank = int(armor_rank)
    if rank < 0 or rank > MAX_RANK:
        raise ValueError("armor_rank 必须在 0..3")
    return ARMOR_REDUCTION_PER_RANK * rank


def sonar_metrics(sonar_rank: int) -> Tuple[float, float]:
    """返回 (探测半径 m, 冷却秒)；半径 9+rank，CD (48-6*rank)/20。"""
    rank = int(sonar_rank)
    if rank < 0 or rank > MAX_RANK:
        raise ValueError("sonar_rank 必须在 0..3")
    radius = SONAR_RANGE_BASE_M + SONAR_RANGE_PER_RANK * rank
    cooldown = (SONAR_CD_TICKS_BASE - SONAR_CD_TICKS_PER_RANK * rank) / TICKS_PER_SECOND
    return float(radius), round(cooldown, 4)


def qualifies_assist(ally_team, viewer_team, ally_alive, distance_m) -> bool:
    """协同奖励资格：同队、友军存活、距离队友补刀点 <= 4m。"""
    if ally_team is None or viewer_team is None:
        return False
    if str(ally_team) != str(viewer_team) or not bool(ally_alive):
        return False
    try:
        distance = float(distance_m)
    except (TypeError, ValueError):
        return False
    return math.isfinite(distance) and 0.0 <= distance <= ASSIST_RADIUS_M


def grant_xp(level: int, xp: int, gained: int) -> Tuple[int, int]:
    """与 server/src/online.rs:reward 一致：每次奖励最多升一级。"""
    current_xp = int(xp) + int(gained)
    current_level = int(level)
    needed = current_level * LEVEL_XP_PER_LEVEL
    if current_xp >= needed and current_level < MAX_LEVEL:
        current_xp -= needed
        current_level += 1
    return current_level, current_xp


@dataclass(frozen=True)
class Scene:
    """一个确定性场景；事件按秒等距分布，购买按顺序尽早执行。"""

    duration_s: int
    last_hits: int
    assists: int
    purchase_order: Sequence[str]
    hero: str = "lyra"
    initial_gold: int = 0
    assist_same_team: bool = True
    assist_ally_alive: bool = True
    assist_distance_m: float = 0.0
    attack_interval_s: float = 0.8


def _event_seconds(count: int, duration_s: int) -> List[int]:
    """把 count 个事件稳定地放在 1..duration_s 秒内，不放在第 0 秒。"""
    if count <= 0:
        return []
    return [max(1, int(round(i * duration_s / (count + 1)))) for i in range(1, count + 1)]


def _metrics(hero: str, ranks: Dict[str, int], attack_interval_s: float) -> Dict[str, object]:
    attack = blade_damage(hero, ranks["blade"])
    radius, cooldown = sonar_metrics(ranks["sonar"])
    return {
        "attack_damage": attack,
        "dps": round(attack / attack_interval_s, 4),
        "damage_reduction_pct": damage_reduction_pct(ranks["armor"]),
        "sonar_range_m": radius,
        "sonar_cd_s": cooldown,
    }


def build_report(scene: Scene) -> dict:
    """按场景生成金币曲线、等级曲线、三路线指标和 JSON 友好摘要。"""
    duration = int(scene.duration_s)
    if duration < 0 or int(scene.last_hits) < 0 or int(scene.assists) < 0:
        raise ValueError("duration_s / last_hits / assists 必须为非负整数")
    hero = normalized_hero(scene.hero)
    interval = float(scene.attack_interval_s)
    if not math.isfinite(interval) or interval <= 0:
        raise ValueError("attack_interval_s 必须为正的有限数")

    order: List[str] = []
    for raw in scene.purchase_order:
        kind = str(raw).strip().lower()
        if kind not in COSTS:
            raise ValueError("未知装备类型: %r" % raw)
        order.append(kind)

    income: Dict[int, Dict[str, int]] = {}
    for second in _event_seconds(int(scene.last_hits), duration):
        income.setdefault(second, {"last_hits": 0, "assists": 0})["last_hits"] += 1
    for second in _event_seconds(int(scene.assists), duration):
        income.setdefault(second, {"last_hits": 0, "assists": 0})["assists"] += 1

    viewer_team = "blue"
    ally_team = viewer_team if scene.assist_same_team else "red"
    assist_ok = qualifies_assist(
        ally_team, viewer_team, scene.assist_ally_alive, scene.assist_distance_m
    )

    gold = int(scene.initial_gold)
    xp = 0
    level = 1
    ranks = {"blade": 0, "armor": 0, "sonar": 0}
    cursor = 0
    credited_assists = 0
    rejected_assists = 0
    events: List[dict] = []
    purchases: List[dict] = []
    capped: List[dict] = []
    curve: List[dict] = []

    for second in range(duration + 1):
        slot = income.get(second)
        if slot:
            for _ in range(slot["last_hits"]):
                gold += CREEP_GOLD
                level, xp = grant_xp(level, xp, CREEP_XP)
                events.append({"second": second, "type": "last_hit",
                               "gold_delta": CREEP_GOLD, "xp_delta": CREEP_XP})
            for _ in range(slot["assists"]):
                if assist_ok:
                    gold += ASSIST_GOLD
                    level, xp = grant_xp(level, xp, ASSIST_XP)
                    credited_assists += 1
                    events.append({"second": second, "type": "assist",
                                   "gold_delta": ASSIST_GOLD, "xp_delta": ASSIST_XP})
                else:
                    rejected_assists += 1
                    events.append({"second": second, "type": "assist_rejected",
                                   "gold_delta": 0, "xp_delta": 0})

        while cursor < len(order):
            kind = order[cursor]
            if ranks[kind] >= MAX_RANK:
                capped.append({"second": second, "kind": kind})
                events.append({"second": second, "type": "cap_rejected", "kind": kind})
                cursor += 1
                continue
            cost = COSTS[kind]
            if gold < cost:
                break
            gold -= cost
            ranks[kind] += 1
            purchases.append({"second": second, "kind": kind, "cost": cost,
                              "rank_after": ranks[kind], "gold_after": gold})
            events.append({"second": second, "type": "buy", "kind": kind,
                           "gold_delta": -cost, "xp_delta": 0})
            cursor += 1

        row = {
            "second": second,
            "gold": gold,
            "xp": xp,
            "level": level,
            "blade_level": ranks["blade"],
            "armor_rank": ranks["armor"],
            "sonar_rank": ranks["sonar"],
        }
        row.update(_metrics(hero, ranks, interval))
        curve.append(row)

    metrics = _metrics(hero, ranks, interval)
    summary = {
        "duration_s": duration,
        "hero": hero,
        "initial_gold": int(scene.initial_gold),
        "final_gold": gold,
        "final_level": level,
        "current_xp": xp,
        "xp_to_next_level": level * LEVEL_XP_PER_LEVEL if level < MAX_LEVEL else None,
        "total_gold_earned": int(scene.last_hits) * CREEP_GOLD
                             + credited_assists * ASSIST_GOLD,
        "total_xp_earned": int(scene.last_hits) * CREEP_XP
                           + credited_assists * ASSIST_XP,
        "last_hits_credited": int(scene.last_hits),
        "assists_credited": credited_assists,
        "assists_rejected": rejected_assists,
        "assist_eligible_by_scene": assist_ok,
        "purchases": purchases,
        "capped_rejections": capped,
        "pending_purchases": list(order[cursor:]),
        "final_metrics": metrics,
    }
    return {
        "schema_version": 1,
        "source": "docs/V0.5_design_review.md",
        "disclaimer": "开发预设数值的可复跑报告，不构成真实玩家平衡结论。",
        "scene": {
            "duration_s": duration,
            "last_hits": int(scene.last_hits),
            "assists": int(scene.assists),
            "purchase_order": list(order),
            "hero": hero,
            "initial_gold": int(scene.initial_gold),
            "assist_same_team": bool(scene.assist_same_team),
            "assist_ally_alive": bool(scene.assist_ally_alive),
            "assist_distance_m": float(scene.assist_distance_m),
            "attack_interval_s": interval,
        },
        "assumptions": {
            "events": "补刀/助攻按秒数等距分布，同一秒先补刀后助攻再购买",
            "purchases": "按给定顺序尽早购买；金币不足则等待，达到3级上限则拒绝并跳过",
            "attack_interval_s": "0.8s 来自 server/src/online.rs 的 16 tick，文档未规定",
            "level_curve": "需求 level*70，单次奖励最多升一级，上限12，来自 server/src/online.rs",
            "armor_rounding": "四舍五入 half-up（与服务器一致），文档仅写 round",
        },
        "summary": summary,
        "curve": curve,
        "events": events,
    }


CURVE_FIELDS = [
    "second", "gold", "xp", "level", "blade_level", "armor_rank", "sonar_rank",
    "attack_damage", "dps", "damage_reduction_pct", "sonar_range_m", "sonar_cd_s",
]


def write_report(report: dict, output_dir, prefix: str = "economy") -> Dict[str, str]:
    """输出 JSON 报告、逐秒 CSV 曲线与摘要 CSV，返回文件路径。"""
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)
    json_path = out / ("%s_report.json" % prefix)
    curve_path = out / ("%s_curve.csv" % prefix)
    summary_path = out / ("%s_summary.csv" % prefix)

    json_path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    with curve_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=CURVE_FIELDS)
        writer.writeheader()
        for row in report["curve"]:
            writer.writerow({field: row[field] for field in CURVE_FIELDS})
    with summary_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["metric", "value"])
        for key, value in report["summary"].items():
            rendered = json.dumps(value, ensure_ascii=False, sort_keys=True) \
                if isinstance(value, (list, dict)) else value
            writer.writerow([key, rendered])
    return {"json": str(json_path), "curve_csv": str(curve_path),
            "summary_csv": str(summary_path)}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="经济与装备平衡的可复跑模拟")
    parser.add_argument("--duration", type=int, default=600, help="场景时长（秒）")
    parser.add_argument("--last-hits", type=int, default=40, help="本人补刀数")
    parser.add_argument("--assists", type=int, default=20, help=" qualifying 助攻数")
    parser.add_argument("--buy", default=",".join(["blade", "armor", "sonar"] * 3),
                        help="购买顺序，逗号分隔")
    parser.add_argument("--hero", default="lyra", help="guardian / harmonia / lyra")
    parser.add_argument("--initial-gold", type=int, default=0)
    parser.add_argument("--assist-same-team", action="store_true", default=True)
    parser.add_argument("--assist-enemy", action="store_true", help="助攻者改为敌方（用于验证拒绝）")
    parser.add_argument("--assist-dead", action="store_true", help="助攻者阵亡（用于验证拒绝）")
    parser.add_argument("--assist-distance-m", type=float, default=0.0)
    parser.add_argument("--attack-interval-s", type=float, default=0.8)
    parser.add_argument("--out-dir", default="economy_report")
    parser.add_argument("--prefix", default="economy")
    args = parser.parse_args(argv)

    order = tuple(kind.strip() for kind in args.buy.split(",") if kind.strip())
    scene = Scene(
        duration_s=args.duration,
        last_hits=args.last_hits,
        assists=args.assists,
        purchase_order=order,
        hero=args.hero,
        initial_gold=args.initial_gold,
        assist_same_team=not args.assist_enemy,
        assist_ally_alive=not args.assist_dead,
        assist_distance_m=args.assist_distance_m,
        attack_interval_s=args.attack_interval_s,
    )
    report = build_report(scene)
    paths = write_report(report, args.out_dir, args.prefix)
    print(json.dumps({"summary": report["summary"], "files": paths},
                     ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
