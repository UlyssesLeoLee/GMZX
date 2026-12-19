# WBS-05 双引擎规则对等回归

## 共享向量

- 唯一数据源：`tools/parity_vectors.json`（19 条，4 类）。
- Rust：`server/src/online.rs` 中 `#[cfg(test)] mod parity_vectors`，用
  `include_str!("../../tools/parity_vectors.json")` 编译期内嵌同一文件，驱动 `Arena`。
- Flutter：`test/parity_test.dart` 运行时读取 `tools/parity_vectors.json`，驱动 `GameWorld`。
- JSON 契约由 `tools/test_parity_vectors.py` 本地校验（结构、唯一性、预期字段、尝试次数对齐、延迟与距离一致、两侧路径接线）。
- `steps` 中 `tick` 在 Dart 侧为 `world.tick(0.05)`，在 Rust 侧为一次 20 Hz `Arena::step()`；
  `move` 只使用单轴（forward/strafe 其一为 0）；角度在 setup/expected.player 用弧度，在 echo 用角度。

## 覆盖与断言口径

| 类别 | 向量 | 双方断言 |
|---|---|---|
| 移动 | 前进、右平移、后退、山脊阻挡、边界阻挡、转向后前进 | 玩家坐标/朝向、是否被阻挡 |
| 声呐 | 山脊遮挡、无遮挡、超距、身后 | 仅 `kind == "enemy"` 的回声数量/距离/相对角/延迟；遮挡、量程、视锥均覆盖 |
| 冷却 | 普攻、技能 1/2/3 | 连续指令接受序列 `[true,false,true]`；普攻额外断言对手血量 |
| 经济 | 小兵补刀、购买战弦 ×4 | 金币、攻击加成、指令接受、小兵存活；只比较金币，不比较经验 |

冷却向量在精确冷却时长之后再走 1 tick，避免 Dart 浮点累减残留（例如 `4.0 - 80×0.05`
会留下约 `5.8e-15`）造成假失败；Rust 侧整数 tick 在同样的输入下仍然通过。

## 已知差异（不伪造一致，向量刻意避开）

1. **声呐冷却归属不同**：`GameWorld.scan()` 无冷却；离线 UI 在 `lib/main.dart::_scan`
   用 `world.time - lastScanTime < 2.4` 门控。`Arena::command(Scan)` 内置 48 tick（2.4 s）
   且随 `sonar_rank` 每级缩短 6 tick。向量只断言双方都表达的扫描回声，不断言扫描冷却；
   声呐升级只存在于 Rust。
2. **回波表示不同**：Dart `AcousticScene.scan` 对 41 条射线按墙取最小距离、保留目标原名、
   不限制通道；Rust `scan` 按扇区归并墙回波、截断 12 通道、额外产生无身份的 `indirect`
   墙缘线索。故只比较直接 `enemy` 回波，不比较墙回波、标签或通道数。
3. **移动语义不同**：Rust `Move` 支持归一化斜向移动并检查起点到终点的视线；Dart
   `GameWorld.move(longitudinal, lateral)` 两轴互斥且只检查终点可走。向量只用单轴移动，
   且所选路径不跨越墙；斜向输入不纳入对等断言。
4. **技能数值不同**：音矢伤害 34（Dart）对 37/30（Rust lyra/guardian）；护盾治疗 35 对
   32/48；风暴伤害 43 对 50/40。只断言冷却门控，不断言技能伤害/治疗量。
5. **经验与升级不同**：小兵 26 对 25、英雄 110 对 100、塔 26 对 90；升级回血 18 对 22。
   经济向量只断言金币（14/80/100 两侧一致）。
6. **商店实现位置不同**：`GameWorld` 没有商店；离线战弦购买在 `lib/main.dart::_buy`
   （60 金币、+6、x≤4.4、上限 18）。Dart 测试用与生产 UI 同规则的测试辅助函数验证数据层
   结果，Rust 侧走真实 `Buy{blade}`；UI 门控本身不由 `GameWorld` 覆盖。Rust 另有 armor/sonar
   与严格 `x<4.4`，不纳入比较（向量使用 x=2.6）。
7. **对手 AI 不同**：`GameWorld.tick` 中 rival 会自主移动/攻击；双人 `Arena` 中的玩家 2
   不由 AI 驱动。向量固定位置/血量，只断言玩家侧结果，不比较玩家承伤。
   `cooldown-skill-arrow` 在 4 秒 tick 期间受 rival 自主位移影响，Dart 侧第三次施法可能因
   目标脱离感知而失败，Rust 侧按双人玩家语义仍可接受；该向量通过 `skip_engines: ["dart"]`
   在 Dart 驱动中跳过，不伪称两侧一致。

## 验证状态

- 本地已执行：`python -m unittest discover -s tools -p 'test_*.py'`（34 项通过）、
  `cargo test --manifest-path server/Cargo.toml --all-targets`（lib 41 + bin 3 通过，
  含 2 项新增 parity 测试）、
  `cargo clippy --manifest-path server/Cargo.toml --all-targets -- -D warnings`（通过）。
- Dart/Flutter：本机未安装 SDK，`test/parity_test.dart` 标注「CI 待验证」，由 CI 的
  `flutter test` 执行。首次 CI run `50448408981` 在 `cooldown-skill-arrow` 暴露上述
  rival 自主位移差异；已按差异声明在 Dart 驱动跳过该向量。CI run `50449179691`
  复核五项全绿（含 widget-tests），本机仍未声称本地 Dart 测试通过。
