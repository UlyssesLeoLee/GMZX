# 微信小游戏化迁移说明（V0.7 客户端）

> 目标：把 ECHO FRONT 做成可在微信里玩的游戏。**复用现有 Rust 权威网关**，不迁到云开发数据库；传输层已由 `wx.connectSocket`（WSS）切换为默认 `wx.cloud.connectContainer` 微信云托管私有链路，WSS 保留为回退模式。云托管部署详见 `docs/cloudrun_deployment.md`。
> 本文只记录已落地的工程事实与未闭环门槛；自动化绿灯不等于真机可玩、无障碍达标或发布成功。

## 1. 类目与技术选型

| 项 | 现状 | 说明 |
|---|---|---|
| 工程形态 | 原生微信小程序（页面型） | `project.config.json` / `app.json` / WXML / WXSS，由 `workbuddy_miniprogram_scaffold` 展开 `workbuddy-native-basic@1.0.0` |
| 官方「小游戏」类目 | **未切换** | 小游戏类目使用 `game.json` + `game.js` + Canvas 运行时、需要游戏自审与版号；当前工具链/模板只提供页面型小程序，游戏交互在小程序页面内用 `<canvas type="2d">` + 音频实现 |
| 原 Flutter 客户端 | **不复用** | `flutter_soloud` / `flutter_tts` / `web_socket_channel` 无法在小程序运行时执行，`lib/` 保持为原 Android/Web 客户端，不在本工程内 |
| 规则引擎 | 复用 Rust | `server/src/online.rs` 的 Arena 仍是 20Hz 权威模拟，隐藏坐标与 LOS 只在服务端裁决 |
| 数据/登录 | 沿用 guest 协议 | 未接入云数据库、微信登录态或虚拟支付；`wx.login` / openid 与 WBS-15 绑定 |

## 2. 工程结构（`F:/GMZX/minigame/`）

```
app.js / app.json / app.wxss        页面型原生工程 + 基础访问统计（__WORKBUDDY_APPLICATION_ID__ 占位）
project.config.json                  miniprogramRoot=./，urlCheck=true，appid=touristappid（绑定后由平台写入）
package.json                        @tencent-ai/workbuddy-analytics
audio/*.wav                         52 条原创确定性 WAV（1,459,352 字节），与 assets/audio 逐字节一致
utils/cues.js                       由 tools/sync_minigame_audio.py 从 tools/audio_catalog.json 生成
utils/net.js                        双传输协议层：默认 wx.cloud.connectContainer，回退 wx.connectSocket
utils/frame_contract.js             出站字段白名单投影（网关/小程序/Flutter 共享契约）
utils/audio.js                      InnerAudioContext 优先级播放与有界 ducking
utils/render.js                     Canvas 2d 辅助战场（只画服务端授权字段）
pages/index/                        大厅：WSS 地址、房间、英雄、三态、门槛提示、图鉴入口
pages/battle/                       对局：权威状态、回声、事件播报、Canvas、大按钮操作
pages/gallery/                      52 条音效图鉴（试听）
```

## 3. 协议映射（客户端 → Rust 网关）

首帧必须是 `join`；其后每条命令带严格递增的 `seq`，服务端拒绝 `seq <= last_seq`（WBS-26 重放测试覆盖）。

| 客户端 | 服务端 | 说明 |
|---|---|---|
| `join{room,name,hero,resume_token}` | `ClientMessage::Join` | 首包；`quick` 六人快速房、`practice` 五 AI 单人练习；`resume_token` 恢复原座位 |
| `welcome{player_id,team,slot,room,resume_token,last_seq}` | 下发 | 客户端以 `last_seq` 重新起步，保存 resume_token 用于断线重连 |
| `ready` | `Command::Ready` | 两队各有人准备且全员在线才进 `fighting` |
| `move{forward,strafe}` | `Command::Move` | 每次 0.65 单位位移；`forward`/`strafe` 绝对值 ≤1，冷却 2 tick |
| `rotate{steps}` | `Command::Rotate` | `steps ∈ {-1,0,1}`，每步 π/6 |
| `scan` | `Command::Scan` | 成功由 `echoes{returns}` 返回合法回声（含空数组） |
| `attack{target_id?}` | `Attack` / `AttackTarget` | 目标必须位于合法感知/LOS/范围内，服务端复核 |
| `skill{slot}` / `buy{kind}` / `ping{call}` | 对应 Command | 技能槽 1..3；装备 blade/armor/sonar；战术信号 help/day/altar/defend |
| `frame{data}` / `event{data}` / `error` | 下发 | 200ms 一帧；`Event{cue,text,priority}` 驱动音效与文字播报 |

