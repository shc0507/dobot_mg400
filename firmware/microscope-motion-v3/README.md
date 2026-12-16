[English](README.en.md)

# 显微镜运动控制器 v3

Author: Mark

此 Uno R3 固件用 AS5600 编码器定位物镜。调焦保留 [v2](../legacy-firmware/microscope-motion-v2/README.md) 的脉冲控制。Arduino 根据实测电机轴转数控制物镜。Console 保存人工记录的物镜位置。

## 接线

| 信号 | 物镜 | 调焦 |
| --- | --- | --- |
| DIR | D8 | D11 |
| STEP | D9 | D12 |
| ENABLE | D10 | D13 |
| SLEEP | D6 | D7 |

共用细分引脚保持 MS1=D4、MS2=D3、MS3=D2。AS5600 直接连接 A4/SDA 和 A5/SCL，并共用逻辑地。电机释放时，编码器必须保持供电。I2C 地址为 `0x36`，频率为 400 kHz，单次通信超时为 1 ms。不必使用多路复用器。固件不写入编码器配置或 OTP。

换算假定电机每转 200 整步，编码器每转 4096 计数。编码器正方向必须对应 DIR HIGH。只有调试确认编码器方向相反时，才在构建时定义 `OBJECTIVE_ENCODER_INVERT`。可选调焦原点开关仍未配置，且不能使用 A4 或 A5。

启动时，两个电机均禁用并休眠。ENABLE 低电平有效。休眠时，SLEEP 为低电平。运行时，RESET 必须保持高电平。保留 v2 的驱动板接线要求。

## 人工参考点

1. 释放两个电机，手动对齐 5x 物镜。
2. 发送 `OBJ ZERO`，把当前位置设为 0 电机转数。该命令不发送脉冲。
3. 手动对齐 10x、20x 和 50x，并通过 Console 记录各个实测位置。

电机释放时，编码器仍跟踪人工移动。目标使用带符号的累计转数，不取模，也不选择环形捷径。电机轴反馈不直接测量光学对齐或传动机构打滑。

Arduino 重启后，当前参考点失效。使用保存的位置前，手动回到 5x 并重新归零。EEPROM 日志让每次重启的 `boot` 值不同。每次归零或丢失已建立的参考点，都会改变 `revision`。`referenced` 区分有效的 5x 参考点和任意启动计数。重新连接或故障恢复均不会自动建立零点。如果 EEPROM 无法保存启动标识，则不能归零。

## 反馈和完成条件

编码器每 4 ms 采样。读取失败后，固件在后续采样时重试。最后一次有效采样未超过 250 ms 时，单次读取失败不会停止运动。超过该间隔，参考点失效，物镜脉冲停止。即使前台处理延迟，Timer1 仍执行此时限。检测到磁铁故障后，物镜停止。

物镜命令的速度上限为每秒 1 电机转。在此速度下，250 ms 对应 0.25 转，小于 0.5 转的解包边界。人工移动也必须保持相邻有效采样间小于 0.5 转。单圈传感器无法识别观测间任意整圈转动，也无法恢复断电期间的转数。相邻采样恰好相差 0.5 转时，方向不明确，参考点失效。

命令运行期间，控制器修正实测位置。位置连续 150 ms 保持在原生容差内后，命令完成。容差为 `ceil(2048 / (200 * MICRO) + 2)` 计数。整步时为 13，八分之一步时为 4，十六分之一步时为 3。完成后不继续主动保持位置。保持电流持续至释放或空闲休眠。

堵转判定要求至少 3 s 无实测进展。尝试行程还必须达到 8 脉冲与 0.05 转中的较大值。反向运动、编码器故障、堵转和命令超时均终止操作，并使参考点失效。Stop 取消操作，但保留健康的编码器跟踪。失败或停止的操作均不会自动恢复。

## 调焦和电源

