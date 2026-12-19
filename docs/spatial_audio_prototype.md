# WBS-22 空间音频原型（ITD/ILD 近似）

## 状态与边界

本目录新增的 `tools/spatial_audio.py` 是一个**可验证的离线原型**，用于展示方位、距离与简化墙体回声的可重复计算。它**不是真实 HRTF 耳廓卷积**：没有头相关传输函数测量数据、没有耳廓/头部/躯干散射建模，也没有个人化或耳机补偿。

墙体反射采用**游戏化延迟模型**：固定毫秒延迟 + 增益衰减 + 可选一阶低通近似。它**不是物理波动方程求解**，不模拟材料吸收谱、衍射、房间模态、多次反射或真实几何声学传播。

当前原型**不宣称已集成到游戏**。生产集成需要 Flutter/Dart 工具链接入真实播放器/混音总线，需要真实 HRTF 数据集（或经盲听验证的滤波器组），并需要耳机/扬声器盲听评估来确认方位与距离可辨认率。本改动不修改现有音频资源、生成脚本、Flutter/Dart 代码、CI 或 WBS。

## 约定与纯函数

方位角约定：`0°` 为正前方，`+90°` 为右侧，`-90°` 为左侧，`±180°` 为正后方。正角延迟左声道，负角延迟右声道；距离以米为单位，采样率默认 `22050 Hz`。

- `itd_delay_samples(angle_deg, distance_m, rate=22050)`：按 Woodworth 风格的 `theta + sin(theta)` 近似并加入近场修正，返回 ITD 延迟样本数；正前/正后为 `0`，最大延迟被限制在约 `0.8 ms`。
- `ild_gains(angle_deg)`：返回 `(left_gain, right_gain)`，远耳增益按 `sin(angle)` 衰减，范围 `0.55..1.0`。
- `distance_attenuation(distance_m)`：返回单调递减且有下限的增益，下限为 `0.06`，距离越远增益越低但不会降到零。
- `wall_reflection(samples, delay_ms, attenuation, lowpass, rate)`：返回与输入等长的回声信号；支持延迟、衰减与可选一阶低通近似系数 `0 < coef <= 1`。
- `render_binaural(mono_samples, angle_deg, distance_m, rate=22050, ...)`：返回 `(left, right)` 两个 `int16` 安全范围的列表。所有音频输出在 `[-32767, 32767]` 内；若叠加回声后超过上限，会整体缩放以避免削波。回声默认关闭，可通过可选参数开启。

实现只依赖 Python 标准库 `argparse`、`math`、`struct`、`wave`，不读取外部采样或音频素材，输出由输入和参数确定性决定。

## CLI 用法

从已有单声道 cue 生成双声道 WAV：

```bash
python tools/spatial_audio.py \
  --input assets/audio/pulse.wav \
  --angle 45 --distance 2.5 \
  --output /tmp/pulse_binaural.wav
```

可选墙体回声：

```bash
python tools/spatial_audio.py -i assets/audio/wall.wav -o /tmp/wall_echo.wav \
  --angle -60 --distance 3 --reflection-ms 62 \
  --reflection-attenuation 0.35 --reflection-lowpass 0.35
```

内置自检：

```bash
python tools/spatial_audio.py --self-test
```

## 验证

```bash
python -m unittest discover -s tools -p 'test_*.py'
```

`tools/test_spatial_audio.py` 使用合成样本，不依赖 `assets/audio/` 中任何资源，覆盖确定性、距离衰减单调性、左右能量随角度变化、反射延迟/衰减/低通、单声道回退、峰值不削波及 WAV 读写。

## 后续生产化要求

1. 在 Flutter/Dart 侧接入混音总线、耳机/扬声器输出与实时参数更新。
2. 用真实 HRTF 数据集或经过测量的滤波器替换 ITD/ILD 近似。
3. 用真实墙体几何与材料参数替换游戏化回声模型，或明确标注其为风格化效果。
4. 进行盲听评估（方位、距离、前后混淆、耳机差异），并记录可辨认率与延迟数据。
5. 上述工作完成前，本文件仅描述原型验证结果，不代表游戏已具备生产级 HRTF 空间音频。
