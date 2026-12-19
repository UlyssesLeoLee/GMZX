# 微信云托管部署手册（ECHO FRONT 权威网关）

> 目标方向：用微信云托管 `wx.cloud.connectContainer` 私有链路承载 Rust 权威网关，替代「自配 WSS + ICP 备案域名 + socket 合法域名」主线。
> **当前状态：工程与部署资产就绪，云端部署本身未执行**——创建环境、新建服务与版本、分配流量都属于微信云托管控制台操作，需要你的小程序账号与 AppID，本机无微信开发者工具、无云托管环境 ID，不能代为完成。

## 1. 为什么走云托管（备案口径）

| 阶段 | 云托管方案需要的备案/资质 |
|---|---|
| 开发版、真机调试、预览 | 0 项备案 |
| 体验版 | 0 项备案（微信运营专员口径「体验小程序不需要备案」） |
| 范围测试（未备案上架内测） | 0 项备案，但不可被搜索、限制用户数（约 50 人额度），完成备案即解除 |
| 正式上架发版 | **必须完成小程序 APP 备案**（工信部信管〔2023〕105 号 / 微信《关于开展微信小程序备案的通知》） |

- 云托管默认链路**不需要域名 ICP 备案、TLS 证书、socket 合法域名配置**：官方《自定义域名》文档明确「小程序/公众号前端调用云托管服务，不需要使用域名……也不需要域名备案」，《网络·使用说明》明确 `callContainer` / `connectContainer` 走微信私有协议可「无需配置通讯域名」。
- 只有「除小程序/公众号之外还要对外提供公网 API」时才需要绑定自定义域名，且该域名必须已备案；云托管默认公网域名仅可做测试之用。
- 开通云托管**不要求微信认证或企业主体**，但必须先有微信小程序或公众号账号（个人主体可）；这与小程序能否上架是两件事。
- 合规边界：工信部 105 号文的义务前提是「从事互联网信息服务」，体验版/范围测试仅限内部体验成员；面向不特定公众提供实际服务前应先完成小程序 APP 备案。建议把备案与内测并行提交（微信初审约 1–2 工作日、通管局 1–20 工作日）。

## 2. 前置条件

1. 一个真实小程序/公众号账号（AppID）。当前 `minigame/project.config.json` 是 `touristappid`，只能用于 WorkBuddy 应用卡试用，**不能开通云托管**。
2. 微信云托管控制台开通环境，记下**环境 ID**（`env`，形如 `wxrun-xxxx`）。
3. 小程序基础库 ≥ **2.21.1**（`connectContainer` 最低版本）；`app.js` 已在 `onLaunch` 调用 `wx.cloud.init({ traceUser: true })`。
4. 上传目录：`F:/GMZX/server/`（含 `Dockerfile`、`container.config.json`、`Cargo.lock`、`src/`）。

## 3. 控制台部署步骤

1. 微信公众平台 / 微信云托管控制台 → 开通云托管 → 创建环境，记录**环境 ID**。
2. 服务管理 → 新建服务，服务名填 **`echo-front`**（必须与客户端 `service` 参数一致）。
3. 进入服务 → 「新建版本」→ 版本方式选**本地上传（文件夹或 ZIP）**，上传 `server/` 目录（含 `Dockerfile`）。
4. 端口配置填 **3000**：`container.config.json` 的 `containerPort`、`Dockerfile` 的 `EXPOSE 3000` / `ENV ECHO_PORT=3000`、服务端实际监听端口三者必须一致。
5. 高级配置可沿用 `container.config.json`：`minNum 0` / `maxNum 5` / `cpu 0.5` / `mem 1` / `policyType cpu` / `policyThreshold 60` / `initialDelaySeconds 5`。
6. 提交后查看实时部署日志，出现构建成功即为新版本；**为版本分配流量比例（可先 100% 用于内测）**，否则新版本不接流量。
7. 在云托管「服务设置」中**关闭公网访问 / 只保留微信私有链路**，以获得专线安全与免费 DDoS 防护；`GET /health` 用于探活，`/ws` 是 WebSocket 升级路径。

## 4. 客户端参数映射

