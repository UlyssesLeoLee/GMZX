# WBS-10 · 经济与装备平衡数据化（可复跑报告）

> **重要声明**：本文和 `tools/economy_sim.py` 生成的所有报告，都是**开发工具预设数值的可复跑报告**，
> 用来核对公式、扣费、上限与时间轴实现是否自洽，**不构成真实玩家平衡结论**。
> 长期平衡必须依赖真人对局数据与盲测（含不同水平玩家、分路线/分英雄样本与反作弊压力测试），
> 不能因单元测试或 CI 全绿而宣称平衡已验证。

## 1. 数值来源与严格公式

唯一数值来源：`docs/V0.5_design_review.md`。模拟器不改动任何数值。

| 装备 | 单次费用 | 每级收益 | 独立上限 |
|---|---:|---|---:|
| 战弦 / blade | 60 金币 | 普攻伤害 +6 | 3 |
| 共鸣护甲 / armor | 70 金币 | 承受伤害 -8% | 3 |
| 谐波棱镜 / sonar | 80 金币 | 探测距离 +1m、CD -0.3s | 3 |

- 普攻伤害：`hero_base_damage + 6 × blade_level`。
- 受到伤害：`max(1, round(D × (100 - 8 × armor_rank) / 100))`；三级累计减伤 24%。
- 主动探测半径：`R = 9 + sonar_rank`（米）；冷却：`(48 - 6 × sonar_rank) / 20` 秒，即 2.4 → 1.5 秒。
- 补刀：补刀者 +14 金币、+25 XP；**4m 内**同队且存活的友军额外 +5 金币、+10 XP，不扣减补刀者奖励。
- 助攻资格严格为：同队、友军存活、距离补刀点 ≤ 4m；敌方、阵亡或超距均不计入。

## 2. 模拟器的可复跑约定

命令（在 worktree 根目录执行）：

```bash
python tools/economy_sim.py \
  --duration 600 --last-hits 40 --assists 20 \
  --buy blade,armor,sonar,blade,armor,sonar,blade,armor,sonar \
  --out-dir economy_report
python -m unittest discover -s tools -p 'test_*.py'
```

- 纯 Python 标准库、无第三方依赖、无随机数；同一 `Scene` 永远得到同一报告。
- 时间轴以秒为单位：第 0 秒记录初始状态；补刀/助攻事件按 `round(i * duration / (n+1))` 等距落在 1..duration 秒；
  同一秒先结算补刀、再结算助攻、最后按给定顺序尽可能购买。
- 购买策略：按 `purchase_order` 尽早购买；金币不足就等待下一秒；达到 3 级上限则拒绝并跳过该项；
  未执行项列入 `pending_purchases`，不伪造购买。
- 输出：`*_report.json`（完整曲线、事件与摘要）、`*_curve.csv`（逐秒金币/等级/三路线指标）、
  `*_summary.csv`（键-值摘要）。stdout 同时打印摘要与文件路径。

## 3. 示例场景与结论（仅示例，非平衡判断）

场景：`duration=600s`、`last_hits=40`、`assists=20`（同队/存活/4m 内）、
`hero=lyra`、`initial_gold=0`、购买顺序为三路线循环各 3 次。

| 项目 | 结果 |
|---|---:|
| 总获得金币 / XP | 660 / 1200 |
| 最终金币 / 等级 | 30 / 6（当前 XP 150，距下一级 420） |
| 购买记录 | 第 59/117/190/249/307/380/429/498/571 秒依次完成 9 次购买 |
| 达到的路线等级 | blade 3 / armor 3 / sonar 3 |
| 最终 DPS | 40.0（普攻伤害 32，按 0.8s 间隔换算） |
| 最终减伤 | 24% |
| 最终声呐 | 半径 12m、CD 1.5s |
| 拒绝 / 待购 | 0 / 0 |

示例结论仅限于：收入与扣费守恒、三条路线均能到 3 级、指标随等级单调变化、事件时间轴可复跑。
**不能**据此推断哪条路线更强或经济是否平衡。

## 4. 文档与代码的差异 / 未覆盖说明

未发现直接数值冲突；以下为歧义或文档未覆盖项，模拟器**不修改代码**，仅按服务器行为对齐并在报告中标注：

1. `round` 语义：文档写 `round(D × (100 - 8r) / 100)`，未定义舍入方式；
   `server/src/online.rs:661` 使用 `(damage*(100-8*r)+50)/100` 的四舍五入（half-up），
   Python 内置 `round` 是银行家舍入。模拟器采用服务器 half-up 语义，并对最低伤害取 1。
2. `4m` 单位：文档写“4m 内”，`server/src/online.rs:709` 用 `pos.distance(pos) <= 4.0`，
   即 **4 米**而非 4 分钟；模拟器按 4 米实现。
3. 文档未规定英雄基础伤害、普攻间隔、等级曲线；代码分别为
   `server/src/online.rs:76`（guardian 12 / harmonia 9 / lyra 14）、
   `server/src/online.rs:367`（16 tick = 0.8 秒）、
   `server/src/online.rs:734`（每级需求 `level*70`、上限 12、单次奖励最多升一级）。
   模拟器把这些作为**显式假设**写入 JSON 的 `assumptions`，DPS 只是伤害/间隔的换算，不是文档公式。
4. 声呐 CD 表达形式不同但等价：文档 `(48-6r)/20` 秒；代码 `next_scan = tick + 48 - 6r`，
   由 `TICKS_PER_SECOND = 20`（`server/src/online.rs:9`）换算后一致。
5. 文档提到“拆塔另有队友共享奖励”但未量化；代码为击杀者 80 金/90 XP、队友 20 金/28 XP
   （`server/src/online.rs:702`、`server/src/online.rs:712`）。本模拟器只覆盖用户要求的补刀与助攻口径，
   不把拆塔奖励混入报告。

## 5. 本地验证记录

- `python -m unittest discover -s tools -p 'test_*.py'`：全部通过（worktree 内 35 项，其中 `test_economy_sim.py` 8 项）。
- 示例脚本运行后，`economy_report.json` 可由 `json.load` 解析，`economy_curve.csv` 601 行数据、
  `economy_summary.csv` 17 行指标；stdout 摘要与 JSON 摘要一致。
- 覆盖点：费用精确扣减、三级上限、护甲减伤公式、声呐增益、助攻资格（同队/存活/4m）、
  确定性复跑、补刀与等级曲线、CLI 输出可解析。
