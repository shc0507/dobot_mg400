[English](vision.en.md)

# 视觉服务

YOLO 从摄像头图像中检测无标签芯片和机械臂。
芯片身份由槽位和运行记录确定。QR 和 Micro QR 读取器保留用于晶圆侧标签。
相机校准使用机械臂和托盘上的 ArUco 标记，与芯片检测分开。
go2rtc 管理摄像头。视觉服务读取其 JPEG 接口，不打开摄像头设备。
只有启动服务或收到请求时，服务才加载模型或执行推理。

## 运行环境与启动

真实模式使用 `vision`、`vision-gpu` 依赖组和经过校验的本地模型权重。
运行环境见 [视觉运行环境与 GPU 使用](adr/0006-vision-runtime.md)。
服务不会在预测期间下载模型。
加载 Ultralytics 前，服务设置 `YOLO_OFFLINE=1`。此后，无论其 `settings.json` 如何设置，Ultralytics 都不发送使用统计或错误报告，也不检查软件包更新。
部署另见 [主机部署](deploy.md)。

在仓库根目录启动离线演示：

```sh
uv sync
uv run python -m vision --demo
```

演示模式读取 `tests/fixtures/vision/scene.ppm` 和 `tests/fixtures/vision/detections.json`。
演示摄像头 1、2 和 4 使用相同的图像和检测结果。
演示使用真实 QR 读取器和模拟定位器，不导入 torch，也不访问摄像头。
演示结果不能验证真实模型或摄像头几何关系。
演示摄像头没有稳定端口路径。`calibrate_camera`、`check_calibration` 和 `observe_slots` 返回 400，`read_markers` 返回 `camera_device=null`。
演示服务启动后即报告 `connected=true`。

启动时，服务加载模型，并用合成图像执行 1 次预热预测。
预热不请求摄像头图像。
GPU 内存配置在模型加载前执行。
随后服务启动租约轮询线程，即使没有 HTTP 请求也检查过期状态。
导入模块或创建服务对象不会启动线程、加载模型或读取图像。
启动失败或取消后，该服务对象关闭。再次启动前必须创建新的服务对象。

## 配置

命令行选项覆盖环境变量。环境变量为空时使用默认值。

| 配置项 | 选项 | 默认值与含义 |
| --- | --- | --- |
| 无 | `--bind` | `127.0.0.1` |
| 无 | `--port` | `8771`，范围为 `1` 到 `65535` |
| 无 | `--base-path` | `/`，所有路由的前缀 |
| `MG400_VISION_WEIGHTS` | `--weights` | `/var/lib/mg400/models/chip-arm-yolo26s-seg-v1.pt` |
| `MG400_VISION_DEVICE` | `--device` | CUDA 可用时为 `cuda`，否则为 `cpu`。显式 `cuda:N` 选择设备 |
| `MG400_VISION_GPU_FRACTION` | `--gpu-fraction` | `0.15`，必须有限、大于 0 且不大于 1 |
| `MG400_VISION_FRAME_TIMEOUT` | `--frame-timeout` | 每次 HTTP 套接字操作和响应正文读取的时限均为 `2` 秒。必须有限且大于 0 |
| 无 | `--demo` | 使用离线数据，不加载检测运行库 |
| `MG400_VISION_CALIBRATION_DIR` | 无 | `/var/lib/mg400/calibration/cameras`，相机模型目录 |
| `MG400_VISION_TAG_HEIGHT_MM` | 无 | `100`，机械臂标记高于法兰的名义高度，单位为 mm。必须大于 0 且不大于 1000 |
| `MG400_VISION_CALIBRATION_RMS_MM` | 无 | `1`，校准验收阈值，单位为 mm RMS。必须大于 0 且不大于 1 |
| `MG400_VISION_CACHE_DIR` | 无 | `/var/lib/mg400/vision/yolo`，用作 Ultralytics 的 `YOLO_CONFIG_DIR` |