客户端本地命令上限 12 条/秒（服务端 24 条/秒限流），连续前进定时器为 250ms 一次合法 `move`。断线后用 `resume_token` 自动重连同一房间。

## 4. 音频与无障碍边界

- 52 条 WAV 随包分发，`tools/sync_minigame_audio.py --check` 保证与源资产 SHA 一致；`utils/cues.js` 由目录生成，禁止手写。
- `utils/audio.js` 实现 P0 紧急警报抢占与 700ms 低优先级 ducking，对应 WBS-23 的工程层逻辑；**没有** HRTF 卷积、距离衰减、墙体反射、响度一致性或专业混音。
- 小程序没有系统 TTS（原 Flutter `flutter_tts` 不可用）。当前只用高对比文字 + `aria-label` 读屏降级；**全盲用户真机验收（WBS-25/27）未执行**，不能据本工程宣称无障碍达标。
- Canvas 只绘制 `me` / `allies` / `units` / `enemies`（LastSeen）；隐藏敌方坐标不会进入客户端帧，符合 WBS-21 的服务端过滤结论。视觉是辅助通道，音频与播报才是主通道。
- 全链路字段契约（R1-06）：`tools/wire_contract.json` 是网关出站、小程序与 Flutter 客户端共享的字段白名单；`server/src/bin/server.rs::outbound` 在发包前逐层投影，`minigame/utils/net.js` 与 `lib/online/online_battle.dart` 在解析入口再次投影。`tools/test_field_contract.py` 与真实 WebSocket E2E 校验每一层字段集合一致，防止内部字段或非声学信息意外泄漏。

## 5. 发布硬门槛（未闭环）

1. **联网链路**（WBS-31/35）：默认走云托管私有链路，**免域名 ICP 备案、TLS 证书与 socket 合法域名配置**；但需真实 AppID、云托管环境 ID 与云端服务版本（当前未部署，见 `docs/cloudrun_deployment.md`）。回退的 WSS 模式仍要求真机 `wx.connectSocket` 只接受 `wss://`、域名在小程序后台登记为 socket 合法域名并备案，且需要 TLS 终止层、`ECHO_ALLOWED_ORIGINS` 白名单与公网延迟基准。`ws://` 仅用于开发者工具/局域网联调，客户端会明确提示。
2. **AppID 与绑定**：`project.config.json` 仍是 `touristappid`；需在分享面板绑定已有小程序或创建试用版。
3. **官方小游戏类目**（WBS-34）：如需以「小游戏」类目发布，须切换到 `game.json`/Canvas 运行时并完成游戏自审、备案与版号流程；当前工程是页面型小程序。
4. **语音播报与真机无障碍**：需后端合成语音或预录语音资源，并在 TalkBack/读屏与全盲玩家实测中验收。
5. **包体**：主包约 1.46MB 音频 + 代码，低于 2MB 主包预算；若继续增加资源需走分包或 CDN（并配置 downloadFile 合法域名）。
6. **独立审核与发布冻结**（WBS-19/20/28）：真人盲测、独立人工三轮审核、混音盲听、生产反滥用仍未闭环。

## 6. 已执行与未执行的验证

已执行（本地）：

- `python tools/sync_minigame_audio.py` / `--check`：52 条 WAV 与 cues.js 一致、无多余文件。
- `python -m unittest discover -s tools -p 'test_*.py'`：**61 项通过**（含 `test_minigame_audio.py` 6 项、`test_minigame_project.py` 11 项）。
- 工程静态校验：严格 JSON、`pages` 四件套齐全、`lazyCodeLoading`、`miniprogramRoot`、本地 `require` 可解析、无浏览器 API / WXML 不支持表达式、`aria-label` 覆盖、analytics 占位符保留、无硬编码 ws://127.0.0.1。
- `node --check`：全部小程序 JS 语法通过。
- `tools/test_cloudrun_deploy.py`：云托管部署资产静态一致性（containerPort / Dockerfile / connectContainer / wx.cloud.init / `/ws`）。
- `cargo test --manifest-path server/Cargo.toml --all-targets`：新增 `PORT` 优先级与微信私有链路头两项单测。

未执行：WorkBuddy 原生校验/编译、微信开发者工具模拟器、真机预览与调试、WSS 真实联调、盲人用户验收、发布提审。这些不以本地绿灯替代。