Timer1 以 20000 Hz 调度两个电机。STEP 高电平保持 50 微秒。I2C 和串口操作必须位于中断之外。不要加入另一个 Timer1 使用者。

调焦保留带符号的脉冲移动，速度范围为每秒 1 至 10000 脉冲。加速度为每秒平方 2000 脉冲。调焦空闲 30 s 后禁用。两个轴均在空闲 120 s 后休眠。轮询状态不会推迟释放。调焦禁用或休眠后，其计数参考点失效。物镜释放后，编码器仍继续跟踪。

`ENABLE` 唤醒轴，但不移动。`DISABLE` 停止脉冲并切断保持电流。`STOP` 停止脉冲并保留使能状态。这些操作均不会恢复已取消的命令。`MICRO` 同时影响两个驱动器。两个轴空闲时，它接受 1、2、4、8 或 16。改变细分后，调焦脉冲参考点失效。

## 串口接口

使用 115200 波特率和换行结尾的 ASCII。读取每条确认回复。等待物镜实测完成后，再发送下一条物镜移动命令。

```text
VERSION
STATUS
OBJ DISABLE
FOCUS DISABLE
OBJ ZERO
MICRO 8
OBJ ENABLE
OBJ SPEED 400
OBJ GOTO 1.25
STOP ALL
```

版本为 `VERSION microscope-axes 3.0.0`。`OBJ GOTO` 接受带符号的电机转数，并舍入到最近的编码器计数。半计数向远离零的方向舍入。示例确认回复为 `OK OBJ GOTO COUNTS 5120`。完成回复为 `DONE OBJ COUNTS <measured_count>`。接受命令不代表已经到达。

原有 `OBJ`、`FOCUS` 和 `FOCUS_REF` 状态行保留脉冲单位。新增状态行提供编码器证据：

```text
OBJ_REF: boot=1 revision=1 referenced=1 counts=0 rotations=0.000000 target_counts=0 raw=1000 encoder=ok age_ms=0 fault=none tolerance_counts=4
```

用 `counts` 读取精确位置。`rotations` 是十进制显示值。编码器状态为 `ok`、`offline`、`magnet` 或 `untrusted`。活动故障返回 `ERR OBJ ENCODER`、`ERR OBJ MAGNET`、`ERR OBJ STALL`、`ERR OBJ DIRECTION` 或 `ERR OBJ TIMEOUT`。累计脉冲证据溢出前，`ERR OBJ POSITION_RANGE` 停止运动。故障或 Stop 后不发送完成回复。

`OBJ MOVE` 接受带符号的脉冲请求。固件按当前细分将其换算为相对编码器目标。它要求有效参考点，并根据编码器反馈完成。原有 `DONE OBJ POS` 回复报告尝试脉冲位置。调焦命令和脉冲完成回复保持不变。

`OBJ ZERO` 要求两个电机均释放且空闲。它还将物镜脉冲证据归零。确认回复为 `OK OBJ ZERO`。读取状态以获取归零后的参考版本。

## 构建和离线检查

```sh
arduino-cli compile --fqbn arduino:avr:uno firmware/microscope-motion-v3
uv run pytest -q tests/test_microscope_motion_v3.py tests/test_microscope_motion_v2.py tests/test_microscope_motors.py
```

原生测试编译实际草图，并模拟编码器、EEPROM、GPIO、串口和定时器输入。测试要求 `g++`，或在 `MICROSCOPE_NATIVE_CXX` 中指定可执行文件。后者通过 `MICROSCOPE_NATIVE_CXX_ARGS` 接受 JSON 参数。测试覆盖人工转动、参考点变化、丢步、反馈间断、故障、Stop 和调焦行为。测试不打开串口设备，也不刷写硬件。构建检查不能证明物理对齐、电流限制或带载运动性能。

固件上传是独立操作。获准上传前，停止显微镜服务并关闭串口监视器。选择正确的 Uno 和端口。保留旧固件以便恢复。
