[English](microscope.en.md)

# 显微镜服务与算法

`microscope` 包在 Linux 上提供自动调焦、编码器物镜定位、校准配置和显微图像采集。
它不依赖桌面或 Tk。
契约服务在切换转盘前检查所选配置和物镜身份。
AI Chemistry Console 的 Furnace 工作区通过服务提供日常控制。直接调用算法不会取得服务租约，也不提供服务联锁。
真实运动前，操作员必须确认安全调焦行程及炉顶窗口的避让位置。

## Linux 环境

使用 Python 3.12 或更高版本。
在仓库根目录安装锁定版本的依赖：

```sh
uv sync --locked
```

默认的 `microscope` 依赖组包含 NumPy、opencv-python-headless、pyserial、Flask、waitress 和 minimalmodbus。
导入包不会打开相机或串口。
Toupcam 适配器为 `toupcam_camera.MicroscopeCamera`。
真实 Toupcam 采集必须具备匹配的 Linux 厂商库和设备权限。
主机配置见[部署指南](deploy.md)。

## 主机托管服务

安装器默认安装 `microscope` 服务。
启动服务前，安装锁定版本的 [Toupcam 库](deploy.md#toupcam-库)，并配置下文参数。
安装器在 `/opt/mg400/.venv` 中准备 `microscope` 依赖组，并安装 USB 访问规则。
它还准备默认的数据目录，不启动设备，也不创建校准值。

单元以 `1000:1000` 运行，具有 `dialout` 和 `video` 访问权限。
它设置 `LD_LIBRARY_PATH=/usr/local/lib/mg400`，监听 `127.0.0.1:8770`。
它从 `http://127.0.0.1:8769/` 读取炉控元数据。
`--bind`、`--port` 和 `--base-path`（默认 `/`）可改变监听默认值。炉控地址固定。

使用前，停止冲突的相机和电机程序。
用 `labctl start microscope` 启动显微镜。服务用 Toupcam 采集图像，用 AS5600 编码器读取转盘位置。
用 `labctl logs microscope` 检查故障，用 `labctl stop microscope` 停止服务。
单元没有 systemd 停止超时，允许清理完成。清理出错后，检查原因再重启。
日常真机使用前，操作员必须完成 `H-21`。

## 契约服务

显示服务选项时不会打开设备。以下命令也可启动模拟器：

```sh
uv run python -m microscope --help
uv run python -m microscope --demo --bind 127.0.0.1 --port 8770
```

演示模式使用模拟编码器电机和生成的显微图像。
其调焦限位和避让位置是合成值，不能作为硬件安全配置。
它把校准、快照和录像保存在私有临时目录中，关闭时删除该目录。它不读写 `/var/lib/mg400` 下的主机数据目录。
服务启动时才打开设备。配置无效时，以状态码 `2` 退出，systemd 不重启服务。
设备打开失败或服务运行失败时，以状态码 `1` 退出，systemd 在 10 s 后重启服务。每次启动都会复位控制板。
收到 `SIGINT`、`SIGTERM` 或 `SIGHUP` 后，服务取消工作，停止并禁用电机，关闭设备后退出。
清理失败时，退出状态码不为零。

| 配置项 | 配置内容 |
| --- | --- |
| `MG400_MICROSCOPE_SERIAL` | 控制板的稳定 `/dev/serial/by-id/` 路径。 |
| `MG400_TOUPCAM_SERIAL` | 可选相机序列号。它与索引只能设置一项。 |
| `MG400_TOUPCAM_INDEX` | 可选的非负相机索引。两项选择器都为空时，索引为 `0`。 |

物镜 ID：`0` = 5x，`1` = 10x，`2` = 20x，`3` = 50x。

编码器操作要求 microscope-motion-v3 固件。
受监督命令行工具使用 `src/microscope/calibrate.py` 中的固定值：

| 常量 | 值 | 含义 |
| --- | --- | --- |
| `FOCUS_LIMITS` | `0,10000` | 旧工具的调焦边界，单位为 `MICRO 4` 脉冲；这些值不能测量当前控制台的物理位置 |
| `SWITCH_FOCUS` | `0` | 旧工具的避让原点；控制台在当前调焦高度切换 |
| `HOME_SWITCH` | `False` | 没有调焦归零开关 |
| `NUDGE_WINDOW` | `20` | `objective_nudge` 的转盘范围，单位为整步，取 `0` 到 `20`。为 `0` 时，服务拒绝所有微调 |

使用旧工具前，验证其测量值。控制台改用操作员设置的累计调焦行程预算。
每次控制台操作时，服务设置相对脉冲原点，固件边界设为正负预算值。这些边界不是实测机械端点。

不得把演示限位复制到硬件。
下列路由路径相对于基础路径 `/`。
服务不检查令牌、`Host` 或 `Origin`。VPN 是访问边界。
POST 请求必须带 `Content-Type: application/json` 和 `X-MG400-Client`。
控制租约为 3 秒，工作期间必须续租。

| 路由 | 用途 |
| --- | --- |
| `GET /api/describe` | 契约版本、支持的命令、物镜 ID 和名称，以及租约行为。 |
| `GET /api/state` | 调焦位置和参考状态、限位、物镜 ID、转盘偏移、所选配置、转盘编码器参考、电机电源、相机、故障和命令结果。 |
| `GET /api/camera/microscope/settings` | 读取当前曝光、增益、硬件范围、支持的控制项和错误，不获取控制权。 |
| `GET /api/events` | 服务事件历史。 |
| `GET /api/turret-calibration` | 手动校准会话、草稿、已保存配置和选择状态。 |
| `POST /api/turret-calibration/<action>` | 持有显微镜控制权时执行 `begin`、`zero`、`record`、`finish`、`cancel`、`save`、`load`、`select`、`delete` 或 `upload`。校准不驱动电机。 |
| `GET /api/turret-calibration/profile/<id>` | 下载已保存配置的 JSON。 |
| `GET /api/focus-travel-limit`, `POST /api/focus-travel-limit` | 读取 `focus_travel_limit_pulses`。人工操作员或获授权的代理持有空闲显微镜租约时，可用 `{"pulses": 20000}` 设置。此操作不改变电机位置。 |
| `GET /api/autofocus-settings`, `POST /api/autofocus-settings` | 读取 4 个搜索半范围。人工操作员或获授权的代理持有空闲显微镜租约时，可设置 `five_x_half_range_pulses`、`ten_x_half_range_pulses`、`twenty_x_half_range_pulses`、`fifty_x_half_range_pulses` 中的任意非空子集。全部提交值必须有效，服务才一起保存，未提交字段保持不变。 |
| `POST /api/heartbeat`, `POST /api/renew`, `POST /api/release` | 取得、续期或释放普通控制权。 |
| `POST /api/command` | 提交动作和参数。`202` 响应返回命令 ID，不代表命令完成。 |
| `POST /api/stop` | 任何带 `X-MG400-Client` 请求头的客户端都能停止，无须持有控制租约。读取其 `confirmed`、`pending` 或 `unconfirmed` 结果。 |

通过 `POST /api/command` 调用 `set_camera_settings`，可设置 `auto_exposure`、`exposure_us`、`gain` 的非空子集。
曝光使用整数微秒。增益使用 SDK 的整数百分比值。
设置手动曝光或增益前，必须关闭自动曝光。同一请求可以关闭自动曝光并设置手动值。
`auto_white_balance` 不接受参数，请求 1 次自动白平衡调整。命令完成只确认请求，不证明颜色调整已收敛。
两项操作都使用普通控制租约和空闲准入检查。按相机返回的范围和支持标志操作。
写入失败后，刷新设置，因为部分值可能已改变。

运动命令包括带 `id` 的 `select_objective`、带 `steps` 的 `objective_nudge`、带 `mode`（`full` 或 `local`）的 `autofocus`，以及带相对 `steps` 的 `focus_move`。
`autofocus_sequence` 按 5x → 10x → 20x → 50x 运行，失败时停止。它没有参数，移动前必须通过编码器识别到 5x。自动对焦从当前高度开始。`snapshot` 接受可选的 `path`。
选择或微调物镜、按物镜自动对焦时，必须有完整的 schema-7 编码器配置和有效的转盘零点。手动 `focus_move` 保留相对脉冲限位，不要求编码器配置。
执行下一动作前，读取对应的 `last_command` 结果。`select_objective` 允许任意顺序，并保持当前调焦高度。服务发送已存轴转数的 `OBJ GOTO`，等待实测到位。移动不跨过 50x 与 5x 之间的空缺。

Uno 通过 A4/SDA 和 A5/SCL 读取 AS5600。电机释放时仍读取角度。重启会使累计转数参考失效。`turret_encoder` 报告 `boot_id`、`reference_revision`、`referenced`、当前和目标转数、状态及读数年龄。重启后，手动对准 5x 并设置零点。已存物镜位置不变。

转盘静止时，控制台和自动对焦按已存位置的 ±100 个编码器累计计数识别物镜。如果匹配的物镜超过 1 个，物镜状态显示为未知。再次选择该物镜时，固件仍按四分之一步细分下的 ±5 个计数定位。

固件重试短暂的编码器读取失败。超过配置的等待时间仍没有新反馈时，停止转盘脉冲。磁铁信号无效或参考丢失会明确报错。服务不会重复发送结果未知的运动命令。

`objective_nudge` 保留整步参数 `-10`、`-1`、`1`、`10`。服务按每轴转 200 整步换算编码器目标。`NUDGE_WINDOW` 继续限制累计微调。`objective_offset_steps` 报告相对微调，转动失败或中断后变为未知。选择物镜会恢复已存目标，即使用户用手转离了该位置。

调焦移动和自动对焦使用新的相对脉冲参考。自动对焦从操作员准备的当前高度开始，不要求初始高度记录。
自动对焦使用显微镜图像清晰度。每个物镜有独立的可设置搜索半范围，单位为四分之一步脉冲。5x、10x、20x 默认使用 `5000`，50x 默认使用 `3000`。已保存的设置优先于默认值。搜索范围和累计行程预算都不能证明物理行程范围。
对焦评分平坦，或最佳评分位于窗口边缘且该边缘不是对焦限位时，自动对焦失败。
录像期间，自动对焦不改变防抖设置。
快照在运行根目录内新建 PNG。目标已存在时，服务在派发前以 HTTP 400 拒绝。
真实和模拟显微镜快照的 `captured_at` 都使用主机系统时间。
这个时间戳不代表传感器曝光时间。

## 调焦参考与控制交接

控制台使用 4 个转盘编码器位置。界面没有 **Set focus zero** 或粗定位按钮。
操作员准备当前高度。自动对焦在所选物镜的范围内按图像清晰度搜索。
可以按任意顺序直接选择物镜。按需单独执行 **Autofocus**。操作员负责检查机械避让空间并决定选择顺序。
组合流程可选，从当前 5x 高度开始，每次验证自动对焦后才切换下一个物镜。物镜之间保持调焦电机通电，最后释放调焦轴后再次检查末端物镜。失败或 Stop 会阻止后续步骤。
调焦脉冲计数是相对测量。齿轮可能打滑，释放后的调焦电机不保持位置。
物镜移动前，服务检查当前编码器参考。`focus_reference: "relative_command"` 表示脉冲位置属于当前命令，不是绝对物理坐标。
手动预算默认为 `20000` 个四分之一步脉冲，必须是 `1` 到 `2147483647` 之间的整数。请按机构选择合适的值。服务把该值保存在 `/var/lib/mg400/calibration/microscope/focus-travel-limit.json`。
每个自动对焦半范围接受 `4` 到 `1000000` 之间的整数。服务把全部范围保存在 `/var/lib/mg400/calibration/microscope/autofocus-settings.json`。旧文件只有 5x 设置时，保留该值，其他物镜使用默认值。单次自动对焦的累计预算为半范围的 `16` 倍，不另加定位预算。组合流程预算为 4 个半范围之和的 `16` 倍，不另加定位预算。每条命令接受时固定其设置。服务不会静默把搜索范围缩小到手动预算。

操作结束后，通过 `POST /api/release` 释放控制权，再由另一客户端取得控制权。
释放不会延长租约。后续操作必须重新检查当前参考。

运动成功时，服务释放调焦轴，并清除内部脉冲参考。自动对焦还必须在释放后通过最终清晰度检查，才算成功。下次移动物镜时，服务使用最新的编码器读数。
显式停止、租约到期、固件复位或调焦参考状态变化也会使脉冲参考失效。
发送每次调焦运动的脉冲前，服务按当前固件边界检查请求的移动量。
命令可能先以 HTTP `202` 接受，再在工作线程的图像或行程检查中失败。读取 `last_command.result` 和 `last_command.message`。
已接受的图像运动命令失败时，服务请求停止和禁用电机，并清除参考。无法识别物镜时也不保留参考。
接收阶段拒绝请求时，不启动命令。例如，缺少完整配置或已知转盘微调越界时返回 HTTP `409`。
仅操作相机的命令（快照、录像、稳像、相机设置、白平衡）被拒绝或失败时，服务不停止电机，不改变参考，也不锁定。
空闲时读取状态失败，服务通过当前串口连接重试。
服务先检查 `VERSION`，再用 `STATUS` 读取最新状态。服务不会重复运动命令。
编码器离线时，Arduino 会继续检查编码器。
读数恢复后，检查 5x 零点。如果零点丢失，手动对准 5x。然后选择 **Set 5x zero**。

命令或停止结果不确定时，服务锁存故障，锁定普通命令。
停止仍可用，但成功停止不会清除该故障。
`stop_recording` 和 `enabled: false` 的 `record_with_sequence` 也仍可用。
排除原因后，通过受控的服务重启重新连接。检查所选配置和当前相机画面。
不得自动重试结果未知的运动，也不得用缓存位置建立参考。

## AI Chemistry Console 操作

显微镜服务没有网页。在 AI Chemistry Console 的 Furnace 工作区操作显微镜：

1. 在显微镜卡片上选择 **Take control**。其他客户端持有租约时，控制台无法取得控制权，也不接管自动化控制。
2. 打开 **Operation**。查看所选配置、自动对焦状态和电机电源状态。
3. 在物镜按钮旁的 **Lens calibration** 中选择已保存的完整配置。5x、10x、20x 和 50x 按钮使用配置中记录的电机轴转数。服务重启后保留所选配置。按钮显示 `GET /api/describe` 中 `select_objective` 的 `id.names` 给出的物镜倍率。没有名称的物镜显示 ID。
4. 在工作焦点处，展开 **Turret**，用 **−10**、**−1**、**+1** 或 **+10** 按整步转动转盘。按钮旁显示转盘偏移及其上限。
5. 用 **Autofocus** 对焦当前物镜。它使用已设半范围和服务的 `local` 模式。各物镜都从当前高度开始。要自动完成全部物镜，先放好 5x，再选择 **Focus 5× → 50×**。
6. 在 **−** 和 **+** 之间填写脉冲数，再用 **−** 或 **+** 在限位内点动。
7. 展开 **Recording**，用 **Save snapshot** 保存快照。

在 5×、20× 和 50× 之间切换物镜后，可在 **Operation** 的 **Lens offset** 区域将同一特征移回视野中心附近。
保持显微镜控制权，选择 **Take stage control** 获取位移台控制权。选择完整的[物镜偏移配置](sample-search.md)，在 **Lens change** 中选择切换方向。
核对 X/Y 偏移量的正负和数值（单位为转）。每次切换物镜后，只点击一次 **Apply offset**。
每次应用时，控制台将偏移量加到当前编码器读数上，先移动 Y 轴，再移动 X 轴。物镜、焦点和插杆位置保持不变。要中断移动，请点击 **Stop stage**。

未选择完整配置时，物镜、微调、点动和自动对焦按钮不可用。已有完整配置和控制权时，空闲期间可以选择任何物镜，无须先自动对焦。
转盘偏移未知，或微调会使偏移超出上限时，对应的微调按钮不可用。
`objective_offset_limit_steps` 为 `0` 时，卡片不显示微调按钮。
显微镜命令失败时，卡片显示该命令及原因，直到出现下一条命令结果。
控制台每条命令只发送 1 次，不自动重试。下一动作前，读取命令结果。
**Stop** 无须持有控制权。
控制台停止续租后，租约到期，服务停止并禁用两轴，参考随之失效。

在 **Manual travel limit** 中填写自定义整数，或选择预设：`200`、`500`、`1000`、`2000`、`20000`。空闲时选择 **Apply**。此值限制手动累计调焦脉冲，不是绝对位置。自动对焦先选择 **Lens**，填写 **Search half-range**，再选择 **Apply**。预设为 `100`、`300`、`500`、`1500`、`3000`、`5000`、`10000`。半范围 `5000` 表示 ±`5000`，总跨度为 `10000`。页面显示全部 4 个已存范围。切换物镜会保留未存编辑；应用只保存当前物镜。获授权的代理可以修改这些操作设置。校准编辑仍只允许人工操作。
**Autofocus status** 显示物镜、阶段、扫描阶段、分数、已验证步骤、实际扫描半范围、累计移动预算和失败原因。`autofocus_run.search_half_range_pulses` 报告当前或上次扫描固定使用的范围。累计移动预算显示已用和允许的累计脉冲，不是搜索跨度。完成步骤来自服务验证。组合流程的中间步骤在通电时验证；末端物镜还要通过释放后检查。
**Calibration** 包含人工校准和配置管理。两个子页面都保留 **Stop**。
电机电源状态显示启用、释放或休眠。移动前，驱动器先从休眠唤醒，再发送脉冲。
保留的标记观测不代表空闲时持续跟踪。标记 Y 不控制自动对焦。
图像运动操作完成后，调焦电机释放。同一操作的各次移动之间保持启用，包括自动对焦扫描。
长时间空闲后，驱动器进入休眠。见[电机固件](../firmware/microscope-motion-v3/README.md)。

### 相机设置

在 **Furnace** 中，打开显微镜的 **Operation** 标签，再展开 **Camera settings**。
展开面板会读取当前相机值。**Refresh** 更新读数，并保留未应用的编辑。

1. 取得显微镜控制权，等待服务空闲。
2. 设置 **Auto exposure**。选择 **Apply** 前，复选框只修改草稿。
3. 手动控制时，关闭 **Auto exposure**。按相机显示的范围填写 **Exposure (ms)** 和 **Gain (%)**。
4. 选择 **Apply**。命令完成后，检查返回值和实时画面。
5. 要自动调整颜色，选择 **Auto white balance**。它请求 1 次调整，不启用连续白平衡。

草稿关闭自动曝光，且相机报告支持并提供有效范围时，手动字段才可用。
面板显示读取错误和不支持的控制项。写入失败后，用 **Refresh** 查看实际设置，再作修改。
面板按需读取设置，常规仪表盘轮询不会读取这些值。
这些运行时设置影响两个 Console 共用的显微镜画面。它们不改变其他相机。
Console 不保存这些设置，也不在服务重启时重新应用。

| 预览路由 | 结果 |
| --- | --- |
| `GET /api/camera/microscope/mjpeg` | 服务按相机帧率以 MJPEG 格式发送新帧。服务先按整数倍把图像缩小到 `1296x972` 以内，再把宽和高裁到 8 的倍数。`2592x1944` 的画面变为 `1296x968`。 |
| `GET /api/camera/microscope/full.mjpeg` | 供压缩视频使用的原尺寸 MJPEG，最高 15 fps。配置的帧尺寸为 `2592x1944`。从已有相机所有者读取，不缩放或裁剪。 |
| `GET /api/camera/microscope/diagnostics` | 只读相机时序和 SDK 设置。不接受查询参数，不获取控制权，也不改变相机设置。 |
| `GET /api/camera/microscope/frame.jpg` | 相机原尺寸的单张 JPEG，没有更新的帧时返回 `204`。 |
| `GET /api/camera/microscope/still.png` | 最新帧的原尺寸无损 PNG，没有帧时返回 `204`。不接受查询参数。 |

诊断信息包括曝光、增益、相机速度、SDK 帧率、采集帧数和处理耗时。不支持的读数保持未知，并附错误说明。排查性能问题时读取此路由；常规仪表盘状态轮询不查询 SDK。预览限制是上限，不保证相机达到该帧率。编码耗时计入帧间隔。

用 `labctl microscope frame microscope [--png] [--out PATH]` 保存单帧图像。默认格式为 JPEG。
预览请求接受可选的非负 `after_id` 游标。
每张 JPEG 带 `X-Frame-Id` 和 `X-Captured-At` 响应头。时间戳使用主机系统时间。
不得跨相机比较时间戳，也不得将其作为传感器曝光时间。
MJPEG 视图的所有观看者共用每帧的 1 次 JPEG 编码。
go2rtc 通过 HTTP 读取 `/api/camera/microscope/full.mjpeg`，供两个控制台使用。H.264 码率上限为 3 Mbit/s，使用 NVENC 的 H.265 上限为 2 Mbit/s。缩小的 `/api/camera/microscope/mjpeg` 回退保持不变。视频帧率上限不改变全分辨率采集、自动对焦或录像。参见[摄像头](olares.md#摄像头)。
最多同时保留 4 个 MJPEG 响应。额外的流返回 `503`，关闭其他预览后再连接。
该限制为控制请求保留工作线程，但不保证停止响应时间。
预览请求不获取控制权，也不续期。服务关闭时先等已接受的读取请求完成，再关闭相机。

## 录像与炉控序列

在 Furnace 工作区录制本服务已独占的相机。
录像命令要求有效的普通控制权和空闲服务，不取得炉控控制权，也不启动炉控序列。
控制台页面为进行中的录像持有显微镜租约时，控制台自行续租，并等待页面心跳最多 120 秒。标签页隐藏、笔记本休眠或短于 120 秒的网络中断不会结束录像。
超过 120 秒无心跳时，控制台停止录像，保持租约直到收尾结束，然后释放。页面通知显示控制结束的原因。尚未开始的预备序列录像直接结束，没有摘要。
该页面持有的其他设备仍使用 3 秒心跳超时。**Release**、**Release all** 和页面关闭会结束录像，且不收尾。

| 动作 | 参数与结果 |
| --- | --- |
| `start_recording` | 提供新的 `recording_id`，恰好包含 32 个小写十六进制字符。可选字段为 `run_name`、`mode`、`capture_interval_seconds` 和 `output_fps`。 |
| `stop_recording` | 提供同一客户端正在录制的 `recording_id`。完成条件包括采集关闭、摘要视频编译，以及设置 `MG400_FURNACE_ARCHIVE_DIR` 时的归档复制。 |
| `record_with_sequence` | 用 `enabled: true`、新的 `recording_id` 和可选录像字段预备单次录制。用 `enabled: false` 和该 ID 取消。 |
| `set_stabilization` | 用布尔值 `enabled` 改变相机防抖状态。服务启动时防抖为关闭。 |

控制台提供 **Start recording** 和 **Stop recording**。**Record next furnace sequence** 预备序列录制，**Cancel sequence recording** 取消预备。
**Furnace > Operate** 中的 **Image stabilization** 开关显示当前状态，并切换相机防抖。先取得显微镜控制权，再使用开关。
移动位移台时，保持防抖关闭。开启后，防抖会平移预览和录像画面，并用镜像像素填充露出的边缘。Sample Search 原始帧不经过防抖。
卡片把 **Run name**、**Mode**、**Interval s** 和 **Output fps** 作为 `run_name`、`mode`、`capture_interval_seconds` 和 `output_fps` 发送。**Live** 模式不发送间隔。
可选运行名称最多包含 80 个可打印字符，不能用来选择文件路径。
`time_lapse` 默认每隔 30 秒采集一帧，输出帧率为每秒 1 帧。
`live` 默认输出帧率为每秒 30 帧，没有采集间隔。
显式 `capture_interval_seconds` 范围为 0.1 至 3600，显式 `output_fps` 范围为 0.1 至 120。
`live` 拒绝 `capture_interval_seconds`。可用磁盘空间低于 2 GB 时，`live` 录像停止。录像超过 1024 个分段（约 170 小时）时失败。

读取 `recording`、`recording_sequence`、`last_result` 和匹配的 `last_command` 回执。
报告成功前，检查录像 ID、命令 ID、动作、客户端和预期结果。
结果未知时，不自动重试。
移动或收尾期间，控制台的普通录像控件不可用，但 Stop 仍可用。

预备序列录制时，炉控状态必须新鲜、健康且空闲。
服务等待新的序列 `started_at`，随后只录制该序列。
同一序列必须进入 `complete` 或 `cooling`，才能正常收尾。
每次预备只生效一次。监视器不能取得或续期控制租约。

服务以 1 Hz 轮询炉控状态，逐帧元数据读取缓存值。
`video.timestamps.csv` 的列保持不变。
演示模式使用生成帧，不连接炉控。除非嵌入程序提供模拟读数，否则元数据留空。

炉控读数不可用时，元数据字段留空，并添加服务事件，采集继续。
读取失败 1 次后，服务保留上一个健康样本。连续失败 2 次后，字段留空。事件包含错误文本。
缺少回复不代表序列结束。序列标识改变或序列不健康时，不正常完成录像。

服务在 `/var/lib/mg400/recordings/` 内独占预留录像 ID。
输出文件创建时即为私有，并拒绝已存在或不安全的目标。
完成收尾的录像保留视频分段、`video.timestamps.csv` 和目标时长为 3 分钟的摘要视频。较短片段不会延长。
取消或失败的录像保留已有本地文件，不保证生成摘要视频。
收尾要求已有采集帧和有效媒体，主机必须装有 FFmpeg 和 ffprobe。
缺少 `ffmpeg` 或 `ffprobe` 时，录像失败，错误信息写明缺少的程序。
服务日志记录每次录像失败的原因，用 `labctl logs microscope` 查看。
收尾后，录像保存在 `/var/lib/mg400/recordings`。
每个录像是目录 `/var/lib/mg400/recordings/<recording_id>/`，含 `run.json`、10 分钟分段 `video_0001.mp4`、`video_0002.mp4` 等、`video.timestamps.csv` 和 `<recording_id>_shortened_3_min.mp4`。
设置 `MG400_FURNACE_ARCHIVE_DIR` 时，收尾把该目录复制到 `<archive>/<recording_id>/`，不替换已有副本。

要在录像上显示炉温，运行 `uv run python scripts/recording_overlay.py <run-directory> --out <file>.mp4`。
脚本从 `video.timestamps.csv` 读取 PV 和 SV，画在每帧左下角，并写出 1 个新的 MP4。输出文件已存在时，脚本拒绝写入。脚本不修改录像目录中的文件。
`--minutes` 设置曲线时间窗口（默认 30）。`--speed` 设置播放倍速。运行脚本的用户必须能读取录像目录；否则使用副本或归档副本。

Stop、释放控制权、租约到期和关闭都会立即撤销录像权限。电机停止指令不等待编码器。
电机命令被拒绝或失败、服务锁存故障时，服务停止电机，但不结束录像。用 `stop_recording` 收尾录像。
可选参数 `wait_s` 在同一个 `0..15` 秒限时内观察电机和录像的清理结果。
`pending` 表示已接受的清理尚未结束，`unconfirmed` 表示清理失败。
已接受的录像工作结束前，服务保持忙碌。开始新工作前，检查停止结果。
编译器和归档回调在报告成功前检查取消状态。权限撤销后，工作不能恢复或自动重试。

编排技能 `microscope.record(chip_id, seconds, run_name='', mode='time_lapse')` 使用同一受控命令流程。
使用有限的正数时长，并为步骤设置足够完成收尾的截止时间。
技能在派发前保存有大小限制的 JSON 意图记录，只在收到精确的收尾回执后保存完成清单。
清单关联芯片、运行、步骤、录像 ID 和媒体文件名。媒体和逐帧 CSV 数据保留在录像目录中。
芯片档案可下载清单，但不跟随其中的文件名，也不通过运行存储提供视频。
取消或结果未知时，意图记录保留，不生成虚假的完成附件。

## Python 接口

向算法类显式传入相机和电机对象。
软件测试使用模拟对象。

| 接口 | 用途 |
| --- | --- |
| `microscope.autofocus.AutoFocuser` | 连续粗调焦扫描及自适应精调焦扫描。 |
| `microscope.aruco_locator.Locator` | 测量历史图像中的标记位移。 |
| `microscope.encoder_control.EncoderTurretMixin` | 使用 AS5600 参考和已存轴转数定位物镜。 |
| `microscope.aruco_switch.ArucoObjectiveSwitcher` | 历史相机定位算法，v3 服务不使用它。 |
| `microscope.objective_calibration.ObjectiveCalibrator` | 根据图像位移图谱校准物镜运动。 |
| `microscope.light_calibration.LightObjectiveCalibrator` | 通过短行程扫描和自动调焦对准已知参考视图。 |
| `microscope.motors.MotorController` | 管理显式串口连接和命令回复。 |
| `cameras.usb.enumerate_usb_cameras` | 列出 Linux 相机元数据和稳定设备路径，不打开采集。 |

图像位移、电机指令行程和固件位置是不同的值。
标记参考不能证明机械就位或避让空间安全。
调用方必须处理取消，并在工作结束时关闭相机连接、停止或禁用电机。

## 校准与运行文件

| 目录 | 内容 |
| --- | --- |
| `/var/lib/mg400/calibration/microscope` | 转盘编码器配置、校准 CSV 文件和参考图像。 |
| `/var/lib/mg400/runs` | 自动调焦曲线、物镜切换日志和图像分析输出。 |

校准路径使用 `microscope.paths.calibration_path()`，运行路径使用 `microscope.paths.run_path()`。
相对路径按对应根目录解析。
绝对输出路径必须位于对应根目录内。
根目录必须为绝对路径，不得包含父目录跳转。
解析路径不会创建文件。

v3 服务使用 `turret_profiles/` 中的编码器配置。拆除侧视相机不影响这些配置。
离线分析时，旧版定位器从校准根目录的 `side_camera_images/` 读取 `microscope.aruco_locator.REFERENCES` 列出的文件。
图像尺寸和标记 ID 必须与预期值一致。
包内不附带历史 CSV 文件或图像。

输出辅助函数以 `0750` 创建目录，以 `0640` 创建文件。
进程 umask 可以进一步收紧权限。
现有输出目录和文件必须归当前用户所有，并保留私有权限。
写入函数拒绝父目录跳转、符号链接和带多个硬链接的文件。
不得用仓库路径或公共共享目录代替配置的根目录。

## 电机兼容性

把 `MG400_MICROSCOPE_SERIAL` 设为 Uno 的稳定 `/dev/serial/by-id/` 路径。服务以 `115200` 波特率打开端口并查询 `VERSION`。编码器定位要求 `VERSION microscope-axes 3.x.y`。解析器保留旧调焦协议支持，但旧固件不能执行新的编码器校准和定位。

`OBJ ZERO` 以人工对准的 5x 建立原点。`OBJ GOTO <rotations>` 请求带符号的绝对轴位置。`OBJ_REF` 报告启动标识、零点版本、原始角度、累计计数、状态和目标。控制器等待实测完成。Stop 可中断等待。结果未知时，必须显式恢复，不得重发命令。

调焦保留相对脉冲协议、定时脉冲、加减速、D6/D7 休眠输出、30 秒空闲释放和 120 秒空闲休眠。自动对焦从当前高度开始，在静止位置采样。接线、命令、时序和手动上传见 [v3 固件指南](../firmware/microscope-motion-v3/README.md)。V2 保存在 `firmware/legacy-firmware/microscope-motion-v2/`。

Python 接口保留 `focus_move_async()`、`wait_focus_done()` 和 `focus_move()`。新调焦命令等待 `DONE FOCUS POS`。只有精确的旧版 `ERR UNKNOWN_COMMAND` 版本回复才选择估算等待。

## 引导式转盘校准

打开 **Furnace → Microscope → Calibration**，取得显微镜控制权。

1. 选择 **New profile**，保留或修改日期名称。选择 **Start calibration**，两个电机保持释放。
2. 手动转到 5x。选择 **Set 5x zero**，重置编码器转数并记录 5x。
3. 依次手动转到 10x、20x 和 50x，各记录一次。服务读取轴转数，不发送移动或图像采集命令。
4. 选择 **Finish calibration**，再选择 **Save & use**。加载已存配置可编辑。未完成草稿可以保存。列表支持选用、上传、下载和删除。

上传 JSON 必须符合 schema 7，且不超过 `2 MiB`。每次上传生成新的配置 ID。

Arduino 重启后，手动对准 5x，在 Operation 中选择 **Set 5x zero**。此操作恢复实时参考，不改写已存配置。运行中改变零点会使该操作的参考失效。

配置位于 `/var/lib/mg400/calibration/microscope/turret_profiles`。Schema 7 的 `positions` 保存 ID `0`、`1`、`2`、`3` 的实测 `rotations` 和记录证据。`simulated` 标志区分预览配置和硬件测量。真实服务不能选用模拟配置。5x 为零点，其余位置按同一有符号方向排列，不绕过转盘空缺。无须侧视图像、标记坐标或调焦高度记录。

迁移只删除已停用的侧视转盘配置及其中的校准图像。Sample Search XY 和 Lens Offsets 配置保留。原有转盘绑定不被静默改写。绑定到已删除转盘配置的记录可能显示不兼容。

运行 `scripts/remove_legacy_turret_profiles.py --profiles-dir <turret_profiles-directory>` 前，停止配置写入。它预览要删除的旧文件和内嵌图像数量。添加 `--apply` 后才删除。它保留编码器配置和其他目录，拒绝未知文件和链接文件。服务启动时不会自动清理。

只有人工可以创建、记录、编辑、上传、删除或归零转盘校准。智能体可以选用完整配置并调用已发布的 Operation 命令。人工负责检查机械避让空间。自动对焦从当前准备的高度开始。

## 受监督的校准

以下工具用显微镜图像执行旧版校准流程，不生成 v3 编码器配置。使用 v3 控制板时，请按上文的引导式转盘校准步骤操作。

这些命令必须由操作员在交互终端运行。输入和输出都必须是 TTY。
不得从代理、服务契约、编排器、AI Chemistry Console 或无人值守脚本运行。
工具不会自动停止其他服务。
启动前，操作员必须释放冲突的显微镜和相机占用。
用 `sudo labctl calibrate` 运行。它以 UID `1000` 和主机的 `MG400_*` 配置运行工具。

把 `MG400_MICROSCOPE_SERIAL` 配置为控制板的稳定路径。
校准的主相机使用 `MG400_TOUPCAM_SERIAL` 或 `MG400_TOUPCAM_INDEX`，不得同时配置。
这些命令的运动还必须具备上表所列的 `H-06` 实测限位、避让位置和归零开关配置。
缺少测量值时，工具拒绝启动。不得用演示值代替。

校准运动前，工具必须收到显微镜相机的有效首帧，并独占串口。

### 零点与运动规则

这些规则适用于下述交互式命令行校准工具。控制台的转盘校准使用上文的引导流程。
受监督的配置控制台采用下述独立人工测量规则。

实测限位和避让位置采用 `MICRO 4` 坐标。
当前细分为 `m` 时，下限为 `ceil(MIN * m / 4)`，上限为 `floor(MAX * m / 4)`。
向内取整后必须仍有可用行程。避让位置和请求的绝对位置必须能够精确换算。
工具拒绝不能整除或超出限位的坐标。

没有归零开关时，操作员在避让位置设零。`SWITCH_FOCUS` 必须为 `0`。
配置了开关时，`FOCUS HOME` 建立归零原点。它不会退回 `FOCUS ZERO`。
实测限位和避让位置必须采用同一个归零原点。
每次调焦移动都必须具备当前零点和实测限位。
每次转盘移动还要求调焦轴静止在避让位置，下述有界校准移动除外。

首次运动必须明确确认零点。
实际改变细分或禁用调焦前，工具先用当前有效零点移动到避让位置。
操作后，工具停止两个电机，并再次要求确认：

1. 观察调焦轴和物镜。
2. 检查调焦轴位于避让位置，且物镜已避开窗口。
3. 在 60 秒内输入 `CLEAR` 并按回车。

每次提示都会丢弃此前的输入，必须重新回答。
确认后，工具执行 `FOCUS ZERO` 或 `FOCUS HOME`，再发送换算后的限位。
其他回答、输入结束、超时、复位、断连或图像失败都会触发两个电机的停止和禁用清理。
命令随后以非零状态结束，不会自动重试或恢复零点。
清理错误会报告失败，不能证明硬件已停止。
取消以及 `SIGINT`、`SIGTERM` 或 `SIGHUP` 采用相同的清理规则。

### 校准命令

以下命令显示选项，不打开设备：

```sh
sudo labctl calibrate --help
```

校准命令必须遵守上述监督规则：

| 命令 | 操作与默认输出 |
| --- | --- |
| `sudo labctl calibrate reference` | 采集原始 PNG，保存为 `objective_reference.png`。不归零、不设零，也不移动调焦轴。 |
| `sudo labctl calibrate objective` | 执行物镜校准，写入 `objective_calibration.csv`。 |
| `sudo labctl calibrate light` | 执行轻量物镜校准，写入 `light_objective_calibration.csv`。 |

`--reference` 为物镜或轻量物镜校准选择私有校准 PNG，默认为 `objective_reference.png`。
`--output` 选择 `/var/lib/mg400/calibration/microscope` 内的文件。
校准可以替换现有的自有私有输出文件。若要保留原结果，选择其他输出名称。
运行失败或被停止时，工具保留现有文件，并把日志写入 `<name>.failed.csv`。
运行结束但结果不稳定时，工具写入文件，并以状态 `1` 退出。
参考图像采集必须通过终端和设备占用检查，但不要求运动测量值或零点确认。
它接受 `[focus]` 中的相机尺寸，并在清理时停止和禁用电机。

`--settings FILE` 读取 TOML 文档。
校准时，`[focus]` 提供调焦配置，`[calibrator]` 提供算法选项，`[scan]` 提供扫描选项。
工具拒绝未知段、未知名称和无效值。
默认值保留原 GUI 配置。支持的名称和默认值见 [calibrate.py](../src/microscope/calibrate.py)。
相机尺寸默认为 `2592x1944`。

### 工作焦点处的校准

`NUDGE_WINDOW` 是实测转盘范围，单位为整步。
为 `0` 时，保留上述避让行为。`1` 到 `20` 允许工作焦点处的有界移动。
其他值会拒绝启动。在校准工具中，此模式仅适用于物镜和轻量物镜校准。服务的 `objective_nudge` 使用同一范围。

使用 `H-06` 在靠窗口的调焦限位处测得的值，测量时逐个把物镜置于工作位置。
该范围必须保证每个物镜在两个方向都保留物理余量。
不得从校准数据估算此值，也不得采用其他显微镜的测量值。

范围为正时，两条命令都必须提供 `--focus-start N`，单位为实测 `MICRO 4` 坐标，且必须在调焦限位内：

```sh
sudo labctl calibrate objective --focus-start N
sudo labctl calibrate light --focus-start N
```

把 `N` 替换为实测调焦起点坐标。
首次输入 `CLEAR` 前，检查调焦轴在避让位置，且物镜在工作位置。
工具随后移动调焦轴到 `N`，并按 `[focus]` 配置执行一次局部自动调焦。
若 `N` 到限位的距离小于 `local_half_range`，调焦轴向内移动，直到局部窗口位于限位内。
光路校准在其粗扫细分下再执行 1 次局部自动调焦。它把 `[focus]` 的脉冲值从 `MICRO 4` 换算到该细分，并以同样方式把窗口移到限位内。

每次转盘移动都必须具备当前零点、实测限位和静止的调焦轴。
工具从首次确认时的转盘位置起累计指令位移，单位为 `1/16` 整步。
允许位移从负的配置范围到正的配置范围，包含边界。
细分改变和后续 `CLEAR` 不会重置此原点。
若移动将超出范围，工具在发送前停止并禁用两个电机，然后结束命令。

改变细分时，工具仍在零点失效前移动调焦轴到避让位置。
提示会先说明调焦返回位置，再要求新的 `CLEAR` 回答。
设零或归零并发送换算限位后，调焦轴按新细分返回先前位置。
返回位置取最近的整数脉冲，且必须在限位内。
仅在此模式下，校准的调焦禁用请求改用 `STOP FOCUS`，保留零点。
完整物镜切换仍只在避让位置转动转盘。

### 受监督的配置控制台

使用此控制台测量 `H-06` 的避让位置、行程限位和转盘范围：

```sh
sudo labctl calibrate setup
```

先停止显微镜服务。操作员必须能触及急停，并看清调焦轴和所有物镜。
控制台必须使用交互输入、交互输出和独占串口。
它不要求 `H-06` 数值，也不打开相机。
它不接受 `--settings`、`--output` 或 `--focus-start` 选项，也拒绝自定义 `--reference`。
它不写配置文件，也从不发送 `FOCUS LIMIT`。

控制台使用 `MICRO 4`，调焦速度为 `200` 脉冲/秒，转盘速度为 `40` 脉冲/秒。
每次移动完成后，控制台才接受下个移动按键。
直接按单个键，不按回车。`0` 的确认要求在 60 秒内输入 `CLEAR` 后按回车。
在 300 秒内输入新的按键。此前排队的输入不能授权另一次移动。

| 按键 | 动作 |
| --- | --- |
| `a` / `z` | 调焦 `+1` / `-1` 脉冲。 |
| `s` / `x` | 调焦 `+10` / `-10` 脉冲。 |
| `d` / `c` | 调焦 `+100` / `-100` 脉冲。 |
| `f` / `v` | 调焦 `+1000` / `-1000` 脉冲。 |
| `j` / `l` | 转盘 `-1` / `+1` 整步。 |
| `u` / `o` | 转盘 `-10` / `+10` 整步。 |
| `m` | 把当前转盘计数标为显示原点。 |
| `0` | 要求新输入 `CLEAR`，然后发送 `FOCUS ZERO`。 |
| `q` | 停止并禁用两个电机，然后退出。 |

没有动作的按键会停止两个电机，移动期间也有效。
移动期间，`q` 和输入结束会停止并退出。
控制台丢弃移动期间输入的运动按键、`m` 和 `0`。
输入结束、拒绝、超时、复位或断连会停止并禁用两个电机，然后结束控制台。
控制台在运行中和结束时打印已完成动作的调焦计数及转盘位移。
移动中断后，当前位置可能未知。
这些计数不能测量物理位置，也不能证明已避开窗口。
观察每次移动，并另行记录实测值。控制台不会写入这些值。

### 导入现有校准数据

操作员检查源数据后，在 Olares 运行导入：

```sh
sudo labctl calibration import microscope DIR
```

把 `DIR` 替换为 Objective-Control `3a2dad0` 的数据目录。
导入器选择 `objective_views/`、`side_camera_images/`、`objective_reference.png` 和根目录的 CSV 文件。
它复制目录内容，拒绝符号链接及不安全的选中文件，并列出每个已复制路径。
目标已存在时拒绝复制，不会覆盖。
目标目录归 `1000:1000` 所有，权限为 `0750`。文件归 `1000:1000` 所有，权限为 `0640`。
后续复制失败时，已完成的副本保留。再次尝试前，先检查这些副本。
导入器不打开设备。在 Olares 上运行导入。

## 离线检查

以下显微镜测试使用模拟串口、生成的图像和临时数据目录：

```sh
uv run pytest -q tests/test_microscope_*.py
```

这些测试不连接实验室电机，不打开原生相机，也不向实验室硬件发送命令。
测试通过不能确定物理行程限位、安全避让位置或真实相机带宽。
