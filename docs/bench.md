# 实验台入口脚本

`scripts/bench/` 中的脚本以固定步骤和经过检查的参数执行实验台操作。用它们代替一次性脚本。每个脚本用 1 条命令完成 1 项操作，所有设备请求都经过 `labctl` 和各服务，并写入结果目录。

脚本不代替所有者同意：

- 加热、通气和机械臂运动前，必须取得所有者对实验计划的同意。计划写明温度、气体、时长和设备。
- 1 次同意适用于计划内的所有运行，也适用于智能体为该计划编写的脚本。这些脚本只通过 `labctl` 和 `scripts/bench/` 操作设备。
- 超出计划的运行必须重新取得同意。
- 每次部署都必须取得所有者同意。

## 脚本

| 脚本 | 工作 | 所有者同意 |
| --- | --- | --- |
| `status.py` | 只读：`labctl all state`、服务单元和 Console 提交 | 不必 |
| `arm_status.py` | 只读：机器人、位移台、炉子、芯片记录，以及阻止各芯片转移命令的原因 | 不必 |
| `gas_check.py` | 探测气路端口，检查所有阀门保持关闭。不打开气体 | 不必。它会取得炉子租约 |
| `gas_run.py` | 对 Gas 1 按步通气，带看门狗，然后关闭 | 按计划 |
| `heat_run.py` | 1 个原生加热程序段，带看门狗，然后停止炉子 1 次 | 按计划 |
| `furnace_deploy.py` | 快进 `/opt/mg400`，重启 `mg400-furnace` | 每次部署 |
| `web_deploy.py` | 快进 `/opt/mg400`，重启主 Console | 每次部署 |
| `chip_transfer.py` | 在托盘和坩埚槽之间搬运 1 片芯片 | 按计划，`status` 除外 |
| `pick_check.py` | 在托盘上取片和放片，每次放片后观察 | 按计划 |

`--dry-run` 和 `--sim` 不必取得所有者同意。`--dry-run` 读取实时状态，不发送任何改变设备的命令。`--sim` 只使用模拟器。

- 机械臂脚本的试运行不打印实时状态读取。它把模拟的请求打印为 `> labctl ...`。
- 模拟器启动 `to-tray` 时没有我们芯片的记录，所以以 `CHIP_UNKNOWN` 停止。加 `--trench-chip ours` 可以模拟完整的 `to-tray` 流程。

## 首次运行前