腕部相机有单独的权重文件 `/var/lib/mg400/models/chip-wrist-yolo26s-seg-v2.pt`，模型输入为 1280x1280。
如果配置了腕部相机，并且该文件存在，服务在启动时同时加载它，`detect` 对腕部相机使用它。
如果文件不存在，`detect` 对所有摄像头使用主权重。`detect` 结果的 `weights` 字段给出服务所用的文件。
该文件是资源 `vision-wrist-weights`。要安装它，运行 `install.py --fetch-assets`（见[外部资源](deploy.md#外部资源)）。

标记到指尖的名义距离等于名义标记高度加 `tool_dz_mm`。
服务不检查令牌、`Host` 或 `Origin`。VPN 是访问边界。
配置无效时，退出码为 2，systemd 不重启服务。模型加载、相机或服务运行失败时，退出码为 1，systemd 在 3 s 后重启服务。

使用 CUDA 时，服务先调用 `torch.cuda.set_per_process_memory_fraction`，再加载定位器。
该比例限制本进程的 PyTorch 分配量。其他 CUDA 分配仍可能使用额外内存。
显式请求的 CUDA 设备不可用时，启动失败。
服务不会把显式 CUDA 请求自动改为 CPU。

## 图像来源与坐标

真实模式沿用原摄像头编号。位移台为 1，插入导轨为 2，坩埚为 4，腕部为 5。编号 3 已停用。
服务与安装器、预览使用相同的 `MG400_CAMERA_DEVICES` 和 `MG400_CAMERA_MODES` 配置。
允许的模式和默认值见[摄像头](olares.md#摄像头)。设备配置为空时，关闭真实图像命令。
命令参数说明只列出已配置的摄像头编号。服务在请求图像前拒绝未配置的编号。
真实模式使用以下固定地址，把 `N` 替换为摄像头编号：

```text
http://127.0.0.1:1984/api/frame.jpeg?src=cameraN
```

图像来源不使用环境代理，也不跟随重定向。
每次读取前后，服务都检查响应正文的累计读取时间。
已开始的套接字读取可持续到该次操作超时，随后服务才再次检查正文读取时限。
连接、响应头和 HTTP 传输格式读取使用套接字超时，不设单独的总时限。
每张图像最多 8 MiB、16,000,000 像素。
解码器检查 JPEG 数据，应用 EXIF 方向，再输出 RGB 像素。
输出尺寸必须与配置的采集模式一致。不一致时失败，不调整图像尺寸。
`vision.frames.still(camera)` 和服务读取都从同一 go2rtc 流请求 1 帧。
它们不改变采集模式，也不另行打开设备采集。
读取失败返回 503。请求不自动重试。

结果的 `coordinate_system` 为 `oriented_original_image_pixels`。
检测字段 `xyxy`、`center_xy`、`polygon` 和 `size_px` 使用该图像的坐标。
`angle_deg` 遵循定位器的 OpenCV 矩形角度约定。
QR 结果的 `corners_px`、`center_px` 和 `bounds_px` 使用完整图像坐标。
无法解码的标签标为 `decoded=false`，其文本不是经过验证的身份。

相机模型有效时，检测结果和 QR 标签在其中心提供 `robot_mm`，包含 `x` 和 `y`。
服务先消除像素畸变，再求射线与已存水平托盘平面的交点。
`calibrated_cameras` 列出已加载有效模型的相机。缺少校准时，返回 `calibrated=false`，不提供 `robot_mm`。
相机端口或图像尺寸改变会使校准失效。服务不会复用其他端口的文件，也不会缩放模型。
图像尺寸不匹配时，操作失败，不发布机器人坐标。
机器人运动目标仍必须具备适用平面上的有效校准，并通过常规运动检查。

## 路由与命令

路由相对于 `--base-path`，遵循 [服务契约](adr/0001-instrument-service-contract.md)。
同一时刻只运行 1 个操作，包括检测、QR 读取、标记读取、校准、漂移检查和槽位观测。
与另一命令重叠的命令返回 409，服务不排队执行额外命令。
读取路由等待正在运行的操作结束，且不使服务进入忙状态。读取期间到达的命令等待读取结束。

| 读取路由 | 结果 |
| --- | --- |
| `GET api/detect?camera=N` | 新图像的检测 JSON |
| `GET api/labels?camera=N` | 新完整图像的 QR 和 Micro QR 结果 JSON |
| `GET api/annotated.jpg?camera=N` | 新检测结果的标注 JPEG |
| `GET api/state` | 模型、设备、连接、忙状态、故障、租约和最近结果摘要 |
| `GET api/describe` | 契约版本和命令参数说明 |
| `GET api/events?since=0` | 服务事件，同时写入日志 |
| `GET api/results/<job_id>?instance=...` | 指定服务进程和作业的结果，不启动推理 |

读取路由不要求租约，也不检查请求头。
3 个推理路由必须且只能包含 1 个 `camera` 查询参数，不接受其他查询参数。
响应使用 `Cache-Control: no-store`。
每个请求正文都不得超过 16 KiB。

命令必须带 `Content-Type: application/json` 和 `X-MG400-Client`。
先通过 `POST api/heartbeat` 获取控制租约，再发送命令。
租约有效期为 3 秒。命令运行期间，客户端必须通过 `POST api/renew` 续期。
用 `POST api/release` 释放租约。持有者释放租约时，服务取消其正在运行的命令。
向 `POST api/command` 发送命令：

```json
{"action":"detect","camera":1}
```

```json
{"action":"read_labels","camera":1,"region":[10,20,80,60]}
```

`region` 可省略。它是整数像素边界 `[x0,y0,x1,y1]`，不含右边界和下边界。
边界必须递增、非负，并位于图像内。
返回的标签坐标包含裁剪偏移，仍使用完整图像坐标。

校准使用 3 个要求租约的命令：

| 命令 | 参数与结果 |
| --- | --- |
| `read_markers` | `camera`。返回含 `id`、`center_px` 和 `corners_px` 的 `markers`，以及 `camera`、`calibrated=false`、`coordinate_system`、`image_size`、`camera_device`、`frame_sha256` 和 `read_at`。没有稳定端口路径时，`camera_device` 为 `null`。对腕部相机，可选的 `flange_mm`（法兰位姿 `[x, y, z, r]`）和 `touch_z_mm` 给每个标记加上 `robot_mm`：标记中心的机械臂 x 和 y，标记须在 1 个水平面上。`detect` 接受同样的 2 个参数。此时结果含 `calibrated=true`。见[腕部相机校准](#腕部相机校准)。 |
| `calibrate_camera` | `camera`、`tag_points`、`tag_pixels`、`tray_points`、`tray_pixels`、`image_size`、`scan_r_deg` 和 `tool_dz_mm`。在持有租约时拟合并保存模型。返回 `camera`、`calibrated=true` 和已保存的模型 `calibration`。 |
| `check_calibration` | `camera`、`flange_mm` 和可选 `limit_px`。返回同一图像的标记 4 检查。 |

`tag_points` 包含 24 行未经修正的法兰 XYZ，`tag_pixels` 包含对应的 24 行像素 XY。
拟合程序为这些网格点加上名义标记高度。
`scan_r_deg` 是全部 24 个网格点的法兰 R，单位为度。
`tool_dz_mm` 是工具文件中的实测工具 Z 偏移，单位为毫米。名义标记高度加 `tool_dz_mm` 必须大于 0 且不超过 1000 mm。
`tray_points` 包含 2 到 4 行修正后的指尖 XY 和原始接触法兰 Z。
技能按各参考点记录的 R 旋转配置工具的 XY 偏移，再加到参考法兰 XY。
它保留法兰 Z，用于拟合未知距离，不应用工具 Z 偏移。
`tray_pixels` 包含对应的像素 XY。
`image_size` 为 `[width, height]`。
使用下述受保护的校准技能采集这些数组。不得把历史接触数据转换为机器人移动命令。

命令完成前返回 202 和 `command_id`。
读取 `state.last_command` 中的 `result`、`message` 和 `finished_at`。
成功命令在 `last_command.output` 中提供完整 JSON 结果。
结果必须是有限的 JSON 值，编码为紧凑 ASCII JSON 后不超过 256 KiB。
无效或过大的结果返回 503，且不发布。
失败或停止的命令为 `output=null`。
`last_result` 保存最近一次成功操作的 `instance`、`job_id`、`camera`、`action`、`count` 和 `finished_at`。
真实模式在首次成功处理图像前报告 `connected=false`。
任何失败的命令都设置 `fault`，下次成功的命令或读取清除它。只有返回 503 的命令失败才把 `connected` 设为 `false`。失败的读取只返回错误，不改变状态。
`fault` 不为空时，校准技能和漂移检查拒绝执行。此时先完成 1 次成功读取，例如 `GET api/detect`。

### 最终事件与结果查询

`state.instance` 标识当前服务进程，与事件和结果中的 `instance` 一致。服务重启后，此值改变。用 `(instance, job_id)` 标识作业。异步命令的 `job_id` 等于响应中的 `command_id`。

每个已接受的作业，包括推理读取请求，在完成并确定取消结果后只生成 1 条最终事件。事件的 `result` 和 `status` 同为 `ok`、`failed` 或 `stopped`。已取消的作业不发布成功结果。事件字段还包含 `instance`、`job_id`、`source`、`action`、`camera` 和 `finished_at`，不包含图像或完整检测数组。`source` 为 `vision`。`finished_at` 是作业完成时的 Unix 秒数，采集时间未知时，`observed_at` 为 `null`。

结果查询必须且只能包含 1 个 `instance` 查询参数。查询不要求租约。响应如下：

| HTTP 状态 | 查询结果 |
| --- | --- |
| 200 | `available=true`，`status` 为 `ok`、`failed` 或 `stopped`。成功结果包含 `output`，失败或停止时为 `output=null`。 |
| 202 | `available=false`，`status=pending`，`reason=pending`。 |
| 404 | `available=false`，`status=unavailable`，`reason=not_found`。 |
| 410 | `available=false`，`status=unavailable`。过期或淘汰时为 `reason=expired_or_evicted`，进程不匹配时为 `reason=restarted`。 |

缓存最多保留 100 个结果。每个结果保留不超过 600 s。全部紧凑 ASCII JSON 记录合计不超过 8 MiB。缓存不保留图像。结果缺失时，查询不会返回其他作业的最新结果。不可用响应中的 `instance` 标识当前进程，`requested_instance` 保留查询值。

## 相机到机器人校准

移动相机、更换 USB 端口、改变采集尺寸或调整机械臂标记、托盘几何关系后，重新校准。
校准前，操作员必须准备可信参考数据和示教站位。
部署或实机扫描前，先审核变更并完成适用的硬件检查。
软件检查和演练不能验证物理避让空间或真实相机几何关系。

### 准备参考数据与安全入场

机械臂标记位于 J4 轴线上，使用 `DICT_4X4_50` 的 ID `4`。
托盘参考标记使用同一字典，从 `0`、`1`、`2`、`7` 中选取不重复 ID。
在私有 TOML 文件中配置 2 到 4 个实测托盘参考点。
编排器读取 `/var/lib/mg400/calibration/cameras/references.toml`。设置 `MG400_CAMERA_CALIBRATION_REFERENCES` 时，改读该路径。
文件必须可信、没有链接，且不超过 4 KiB。

以下是模板，不是实测坐标。用操作员记录的法兰数值替换 `X`、`Y`、`Z` 和 `R`：

```text
[[references]]
id = 1
flange_mm = [X, Y, Z, R]
```

XYZ 的单位为毫米，R 的单位为度。
`references.toml` 中的参考接触位置始终属于校准数据，即使某个位置超出当前自动运动限位。
例程绝不会移动到这些接触姿态。

示教 2 个网格角点站位，X 和 Y 均不同，R 相同，并归属同一个明确区域。
把该区域的控制者配置为 `robot`。
站位描述指尖位置。技能通过现有工具定义把它们转换为法兰姿态。
选择相差至少 40 mm 的 2 个可达法兰高度。
现有工作空间、关节、路径、反馈和控制检查仍然生效。

扫描前，通过批准的人工或示教路线到达低法兰高度的第一个角点。
机器人必须已使能、空闲，具备新鲜反馈，且由当前运行控制，并位于该姿态。
校准技能不会使能机器人，不会从其他姿态入场，也不会自动恢复已停止的运行。

扫描要求视觉服务报告 `connected=true`。真实服务启动后先报告 `connected=false`。
所选相机的一次成功帧操作（例如 `GET api/detect?camera=N`）会把状态设为 `connected=true`。
视觉状态不明时，扫描会拒绝执行。它不会暗中发起预览请求，也不会靠移动来确认状态。

### 执行受保护的扫描

类型化配方技能接受标量参数：

```text
vision.calibrate(camera: int, corner_a: str, corner_b: str,
                 low_flange_z_mm: float, high_flange_z_mm: float)
```

`camera` 选择已配置的相机，`corner_a` 和 `corner_b` 指定示教站位名称。
例程在两个高度分别采集 3 行、4 列网格，共 24 个标记点。
每个点都保持静止监测，服务按顺序读取 5 帧 ArUco 图像。
静止监测要求法兰 XYZ 与预期姿态相差不超过 0.1 mm，R 相差不超过 0.1 度。
例程使用标记中心的中位数。所需标记缺失或不唯一时，中止扫描。

同一点的各次采样必须具有不同的 RGB SHA256。每点的第 1 帧也不得与上一点的最后 1 帧相同。
这会拒绝完全相同的图像内容，但不能证明传感器图像新鲜。
go2rtc 不提供采集时间戳或传感器帧 ID。`read_at` 是服务读取时间。
整个采集期间，相机路径和图像尺寸必须保持不变。

完成网格后，技能在机器人静止时读取可见托盘标记。
它只提交 1 次采集点，并且只接受当前控制者对应的准确命令回执。
失去控制、取消或结果不明时，不重试，也不重新获取控制权。
运行把已接受的校准保存为产物。

例程在校准区域内结束，完成不代表离场。
区域占用保留，直到后续显式离场或受监督恢复确认区域已清空。

### 离线校准演练

公开演练 CLI `labctl rehearse`（见[编排器](orchestrator.md)）和演示注册表使用同一演练池拥有的合成机器人与视觉服务。
合成相机跟随该机器人，为相机 `1` 生成 `1920x1080` 的 ArUco 图像。
它们自行生成合成参考数据，不读取主机的参考文件或相机模型文件。
演练不打开相机设备，也不启动原生采集。

使用合成工具偏移 `[0, 0, 146]`，按法兰坐标准备网格：

| 参数 | 合成值 |
| --- | --- |
| X 范围 | 200 到 260 mm |
| Y 范围 | 0 到 40 mm |
| 低位与高位 Z | 50 和 90 mm |
| R | 0 度 |

使用该工具偏移定义对应的指尖角点站位，并归属同一个明确由 `robot` 控制的区域。
扫描前，前序配方步骤必须使能合成机器人，并到达低位的第一个角点。
校准技能不会暗中使能机器人，也不会获取额外控制权。
演练成功只验证软件流程，不能证明硬件可达性、实测相机几何关系或物理避让空间。

### 拟合、验收与限制

拟合先采用归一化直接线性变换（DLT）和 RANSAC，阈值为 2 像素。
18 个训练标记点中，至少 12 个必须为内点。
程序使用 `cv2.calibrateCamera`、`CALIB_USE_INTRINSIC_GUESS`，仅拟合径向 `k1` 和 `k2`。
其余 6 个标记点始终不参与拟合。

联合拟合还使用托盘参考点，恢复标记到指尖的垂直距离 `D`。
其名义值等于名义标记高度加 `tool_dz_mm`，固定允许偏差为 10 mm。
更换工具后，先写入实测偏移，再校准。
标记高于法兰的名义高度默认为 100 mm。
拟合报告 `distance_mm`，并分别报告 `rms_mm.held_out` 和 `rms_mm.tray`。

RMS 为水平位置误差的均方根值。
保留点 RMS 使用未参与拟合的标记点。托盘 RMS 是参与拟合的参考点残差，不是独立验证结果。
每个误差都使用该点自身的高度。两个 RMS 都必须满足配置阈值，且不得超过 1 mm。
映射平面采用模型坐标下恢复的托盘平均高度。
`tray_height_mm` 取决于名义标记高度，不是独立实测的物理机器人 Z。
绝不能把它作为机器人运动高度。服务只返回 XY。
倾斜托盘仍有限制：此模型使用水平平面，不对倾斜建模。
通过 RMS 检查不会消除该限制，也不能确定安全运动路径。

### 模型保存与失效

服务在 `/var/lib/mg400/calibration/cameras/` 下保存有大小限制的 JSON。
文件名为完整 `/dev/v4l/by-path/` 设备路径的 SHA256，加上 `.json`。
文档也保存该完整路径和图像尺寸。
它保留相机矩阵、畸变、旋转、平移、托盘高度、恢复距离、扫描 R、采样点、划分索引、误差和创建时间。
模型点以 `tray_tip_xy_flange_z_mm` 保存修正后的托盘 XY 和原始法兰 Z。
运行产物在 `reference_provenance` 中保存原始参考法兰姿态、标记 ID 和配置工具偏移。
校准 JSON 不包含这些原始参考来源信息。

新模型使用 `schema` 2，并用 `scan_r_deg` 保存扫描 R。
坐标映射也接受没有 `scan_r_deg` 的 `schema` 1 模型。漂移检查拒绝 `schema` 1 模型。
使用漂移检查前，重新校准相机。

安装器创建该目录，属主为 `1000:1000`，权限为 `0700`，见[主机部署](deploy.md)。
目录必须归服务账户所有，权限为 `0700` 或 `0750`。
模型必须是权限为 `0600` 或 `0640` 的私有普通文件，不得带符号链接或多个硬链接。
新模型文件使用 `0600`，在最终权限检查后原子替换。每个文档最多 64 KiB。
停止、释放租约或租约过期都会拒绝后续发布。

新 USB 端口路径会选取不同的校准键，图像尺寸改变也会阻止坐标使用。
不得重命名旧文件来绕过检查。使用预期相机及采集模式重新校准。
服务仅凭端口名不能发现所有物理相机移动。
保持相机固定，发生物理变化后重新验证。

## 校准漂移检查

视觉引导技能 `vision.slot_state`、`vision.find_chip`、`vision.pick_chip` 和 `vision.tray_transfer` 在观察托盘前自行执行此检查。单独检查时，调用 `vision.check_calibration(camera)`。
此类型化技能要求机器人和视觉服务保持当前运行的控制权。
它读取实测机器人姿态，不移动或使能机器人。
检查保留现有工作空间、吸盘、反馈和控制权要求。

视觉服务必须已经报告 `connected=true`，且没有故障。
真实服务冷启动时，先按上文完成 1 次成功帧操作。
漂移检查不会另行获取预览租约，也不会自动恢复服务健康状态。

检查时，机器人必须静止在校准网格内的姿态：

- 法兰 X 和 Y 位于 2 个网格角点之间。
- 法兰 Z 位于 2 个扫描高度之间。
- R 与扫描 R 相差不超过 0.1 度。相差 360 度整数倍的 R 视为相同。

服务拒绝其他姿态。保留点只验证网格内的模型。
机械臂标记不完全位于 J4 轴线上时，会随 R 移动。

### 限值与命令数据

像素限值默认为 `3`。设置 `MG400_ORCH_DRIFT_LIMIT_PX` 可降低技能使用的限值，取值必须大于 `0` 且不超过 `3`。技能把该值作为 `limit_px` 发送。

技能通过租约发送 `check_calibration` 命令，字段如下：

| 字段 | 含义 |
| --- | --- |
| `camera` | 已配置的相机编号。 |
| `flange_mm` | 实测 `[X,Y,Z,R]`。XYZ 单位为毫米，R 单位为度。 |
| `limit_px` | 可选像素限值，大于 `0` 且不超过 `3`。命令默认值为 `3`。 |

服务读取 1 张当前图像，加载该相机路径的 1 个模型，并在该图像中检测 1 次 `DICT_4X4_50` 标记。
预期中心和检测中心使用同一模型和图像。服务不运行芯片检测器，不复用缓存结果，也不重写校准。
技能不另行读取主机模型。

### 几何与结果

标记 4 的预期中心取法兰 X 和 Y，Z 取法兰 Z 加 `nominal_tag_height_mm`。校准拟合使用同一标记中心。
服务用存储模型的相机矩阵、畸变、旋转和平移投影该中心。
投影中心在相机坐标系中的深度必须为正，且像素必须位于校准图像内。
真实相机路径和图像尺寸必须匹配存储模型。
缺少模型、图像尺寸改变或使用 `schema` 1 模型时，命令失败，消息以 `camera moved, recalibrate:` 开头。

图像中必须恰好有 1 个标记 4。缺少标记 4 时，检查失败。图像中有重复的标记 ID 时，命令失败。
检测中心到预期中心的距离不超过限值时，检查才通过。

成功命令回执包含 `camera`、`calibrated=true`，以及下列检查字段：

| 字段 | 含义 |
| --- | --- |
| `passed`、`reason` | 布尔结果及失败原因，没有适用原因时为 `null`。 |
| `detected_center_px` | 检测到的标记 4 中心 `[x,y]`，不可用时为 `null`。 |
| `expected_center_px` | 投影得到的标记 4 中心 `[x,y]`，不可用时为 `null`。 |
| `distance_px` | 2 个中心之间的像素距离，不可用时为 `null`。 |
| `limit_px` | 应用的像素限值。 |
| `camera_device`、`image_size` | 此图像和模型的相机路径及 `{width,height}`。 |
| `model_created_at` | 此次检查所用模型的创建时间。 |

`reason` 取以下值之一：`expected_behind_camera`、`expected_outside_image`、`marker_missing`、`marker_beyond_limit` 或 `marker_detection_malformed`。

只有成功命令回执还不够。技能必须取得有效的通过结果。
技能用回执中的 2 个中心重新计算距离。该距离必须与 `distance_px` 一致，且不超过限值。
它只接受命令、动作和控制客户端完全匹配的回执。
读取标记前、读取中和读取后，守卫检查法兰 XYZ 与 R 静止（变化不超过 0.1 mm 和 0.1 度），且机器人控制者和实例不变。

检查结果未通过或无效时，抛出 `camera moved, recalibrate`。运行在下一步之前进入 `held` 状态。
命令失败时，抛出 `Vision calibration failed:` 和服务消息。运行同样进入 `held` 状态。
较早发生的停止、租约丢失或机器人移动错误保留原始原因。
Runner 停止并等待已接受的工作结束，同时保留占用区域。
技能不重试，不重新取得权限，不清空区域，也不自动重新校准。

1 个标记只提供 1 个图像点。某些相机移动使其他图像点的位移大于标记点。
例如，标记靠近图像中心时，相机绕镜头光轴旋转。
通过检查不能发现所有相机移动。它不替代物理避让、关节与工作空间限位，或适用的硬件检查。

## 托盘几何与交叉检查

`vision.tray` 使用传入的 RGB 图像和有效相机模型定位托盘。
它不采集图像，不发送机器人命令，也不确定芯片身份。
`Grooved Platform V2` 使用 [grooved-platform-v2.toml](../config/trays/grooved-platform-v2.toml)。
`load_tray` 读取有大小上限的 TOML 文件。`validate_tray` 检查内存中的配置。
此库接收传入数据。持有租约的 `observe_slots` 命令把它与当前帧和检测器证据结合。

### 受保护的槽位证据

通过现有 `POST api/command` 路由发送 `observe_slots`，保留常规客户端和租约检查。
命令使用以下字段：

| 字段 | 要求 |
| --- | --- |
| `camera` | 已配置的相机编号。该相机必须有稳定端口路径和已安装的校准模型。 |
| `tray` | 通过校验的托盘模型文档，不是主机文件路径。 |
| `targets` | 请求的槽位 ID，以及各槽位准确的示教机器人 XY 对。值为 `null` 时，该槽位没有示教工位，只检查芯片。 |
| `axis` | 按显式吸取约定选择 `long` 或 `short`。只有所有目标都没有示教工位时（吸盘拾取），才使用 `null`。此时每个 `angle_deg` 为 `null`，方形芯片也可接受。 |

完整 JSON 命令不得超过 16 KiB。托盘文件有效，不代表完整命令符合大小限制。
每次观测使用 1 个当前帧和绑定该相机的校准模型。
服务定位托盘，并把该帧中的检测器证据映射到机器人 XY。
空槽位结果必须有成功推理，以及有效的托盘、目标和校准证据。
数据缺失或芯片归属含糊，不能证明槽位为空。
请求的整条槽道必须位于检测区域（居中的 4:3 裁剪区域）内。机械臂遮挡或芯片掩模截断时，无法得到确证。
请求槽道的芯片证据不得与另一条已配置槽道重叠。
芯片归属按槽道宽度判断，不加 `tolerance_mm`。槽道可见性和机械臂遮挡按槽道宽度加 `tolerance_mm` 判断。
`axis` 为 `long` 或 `short` 时，如果掩模边长之差不超过长边的 1%，轴方向含糊。

输出包含 `camera`、`camera_device`、`calibrated`、`image_size`、`model_created_at`、`frame_sha256`、`read_at` 和 `axis`。
每个槽位报告 `state`、`center_xy_mm`、`angle_deg` 和 `reason`。位置和角度可以为空。
角度描述机器人 XY 中选定的芯片轴。它不是原始图像角度，也不是法兰 R 命令。
停止、租约丢失、元数据无效或发布权限撤销时，不能发布成功结果。

`vision.find_chip(slot)` 和 `vision.slot_state(slot)` 技能要求新鲜、已持有控制权的静止机器人状态，并执行校准漂移检查。
组合技能 `vision.tray_transfer` 还要求实测吸取约定和准确的示教槽位目标。
吸盘技能 `vision.pick_chip(slot)` 不要求槽位工位，见[吸盘取芯片](orchestrator.md#吸盘取芯片)。
它把观测结果保留在受保护步骤内，并检查各次观测的相机、图像尺寸和校准身份。
配置和监督流程见[视觉引导的托盘转移](orchestrator.md#视觉引导的托盘转移)。

### 有界槽道几何

托盘有 32 条命名槽道，从 `groove_00` 到 `groove_31`。
原点位于 ID `1` 标记旁的板角。标记中心具有下表所列的偏移。
全部配置坐标采用托盘坐标系，单位为毫米。

| 标记 ID | 中心 XY |
| --- | --- |
| `1` | `(15.15, 15.0)` |
| `0` | `(162.65, 15.0)` |
| `7` | `(15.15, 162.8)` |
| `2` | `(162.65, 162.8)` |

槽道索引为 `k = 0..31`，中心线位于 `x = 5.975 + 5.35 * k`。
槽道 `k = 5..26` 从 `y = 0.0` 延伸到 `y = 177.8`。
其余槽道从 `y = 30.0` 延伸到 `y = 147.8`。
每个 `centerline_mm` 都是有界线段。`reference_mm` 为名义中点，仅描述几何关系。
芯片可以位于槽道内任意有效位置。实际 Y 必须来自视觉观察。
不得用中点代替芯片观察，也不得假定中点是示教运动目标。
这些芯片没有标签区域或 QR 标签。

### 定位托盘

提供当前 RGB 图像，并通过同一相机模型映射该图像中的芯片中心。
Python 接口接受传入的数据：

```text
locate_tray(image, calibration, tray, *, device, tolerance_mm=None)
cross_check_slots(location, *, taught_stations, chips,
                  same_location_slots=(), tolerance_mm=None)
```

`device` 必须匹配校准中的完整稳定相机路径。图像尺寸也必须匹配。
读取器使用 `DICT_4X4_50` ArUco 标记，要求至少 3 个不重复的可见角点 ID。
帧中任一 `DICT_4X4_50` ID 重复时，在拟合前拒绝该帧。非角点 ID 重复时也拒绝。
不要让任何 ID 的重复标记（例如转盘标记和备用打印件）进入托盘图像。
机械臂标记 ID `4` 不属于托盘角点。

函数先通过相机模型映射实测中心，再按配置的托盘几何拟合相似变换。
任一角点残差超过 `tolerance_mm` 时，定位失败。
拟合比例使距角点质心最远的角点移动超过 `tolerance_mm` 时，定位也失败。对所提供的 TOML，4 个角点均测得时，比例限制约为 1 ± 1.9%。
比例误差说明托盘模型或校准的托盘高度有误。新托盘使托盘表面高度改变时，重新校准相机。
它返回变换、实测标记残差，以及采用 `robot_xy_mm` 坐标的 `slots`。
每个槽位包含 `centerline_xy_mm`、`reference_xy_mm`，以及变换后的 `width_mm`。
输出只提供 XY 几何，不确定物理 Z 或安全机器人路径。
这里仍采用校准的水平面假设。托盘倾斜和芯片高于该平面都可能影响映射后的 XY。

只观察到 3 个角点时，`missing_marker` 报告预测的第 4 个标记位置处的单元采样结果。
此结果仅供诊断，不增加实测标记，不替代缺失证据，也不决定 3 标记拟合是否通过。
全部 4 个角点可见时，`missing_marker` 为 `null`。
诊断报告 `match`、`mismatch` 或 `unavailable`，且 `used_for_pose=false`。
所提供托盘采用 24 mm 的黑色标记方块。采样假定其边缘平行于托盘坐标轴。
比较仅测试 90 度整数倍旋转，不测试镜像候选图案。
分辨率低、遮挡或倾斜可能使比较无法得出明确结果。

### 检查工位与芯片证据

调用 `cross_check_slots` 时，按槽位 ID 显式提供证据。
`taught_stations` 把每个槽位映射到示教机器人 XY 坐标对。值为 `None` 时，只检查芯片。
`chips` 为每个槽位提供下列一种观察：

| 观察 | 含义 |
| --- | --- |
| `{"state":"present","center_xy_mm":[x,y]}` | 观察到的芯片中心，采用机器人 XY 坐标，单位为毫米。 |
| `{"state":"empty"}` | 调用者明确确认槽位为空。 |
| `{"state":"unknown"}` | 调用者没有明确的芯片观察。 |

省略的芯片条目表示未知。缺少检测数据绝不代表空槽位。
每条槽道都必须有 `taught_stations` 条目（XY 坐标对或 `None`）和明确芯片证据，检查才完整。
未知槽位 ID 或无效证据会拒绝请求。

检查分别计算示教工位和观察到的芯片到有界槽道线段的距离。
残差包含垂直距离和超出任一端点的距离。
`tolerance_mm` 必须为有限值，大于 0 且不超过 2 mm。所提供 TOML 采用 2 mm。
`tolerance_mm=None` 时，`locate_tray` 继承托盘配置，`cross_check_slots` 继承定位结果中的配置。
残差等于容差时通过，大于容差时失败。

两个位置都存在时，`station_chip_distance_mm` 报告完整 XY 距离。
槽道内不同的有效 Y 位置不表示托盘漂移。
仅当示教工位指向同一芯片实际位置时，才把该槽位加入 `same_location_slots`。
这些槽位的完整 XY 距离也必须满足容差，且两个位置都必须存在。

每个槽位的 `status` 为 `ok`、`incomplete` 或 `failed`，并提供 `missing` 和 `failures` 详情。
只有全部槽位通过时，结果的 `ok` 才为真。
检查不完整或失败时，抛出 `TrayCheckError`。通过 `TrayCheckError.report` 查看完整的逐槽位报告。
`observe_slots` 的错误消息列出每个未通过的槽位，以及其失败项、缺失证据和残差。
不得把不完整证据视为运动许可。常规机器人限位、避让检查、租约和区域规则仍然适用。

## 腕部相机校准

腕部相机（`camera5`）装在机械臂的腕部支架上。该连杆保持水平，只随 J1 转动。工具旋转 R 不带动相机。

`config/cameras/wrist.json` 保存 `3840x2160` 画面的校准：

- 相机矩阵和 OpenCV 有理模型的 8 个畸变系数。
- `mount.offset_xy_mm` 表示相机在腕部连杆坐标系中相对工具轴的 X 和 Y 偏移，单位为 mm。`mount.rotation_link_to_camera` 表示从连杆坐标系到相机坐标系的旋转。校准不给出相机相对法兰的高度。
- `arm_radial_scale` 和 `calibration_radius_mm`：标定板运行使用法兰的真实位置，取自 `src/mg400/kinematics.py` 的 `ERROR`。径向移动与标定板仍有差别时，运行给它定出比例系数，以及该系数所围绕的半径。该系数只在运行位姿附近有效，即 X -79 到 41、Y -316 到 -236。映射函数不使用它。
- `camera_above_tip_mm`：镜头高出吸盘尖端的距离。
- `arm`：在观察位姿和接触点之间，机械臂沿伸展方向报告的移动比真实移动长。映射在连杆坐标系中把法兰到目标点的向量的伸展分量乘以 `radial_scale`，再加上 `radial_drift` 乘以观察位姿的法兰半径与 `radius_mm` 之差。机械臂的横向移动是准确的。这些项是 `src/mg400/kinematics.py` 的 `ERROR` 没有包含的那部分机械臂误差。
- `tool.offset_xy_mm` 表示吸盘中心在法兰坐标系中相对法兰轴的 X 和 Y 偏移，单位为 mm。只修正相机安装位置时，保留该值。
- `touch_fit`：接触拟合的数据数量和误差。
- 拟合误差，单位为像素。

`vision.wrist_camera.load()` 读取该文件。视觉服务的 `read_markers` 和 `detect` 命令对腕部相机使用它。
`surface_points()` 给出水平面上图像点的机械臂 x 和 y。移动到该结果，吸盘就在该点上方。这次移动保持观察位姿的工具旋转 R：吸盘偏移随 R 转动。`surface_pixels()` 是 `surface_points()` 的逆运算。
`locate()` 给出 2 个或更多位姿都看到的 1 个点的机械臂 x、y 和接触 Z。接触 Z 是吸盘尖端接触表面时的法兰 Z。
使用 `surface_points()` 时，选镜头高出表面 170 mm 或更多的位姿。距离更近时，结果可能偏差 2 mm。
改变镜头对焦、相机安装或采集尺寸后，重新校准。

### 用打印的标定板校准

1. 生成标定板：`uv run python scripts/wrist_camera_calibrate.py board work/wrist-camera/board.pdf`。用 A4 纸按 100% 打印。
2. 测量打印图案的长边，即 11 个方格的两端边缘之间的距离。按 100% 打印时为 264 mm。
3. 把打印件固定在硬底板上，放到托盘台上。运行期间不得移动标定板，也不得移动位移台。
4. 把机械臂停在 X -39、Y -236、Z 163.8，偏差在 5 mm 内。标定板必须在相机下方 160 到 190 mm 处。脚本检查这 2 个条件，有一个不满足就拒绝启动。
5. 确认机械臂周围没有障碍物。机械臂从起始位姿出发，X 方向移动 -40 到 80 mm，Y 方向移动 0 到 -80 mm，Z 方向移动 0 到 -38 mm，速度为 15。
6. 运行 `uv run python scripts/wrist_camera_calibrate.py run --board-mm 264 --principal-point 1907.08,1151.67`，填入测得的长度。看住机械臂。`sudo labctl robot stop` 使它停止。
7. 提交新的 `config/cameras/wrist.json`。

脚本用会话 `wrist-calibration` 取得机器人的控制权。它记录 50 个位姿，把机械臂移回起始位姿，再释放机器人。
拟合误差不超过 1 像素时，脚本才保存结果。
脚本把记录的位姿和标定板角点写入 `work/wrist-camera/run.json`。
如果不移动机械臂而重新拟合，运行 `uv run python scripts/wrist_camera_calibrate.py fit work/wrist-camera/run.json --board-mm 264 --principal-point 1907.08,1151.67`。
`--principal-point` 把镜头的主点固定在给定的像素上。标定板不能确定主点。

### 用接触拟合吸盘偏移和机械臂比例

标定板运行看不到工具。接触拟合把相机与吸盘在芯片上密封时的法兰位置作比较。

1. 在水平面上放 8 个或更多芯片。求芯片顶面的接触 Z：表面的接触 Z 加上芯片厚度。不要用开着吸气时首次密封的 Z。吸盘还没碰到薄芯片，吸力就把它吸起来了。
2. 从 8 个或更多位姿观察这些芯片。
3. 拾取每个芯片，放到另一个位置，工具转动不超过 60 度。每次移动前后，从同一位姿各观察一次。移动 12 次或更多。
4. 把记录写入一个 JSON 文件，包含 `touch_z`、`looks` 和 `moves`。`vision.wrist_camera.fit_touch()` 的文档字符串说明各字段。
5. 运行 `uv run python scripts/wrist_camera_calibrate.py touch work/wrist-camera/touch.json`。
6. 提交新的 `config/cameras/wrist.json`。

密封位置的误差不超过 0.4 mm 时，命令才保存结果。
新的标定板拟合把机械臂比例设为 1，把吸盘偏移设为 0。标定板拟合之后，重新运行接触拟合。
接触拟合测不准吸盘偏移。如果已用固定零件的密封边扫描测得吸盘偏移，用 `--cup-offset X,Y` 给出，单位 mm，法兰坐标系。拟合会保留这个值。

### 相机高出工具尖端的距离

接触拟合给出 `camera_above_tip_mm`。它把机械臂的横向移动当作真实距离，因此芯片顶面的接触 Z 必须正确。
不要用 `locate()` 从沿伸展方向的移动得到的高度来求该值。那个高度带有机械臂的比例误差。
`surface_points()` 的接触 Z 也按同一规则：对芯片，给出表面的接触 Z 加上芯片厚度。
`run` 和 `fit` 命令保留已保存的值。改变相机安装或吸盘后，重新拟合。

### 腕部校准的限制

- 标定板的点位于图像中部。图像左边缘和机械臂入镜的区域没有点。
- 每个标定板角点都是自由点，因此标定板不必平整。测得的长度确定比例。
- 标定板运行中相机不倾斜，因此标定板不能确定主点。已保存的主点来自吸盘的密封扫描：从 1 个位姿看，高度相差 127 mm 的 2 个表面上的孔，映射的误差相同。主点偏 1 像素，镜头到表面的距离每 100 mm，`surface_points()` 的结果偏 0.08 mm。
- 拟合把机械臂的 Z 步长当作真实距离。
- 相机在腕部的位置是校准的一部分。相机偏离该位置 2 mm 时，`surface_points()` 在每个表面上的每个结果都偏 2 mm。动过相机、相机线缆或相机支架后，重新做接触拟合。
- 机械臂的各项只在接触拟合的观察和接触附近有效：观察位姿 X -79 到 41、Y -316 到 -236、Z 126 到 164，接触在 Z 23 附近。在该范围内，`surface_points()` 的结果与吸盘密封的位置相差不超过 0.5 mm。
- 在位移台台面上，镜头高出表面 200 mm 或更多时，结果的偏差在 0.5 mm 内。
- 腕部相机的权重认识托盘台面和裸露的位移台台面上的芯片。在训练没有用到的表面上，`detect` 可能漏掉芯片，也可能找到不存在的芯片。
- `detect` 可能把拾取表面之外的物体当成芯片，例如线缆之间的暗缝。只使用机械臂拾取的那个表面上的检测结果。
- 吸盘的垫宽 4 mm。比约 4 mm 窄的芯片要求吸盘与其宽度中线的偏差在 0.2 mm 内，因此拾取流程必须能向侧面 0.5 mm 处再接触一次。

## 坩埚槽相机

坩埚槽相机（`camera4`，Arducam B0497）沿坩埚槽拍摄。`src/vision/trench_camera/` 为芯片转移（`scripts/bench/chip_transfer.py`）测量槽、槽中的芯片、吸盘和吸住的芯片。配置在 `config/trench_camera.toml`。芯片转移从 `config/chip_transfer.toml` 的 `[paths] trench_camera` 读取该文件的路径。

- 画面来自 `camera4` 的 go2rtc 视频流。一次转移期间，模块保持 1 个视频流读取器打开。模块不为采集打开相机设备。
- 视频流打开前，模块设置 `[camera] controls` 中的 V4L2 控制项：手动曝光 8 ms，增益 100，白平衡 4500 K，关闭弱光补偿。参考画面使用这些设置。
- 模块把每帧 1920x1080 画面缩放到 3840x2160。所有搜索带和掩膜都用这个像素尺寸。

### 基准视图与转动校正

槽相机的全部几何都属于 1 个视图：基准画面。基准画面是资产 `trench-camera-base`，安装在 `/var/lib/mg400/cameras/trench-base.jpg`。`config/cameras/trench.json` 保存基准画面的 SHA-256、它的槽检测结果和初始单应矩阵。模块拒绝 SHA-256 不同的基准画面。

- 模块用当前单应矩阵 H 把每帧原始画面变换到基准视图。当前视图是 `[paths] state_dir` 中的 `view.json`。以前的视图在同一目录的 `archive/` 中。没有 `view.json` 时，初始单应矩阵就是当前视图。
- 漂移检查把原始画面与基准画面比较。它不使用坩埚区域，因为每次移出位移台后坩埚位置都会变。拍检查画面时，位移台在移出位置，机械臂在 PARK 或托盘观察位姿。
- 检查给出 4 种结果之一：
  - `ok`：槽处的漂移不超过 10 px。
  - `turned`：相机转动了。1 个单应矩阵即可校正。
  - `moved`：变换后仍有视差。相机移动了，转动校正无效。
  - `no_fit`：画面不是基准场景，例如位移台在移入位置，或视野中有手。
- 结果为 `turned` 时，芯片转移保存新的 H，并把旧视图存档。使用 `--no-auto-camcal` 时，它以 `CAMERA_TURNED` 停止。结果为 `moved` 或 `no_fit` 时，它以 `CAMERA_MOVED` 或 `CAMERA_VIEW` 停止。

用保存的原始画面（转移记录中的 `t_<tag>_raw.jpg`）执行视图命令。这些命令不使用相机：

| 命令 | 作用 |
| --- | --- |
| `uv run python -m vision.trench_camera status` | 当前视图和存档名称 |
| `uv run python -m vision.trench_camera check FRAME` | 漂移检查，不做修改 |
| `uv run python -m vision.trench_camera recalibrate FRAME [--force]` | 结果为 `turned` 时保存新的 H；加 `--force` 时结果为 `ok` 也保存 |
| `uv run python -m vision.trench_camera rollback [NAME]` | 恢复一个存档视图；默认恢复最新的存档 |

### 坩埚槽相机的测量

所有位置都在控制器坐标系中，位于槽壁顶面所在平面上。槽的模型在 `[trench]` 中。

- 槽参考：2 条外侧长边、槽沿、近端和台阶给出从图像到槽壁顶面的单应矩阵。槽中的芯片是槽沿内最大的暗区。模块按芯片低于槽壁顶面的深度校正芯片位置。
- 坩埚偏移：在基准视图中，用模板匹配把槽与上一个参考比较。槽不在上一个参考附近时，芯片转移以 `CAMERA_BUMPED` 停止。
- 落位检查：释放后画面中的芯片：中心、偏航角、长度和宽度，到槽中心的偏移，以及到槽沿、台阶和近端的间隙。
- 吸盘：参考画面为白色坩埚、当前画面变暗的区域给出槽上方吸盘的唇口。
- 吸住的芯片：吸盘下芯片的 2 条长边给出芯片相对槽轴的偏航角和中线 Y。
- 吸起的芯片：吸起前后槽中芯片方框内的亮度。
- 腕部配准：在配准位姿拍 8 帧腕部画面，得到本次移出时槽的中心、轴向和宽度。中心 Y 等于 -Y 外边缘 + 3.03 mm。中心 Y 与槽模型相差超过 0.7 mm 时，结果无效。

### 坩埚槽相机的限制

- `[detect]` 中的搜索带和基准画面只适用于当前相机支架。改动支架后，设置新的搜索带，并制作新的基准画面。
- 每次移出位移台，坩埚在 Y 方向移动 0.3 到 0.45 mm。控制器坐标系中位置的准确度取决于本次移出时槽模型的准确度。腕部配准重新测量中心。到槽沿和台阶的间隙不依赖槽模型。
- 吸住芯片的中线 Y 在槽壁顶面上，没有视差校正。芯片转移用 `config/chip_transfer.toml` 的 `sy` 校正。
- 没有服务管理相机控制项。模块直接把它们写入设备节点。重新插拔相机会重置它们。
- 已安装的基准画面只有服务账户和 root 可读。其他用户从代码目录运行时，以 `TRENCH_CAMERA_NOT_INSTALLED` 拒绝。此时提供另一个配置文件，在 `[paths] base_frame` 中指定可读的基准画面副本。
- 读取吸盘需要 15 行或更多唇口行，且两侧都是白色坩埚。

## 机械臂运动学误差

控制器用关节角计算法兰位姿。它的模型中，大臂（J2 带动的连杆）长 174.208 mm，小臂（J3 带动的连杆）长 175.070 mm。真实机械臂与该模型不同。`src/mg400/kinematics.py` 把差值保存为 `ERROR`：

- `j3_zero_deg`：0.37 度。真实的 J3 角等于报告的角加上该值。
- `j2_scale`：-0.0115。真实的 J2 角等于报告的角乘以 0.9885。

`true_pose()` 给出报告位姿下法兰的真实位置。`reported_pose()` 给出到达某个真实位置要下发的位姿。
腕部相机的映射使用这两个函数。相机位于法兰的真实位置，`surface_points()` 和 `locate()` 返回要下发的位姿。
机器人服务、`labctl robot move`、已保存的位置和配方使用报告坐标，不带修正。

已保存的值来自吸盘的接触测量，不来自相机：

- 吸盘接触已量过高度的零件，零件高出台面 10 到 127 mm。这些接触给出高度误差。
- 密封扫描给出伸展误差。吸盘先找出 4 个台面孔的中心，再找出 1 个零件上 4 个凹孔的中心。该零件立在这些孔上，凹孔高出孔 127 mm。把零件转 180 度后再扫描 1 次，可以消除零件的倾斜。

接触测量的工具不在仓库中。

### 用台面孔检查机械臂误差

腕部相机拍摄光学平台的螺纹孔。孔距 25.4 mm 是长度基准。运行不接触任何表面，也不用标定板。它在相机的观察位姿上检查已保存的值。

1. 确认托盘台在平时的位置。拿走托盘上高于 20 mm 的物品。
2. 把机械臂停在 X -39、Y -236、Z 163.8，偏差在 5 mm 内。起始位姿不同时，脚本拒绝启动。相机看到的台面孔少于 10 个时，脚本也拒绝启动。
3. 确认托盘上方没有障碍物。机械臂按扇形移动到 75 个位姿，速度为 10。扇形的 J1 为 -99、-91 和 -83 度，伸展 236 到 316 mm，法兰 Z 从 163.8 降到 50。Z 为 50 时，吸盘尖端高出托盘台面 28 mm。
4. 运行 `uv run python scripts/arm_calibrate.py run work/arm-calibration/run`。看住机械臂或相机画面。`sudo labctl robot stop` 使它停止。
5. 运行 `uv run python scripts/arm_calibrate.py fit work/arm-calibration/run/frames.json`。
6. 把输出的 `ERROR` 行与已保存的 `ERROR` 比较。画面给出的值与已保存的值一致：`j3_zero_deg` 相差在 0.2 度内，`j2_scale` 相差在 0.5% 内。

不要保存画面给出的值。这些画面不能区分 `j3_zero_deg` 和腕部相机的主点，也不能区分 J2 角度比例误差和大臂偏短。
改动 `ERROR` 后，重新拟合腕部相机：先做标定板拟合，再做接触拟合。在同一次修改中提交 `src/mg400/kinematics.py` 和 `config/cameras/wrist.json`。

脚本用会话 `arm-calibration` 取得机器人的控制权。每次移动都经过 `labctl robot move` 的碰撞检查。
脚本把每个位姿的 1 张画面和 `frames.json` 写入输出目录。然后它把机械臂移回起始位姿，再释放机器人。
移动失败或出现报警后，脚本不再下发移动，并释放机器人。释放会使机械臂失能，机械臂停在原位。

`fit` 命令输出以下数值：

- `error` 和 `sigma`：拟合出的各项及其 1 倍标准差。
- `left_out`：去掉 1 个 J1 方向的画面后，每一项的最小值和最大值。
- `before` 和 `after`：孔的像素误差，以及各画面要求的相机偏移，分为沿伸展方向、横向和高度。`before` 不带拟合出的误差，`after` 带该误差。

`--terms` 选择要拟合的项。默认值是 `j3_zero_deg,j2_scale`。其他项是 `j2_zero_deg`、`rear_arm_mm`、`forearm_mm` 和 `j3_scale`。
一项的值大于其 `sigma` 的 3 倍，并且 `left_out` 的两个值同号时，画面才能确定该项。
拟合结果不随已保存的 `ERROR` 改变：它用拟合出的误差重新匹配孔。

### 机械臂误差的限制

- 接触测量覆盖的 J2 为 37 到 83 度，J3 为 46 到 102 度，伸展为 245 到 358 mm。在这个范围内，加上修正后，同 1 个位置上的高度差偏差在 0.4 mm 内，高度最多高出台面 127 mm。不加修正时，高度差偏大 2%。
- 加上修正后，高出台面 127 mm 的点与它正下方台面上的点相比，伸展的偏差在 0.4 mm 内。
- 加上修正后，台面的真实高度在伸展 305 mm 和伸展 354 mm 之间相差 0.3 mm。不得用真实位置比较不同伸展上的接触高度。
- 腕部相机的观察位姿没有接触测量，那里的 J2 为 -16 到 43 度，J3 为 -16 到 67 度。在这些位姿上，画面与已保存的值一致，相差在 0.2 度和 0.5% 内。
- 这些画面不能区分 `j3_zero_deg` 和腕部相机的主点。主点偏 1 像素，`j3_zero_deg` 改变 0.05 度。
- 高度不能区分 J2 角度比例误差和大臂偏短。密封扫描可以区分：大臂取 -2.9 mm 时高度相同，但高出台面 127 mm 的点会向外偏 1.4 mm。
- 接触测量不能确定 `j2_zero_deg`、`forearm_mm` 和 `j3_scale`。
- 该误差不含伸展和高度的常数部分。真实位置只用于 2 个位姿之差，例如观察位姿和接触位姿。不要把它当作绝对高度。
- J1 和工具旋转不带修正。
- 机械臂够不到的位置，取伸直并指向该位置时的误差。
- 改动 `ERROR` 后，腕部相机的标定板拟合和接触拟合失效。重新拟合。

## 停止与退出

任何客户端都可调用 `POST api/stop`，不必持有租约。
请求必须带 `X-MG400-Client` 和 JSON 正文，例如 `{"wait_s":0}`。
`wait_s` 取 0 到 15 秒。
工作完成后返回 `confirmed`，仍在运行时返回 `pending`。
停止请求可重复发送。

停止请求取消当前操作，并丢弃延迟完成的结果。
启动期间，停止会取消模型发布，并在加载或预热结束前返回 `pending`。
QR 处理在各阶段之间检查取消状态。
已开始的模型预测不能强制中断。只有它返回后，停止才能得到确认。
租约过期或持有者释放租约会取消控制客户端的命令，不会取消独立的读取请求。

SIGINT、SIGTERM 和 SIGHUP 会在退出时请求取消。
退出最多等待当前推理或启动 15 秒，并结束租约轮询。
服务不控制机器人、位移台、吸盘或摄像头设备。

## 检测模型评估

`scripts/vision_eval.py` 用带标签的数据集评估芯片检测。它不训练模型，也不读取摄像头。
数据集和权重不得放入 Git。
H-22 评估集位于 Olares Files 的 `Home/Datasets/h22-tray-eval-v1/`。它的托盘比例为 1.554 px/mm。

数据集目录包含 `images/` 和 `labels/`。标签文件与图像同名，格式为 YOLO 多边形。
类别 `0` 是芯片。其他类别只用于给帧分组。

在 Linux 上，从仓库根目录运行：

```bash
uv run --group vision-gpu python scripts/vision_eval.py ~/datasets/h22-tray-eval-v1 --weights chip-arm-yolo26s-seg-v1.pt --px-per-mm 1.554 --device cuda
```

锁定的 `torch` 没有 macOS 版本。在 macOS 上，在另一个环境中安装锁定版本的 `ultralytics`。运行脚本前，设置 `PYTHONPATH=src`。

评估规则：

- 脚本把每帧交给 `Localizer.predict`，与视觉服务相同。该函数先把宽于 4:3 的图像裁成居中的 4:3 区域（1280x720 裁成 960x720），再拉伸到 640x640。检测坐标仍按完整原图像素报告。
- 脚本只读取 `images/` 中的 `.jpg`、`.jpeg` 和 `.png` 文件。
- `--weights` 默认读取 `MG400_VISION_WEIGHTS`。`--device` 默认为 `cpu`。使用 GPU 时，设置 `--device cuda`。
- `--input-size` 设置模型输入尺寸，默认为 `640`。评估腕部相机权重时，设置 `--input-size 1280`。
- 脚本使用 `Localizer.predict` 的默认置信度阈值 `0.39`，与服务相同。如果要评估其他阈值，设置 `--confidence`。
- 检测框与标签框的 IoU（交并比）不小于 0.5 时，二者匹配。脚本按置信度从高到低匹配。每个标签最多匹配 1 个检测。
- 未匹配的检测计为误检。未匹配的标签计为漏检。
- 精确率等于匹配数除以检测数。召回率等于匹配数除以标签数。
- 中心误差是匹配框的中心距离。`--px-per-mm` 把像素换算为毫米。

输出是 Markdown 报告。报告列出各组帧的计数、芯片精确率和召回率、中心误差，以及有误检或漏检的帧。

### 腕部相机的带标注画面

`scripts/wrist_chip_dataset.py` 用腕部相机拍摄的托盘画面生成带标注的数据集。不需要人标注芯片，也不使用训练过的检测模型。
芯片的轮廓不变。脚本用 1 个布局的多个视角取 1 次每个芯片的轮廓。对之后的布局，脚本把每个已保存的轮廓平移和旋转，使它与每张画面中的物体重合。

```bash
python scripts/wrist_chip_dataset.py OUT LAYOUT [LAYOUT ...] --shapes SHAPES --sam SAM
```

- 每个 `LAYOUT` 文件夹包含芯片的 1 个布局的 `3840x2160` 画面和 `frames.json`。该文件是 `{"image": "name.jpg", "pose": [x, y, z, r]}` 的列表，给出每张画面的法兰位姿。同一个布局的画面之间不得移动芯片。
- `OUT` 得到 `images/` 和 `labels/`，`scripts/vision_eval.py` 可以读取。每个标注是 1 个芯片的已保存轮廓在该画面中的位置，写成类别 `0` 的 YOLO 多边形，角点不超过 32 个。文件名以 `LAYOUT` 文件夹的名称开头。
- `SHAPES` 是 JSON 文件，保存每个芯片的轮廓，单位是 mm。文件不存在时，脚本用第 1 个 `LAYOUT` 生成轮廓并写出该文件。脚本不修改已有的文件。
- `SAM` 是 `ultralytics` 的 Segment Anything 权重文件，例如 `sam2.1_l.pt`。必须在装有 `ultralytics` 的环境中运行脚本，例如视觉环境。
- 托盘板是纯灰色。脚本找出与周围托盘不同的每个物体，Segment Anything 给出该物体的轮廓。
- 脚本用托盘角上的标记 `0`、`1` 和 `2` 找到托盘。每个标记必须出现在同一个布局的 2 张或更多画面中。
- 在同一个布局 60% 或更多的画面中位于托盘同一位置的物体才算芯片。使用 3 个或更多不同方向的视角。芯片的顶面是 80% 的视角共有的区域。
- 画面中有不是已知芯片的物体，或者视野内的芯片位置上没有物体时，脚本不写出该画面。脚本打印这些数量和每个布局中每个芯片的位置。
- 物体必须距托盘边缘和角上的标记块 3 mm 或更远，颜色必须与托盘的灰色不同。

### 用机械臂生成新的芯片布局

`scripts/wrist_chip_shuffle.py` 用机械臂把托盘上的芯片移到新位置，并拍摄每个布局的画面。不需要人移动芯片。

```bash
uv run python scripts/wrist_chip_shuffle.py OUT --layouts N --move K
```

- 运行前，把芯片平放在托盘板上，不要放在角上的标记块上。把机械臂移到托盘观察位姿：X `-39`，Y `-236`，Z `163.8`，R `-25.2`。
- 对每个布局，脚本移动 `K` 个芯片，然后在托盘观察位姿的高度，从多个观察位姿拍摄 16 张画面。`OUT` 为每个布局得到 1 个文件夹（`L000`、`L001`，依此类推），其中有画面和 `frames.json`。每个文件夹是 `scripts/wrist_chip_dataset.py` 的 1 个 `LAYOUT`。`OUT/shuffle.json` 记录每次抓取。
- 芯片的抓取点是 `labctl vision locate chips 5 TOUCH_Z` 给出的 `robot_mm`。`--chip-mm` 设置芯片厚度，默认 `0.51`。
- 吸盘在吸气关闭时接触芯片。然后脚本打开吸气并读取管路压力。没有完全密封时，吸盘沿芯片宽度方向每次偏移 0.5 mm 再接触芯片，每侧最多偏移 1.5 mm。
- 脚本把芯片放到托盘上随机的空位，工具的转角不超过 60 度。每次抓取前，脚本用碰撞世界和关节范围检查整条路径。脚本使 J4 不超过 130 度。
- `--world` 设置碰撞世界文件。默认是已安装的 `twin-collision` 资产。如果你的账户不能读取该文件，提供一份副本。
- 托盘板上方最后 14 mm 内的移动使用 `--no-collision-check`，因为 `labctl robot move` 拒绝离托盘这么近的移动。所有者必须监视运行。
- 出现以下情况后，脚本停止，不再发送移动：报警、移动被拒绝或失败、找不到芯片、芯片没有被抓取却移动了、连续 2 次抓取失败。如果此时吸盘吸着芯片，吸气保持打开。
- 要停止运行，在 `OUT` 中创建名为 `STOP` 的文件。运行在下一个芯片之前停止。
- `--no-looks` 不从观察位姿拍摄画面，用于抓取测试。`--sim` 使用模拟台面，不向机械臂发送命令。

### 把芯片贴到其他表面的画面上

`scripts/wrist_chip_paste.py` 为没有标注画面的表面生成带标注的画面。它从托盘画面中抠出已标注的芯片，贴到没有芯片的画面上。不需要人标注芯片。

```bash
python scripts/wrist_chip_paste.py OUT --chips DATASET [DATASET ...] --empty DIR [DIR ...]
```

- 每个 `DATASET` 是 `scripts/wrist_chip_dataset.py` 生成的托盘标注数据集。每个 `DIR` 包含没有芯片的 `3840x2160` 腕部相机画面。
- `OUT` 得到 `images/` 和 `labels/`。每条标注是 1 个贴上的芯片的轮廓。脚本把每个芯片完整地贴在检测模型收到的区域内。
- 对每张画面，脚本改变画面的亮度，再贴上 10 个或更少的芯片。每个芯片的位置、转角、大小和亮度都是随机的。
- `--scale MIN MAX` 设置贴上的芯片相对它在托盘上的大小，默认 `0.55 1.15`。`--bare SHARE` 设置没有芯片的画面所占的比例，默认 `0.15`。
- `--count` 设置画面数量，默认 `600`。`--prefix` 设置文件名的开头。`--seed` 使运行可以重复。
- 从拾取时的观察位姿拍摄没有芯片的画面。镜头必须高出表面 170 mm 到 270 mm。比托盘上大小的 0.6 倍还小的芯片看起来像划痕。
- 只用贴图画面不够。只见过明亮表面贴图画面的权重，会漏掉该表面上的很多真实芯片。把该表面的真实画面加入训练集。只在真实画面上评估新权重。

### 训练腕部相机权重

`scripts/wrist_chip_train.py` 用带标注的数据集继续训练腕部相机权重。

```bash
python scripts/wrist_chip_train.py DATASET OUT --weights WEIGHTS --val PREFIX [PREFIX ...] [--add DATASET ...]
```

- `DATASET` 包含 `images/` 和 `labels/`。`OUT/data` 得到检测模型实际收到的每张画面：居中的 4:3 区域，拉伸到 1280x1280。标注随画面一起变换。脚本不保留没有完全在该区域内的标注。
- 文件名以某个 `PREFIX` 开头的画面进入验证部分。其他画面进入训练部分。文件名以布局文件夹的名称开头，所以用布局的名称作为 `PREFIX`。
- `--add` 加入更多带标注的数据集，例如贴图画面或其他表面的画面。各数据集的文件名不得重复。`PREFIX` 对所有数据集有效。
- 训练从 `WEIGHTS` 开始，保留 Chip 和 Robotic Arm 这 2 个类别。`OUT/runs/weights/` 得到新权重。`--epochs` 默认 `60`，`--batch` 默认 `4`。`--prepare-only` 只写出 `OUT/data`，不训练。
- 必须在装有 `ultralytics` 并且有 GPU 的环境中运行脚本，例如视觉环境。
- 要评估新权重，对训练没有用到的布局运行 `scripts/vision_eval.py`，并设置 `--input-size 1280`。