| 大厅输入 | `connectContainer` 参数 | 默认值 | 来源 |
|---|---|---|---|
| 云托管环境 ID | `config.env` | 空（必填） | 云托管控制台环境列表 |
| 服务名 | `service` | `echo-front` | 云托管服务名 |
| WebSocket 路径 | `path` | `/ws` | `server.rs` 的 `.route("/ws", get(ws_handler))` |

- `app.js` 的 `globalData.transport = 'cloudrun'` 为默认；大厅可切回「自配 WSS 网关」使用 `wx.connectSocket`。
- `wx.cloud.connectContainer` 返回 `{ socketTask }`，与 `wx.connectSocket` 的返回值一致；`utils/net.js` 用同一个 `attach(task)` 复用 `onOpen` / `onMessage` / `onError` / `onClose` / `send`。
- **协议不变**：首帧 `join`，命令严格递增 `seq`，`welcome` 的 `last_seq` 起步，`resume_token` 断线恢复原座位，本地 12 条/秒限流（服务端 24 条/秒）。
- 服务端 `ws_handler` 对带 `x-wx-source` / `x-wx-openid` 的私有链路跳过浏览器 Origin 白名单；普通公网 WebSocket 升级仍受 `ECHO_ALLOWED_ORIGINS` 限制。注意：iOS 高性能+ 模式下 `connectContainer` 暂不携带微信身份（服务端读不到 `x-wx-openid`）。

## 5. 服务端容器约定

- 端口优先级：`PORT`（平台注入）→ `ECHO_PORT` → `3000`；`ECHO_HOST` 默认 `127.0.0.1`，容器内由 `ENV ECHO_HOST=0.0.0.0` 覆盖。新增 Rust 单测 `cloudrun_port_precedence_and_validation`、`wechat_private_link_headers_bypass_only_browser_origin_check`。
- `cargo build --release --locked` 使用随包 `Cargo.lock` 保证可复现；容器内以非 root 用户 `game`（uid 10001）运行，3000 为非特权端口。
- 房间与规则引擎仍为进程内 `Arena`，**没有持久化、账号体系或跨实例共享状态**。`minNum 0` 会缩容到 0，扩容后房间状态丢失；多实例时不同实例房间互不可见。内测期可接受，正式对战需要共享状态与匹配队列设计。

## 6. 本地已执行验证

```bash
python -m unittest discover -s tools -p 'test_*.py'     # 含 test_cloudrun_deploy.py 静态一致性护栏
for f in minigame/app.js minigame/utils/*.js minigame/pages/*/*.js; do node --check "$f"; done
cargo test --manifest-path server/Cargo.toml --all-targets
cargo clippy --manifest-path server/Cargo.toml --all-targets -- -D warnings
python tools/sync_minigame_audio.py --check
ECHO_PORT=34021 cargo run --manifest-path server/Cargo.toml --bin echo-front-server  # 本地 ws 联调
```

`tools/test_cloudrun_deploy.py`（7 项静态护栏）校验：严格 JSON、`containerPort` 与 Dockerfile 端口一致、`--locked` 构建、`wx.cloud.init` / `connectContainer` / `normalizeCloud` 接入、`/ws` 路径一致、WBS-35 与本文存在。**这些是静态一致性检查，不等于云端部署成功或真机连通。**

## 7. 未执行 / 未闭环

1. **云端部署本身**：创建环境、上传版本、分配流量需在你的控制台完成；本机无 AppID 与环境 ID，未调用任何云托管 API。
2. 真机 `connectContainer` 联调、六客户端真实对战、私有链路延迟基准（NFR-07 公网口径仍不适用）。
3. 正式上架前的小程序 APP 备案、官方小游戏类目（`game.json`）、游戏自审/版号、软著与隐私指引。
4. 无系统 TTS 的语音补偿、全盲玩家真机无障碍验收、混音盲听、独立人工审核。
5. 云托管多实例房间状态共享、断线恢复跨实例、生产鉴权与反滥用。

## 8. 回滚

大厅切到「自配 WSS 网关」即可回到 `wx.connectSocket` 路径（需已备案 `wss://` 域名与 socket 合法域名配置，WBS-31 保留为回退主线）；服务端容器配置不影响本地 `cargo run` 与 `compose.yaml` 的 `127.0.0.1:3000` 本地联调。