- `/opt/mg400` 必须处于包含该脚本的提交。用 `furnace_deploy.py` 或 `web_deploy.py` 快进，或按[主机部署](deploy.md#安装与更新)做完整更新。这些都属于部署。
- 炉子和气体脚本以及部署脚本与 `labctl` 一样使用 `/usr/bin/python3` 和标准库。`arm_status.py`、`chip_transfer.py` 和 `pick_check.py` 使用 `/opt/mg400/.venv/bin/python`。安装程序创建这个环境。
- `chip_transfer.py to-crucible`、`to-tray` 和 `resume` 使用槽相机（`src/vision/trench_camera/`，见[坩埚槽相机](vision.md#坩埚槽相机)）。运行前必须具备：
  - 资产 `trench-camera-base` 已安装到 `/var/lib/mg400/cameras/trench-base.jpg`。见[外部资源](deploy.md#外部资源)。
  - `config/chip_transfer.toml` 中的 `[paths] trench_camera` 指向配置文件。默认值为 `config/trench_camera.toml`。
  - `camera4` 的实时画面。读取实时画面的运行必须取得所有者同意。`--dry-run` 和 `--sim` 不打开 `camera4`。
- `pick_check.py` 和 `chip_transfer.py` 的托盘步骤使用视觉服务。视觉服务必须装有腕部相机权重。

## 运行方法

以 root 身份运行已安装的副本：

```sh
sudo -n /opt/mg400/scripts/bench/<name>.py [ARGUMENTS]
```

- 智能体会话的权限规则写明这个确切路径。`/opt/mg400` 中的副本属于 root，只通过部署改变。不要允许检出目录或工作目录中的副本。
- 没有 root 权限时，炉子和气体脚本以及部署脚本拒绝启动。
- 先做试运行，阅读它打印的命令。如果运行在已同意的计划内，去掉 `--dry-run` 运行同一条命令。如果不在，先取得所有者同意。
- `--session NAME` 设置持有租约的 `labctl` 会话。默认值为 `bench-<name>`，例如 `bench-gas-run` 或 `bench-chip_transfer`。
- 开发时，检出目录中的副本只用 `--dry-run` 或 `--sim` 运行。例如：`uv run python scripts/bench/chip_transfer.py to-crucible --sim`。

## 输出

- 脚本打印它运行的每条命令。炉子和气体脚本以及部署脚本打印 `> COMMAND`。机械臂脚本打印 `> labctl ...`。
- stdout 的最后一行是 1 个 JSON 对象。读取这一行得到结果。
- 用法错误把参数帮助打印到 stderr，不输出 JSON 行。

炉子和气体脚本以及部署脚本的最后一行：

```json
{"script": "gas_run", "dry_run": false, "ok": true, "outcome": "ok", "message": "steps done; closed: ...", "result_dir": "..."}
```

- `outcome`：`ok`、`dry-run`、`refused`、`failed`、`stopped` 或 `unsafe`。
- `message`：拒绝或停止的原因，或结束时的状态。

机械臂脚本的最后一行：

```json
{"ok": false, "outcome": "refused", "cmd": "to-crucible", "chip_at": "tray", "result": null, "result_dir": "...", "stop": {"code": "PRECHECK_FURNACE_HOT", "message": "...", "resume_allowed": false, "held": false, "safe_state_verified": true}, "timing_s": {"total": 1.2}}
```

- `outcome`：`done`、`refused`、`stopped`，只读命令为 `status`。
- `chip_at`：芯片记录中我们的芯片所在位置：`tray`、`cup` 或 `trench`。没有芯片记录时，值为 `unknown`。
- `stop.resume_allowed`：`resume` 可以从机械臂停下的位姿继续该运行。
- `timing_s`：每个阶段的时间和总时间，单位为秒。

### 退出码

所有脚本使用相同的退出码。

| 退出码 | 含义 | 下一步 |
| --- | --- | --- |
| 0 | 完成、试运行通过检查，或读取了状态 | 继续 |
| 1 | 拒绝：改变前检查失败，或读取失败。关闭命令没有继电器回显时，`gas_check.py` 也给出 1 | 阅读 `message` 或 `stop`。见[常见拒绝](#常见拒绝) |
| 2 | 用法错误，例如数值超过上限 | 改正命令 |
| 3 | 工作中停止，脚本已读回安全状态 | 阅读 `message` 或 `stop`。查明原因前不要再次运行 |
| 4 | 已停止，安全状态或部署未经核实 | 必须有人查看设备。告知所有者 |

### 结果目录

| 脚本 | 目录 | 文件 |
| --- | --- | --- |
| 炉子和气体脚本、`status.py` | `/home/olares/console-work/mark/investigations/bench-runs/<name>/<time>/` | `run.log`、`calls.jsonl`（每条命令及其原始输出）、`result.json`。另有 `all_state.json`（`status.py`）、`state_after.json`（`gas_check.py`）和 `reads.json`（`gas_run.py`） |
| 部署脚本 | `/home/olares/console-work/mark/deployments/bench-runs/<name>/<time>/` | `run.log`、`calls.jsonl`、`result.json` |
| `chip_transfer.py`、`pick_check.py` | `/home/olares/console-work/mark/investigations/bench-runs/chip_transfer/<time>_<command>/`、`/home/olares/console-work/mark/investigations/bench-runs/pick_check/<time>/` | `log.json`、`calls.jsonl`（每个请求及其耗时）、`result.json` 和相机图像 |

- `<time>` 为纽约时间。`chip_transfer.py` 或 `pick_check.py` 的试运行或模拟运行在目录名后加 `_dry`。
- 芯片记录 `state.json` 和结果列表 `results.jsonl` 在 `bench-runs/chip_transfer/` 中。`config/chip_transfer.toml` 的 `[paths]` 设置这些位置。
- `arm_status.py` 和 `chip_transfer.py status` 不写目录。

## 状态

```sh
sudo -n /opt/mg400/scripts/bench/status.py
sudo -n /opt/mg400/scripts/bench/arm_status.py
```

- `status.py` 打印每台设备的状态、每个服务单元的运行状态和进程，以及主 Console 的提交。它不取租约。
- `arm_status.py` 打印机器人状态：报警、使能状态、租约、位姿、关节、真空和管路压力。它还打印气管检查、位移台位置、炉子温度和芯片记录。`ready` 列出阻止 `to-crucible`、`to-tray` 和 `pick-check` 的原因。列表为空表示该命令可以开始。
- 无法读取机器人状态时，`arm_status.py` 给出退出码 4。
- `chip_transfer.py status` 给出与 `arm_status.py` 相同的报告。

## 炉子和气体

### 气路检查

```sh
sudo -n /opt/mg400/scripts/bench/gas_check.py
```

- 气路端口未连接时使用它，或在通气运行前用它检查气体箱。
- 步骤：
  1. `take` 炉子。
  2. `connect_flow`：探测继电器板并读取 `RFS` 满量程。
  3. 对 Gas 1 到 3 发 `set_gas_valve open=false`。这不改变状态。脚本检查继电器回显。
  4. 对 Gas 1 到 3 发 `inspect_gas_flow`，读链路计数。
  5. `release`。
- 出现以下情况时，脚本拒绝：
  - 某路气体目标大于 0，或某个阀门打开。
  - 其他客户端持有炉子租约。
  - 炉子有故障。

### 通气运行

```sh
sudo -n /opt/mg400/scripts/bench/gas_run.py --gas 1 --step 50sccm:60 --step 100sccm:120 --dry-run
sudo -n /opt/mg400/scripts/bench/gas_run.py --gas 1 --step 10%:30
```

- 脚本只接受 Gas 1（O2）。Gas 2（H2）和 Gas 3（Ar）没有气瓶。只能通过经过审查的变更修改 `benchlib.py` 中的集合 `GAS_CONNECTED`。
- 每步写作 `FLOW:SECONDS`。`FLOW` 的单位为 sccm（`50sccm`）或满量程百分比（`10%`）。设定值为该通道满量程的 2 % 到 100 %。用 sccm 时，设定值不能超过该通道报告的满量程。每步持续 5 到 1800 s。1 次运行最多 10 步，总时长最多 3600 s。
- 发送第 1 条命令前，炉子必须已停止、未锁定，没有故障和程序。租约必须空闲。气路端口必须已连接，继电器板必须应答。所有气体目标必须为 0，不能有阀门打开。`take` 之后，该通道必须读到 -2 % 到 2 % 的实测流量。
- 看门狗每 3 s 读取 1 次流量。出现以下情况时立即关闭气体：
  - 调用失败、故障或锁定。
  - 炉子不再处于停止状态。
  - 流量不是实测值，或 MFC 状态不是 `N`、`A` 或 `Z`。
  - 流量比设定值高 10 个百分点以上。
  - 流量达到设定值的 1/2 后又低于 1/5。
- 关闭：`set_gas_flow` 0，然后 `set_gas_valve open=false` 并检查继电器回显。若关闭命令失败，脚本发送 1 次 `labctl furnace gas-off CHANNEL`。之后 60 s 内必须连续 2 次读到 -2 % 到 2 % 的流量。然后脚本释放租约。
- Ctrl+C 或停止信号会开始关闭。运行随后以退出码 3 结束。关闭未经核实时，以退出码 4 结束。

### 加热运行

```sh
sudo -n /opt/mg400/scripts/bench/heat_run.py --target 200 --ramp 10 --hold 30 --dry-run
sudo -n /opt/mg400/scripts/bench/heat_run.py --target 200 --ramp 10 --hold 30 --margin 10 --cool-min 5
```

| 参数 | 单位 | 范围 | 默认值 |
| --- | --- | --- | --- |
| `--target` | C | 0 到 1000，且在原生上限内 | 必填 |
| `--ramp` | C/min | 0.1 到 100，且在原生上限内 | 必填 |
| `--hold` | min | 0 到 1440 | 必填 |
| `--margin` | C | 2 到 50 | 10 |
| `--cool-min` | min | 0 到 60 | 5 |

- `labctl furnace describe` 给出目标温度和升温速率的原生上限。
- 发送第 1 条命令前，炉子必须像通气运行一样空闲，控制器链路必须已连接，PV 必须低于目标温度。脚本不发送气体命令。
- 脚本启动 1 个原生程序段：升温到目标温度，然后保温。
- 看门狗每 2 s 读取 1 次状态。出现以下情况时发送 1 次 `labctl furnace stop`：
  - 故障或锁定，或控制器链路未连接。
  - 连续 3 次读取失败。
  - PV 高于目标温度 + 裕量。
  - 60 s 内的升温快于 2 x 升温速率与升温速率 + 5 C/min 中的较大值。
  - 程序停止或失败。
  - 超过 1.5 x 升温时间 + 15 min 仍未保温。
  - 保温时间结束 15 min 后仍未完成。
- 原生程序完成后，脚本也发送 1 次 `labctl furnace stop`。然后释放租约，在 `--cool-min` 分钟内每 10 s 读取 1 次 PV。
- 停止后炉子在无控制状态下冷却。脚本不等待炉子冷却完毕。

## 芯片转移

`chip_transfer.py` 在托盘和坩埚槽之间搬运 1 片芯片。`pick_check.py` 在托盘上取片和放片。设置在 `config/chip_transfer.toml` 中。腕部相机模型和工具偏移来自 `config/cameras/wrist.json`。

| 命令 | 工作 |
| --- | --- |
| `chip_transfer.py to-crucible [--chip X,Y]` | 托盘上的芯片放入槽中。不给 `--chip` 时，脚本选择槽能容纳的芯片 |
| `chip_transfer.py to-tray` | 槽中的芯片放到托盘空位 |
| `chip_transfer.py resume [--back-to-tray]` | 从安全位姿继续已停止的运行。带 `--back-to-tray` 时，在槽上方悬停位置持住的芯片回到托盘 |
| `chip_transfer.py finish` | 工作结束：机械臂去使能并释放机器人 |
| `chip_transfer.py status` | 只读，与 `arm_status.py` 相同 |
| `pick_check.py [--count N]` | 在托盘上取放 N 次，1 到 50。默认值为 10 |

典型工作：

```sh
sudo -n /opt/mg400/scripts/bench/arm_status.py
sudo -n /opt/mg400/scripts/bench/chip_transfer.py to-crucible --dry-run
sudo -n /opt/mg400/scripts/bench/chip_transfer.py to-crucible
sudo -n /opt/mg400/scripts/bench/chip_transfer.py to-tray
sudo -n /opt/mg400/scripts/bench/chip_transfer.py finish
```

`chip_transfer.py` 的其他选项：

| 选项 | 作用 |
| --- | --- |
| `--finish` | 本次运行结束时让机械臂去使能并释放机器人 |
| `--trench-chip ours` 或 `foreign` | 出现 `CHIP_UNKNOWN` 后，所有者说明槽中芯片的归属 |
| `--foreign-owner NAME` | 与外来芯片一起记录的名称 |
| `--force` | `to-tray`：芯片记录显示我们的芯片在托盘上时仍然运行 |
| `--no-foreign-removal` | `to-crucible`：槽中有其他芯片时停止 |
| `--y-bias MM`、`--release-z Z` | 槽中的放置目标和松开时的法兰 Z，代替设置中的值。用于 `to-crucible` 和 `resume` 的放置。松开 Z 必须在 11.5（`z_min`）到 17.5（`servo_z`）之间，否则脚本以 `ARGS` 拒绝 |
| `--always-register` | 每次移出位移台后都做腕部配准 |
| `--no-auto-camcal` | 以 `CAMERA_TURNED` 停止，不做转动修正 |
| `--no-thin-drag` | 不拖动靠近槽壁的薄芯片 |
| `--config FILE` | 代替 `config/chip_transfer.toml` 的设置文件 |

`pick_check.py` 接受 `--count`、`--finish`、`--session`、`--config`、`--dry-run` 和 `--sim`。

### 每次运行的规则

- 工作的第 1 次移动之前，脚本把控制器碰撞检测设为 5 级。此后机械臂保持使能，两次运行之间机器人租约保持持有。`finish` 或 `--finish` 选项在工作结束时让机械臂去使能并释放机器人，只做 1 次。所有者说工作结束时，运行 `finish`。
- 每次移动都经过带孪生检查的 `labctl robot move`。只有 2 个接触区内的竖直段不做检查：槽上方 Z 40 或更低，以及托盘上方悬停高度或更低。
- 脚本拒绝其他所有不做检查的移动，也拒绝超过 20 的速度和低于 11.5 的 Z。
- 脚本在托盘上于法兰 Z 22.7 处松开持住的芯片，在槽中于法兰 Z 13.2 处松开。槽中的放置目标在中心线 +Y 方向 0.10 mm 处。
- 在槽中松开并排气后，竖直抬起在悬停高度 Z 16.5 处停下，拍 1 张槽相机图像。松开 Z 更高时，在松开 Z 处拍这张图像。然后以相同速度继续抬到 Z 40，脚本在那里拍通常的落位图像。吸盘在松开高度时会挡住槽相机看芯片的视线。放置结果给出以下字段：
  - `held_offset_y`：持住的芯片在悬停高度的 Y 偏移，取自最后一次放置伺服读数。
  - `offset_after_vent` 和 `offset_after_lift`：相对槽中心的 (X, Y) 偏移，单位 mm。+Y 指向 +Y 侧槽沿。
  - `release_shift_y`：`offset_after_vent` 减 `held_offset_y`，只算 Y。
  - `lift_shift`：`offset_after_lift` 减 `offset_after_vent`，包括 X、Y 和偏航角。
  - `after_vent_z`：排气后图像的法兰 Z。
  - `after_vent_status` 和 `after_lift_status`：`ok`，或图像不给出偏移的原因。
  - 只有宽度和长度在 `[trench]` 的 `chip_width` 和 `chip_length` 之内，且到槽沿、台阶和近端的间隙都不为负时，拟合结果才是芯片。吸盘挡住芯片时，拟合可能找到吸盘或气管：这时结果为 `not valid`。
  - 排气后的图像失败、找不到芯片或无效时，脚本记录并继续。这时 `offset_after_vent`、`release_shift_y` 和 `lift_shift` 为 `null`。
- 位移台每次只移动 1 个轴。机械臂在路线的托盘一侧时，bottom 保持在 0.6 rot 或以上。槽中有芯片时，位移台以 0.4 rot/s 移动，否则以 0.6 rot/s 移动。
- 每次移出位移台后，槽相机把坩埚与上一张参考图比较。近端角点移动超过 5 px 时，腕部相机重新配准槽。
- 槽中不是我们的芯片先移到托盘空位，芯片记录把它列为外来芯片。脚本无法判断芯片归属时，以 `CHIP_UNKNOWN` 停止。
  - 脚本把槽中芯片与我们上次放置时槽相机测得的尺寸比较，并与放置位置比较（`[foreign]` 中的容差）。
  - 没有槽相机尺寸时，脚本使用腕部相机在托盘上测得的尺寸，2 个长度容差都放宽 `wrist_length_extra_mm`（1.5 mm）。槽相机测得的芯片长度比腕部相机短 1.3 到 2 mm。
- 脚本只按 X、Y 和 Z 比较起始位姿。吸盘为空时不比较 R（J4）。槽相机测量持住芯片的偏转角，转动 R 修正偏转角。
- `pick_check.py` 的结果目录中有名为 `STOP` 的文件时，检查在下一片芯片之前结束。
- 从托盘取片前，脚本用 `labctl robot move` 的 MG400 关节保护检查整条取片路径。检查包括 4 部分：接近、向下的接触段、抬升到悬停高度，以及抬升后的第 1 段。
  - 接近路径是到芯片上方悬停位置的直线。直线违反保护时，脚本尝试 2 段：先在观察位姿下降到悬停高度，再横移。然后尝试先在观察高度横移，再下降。
  - 路径违反保护的芯片被跳过，脚本取下一片。没有芯片可取时，以 `NO_PATH` 停止。
  - 距机器人底座轴线约 200 mm 的芯片常常没有直线路径。保护条件 J3 <= 0 时 J2 >= -19 度标出控制器可能在无接触时报警 -2 的区域。

### 持住的芯片

脚本根据一个持住窗口内的管路压力判断持住的芯片：`hold_reads`（5）次读数，约 1 s。每次抬起后、每段路线、PARK 处和槽上方都做这个判断。限值在 `config/chip_transfer.toml` 的 `[vacuum]` 中。

| 等级 | 条件 | 动作 |
| --- | --- | --- |
| 密封 | 稳定，中位数低于 `hold_hpa`（-350 hPa） | 以正常速度搬运 |
| 弱 | 稳定，中位数在 `hold_hpa` 到下限之间 | 搬运：所有机械臂移动的速度不超过 `weak_speed`（5），机械臂移动时位移台不移动 |
| 丢失 | 1 次或更多读数高于 `hold_floor_hpa`（-220 hPa）。自由空气读数为 -157 到 -190 hPa | 以 `HOLD_LOST` 停止。吸气保持开启 |
| 噪声 | 相对直线拟合的离散度超过 `hold_noise_hpa`（15 hPa） | 把芯片放到最近的安全位置，见下文 |
| 下降 | 窗口向 0 上升的速度超过 `hold_slope_hpa_s`（30 hPa/s）。或中位数比上一个窗口上升超过 `hold_step_hpa`（20 hPa），且前一个间隔也上升超过该值。或上升超过 20 hPa 后距下限不足 `hold_margin_hpa`（30 hPa）。上升 1 步后在远离下限的新水平稳定，不算下降 | 把芯片放到最近的安全位置，见下文 |

稳定指：不是丢失、噪声或下降。持住的第一个窗口之前，脚本按弱持住搬运芯片。

噪声或下降时的最近安全位置：

- 在托盘上抬起后：芯片放回拾取处。机械臂回到托盘观察位姿。运行以 `HOLD_FAILING` 停止。
- 在槽中抬起后，或从槽中拾取后在 PARK 处：芯片放回槽中吸盘拾取它的位置。机械臂回到 PARK，位移台保持在外。运行以 `HOLD_FAILING` 停止。
- 在其他所有检查点，目标就是最近的安全位置。搬运以 `weak_speed` 继续到目标。

摘要给出 `hold`：等级、第一个和最后一个判断窗口，以及窗口出现噪声或下降时的 `failing` 项。弱持住不是停止。

### 起始检查

出现以下任一情况时，`to-crucible` 和 `to-tray` 拒绝开始，退出码为 1：

- 控制器有报警（`PRECHECK_ALARM`）。
- 机械臂不在托盘观察位姿或 PARK（`PRECHECK_START`）。
- J4 超过 110 度，或机械臂在托盘上方且 x 为 -90 或更小（`PRECHECK_TUBE`）。气管会挂在立柱上。
- 位移台未连接，或既不在内也不在外（`PRECHECK_STAGE`、`PRECHECK_STAGE_POS`）。
- Insert 超过 0.05 rot（`PRECHECK_INSERT`）。
- 炉子没有读数，或读数超过 50 C（`PRECHECK_FURNACE`、`PRECHECK_FURNACE_HOT`）。
- 芯片记录显示吸盘上有芯片（`PRECHECK_HELD`）。
- 吸盘有真空（`PRECHECK_VACUUM`）。

其他起始检查：

- 位移台在外且机械臂在托盘观察位姿或 PARK 时，`to-crucible` 拒绝（`PRECHECK_STAGE_POS`、`PRECHECK_START`）。
- 芯片记录显示槽中有芯片时，`to-crucible` 拒绝（`PRECHECK_TRENCH_FULL`）。
- 芯片记录显示我们的芯片在托盘上时，`to-tray` 拒绝（`PRECHECK_NO_TRENCH_CHIP`）。
- `pick_check.py` 只从托盘观察位姿开始。它做报警、气管、持住芯片和真空检查。
- 上一次运行没有停止时，`resume` 拒绝（`RESUME_NOTHING`）。

### 停止

- 停止后不再发送移动。脚本读取状态。只有吸盘连续 2 次读数为自由空气、且芯片记录显示吸盘上没有芯片时，脚本才关闭吸气，并释放它取得的位移台和视觉租约。否则吸气保持开启，摘要中 `held` 为 `true`。机器人租约保持持有。
- `stop.code` 给出原因。机械臂停在 `resume` 可以继续的位姿时，`stop.resume_allowed` 为 `true`。
- `resume` 读取位姿、管路压力、芯片记录和位移台。芯片记录显示吸盘上有芯片，或 1 个持住窗口（约 1 s）的所有读数都低于 `hold_floor_hpa`（-220 hPa）时，吸盘上有芯片。吸盘上有芯片时，这个窗口也确定持住等级，见[持住的芯片](#持住的芯片)。
  - 我们的芯片：继续已停止的命令。
  - 不是我们的芯片，或没有记录的芯片：不论已停止的命令是什么，都放到托盘空位。没有记录的芯片在芯片记录中记为 `unknown`。
  - 芯片记录显示吸盘上有芯片，但吸盘读数为自由空气：`CHIP_LOST`。吸盘读数既不是自由空气，也不是芯片：`CUP_UNCLEAR`。这 2 种情况下脚本不发送命令。
- `resume` 进入槽之前，先做报警、Insert 和炉温启动检查。放置之前，芯片记录显示槽中有芯片时，它以 `TRENCH_FULL` 拒绝。放置前槽相机看到槽中有芯片时，它以 `TRENCH_FULL` 停止。
- 没有合适的继续路径时，`resume` 以 `RESUME_NOT_SAFE` 停止。

## 部署

```sh
sudo -n /opt/mg400/scripts/bench/furnace_deploy.py --title "Furnace link recovery" --purpose "Reconnect the controller after a USB loss" --dry-run
sudo -n /opt/mg400/scripts/bench/web_deploy.py --title "Console layout fix" --purpose "Motion workspace layout"
```

- `--title` 为 1 行，最多 80 个字符。`--purpose` 为 1 行，最多 400 个字符。它们给出日志记录的标题和目的。
- 检查：服务单元从 `/opt/mg400` 运行。`/opt/mg400` 没有改动的文件。`origin/main` 可以快进 `HEAD`。该范围不改动必须由 `deploy/install.py` 安装的文件：`pyproject.toml`、`uv.lock`、`config/systemd/`、`config/udev/`、`config/proxy/`、`config/assets.toml`、`deploy/install.py` 和 `deploy/go2rtc/`。遇到这样的范围，按[主机部署](deploy.md#安装与更新)做完整更新。
- `furnace_deploy.py` 还要求炉子像通气运行一样空闲：租约空闲，气体目标为 0，没有阀门打开。`web_deploy.py` 要求：没有运行，没有设备被占用，机械臂不忙且不在运动，平台不忙。
- `git switch` 之后、重启之前立即再检查 1 次设备。若检查失败，脚本切换回原提交。
- 重启命令为 `labctl restart furnace` 或 `labctl restart orch`，从不带 `--force`。炉子部署从不连接气路端口。重启会关闭气路端口，端口保持关闭。两个脚本都不重启测试 Console 8082。
- 炉子的验证，90 s 内：新的 `instance`、未锁定、无故障、`controller_link` 已连接、`sample_time` 在前进。Console 的验证，300 s 内：新进程、`/lab/` 返回 HTTP 200、新的 Console 提交，以及 `mg400-twin-test` 和 `mg400-furnace` 的进程不变。
- 验证通过后，脚本把记录追加到 `/home/olares/` 中 Mark 的按日期后端日志：America/New_York 时间、`Author: Mark`、提交、实例或进程、恢复方法。
- 快进也会更新 `/opt/mg400/scripts/bench/` 中的脚本。`/opt/mg400` 已经处于 `origin/main` 时，脚本只重启服务。

## 常见拒绝

| 拒绝 | 原因 | 处理 |
| --- | --- | --- |
| `Run as root` | 脚本没有以 root 身份运行 | 运行 `sudo -n /opt/mg400/scripts/bench/<name>.py` |
| 租约被其他客户端持有，`ROBOT_LEASE`、`STAGE_LEASE`、`VISION_LEASE` | 其他会话持有该设备 | 等待该会话释放。不要取走其他持有者的租约 |
| `has no cylinder` | `gas_run.py` 使用了 Gas 2 或 Gas 3 | 使用 Gas 1 |
| 气路端口未连接 | 探测气路端口前运行了 `gas_run.py` | 运行 `gas_check.py`，再运行 `gas_run.py` |
| `the full scale is unknown, give the flow in %` | 该通道没有报告满量程 | 用百分比给出流量 |
| `above 100 %` 或 `below the minimum 2 %` | sccm 值超出该通道满量程 | 改正该步 |
| PV 不低于目标温度 | 在热炉上运行 `heat_run.py` | 等炉子冷却，或给出更高的目标温度 |
| 炉子不空闲 | 故障、锁定、程序在运行、气体目标大于 0 或阀门打开 | 阅读 `status.py` 的输出。等炉子空闲，或询问所有者 |
| 必须由 `deploy/install.py` 安装的文件 | 部署范围改动了安装文件 | 取得所有者同意后，按[主机部署](deploy.md#安装与更新)做完整更新 |
| `/opt/mg400` 中有改动的文件 | 有人编辑了部署检出中的文件 | 不要编辑 `/opt/mg400`。告知所有者 |
| `PRECHECK_START`、`PRECHECK_TUBE` | 机械臂位姿或 J4 不符合起始条件 | 用经过检查的移动把机械臂移到托盘观察位姿或 PARK。这属于机械臂运动，必须取得所有者同意 |
| `PRECHECK_ALARM` | 控制器报警 | 阅读[报警历史](hardware.md#报警与历史日志)。与所有者一起清除报警 |
| `PRECHECK_STAGE_POS`、`PRECHECK_INSERT` | 位移台不在内也不在外，或 Insert 未移出炉子 | 取得所有者同意后，把位移台移到 `[stage]` 的内或外位置 |
| `PRECHECK_FURNACE_HOT` | 炉子读数超过 50 C | 等炉子冷却 |
| `PRECHECK_VACUUM` | 吸盘有真空 | 关闭吸气，等吸盘泄压 |
| `PRECHECK_HELD`、`HELD` | 芯片记录显示吸盘上有芯片 | 运行 `resume` |
| `PRECHECK_TRENCH_FULL` | 芯片记录显示槽中有芯片 | 先运行 `to-tray` |
| `PRECHECK_NO_TRENCH_CHIP` | 芯片记录显示我们的芯片在托盘上 | 没有芯片可搬回。所有者确认记录有误时，加 `--force` |
| `CHIP_UNKNOWN` | 脚本无法判断槽中芯片的归属 | 询问所有者，然后带 `--trench-chip ours` 或 `--trench-chip foreign` 再次运行 |
| `TRENCH_CAMERA_NOT_INSTALLED`、`TRENCH_CAMERA_CONFIG` | 基准画面资产缺失或不可读，`[paths] trench_camera` 为空，或配置文件无法加载 | 安装 `trench-camera-base` 并设置 `[paths] trench_camera`。以 root 身份运行已安装的副本 |
| `CAMERA_TURNED`、`CAMERA_MOVED`、`CAMERA_VIEW`、`CAMERA_BUMPED` | 槽相机的视野变了 | 见[坩埚槽相机](vision.md#坩埚槽相机) |
| `RESUME_NOTHING` | 上一次运行没有停止 | 不必继续 |
| `NO_PATH` | 没有托盘芯片的取片路径符合关节保护。机械臂在托盘观察位姿 | 把芯片移到离机器人底座更远处，再次运行 |
| `PATH_CHECK` | 关节保护检查无法运行，例如缺少 `twin-collision` 资产 | 安装该资产。以 root 身份运行已安装的副本 |
| `RESUME_NOT_SAFE` | 从当前位姿没有继续路径 | 必须有人查看机械臂。告知所有者 |
| `CHIP_LOST`、`CUP_UNCLEAR` | 管路压力不能清楚显示吸盘上是否有芯片，或与芯片记录不一致 | 必须有人查看吸盘。告知所有者 |
| `HOLD_LOST` | 持住的芯片读数高于持住下限（-220 hPa）。芯片可能已离开吸盘 | 必须有人查看吸盘和路线。告知所有者 |
| `HOLD_FAILING` | 持住出现噪声或下降。芯片已放回托盘或槽中 | 再次运行该命令。再次失败时，告知所有者 |

## 限制

- 脚本不询问所有者。试运行和通过的检查不代替所有者同意。
- 孪生不显示真空气管和气体管。`[trench.approach]` 中的路径让机械臂从高处越过气体管。
- 模拟器检查步骤顺序、拒绝和关节保护，不检查障碍物、相机读数或密封。
- 已安装的槽基准画面只有服务账户和 root 可读。以其他用户运行检出目录中的副本时，以 `TRENCH_CAMERA_NOT_INSTALLED` 拒绝。
