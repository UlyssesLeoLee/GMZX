# WBS-06 权威网关延迟与容量基准

`tools/bench_ws_latency.py` 仅使用 Python 标准库，连接**已经运行**的 `echo-front-server`，不自行启动服务；网络协议实现参考 `tools/test_ws_gateway.py` 的手写 WebSocket 客户端。

## 运行

```bash
# 服务由外部启动，例如：
ECHO_PORT=34021 server/target/debug/echo-front-server &

python tools/bench_ws_latency.py --host 127.0.0.1 --port 34021 \
  --clients 6 --requests 20 --timeout 5
```

- `--clients` 默认 6（NFR-07 场景）；1 表示练习房由 5 个服务端 AI 补足，其余必须是 6 的倍数（每 6 人一个 3v3 快速房）。
- `--requests` 是每客户端的权威指令数，`--timeout` 是握手/单次等待的秒数。
- 退出码 0 表示 PASS，1 表示 FAIL 或无法连接；脚本永远不会在条件不满足时打印 PASS。

## 方法

1. 读取 `/health`，用标准库完成 WebSocket 握手（校验 `Sec-WebSocket-Accept`）。
2. N 个客户端进入同一 `quick` 房间（每满 6 人自动换房），发送 `ready` 并等待服务器 `frame.phase == "fighting"`。
3. 每客户端按 `seq = 2..requests+1` 发送权威指令 `{"type":"scan","seq":...}`；只有 `scan` 会返回携带同一 `seq` 的 `echoes` 确认帧。发送前读取服务器帧中的 `me.hp` 与 `scan_cooldown`，避开死亡和技能冷却（不猜测服务器时钟）。
4. RTT = 收到匹配 `seq` 的 `echoes` 帧时刻 − `scan` 帧最后一个字节发送时刻。线程并发，每客户端独立 `seq`，不会重放。
5. 分位数采用最近秩法：`rank = max(1, ceil(q*N))`，对升序样本取第 `rank` 个值。P50/P95、成功/超时/错误数及参数写入单行 `SUMMARY_JSON: {...}`，供机器解析。

## 判定

仅当 **恰好 6 个并发客户端**、全部样本成功、**P95 < 180 ms**、超时数为 0、错误数为 0 时打印 `PASS: NFR-07 达标`；否则打印 `FAIL` 与实测数字和未达标原因。服务器可能对过快或重复指令返回 `error`，此类请求计为错误而非成功，避免掩盖延迟。

## 局限（必须随结果一起阅读）

- **localhost 回环基准不等于公网 / WAN 达标**：真实链路、TLS/WSS、运营商与地理位置会显著改变 P95；本结果不证明生产网络达标。
- **样本量有限**：默认共 120 个样本，且 `scan` 本身有约 2.4 秒服务端冷却；该测试反映此特定版本、此机器与短时窗口，不代表长期容量或峰值负载。
- 测试期间客户端除 `scan` 外不执行战斗操作，服务器游戏状态变化可能影响个别请求；错误会显式计入结果。

## 单元测试

```bash
python -m unittest discover -s tools -p 'test_*.py'
```

覆盖百分位计算（含边界与非法值）、CLI 默认值/覆盖值/非法参数校验，以及客户端帧掩码编码；这些测试不需要服务器。
