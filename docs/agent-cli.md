[English](agent-cli.en.md)

# 智能体命令行

Olares 上的智能体用 `labctl` 设备命令组操作实验室设备。每次调用是 1 个进程，在 stdout 输出 1 行、1 个 JSON 对象。诊断信息输出到 stderr。

- 已安装：`sudo labctl <group> ...`。分派器以 UID 1000 运行调用，不分配终端。
- 代码检出：`uv run labctl <group> ...`，访问同一组回环服务。
- 演示：先启动 `uv run python -m orchestrator serve --demo --port 18772 --base-path /lab/`，再在每次调用中加 `--url http://127.0.0.1:18772/lab/`。

各服务保留停止和每台设备 1 个控制者。它们还保留高温炉上限、机器人速度和报警检查、显微镜相对调焦范围、位移台软限位。操作者必须为物镜选择提供物理净空。`robot move` 还检查台面孪生。见[碰撞检查](#碰撞检查)。

## 会话和控制权

- `--session NAME` 选择智能体会话。没有 `--session` 时，CLI 使用环境变量 `MG400_AGENT_SESSION`。没有该变量时，会话为 `USER.HOST`，即操作系统用户和短主机名。控制台页面为 `agent-NAME`。
- 用 `sudo labctl` 时，`USER` 是运行 `sudo` 的用户（`SUDO_USER`）。`sudo` 通常删除 `MG400_AGENT_SESSION`，所以用 `sudo` 时给出 `--session`。
- 租约持有者为 `agent-NAME-USER@HOST-<12 hex>`。Overview **Control** 卡片、`labctl all session` 和各服务显示该持有者。没有该标签时（旧版 `labctl` 或控制台），持有者为 `agent-NAME-<12 hex>`。`USER@HOST` 只是标签，不改变谁能获取或释放设备。
- 每个智能体使用 1 个会话。同一会话的调用共享控制权，不同用户也是如此。给每个智能体一个不同的名称，例如 `--session chip-transfer-mark`。同一用户在同一台计算机上的智能体共享默认会话。
- `labctl <device> take` 通过 AI Chemistry Console 获取控制权。控制台在两次调用之间持有租约，每 1 秒续租。
- 会话 10 分钟内没有调用时，控制台释放该会话的设备。释放机器人前，先将机械臂下使能。释放位移台前，先停止位移台。
- `labctl <device> release` 释放 1 台设备。`labctl all release` 释放该会话的所有设备。
- 所有者用 Overview 上的 **Release all** 或 `sudo labctl all release --session NAME` 收回控制权。两者都跳过借给运行的设备。先停止或终止该运行。

## 命令

| 命令 | 作用 |
| --- | --- |
| `labctl all state` | 所有设备的状态、控制持有者和当前运行 |
| `labctl all session` | 本会话的设备和剩余空闲时间（`idle_left_s`） |
| `labctl all events [--since ID] [--device D]` | 已保存的事件，最新在前。`ID` 是事件的 `id`。使用 `--since` 时，结果为 `ID` 之后最早的 500 条事件。要读取全部新事件，用最大的 `id` 重复查询，直到结果为空。`fields` 是事件详情，例如 `action`、`params`、`client` 和 `result` |
| `labctl all history [--device D] [--from T] [--to T]` | 已保存的设备状态记录，最新在前。`T` 是 Unix 时间 |
| `labctl <device> state` | 1 台设备的完整状态、持有者和 `mine` |
| `labctl <device> describe` | 服务列出的命令及其 JSON Schema |
| `labctl <device> take`, `labctl <device> release` | 获取或释放控制权 |
| `labctl <device> call ACTION [NAME=VALUE ...]` | 发送 1 条服务列出的命令 |
| `labctl <device> wait [COMMAND_ID] [--timeout S]` | 等待用 `--no-wait` 发送的命令。对机器人，等到其空闲 |
| `labctl camera still VIEW [--out PATH]` | 从摄像头预览保存 1 张 JPEG，例如 `camera1` |
| `labctl microscope frame microscope [--png] [--out PATH]` | 保存一帧显微镜图像 |

设备：`robot`、`stage`、`furnace`、`microscope`、`vision`、`thermal`。

在 `call` 中，`VALUE` 能解析为 JSON 时按 JSON 处理，否则按字符串处理。`NAME=@FILE` 从文件读取 JSON。`NAME=@-` 从 stdin 读取 JSON。参数由服务检查。

快捷命令：

| 快捷命令 | 发送 |
| --- | --- |
| `robot enable`, `robot disable`, `robot home`, `robot clear-alarm` | `enable`、`disable`、`home`、`clear_alarm` |
| `robot move X Y Z R [--speed N] [--relative] [--no-collision-check]` | 带法兰 `targets` 的 `execute`。`--relative` 把数值加到当前 `actual` 位姿上。发送命令前，命令行先做[碰撞检查](#碰撞检查) |
| `robot vacuum suck\|release\|off` | `vacuum` |
| `stage move MOTOR ROTATIONS [--speed N]` | 相对 `move`。ROTATIONS 为正时使用 `ccw`，为负时使用 `cw`。默认速度为 0.25 圈/秒 |
| `stage goto MOTOR POSITION [--speed N]` | `move_to_position`，目标为绝对圈数坐标。默认速度为 0.25 圈/秒 |
| `stage calibrate MOTOR [--speed N]` | `calibrate`。默认速度为 0.25 圈/秒 |
| `stage reset-position MOTOR`, `stage set-limit MOTOR` | `reset_position`、`set_limit` |
| `stage clear-upper-limit MOTOR`, `stage clear-lower-limit MOTOR`, `stage clear-fault MOTOR` | `clear_upper_limit`、`clear_lower_limit`、`clear_fault`。丢失跟踪后，清除故障会将该轴当前位置设为零并清除上下限，电机保持静止 |
| `stage connect [PORT]` | 连接位移台串口。不给 PORT 时列出串口 |
| `furnace setpoint C --ramp C_PER_MIN` | `apply_setpoint` |
| `furnace sequence FILE [--start]` | 从 JSON 文件发送 `set_sequence` 或 `start_sequence` |
| `furnace gas CHANNEL PERCENT`, `furnace valve CHANNEL open\|close` | `set_gas_flow`、`set_gas_valve`。`CHANNEL` 为 0、1 或 2，对应 Gas 1 到 3 |
| `furnace acknowledge` | 确认高温炉报警 |
| `microscope objective ID`, `microscope nudge STEPS`, `microscope focus STEPS` | `select_objective`、`objective_nudge`、`focus_move` |
| `microscope autofocus full\|local` | `autofocus` |
| `labctl microscope call autofocus_sequence` | 从 5x 开始，依次对焦 5x、10x、20x、50x；失败时停止 |
| `microscope record start [--mode time_lapse\|live] [--name RUN_NAME]` | 带新 `recording_id` 的 `start_recording` |
| `microscope record stop ID` | `stop_recording` |
| `vision detect\|markers\|labels CAMERA` | `detect`、`read_markers`、`read_labels`。结果在 `state.last_command.output` 中 |
| `vision locate markers\|chips CAMERA TOUCH_Z` | 对腕部相机发送 `read_markers` 或 `detect`，带当前法兰位姿和 `touch_z_mm`。每个标记或检测结果得到 `robot_mm`。`TOUCH_Z` 是工具尖端接触它们下方表面时的法兰 Z。对芯片，再加上芯片厚度。保持观察时的工具旋转，移动到 `robot_mm`，吸盘就在该点上方。机械臂须保持静止 |

显微镜运动前，人工操作员必须在控制台创建并选中完整配置。参见[显微镜校准](microscope.md#引导式转盘校准)。
人工释放两个电机后，设置 5x 编码器零点，记录 10x、20x 和 50x 的轴转数。自动对焦从操作员准备的当前高度开始，不执行粗定位。
人工操作员释放控制后，先用 `labctl microscope take` 取得控制，再从命令行移动。每次操作时，服务重新读取编码器反馈。
可以按任意顺序选择任何物镜，无须先自动对焦或重新检查清晰度。命令在当前调焦高度移到已存编码器转数，不移动调焦轴，也不自动对焦。操作员负责检查机械避让空间并决定选择顺序。按需单独运行 `labctl microscope autofocus local` 或 `labctl microscope autofocus full`。
人工在 Operation 分别设置各物镜的搜索半范围。5x、10x、20x 默认使用 5000 个四分之一步脉冲，50x 默认使用 3000。服务的两种自动对焦模式都使用所选物镜保存的范围。Console 和 Agent Connect 使用 local 模式。组合命令可选，从 5x 开始，每次自动对焦验证成功后才继续。
命令行解析器仍保留旧的 `microscope zero` 和 `microscope home` 快捷命令，但当前基于配置的服务不支持它们。

位移台坐标使用实测轴圈数。绝对 `goto` 要求完成标定、有效限位和未过期的编码器反馈。已存位置使用 Sample Transfer。旧位移台快捷命令 `home`、`zero`、`pose` 和按名称的 `goto` 均不支持。

每条命令等待其结果。默认 `--timeout` 为 300 秒。`--no-wait` 在控制台接受命令后返回。

## 组合运行

| 命令 | 作用 |
| --- | --- |
| `labctl do RECIPE [NAME=VALUE ...] [--timeout S]` | 用本会话持有的设备运行 1 个目录配方 |
| `labctl chip locate SLOT` | 对 1 个槽位运行 `slot-state`。输出 `state`、`center_xy_mm` 和 `angle_deg` |

Agent Connect 不提供配方派发。

- 先获取配方用到的每台设备。否则调用失败，`hint` 列出要运行的 `take` 命令。
- 运行借用本会话的设备。租约仍由控制台持有，因此机械臂保持上使能。移动物镜前，显微镜会检查编码器参考。每次运动都使用新的相对脉冲参考，结束后释放对焦轴。运行期间，本会话不能向这些设备发命令。停止仍然有效。
- 运行期间，命令行持有编排器租约。失败步骤后保持的运行会被终止。运行结束后，设备归还本会话。
- 运行完成时不发送停止。设备按最后一步结束时的状态归还本会话，包括机械臂的使能状态。运行失败、保持或中止时，会停止该运行使用的每台设备。显微镜停止会禁用电机，并清除临时调焦参考。下次显微镜运动前，检查物理净空。选镜或自动对焦前，检查所选配置是否完整、转盘零点是否有效。自动对焦使用最新的显微图像和相对脉冲范围。
- 每个会话一次只运行 1 个 `do`。运行期间，同一会话的 `do` 和 `chip locate` 以 `busy` 失败。该运行继续。
- 运行期间命令行退出时，编排器租约过期。运行保持，运动停止。用 `POST /lab/api/runs/<run_id>/abort` 终止该运行。HTTP 路由见 [配方编排器](orchestrator.md)。
- 默认 `--timeout` 为 1800 秒。超时后，命令行终止运行。
- `microscope-record` 在采集后需要时间完成收尾。`seconds` 最多设为 3000，`--timeout` 至少设为 `seconds` 加 600。
- 输出包含 `run_id`、`status`（`completed` 或 `aborted`）、`steps`（含 `skill`、`status`、`result` 和 `error`）以及 `devices`。
- 单步目录配方：`slot-state`、`station-transfer`、`crucible-load`、`crucible-unload`、`microscope-record`、`check-calibration`。目录中还有 `chip-pick` 和 `tray-transfer`。

编码器位移台不能运行旧版 `crucible-load` 或 `crucible-unload` 配方。为编码器重新设计坐标后，才能使用这些目录条目。Sample Transfer 按钮只移动位移台，不替代机器人转移流程。

## 停止

停止不需要控制权和会话。只发送 1 次，不重试。

| 命令 | 作用 |
| --- | --- |
| `labctl all stop` | STOP ALL MOTION：控制台停止（同时保持运行）以及机器人、位移台和显微镜的停止 |
| `labctl <device> stop` | 停止 1 台设备 |
| `labctl furnace stop` | 关闭加热和气体 |
| `labctl furnace gas-off [CHANNEL]` | 停止 1 路气体，或全部 3 路 |

使用默认 `--url` 时，每次停止还直接发到回环上的服务，因此控制台停机时也有效。使用其他 `--url` 时，停止只经过该控制台。

`/etc/mg400/mg400.env` 缺失或无效时，`sudo labctl` 的停止命令仍会执行。

流量控制器不回复时，炉控无法读回流量。停止这类气路时，若气体继电器回显阀门关闭且零流量设定值被接受，结果为 `confirmed`。其流量保持未确认（`readback` 为 `unverified`）。流量控制器回复时（`readback` 为 `measured`），实测流量还必须在 `-2` % 至 `2` % 之间。继电器没有回显时，结果为 `unconfirmed`。用 `labctl furnace state` 检查该气路。

没有同步客户端的机器人服务无法确认停止。它发送 `ResetRobot()` 并报告 `unconfirmed`，但不锁定。之后的 `labctl robot take` 重新读取机械臂状态。

## 碰撞检查

机器人服务检查关节范围、速度和报警，不检查障碍物。因此 `robot move` 在发送命令前，先用台面孪生检查这次移动。

- 移动是法兰从当前 `actual` 位姿到目标的直线。检查每隔 2 mm 取 1 个点。
- 检查使用资源 `twin-collision`，位于 `/var/lib/mg400/twin/collision.json`（见[外部资源](deploy.md#外部资源)）。位移台取实时台面工作区报告的位置。某个位移台轴的位置未知时，该轴移动的每个零件变成一个盒子，盒子包住零件在该轴整个行程内的范围。行程是 **Auto calibrate** 测得的两个限位开关之间的范围。轴的位置未知时，检查不使用模型位置。从这种盒子内部开始的移动被拒绝。
- 孪生显示接触或间隙小于 10 mm 时，命令行拒绝移动，`error.code` 为 `collision`。不发送任何命令。`collision` 对象给出 `obstacle`、`group`、`arm_part`、`clearance_mm`、`along_mm`（沿直线的距离）、`pose`（该点的法兰位姿）、`start_clearance_mm` 和 `swept`（障碍物是位置未知的位移台零件时为 `true`）。
- 检查还对起点之后每个点的关节解应用 `src/mg400/joint_limits.py` 中的 MG400 关节保护：厂家范围、J3-J2 在 [-60, 60] 内，以及 J3 为 0 或更小时 J2 不小于 -19 度（平行连杆区）。在目标点，各范围留 1.05 度余量。在连杆区内，控制器可能在无接触时报警 -2 "Collision detected"，且每次使能都可能再次报警。命令行在第 1 个违反保护的点拒绝移动。此时 `collision` 对象给出 `guard`（违反的保护）、`along_mm`、`pose` 和 `joints`（该点的 J1 到 J4）。应改用更大的伸展距离或其他高度规划路径。`--no-collision-check` 不跳过关节保护。
- 起点处距离小于 10 mm 的障碍物是近处障碍物。移动不得更靠近它。此时 `start_clearance_mm` 是数值。允许远离它的移动。
- 起点处已与某个障碍物接触时，不对该障碍物做检查。孪生不给出重叠深度。
- 检查无法运行时，命令行同样拒绝移动：资源缺失，或直线上有 1 个点没有关节解。
- `--no-collision-check` 跳过障碍物检查，关节保护仍然生效。资源缺失时，移动不经关节保护直接发送，机器人服务只检查目标点的关节。只在有人监视的示教移动中使用该选项。以接触结束的移动（例如取样）需要它。
- 只有 `robot move` 做检查。`robot home`、`robot call execute`、配方、键盘点动和网页面板不做检查。停止从不做检查。

拒绝：

```json
{"ok": false, "device": "robot", "collision": {"obstacle": "pole tube 1", "group": "fixtures", "arm_part": "link4_3_0", "clearance_mm": 0.0, "along_mm": 48.8, "pose": [-117.8, -243.0, 163.7, -31.3], "start_clearance_mm": null}, "outcome": "refused", "error": {"code": "collision", "status": null, "message": "The bench twin shows contact of the arm (link4_3_0) with 'pole tube 1' (fixtures) 48.8 mm along the line, at flange (-117.8, -243, 163.7). No command was sent. For a taught, supervised move, add --no-collision-check."}}
```

孪生没有显示台面上的全部物体：

- 线缆、软管和零散物品不在碰撞模型中。
- 机械臂带吸盘工具和腕部相机。腕部相机的尺寸是估计值。其他工具或携带的样品不在碰撞模型中。
- 托盘台在碰撞模型中是 1 块空的平板。支腿、板厚和四角标记块是估计值。
- 每个形状是凸包。凸包填满零件的凹处，因此检查可能拒绝台面上实际畅通的移动。
- 显微镜的调焦和转盘保持在模型位置。
- 编码器位移台的轴只有在 **Auto calibrate** 之后才有已知位置（见[实时台面](dashboard.md#实时台面工作区)）。在此之前，位移台零件在行程内任何位置附近的移动都被拒绝。要在那里移动，先标定位移台；或在机主监视的示教移动中使用 `--no-collision-check`。

规划移动时，使用仓库外孪生建模目录的碰撞工具：`tools/pyc tools/collide.py line X0 Y0 Z0 R0 X1 Y1 Z1 R1`、`descend X Y R --top Z`（首次接触时的法兰 Z）和 `pose X Y Z R`。

## 芯片转移入口

`scripts/bench/` 中的脚本在托盘和坩埚槽之间转移 1 片芯片，并检查托盘取片。每个脚本用 1 条命令完成工作。所有设备请求都经过 `labctl`。设置在 `config/chip_transfer.toml` 中。腕部相机模型和工具偏移来自 `config/cameras/wrist.json`。

| 命令 | 工作 |
| --- | --- |
| `arm_status.py` | 只读状态：报警、使能状态、租约、位姿、关节、真空和管路压力、气管、位移台、炉子、芯片记录，以及阻止各命令的原因 |
| `chip_transfer.py to-crucible [--chip X,Y]` | 托盘上的芯片放入槽中 |
| `chip_transfer.py to-tray` | 槽中的芯片放到托盘空位 |
| `chip_transfer.py resume` | 从安全位姿继续已停止的运行 |
| `chip_transfer.py finish` | 工作结束：机械臂去使能并释放机器人 |
| `pick_check.py [--count N]` | 在托盘上取片和放片，每次放片后拍 1 次 |

在检出目录中用 `uv run python scripts/bench/<script>.py` 运行脚本，或用 `sudo -n /opt/mg400/scripts/bench/<script>.py` 运行已安装的副本。

每次运行的规则：

- 工作的第 1 次移动之前，脚本把控制器碰撞检测设为 5 级。此后机械臂保持使能，两次运行之间机器人租约保持持有。`finish` 或 `--finish` 选项在工作结束时让机械臂去使能并释放机器人，只做 1 次。
- 每次移动都经过带孪生检查的 `labctl robot move`。只有 2 个接触区内的竖直段不做检查：槽上方 Z 40 或更低，以及托盘上方悬停高度或更低。脚本拒绝其他所有不做检查的移动、超过 20 的速度和低于 11.5 的 Z。
- 持住的芯片在托盘上于法兰 Z 22.7 处松开，在槽中于法兰 Z 13.2 处松开。槽中的放置目标在中心线 +Y 方向 0.10 mm 处。
- 位移台每次只移动 1 个轴。机械臂在路线的托盘一侧时，bottom 保持在 0.6 rot 或以上。槽中有芯片时，位移台以 0.4 rot/s 移动，否则以 0.6 rot/s 移动。
- 每次移出位移台后，槽相机把坩埚与上一张参考图比较。近端角点移动超过 5 px 时，腕部相机重新配准槽。
- 槽中不是我们的芯片先移到托盘空位，芯片记录把它列为外来芯片。脚本无法判断芯片归属时，以 `CHIP_UNKNOWN` 停止。机主随后给出 `--trench-chip ours` 或 `--trench-chip foreign`。
- 起始位姿只比较 X、Y 和 Z。吸盘为空时不比较 R（J4）。槽相机测量持住芯片的偏转角，转动 R 加以修正。
- 出现以下任一情况时，预检拒绝开始：控制器有报警；机械臂不在托盘观察位姿或 PARK；J4 超过 110 度；机械臂在托盘上方且 x 为 -90 或更小（气管会挂在立柱上）；位移台既不在内也不在外；Insert 超过 0.05 rot；炉子读数超过 50 C 或没有读数；吸盘有真空；或芯片记录显示吸盘上有芯片。

输出和记录：

- 每个设备请求打印为 `> labctl ...`。最后一行是 1 个 JSON 对象，含 `ok`、`outcome`（`done`、`refused`、`stopped`）、`chip_at`、`result`、`result_dir`、`stop`（`code`、`message`、`resume_allowed`、`held`、`safe_state_verified`）和 `timing_s`（每个阶段的时间和总时间）。
- 退出码：0 完成；1 在任何改变之前拒绝；2 用法错误；3 已停止，且已读回安全状态；4 已停止，且安全状态未经核实（需要有人查看）。
- 每次运行把 `log.json`、`calls.jsonl`（每个请求 1 行，含耗时）、`result.json` 和相机图像写入 `result_dir`，位于 `/home/olares/console-work/mark/investigations/bench-runs/<script>/<time>/` 下。芯片记录 `state.json` 和结果列表 `results.jsonl` 在 `bench-runs/chip_transfer/` 中。
- `--dry-run` 读取实时的机器人、位移台和炉子状态，从该状态模拟整个流程，并打印各次移动，不发送任何命令。`--sim` 只使用模拟器。
- `pick_check.py` 的 `result_dir` 中有名为 `STOP` 的文件时，检查在下一片芯片之前结束。

限制：

- 槽相机的测量代码是 `src/vision/trench_camera/`（[视觉指南](vision.md#坩埚槽相机)）。`[paths] trench_camera` 给出它的配置文件。该值为空或缺少基准画面资产 `trench-camera-base` 时，`to-crucible`、`to-tray` 和 `resume` 以 `TRENCH_CAMERA_NOT_INSTALLED` 拒绝。配置文件无法加载时，给出 `TRENCH_CAMERA_CONFIG`。
- 孪生不显示真空气管和气体管。`[trench.approach]` 中的路径让机械臂从高处越过气体管。
- 模拟器检查步骤顺序、拒绝和关节保护，不检查障碍物、相机读数或密封。

## 输出和退出码

命令结果：

```json
{"ok": true, "device": "stage", "action": "move", "outcome": "ok", "command_id": "42", "message": "...", "last_command": {}, "state": {}}
```

拒绝：

```json
{"ok": false, "device": "robot", "action": "execute", "outcome": "refused", "error": {"code": "not_controlled", "status": 409, "message": "Take control of this device first."}, "hint": "labctl robot take"}
```

- `outcome`：`ok`、`accepted`、`failed`、`rejected`、`stopped`、`refused`、`unknown`、`interrupted`。
- `error.code`：`usage`、`invalid`、`not_controlled`、`held_by_other`、`locked`、`busy`、`collision`、`refused`、`failed`、`rejected`、`stopped`、`unknown`、`timeout`、`unreachable`、`interrupted`。
- `hint`：适用时给出下一条要运行的命令。
- 停止输出 `results`，每台设备为 `confirmed`、`pending`、`unconfirmed`、`unreachable` 或 `not-configured`。
- 命令的回复丢失时，命令行最多读取 3 s 设备状态。服务记录了本会话的该命令时，命令行报告记录的结果。机器人命令仍为 `unknown`。

| 退出码 | 含义 | 下一步 |
| --- | --- | --- |
| 0 | `ok` 或 `accepted` | 继续 |
| 1 | 被拒绝、失败、被驳回或已停止 | 读取 `error` 和 `hint` |
| 2 | 用法错误或参数无效 | 修正调用 |
| 3 | 结果未知：超时、发送后连接中断或停止未确认 | 先读取状态。未检查前不要重复运动 |
| 130 | 被中断。命令行已向正在等待的设备发送 1 次停止 | 读取状态 |

## 实验台入口脚本

`scripts/bench/` 中的每个脚本执行 1 类实验台操作，步骤固定，参数经过检查。用它们代替一次性脚本。脚本不代替所有者的批准。加热、通气和部署每次运行前仍需所有者同意。

- 以 root 身份从部署检出运行：`sudo -n /opt/mg400/scripts/bench/<name>.py ...`。脚本与 `labctl` 一样使用 `/usr/bin/python3` 和标准库。
- 脚本只通过 `labctl` 和各服务操作设备。服务保留各自的上限、租约和停止。
- 脚本把它运行的每条命令打印为 `> COMMAND`。stdout 的最后一行是 1 个 JSON 对象，含 `ok`、`outcome`、`message` 和 `result_dir`。
- `--dry-run` 运行只读检查，打印会改变状态的命令，但不发送。
- `--session NAME` 设置 `labctl` 会话。默认值为 `bench-<name>`，例如 `bench-gas-run`。
- 结果目录为 `/home/olares/console-work/mark/investigations/bench-runs/<name>/<New York time>/`。部署运行用 `deployments/` 代替 `investigations/`。目录中有 `run.log`、`calls.jsonl`（每条命令及其原始输出）和 `result.json`。

| 脚本 | 作用 |
| --- | --- |
| `status.py` | 只读。`labctl all state`、服务单元和 Console 提交。不取租约 |
| `gas_check.py` | 不打开气体。取得炉子控制权，`connect_flow`（探测继电器板并读取 `RFS` 满量程），对 Gas 1 到 3 发 `set_gas_valve open=false`（不改变状态；检查继电器回显），对 Gas 1 到 3 发 `inspect_gas_flow`，读链路计数，释放。若某路气体目标大于 0 或某个阀门打开，则拒绝 |
| `gas_run.py --gas 1 --step 50sccm:60 [--step 10%:30 ...]` | 在已停止的炉子上对 1 路气体按步通气，带看门狗。然后关闭并检查流量归零 |
| `heat_run.py --target C --ramp C_PER_MIN --hold MIN [--margin C] [--cool-min MIN]` | 1 个原生程序段，带看门狗；结束时停止 1 次；释放；读取冷却 |
| `furnace_deploy.py --title TEXT --purpose TEXT` | 把 `/opt/mg400` 快进到 `origin/main`，重启 `mg400-furnace` 1 次 |
| `web_deploy.py --title TEXT --purpose TEXT` | 把 `/opt/mg400` 快进到 `origin/main`，重启主 Console（`labctl restart orch`）1 次 |

| 退出码 | 含义 |
| --- | --- |
| 0 | 完成，或试运行通过检查 |
| 1 | 拒绝：改变前检查失败，或读取失败 |
| 2 | 用法错误，例如数值超过上限 |
| 3 | 看门狗停止了运行。安全状态已验证 |
| 4 | 安全状态或部署未验证。必须有人检查设备 |

### 通气运行

- 脚本只接受 Gas 1（O2）。Gas 2（H2）和 Gas 3（Ar）没有气瓶。只能通过经过审查的变更修改 `benchlib.py` 中的集合 `GAS_CONNECTED`。
- 每步写作 `FLOW:SECONDS`。`FLOW` 的单位为 sccm（`50sccm`）或满量程百分比（`10%`）。设定值为该通道满量程的 2 % 到 100 %。用 sccm 时，设定值不能超过该通道报告的满量程。每步持续 5 到 1800 s。1 次运行最多 10 步，总时长最多 3600 s。
- 发送第 1 条命令前，炉子必须已停止、未锁定，没有故障和程序。租约必须空闲。气路端口必须已连接，继电器板必须应答。所有气体目标必须为 0，不能有阀门打开。`take` 之后，该通道必须读到 -2 % 到 2 % 的实测流量。若气路端口未连接，先运行 `gas_check.py`。
- 看门狗每 3 s 读取 1 次流量。出现以下情况时立即关闭气体：调用失败；故障或锁定；炉子不再处于停止状态；流量不是实测值；MFC 状态不是 `N`、`A` 或 `Z`；流量比设定值高 10 个百分点以上；流量达到设定值的 1/2 后又低于 1/5。
- 关闭：`set_gas_flow` 0，然后 `set_gas_valve open=false` 并检查继电器回显。若关闭命令失败，脚本发送 1 次 `labctl furnace gas-off CHANNEL`。之后 60 s 内必须连续 2 次读到 -2 % 到 2 % 的流量。然后脚本释放租约。

### 加热运行

- 目标温度和升温速率必须在 `labctl furnace describe` 给出的原生上限内。保温时间最多 1440 min。
- 发送第 1 条命令前，炉子必须像通气运行一样空闲，控制器链路必须已连接，PV 必须低于目标温度。脚本不发送气体命令。
- 看门狗每 2 s 读取 1 次状态。出现以下情况时发送 1 次 `labctl furnace stop`：故障或锁定；控制器链路未连接；连续 3 次读取失败；PV 高于目标温度 + 裕量（默认 10 C）；60 s 内的升温快于 2 x 升温速率与升温速率 + 5 C/min 中的较大值；程序停止或失败；超过 1.5 x 升温时间 + 15 min 仍未保温；保温时间结束 15 min 后仍未完成。
- 原生程序完成后，脚本也发送 1 次 `labctl furnace stop`。然后释放租约，在 `--cool-min` 分钟内每 10 s 读取 1 次 PV（默认 5）。

### 部署

- 检查：服务单元从 `/opt/mg400` 运行。`/opt/mg400` 没有改动的文件。`origin/main` 可以快进 `HEAD`。该范围不改动需要 `deploy/install.py` 的文件：`pyproject.toml`、`uv.lock`、`config/systemd/`、`config/udev/`、`config/proxy/`、`config/assets.toml`、`deploy/install.py` 和 `deploy/go2rtc/`。遇到这样的范围，按[主机部署](deploy.md#安装与更新)做完整更新。
- `furnace_deploy.py` 还要求炉子像通气运行一样空闲：租约空闲，气体目标为 0，没有阀门打开。`web_deploy.py` 要求：没有运行，没有设备被占用，机械臂不忙且不在运动，平台不忙。
- `git switch` 之后、重启之前立即再检查 1 次设备。若检查失败，脚本切换回原提交。
- 重启命令为 `labctl restart furnace` 或 `labctl restart orch`，从不带 `--force`。炉子部署从不连接气路端口。重启会关闭气路端口，端口保持关闭。两个脚本都不重启测试 Console 8082。
- 炉子的验证，90 s 内：新的 `instance`、未锁定、无故障、`controller_link` 已连接、`sample_time` 在前进。Console 的验证，300 s 内：新进程、`/lab/` 返回 HTTP 200、新的 Console 提交，以及 `mg400-twin-test` 和 `mg400-furnace` 的进程不变。
- 验证通过后，脚本把记录追加到 `/home/olares/` 中 Mark 的按日期后端日志：America/New_York 时间、`Author: Mark`、提交、实例或进程、恢复方法。`--title` 和 `--purpose` 给出标题和目的。

## 限制

- 没有保持运行的操作员提示：`do` 终止该运行。
- 不支持键盘点动和位移台按住运动。它们分别需要在 0.4 秒（键盘点动）和 1 秒（位移台按住）内刷新。
- 命令行退出前已开始的运动按命令继续。
- 未给 `--out` 时，图像文件保存到 `/tmp/labctl-<UID>/`。已安装的命令行以 UID 1000 运行，不能写入 `/home/olares`。
