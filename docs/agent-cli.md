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

位移台坐标使用实测轴圈数。绝对 `goto` 要求完成标定、有效限位和未过期的编码器反馈。已存位置使用 `labctl transfer` 或 Sample Transfer。旧位移台快捷命令 `home`、`zero`、`pose` 和按名称的 `goto` 均不支持。

结果为 `Motor stopped without reaching the requested position.` 时，`stage goto` 再发送 1 次同一目标。重发前等待 1 秒冷却，最多等 3 秒。以下情况不重发：之后有 Stop 或其他命令，服务已锁定，该轴有故障或编码器异常，参考无效，或运动方向上的限位开关已按下。结果中的 `notice` 写明未到位后哪个开关处于按下状态，`retry.attempts` 给出发送次数。Insert 在上限开关旁开始取出时可能立即停止：驱动器唤醒可能压下上限开关，开关闭合过程中的读数可能像下限开关。`--no-wait` 和 `stage call` 只发送一次。

如果位移台电机报告堵转且没有移动，结果中的 `notice` 提示检查电机电源。`labctl transfer` 给出相同提示。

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

## 样品搜索和样品转移

| 命令 | 作用 |
| --- | --- |
| `labctl search find --reference NAME --to LENS [--movement PERCENT]` | 运行从 5x 到 `LENS` 的[整个搜索](sample-search.md#用-labctl-完成整个搜索) |
| `labctl search focus --to LENS` | 从 5x 到 `LENS`，依次选择各物镜并[对焦](sample-search.md#整个搜索中的对焦)，不搜索，也不移动位移台 |
| `labctl search state` | 已存搜索、所选窗口和物镜偏移，以及图像配置 |
| `labctl search sweep --reference NAME --lens LENS [--movement PERCENT]` | 用当前物镜运行 1 次完整窗口搜索 |
| `labctl search match --reference NAME --lens LENS` | 在 20x 或 50x 下匹配当前视野，并将匹配居中 |
| `labctl search offset --lens LENS` | 在 20x 或 50x 下，用已存的物镜偏移返回低一级物镜的目标 |
| `labctl search report --lens LENS [--out PATH]` | 保存该物镜搜索的报告 JSON |
| `labctl search reference add NAME --image FILE --panel LENS=X,Y,WIDTH,HEIGHT` | 将特征图像保存为新的搜索图像配置 |
| `labctl search stop` | 停止搜索、位移台和显微镜 |
| `labctl transfer insert`, `labctl transfer extract` | 将 Insert 移到 Sample Transfer 的 **Insert Sample** 或 **Extract Sample** 目标 |
| `labctl transfer microscope` | 将 X 和 Y 移到 Sample Transfer 已存的 **Microscope** 位置 |

- `LENS` 为 `5x`、`20x` 或 `50x`。`--reference` 中的 `NAME` 是搜索图像配置的名称或 ID。
- `sweep`、`match` 和 `offset` 各运行 `find` 的 1 个步骤。它们不切换物镜，也不自动对焦。先选择物镜并自动对焦。
- `find`、`focus`、`sweep`、`match`、`offset` 和 `transfer` 取得所用设备，并释放由它们取得的设备。结果未知或被中断后，保留这些设备。
- 这些命令等待结果。1 次搜索最多用时 1800 秒。
- `transfer` 不切换物镜。移动前，检查当前物镜的间隙。
- `--panel` 从图片中裁剪 1 个物镜的图像，单位为图片像素。对每个物镜重复此选项。如果各物镜有单独的图片，为每个物镜使用 `--image LENS=FILE`。
- `--target LENS=X,Y` 在裁剪后的图像中标记特征。没有此选项时，目标为图像中心。`--exclude LENS=X,Y,WIDTH,HEIGHT` 忽略一个区域，例如标签或比例尺。
- 图片显示样品的镜像时，不必翻转。
- 已安装的命令行不能读取 `/home/olares` 中的文件。使用 `--image -`，从 stdin 发送图片。

## 停止

停止不需要控制权和会话。只发送 1 次，不重试。

| 命令 | 作用 |
| --- | --- |
| `labctl all stop` | STOP ALL MOTION：控制台停止（同时保持运行）以及机器人、位移台和显微镜的停止 |
| `labctl <device> stop` | 停止 1 台设备 |
| `labctl search stop` | 停止搜索、位移台和显微镜 |
| `labctl furnace stop` | 关闭加热和气体 |
| `labctl furnace gas-off [CHANNEL]` | 停止 1 路气体，或全部 3 路 |

使用默认 `--url` 时，每次停止还直接发到回环上的服务，因此控制台停机时也有效。使用其他 `--url` 时，停止只经过该控制台。

`labctl furnace stop` 和 `labctl furnace gas-off` 的直接停止最多等待服务 10 s，因为每次关闭气阀都要等待继电器回显。其他直接停止最多等待 2 s。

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
- `error.code`：`usage`、`invalid`、`not_controlled`、`held_by_other`、`locked`、`busy`、`collision`、`refused`、`failed`、`rejected`、`stopped`、`not_found`、`unknown`、`timeout`、`unreachable`、`interrupted`。
- `hint`：适用时给出下一条要运行的命令。
- 停止输出 `results`，每台设备为 `confirmed`、`pending`、`unconfirmed`、`unreachable` 或 `not-configured`。
- 命令的回复丢失时，命令行最多读取 3 s 设备状态。服务记录了本会话的该命令时，命令行报告记录的结果。机器人命令仍为 `unknown`。

| 退出码 | 含义 | 下一步 |
| --- | --- | --- |
| 0 | `ok` 或 `accepted` | 继续 |
| 1 | 被拒绝、失败、被驳回、已停止或未找到特征 | 读取 `error` 和 `hint` |
| 2 | 用法错误或参数无效 | 修正调用 |
| 3 | 结果未知：超时、发送后连接中断或停止未确认 | 先读取状态。未检查前不要重复运动 |
| 130 | 被中断。命令行已向正在等待的设备发送 1 次停止 | 读取状态 |

## 实验台入口脚本

`scripts/bench/` 中的脚本以固定步骤和经过检查的参数执行实验台操作：状态读取、气路检查、通气运行、加热运行、芯片转移、托盘取片检查，以及炉子和 Console 部署。所有设备请求都经过 `labctl`。用 `sudo -n /opt/mg400/scripts/bench/<name>.py` 运行。见[实验台入口脚本](bench.md)。

## 炉子智能体

`agents/furnace/` 包含炉子工位的 Claude Code 智能体。它的工具调用 `labctl` 和实验台脚本，并为每个结果给出结论。这些工具不直接连接设备，也不增加限制。

- 在它的目录中启动智能体：`cd agents/furnace && claude --plugin-dir .`。Claude Code 读取 `CLAUDE.md` 以及技能 `firing` 和 `sample-search`。
- 默认会话为 `furnace-agent-USER`。如果要用其他名称，设置 `QUMUS_FURNACE_SESSION`。
- 如果要用模拟 Console，先启动演示，再把 `--sim` 放在最前面：`python3 -m tools.console --sim furnace state`。
- 加热、通气和机械臂运动前，必须取得所有者同意。见[实验台入口脚本](bench.md)。
- `chip_transfer` 使用设置文件 `agents/furnace/config/chip_transfer.held2.8.toml`。它和 `config/chip_transfer.toml` 只有 `held_width` 不同。

## 限制

- 没有保持运行的操作员提示：`do` 终止该运行。
- 不支持键盘点动和位移台按住运动。它们分别需要在 0.4 秒（键盘点动）和 1 秒（位移台按住）内刷新。
- 命令行退出前已开始的运动按命令继续。
- 未给 `--out` 时，图像文件保存到 `/tmp/labctl-<UID>/`。已安装的命令行以 UID 1000 运行，不能写入 `/home/olares`。
