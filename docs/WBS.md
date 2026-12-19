# ECHO FRONT 开发工作分解结构（WBS）

基线：`dev` @ `b97c658`（由 `main` 创建，已汇总 6 条历史分支；代码树与 `main` 完全一致）。
更新日期：2026-12-18。

原则：自动化绿灯只代表工程门槛通过；真实盲人用户验收、生产安全与商业发布条件另计，不得互相替代。

## A. 基线固化与回归门槛

| 编号 | 任务 | 交付物 / 验收标准 | 优先级 | 依赖 | 状态 |
|---|---|---|---|---|---|
| WBS-01 | 汇总所有分支到 `dev` | 6 条远程分支历史均合并；`git diff main dev` 为空；`dev` 已推送 | P0 | — | 完成 |
| WBS-02 | CI 触发覆盖 `dev`（含 `audit/**`） | push 触发包含 `main, dev, feat/**, audit/**`；dev 上提交会跑完整流水线 | P0 | WBS-01 | 完成 |
| WBS-03 | 音效数量口径与回归护栏 | 目录/测试/文档统一为 52 条；精确计数断言；`generate_audio.py --check` 通过 | P1 | — | 完成 |
| WBS-04 | 建立本地回归基线 | Rust 测试、Python 工具测试、音频校验可重复执行并记录结果 | P0 | — | 完成（Flutter 工具链本地缺失，需 CI 补足） |

## B. 质量与规则一致性

| 编号 | 任务 | 交付物 / 验收标准 | 优先级 | 依赖 | 状态 |
|---|---|---|---|---|---|
| WBS-05 | 双引擎规则对等回归 | 同一组输入下 Flutter `GameWorld` 与 Rust `Arena` 的移动、遮挡、冷却、经济结果一致；CI 自动执行 | P1 | WBS-04 | 待办 |
| WBS-06 | 权威网关延迟与容量基准 | 6 客户端真实 WebSocket 压测；记录输入往返 P50/P95，验证 NFR-07（P95<180ms）或明确不达标 | P1 | WBS-04 | 待办 |
| WBS-07 | 断线 / 重连 / 弃权跨客户端 E2E | 真实多客户端覆盖 90s 全队断线弃权、重连取消倒计时、座位回收 | P1 | WBS-06 | 待办 |
| WBS-08 | `dev` 完整 CI 绿灯 | audio / rust / flutter / widget-tests / android 全部成功并归档 APK、Web、Server 构件 | P0 | WBS-02 | 待办 |

## C. 玩法与 AI（V0.7 候选）

| 编号 | 任务 | 交付物 / 验收标准 | 优先级 | 依赖 | 状态 |
|---|---|---|---|---|---|
| WBS-09 | 练习模式 AI 战术增强 | 机器人具备分路推进、目标优先级、防守回援行为；不通过隐藏坐标泄漏获得优势；有回归测试 | P1 | WBS-05 | 待办 |
| WBS-10 | 经济与装备平衡数据化 | 三路线成本/收益、助攻、兵线节奏形成可复跑模拟报告；禁止以主观数值宣称平衡 | P2 | WBS-05 | 待办 |
| WBS-11 | 结算与回放前置协议 | 脱敏事件流版本化、结果原因码、战绩字段定义；为持久化做准备 | P2 | WBS-07 | 待办 |

## D. 无障碍与音频

| 编号 | 任务 | 交付物 / 验收标准 | 优先级 | 依赖 | 状态 |
|---|---|---|---|---|---|
| WBS-12 | 真机屏幕阅读器验收 | Android TalkBack 与 iOS VoiceOver 上独立完成教程、房间、胜负、断线恢复、危急提示 | P0 | WBS-08 | 待办 |
| WBS-13 | 听觉通道适配测量 | 单声道、蓝牙耳机、手机扬声器、12 回声拥挤场景的类别/方位/距离可辨识率报告 | P1 | WBS-12 | 待办 |
| WBS-14 | 混音与空间化评估 | 动态闪避、峰值/响度一致性、HRTF 可行性评估；明确当前立体声 pan 的边界 | P1 | WBS-13 | 待办 |

## E. 正式服务化

| 编号 | 任务 | 交付物 / 验收标准 | 优先级 | 依赖 | 状态 |
|---|---|---|---|---|---|
| WBS-15 | 账号、鉴权、WSS 与隐私合规 | 正式身份、授权、TLS/WSS、最小个人信息与账户删除机制；替代 Guest 本地玩法 | P0 | WBS-08 | 待办 |
| WBS-16 | 匹配、队伍与战绩持久化 | MMR、组队、排位、跨节点可信配队、持久化战绩与惩罚机制 | P0 | WBS-15 | 待办 |
| WBS-17 | 生产反滥用与可观测性 | 生产级限流、审计、举报封禁、队列/延迟/掉线指标、值班与回滚预案 | P0 | WBS-15 | 待办 |
| WBS-18 | iOS 签名与发布流水线 | 正式签名、TestFlight/App Store 构件与发布门禁 | P0 | WBS-08 | 待办 |

## F. 发布验收

| 编号 | 任务 | 交付物 / 验收标准 | 优先级 | 依赖 | 状态 |
|---|---|---|---|---|---|
| WBS-19 | 全盲用户端到端验收 | 全盲玩家不看屏幕独立完成完整对局与新用户学习流程；未执行不得宣称无障碍达标 | P0 | WBS-12, WBS-16 | 待办 |
| WBS-20 | 发布冻结检查单 | 对照 `docs/V0.4_acceptance.md`、`docs/requirements.md` 逐项签署；任一 P0 未闭环不得发布 | P0 | 全部 | 待办 |

## 首批推进记录

- WBS-01：从 `main` 建 `dev`，依次合并 6 条分支；冲突按“保留 main 最新代码树”解决；`git diff main dev` 为空；已推送 `origin/dev`。
- WBS-02：`.github/workflows/ci.yml` 的 push 分支扩展为 `main, dev, feat/**, audit/**`。
- WBS-03：`tools/test_audio.py` 增加精确 52 条断言；README、`docs/test_plan.md`、`docs/V0.4_acceptance.md`、`docs/V0.5.1_adversarial_audit.md` 统一为 52 条口径。
- WBS-04：本地验证结果——`cargo test --manifest-path server/Cargo.toml --all-targets`：32 项通过（lib 29 + bin 3）；`python -m unittest discover -s tools -p 'test_*.py'`：8 项通过；`python tools/generate_audio.py --check`：52 条 SHA/峰值/RMS 校验通过；`cargo clippy --all-targets -- -D warnings`：通过。Flutter/Dart 未安装，WBS-08 需由 CI 验证。
- 下一批建议：WBS-05（双引擎规则对等回归）→ WBS-06（网关延迟基准）→ WBS-08（dev 全量 CI 绿灯）。
