[English](deploy.en.md)

# 主机部署

[项目首页](../README.ch.md) · [安装](#安装与更新) · [配置](#配置文件) · [日常命令](#日常命令) · [连接锁](#面板连接锁) · [迁移](#迁移到新主机)

本页说明如何在 Linux 主机上安装、更新和运行本项目的服务。
部署不依赖特定平台。Olares 的网络、代码获取和 USB 排障见 [Olares 配置与维护](olares.md)。

## 部署内容

| 路径 | 内容 | 属主与权限 |
| --- | --- | --- |
| `/opt/mg400` | Git 工作副本和 Python 环境 `.venv`、可选的 `.venv-vision` | `root:1000`，`0750` |
| `/etc/mg400/mg400.env` | 本主机的硬件配置 | `root:root`，`0600` |
| `/etc/mg400/go2rtc.yaml` | 摄像头采集配置，由安装器生成 | `root:1000`，`0640` |
| `/etc/mg400/Caddyfile` | 代理配置，由安装器生成 | `root:1000`，`0640` |
| `/var/lib/mg400` | 运行数据的上级目录 | `root:1000`，`0750` |
| `/var/lib/mg400/locks` | 机械臂连接锁 | `1000:1000`，`0700` |
| `/var/lib/mg400/work` | 模式切换备份 | `1000:1000`，`0750` |
| `/var/lib/mg400/camera` | 摄像头采集的工作目录，拍摄全分辨率单帧时存放临时的 `still.yaml` | `1000:1000`，`0700` |
| `/var/lib/mg400/robot` | `tool.toml` 中的实测工具偏移与 `stations.toml` 中的示教工位，文件为 `0600` 或 `0640` | `1000:1000`，`0750` |
| `/var/lib/mg400/vision` | 启用视觉服务时创建的数据目录 | `1000:1000`，`0750` |
| `/var/lib/mg400/models` | 按资源清单安装的模型权重，文件权限为 `0640` 或 `0600` | `1000:1000`，`0750` |
| `/var/lib/mg400/stage` | `stage.toml` 中可写的位移台校准和相机参考 | `1000:1000`，`0700` |
| `/var/lib/mg400/calibration` | 仪器校准数据的父目录 | `1000:1000`，`0750` |
| `/var/lib/mg400/calibration/cameras` | 相机到机械臂的校准 JSON 和操作者示教参考，文件为 `0600` 或 `0640` | `1000:1000`，`0700` |
| `/var/lib/mg400/calibration/microscope` | 选中显微镜服务所用的已导入校准 | `1000:1000`，`0750` |
| `/var/lib/mg400/recordings` | 校验归档副本前保留的本地显微镜录像 | `1000:1000`，`0750` |
| `/var/lib/mg400/thermal` | `rois.toml` 中的命名热像区域，文件权限 `0640` 或 `0600` | `1000:1000`, `0750` |
| `/var/lib/mg400/furnace` | 炉控状态和持久锁，文件为 `0600` | `1000:1000`，`0750` |
| `/var/lib/mg400/runs` | 编排器记录和显微镜运行输出，文件为 `0600` 或 `0640` | `1000:1000`，`0750` |
| `/var/lib/mg400/zones` | 区域配置和保留占用，文件为 `0640` 或 `0600` | `1000:1000`，`0750` |
| `/usr/local/lib/mg400/go2rtc` | 摄像头采集程序 go2rtc 1.9.14，带 `deploy/go2rtc/` 中的补丁 | `root:root`，`0755` |
| `/usr/local/lib/mg400/caddy` | 代理程序 Caddy 2 | `root:root`，`0755` |
| `/usr/local/lib/mg400/libtoupcam.so` | 可选的 Toupcam 59.30594.20260120 Linux x64 库 | `root:root`，`0755` |
| `/usr/local/bin/labctl` | 日常命令，链接到 `/opt/mg400/deploy/labctl` | 无 |

所有服务以数字 ID `1000` 的用户和组运行。
服务定义位于 `config/systemd/`，安装到 `/etc/systemd/system/`：

| 服务 | `labctl` 名称 | 用途 | 附加组 |
| --- | --- | --- | --- |
| `mg400-web-panel.service` | `web` | [机器人服务](development.md#机器人服务接口)，端口 `8766` | 无 |
| `mg400-stage-panel.service` | `stage` | [位移台服务](stage-panel.md)，端口 `8767` | `dialout` |
| `mg400-camera-preview.service` | `camera` | 摄像头视频流，端口 `1985` | 无 |
| `mg400-camera-capture.service` | `camera` | go2rtc 采集和 H.264/H.265 预览编码，只监听 `127.0.0.1:1984` 和 `127.0.0.1:8554` | `video` |
| `mg400-thermal.service` | `thermal` | 可选的[热像仪服务](thermal.md)，端口 `8768` | 无 |
| `mg400-furnace.service` | `furnace` | [炉温与气体服务](furnace.md)，端口 `8769` | `dialout` |
| `mg400-microscope.service` | `microscope` | [显微镜服务](microscope.md)，回环端口 `8770` | `dialout video` |
| `mg400-vision.service` | `vision` | 可选的[视觉服务](vision.md)，回环端口 `8771` | 无 |
| `mg400-orchestrator.service` | `orch` | [配方服务](orchestrator.md#http-服务)，端口 `8772`，控制台控制套接字端口 `8774` | 无 |
| `mg400-proxy.service` | `proxy` | [单端口代理](olares.md#单端口代理)，端口 `8080` 和 `8081` | 无 |

基础安装器不会将这些清单单元设为自动启动。请手动启动。
单独安装的测试单元可以采用不同策略，包括下方已启用开机启动的紧急网关。

### 主控制台、测试控制台与共享服务

下表说明主部署和文档中的测试部署。维护前，检查已安装的单元。

| 组件 | 单元和入口 | 范围 |
| --- | --- | --- |
| 主 Console | `mg400-orchestrator.service`：HTTP `127.0.0.1:8772`，WebSocket `127.0.0.1:8774` | 主检出目录 `/opt/mg400` |
| 主代理 | `mg400-proxy.service`：VPN 端口 `8080` 和 `8081`，`/etc/mg400/Caddyfile` | 转发主面板和摄像头 |
| 测试 Console | `mg400-twin-test.service`：HTTP `127.0.0.2:8872`，WebSocket `127.0.0.2:8774` | 测试部署目录 `/opt/mg400-twin-test` |
| 测试代理 | `mg400-twin-proxy.service`：VPN 端口 `8082`，`/etc/mg400/twin-test.Caddyfile` | 转发测试面板、摄像头和紧急备用路径 |
| 紧急网关 | `mg400-agent-emergency-test.service`：`127.0.0.2:8874` | 独立的固定 Stop 和状态路由 |

测试代理通过 `8082` 提供面板。两个 Console 均通过共享摄像头监听端口 `8081` 读取 `/camera/*` 下的视频流。
转发面板请求时，代理将上游请求头 `X-MG400-Camera-Port` 设为 `8081`。
更新代理配置时，保留 `8082` 上现有的紧急 Stop 和状态路由。

两个 Console 共用上方清单中的设备和摄像头服务。共享后端修改可能影响两个面板。
测试 Console 将自身的运行记录保存在 `/var/lib/mg400/twin-test/runs`。
两个连接实机的 Console 共用[样品搜索](sample-search.md)配置目录 `/var/lib/mg400/calibration/sample-search` 和证据目录 `/var/lib/mg400/runs/sample-search`。
在任一 Console 清除搜索，都会删除双方共用的对应文件。

测试单元不在该清单中。`labctl start all`、`labctl stop all` 和 `labctl status` 不管理或报告它们。
[紧急网关指南](agent-connect.md#独立-stop-网关)说明开机启动、代理路由、检查和单独重启流程。
更新测试 Console 不会重启该网关、测试代理或共享设备服务。
仅当所需测试覆盖配置通过验证时，更新器才可能重启共享摄像头预览。

### 确认实际后端

修改共享服务前，检查单元、覆盖文件、可执行程序、工作目录和 `PYTHONPATH`。
重新加载 systemd 后，运行中的进程仍可能沿用原配置。
以显微镜为例，用 root 身份对照单元配置和运行中的进程。

```sh
systemctl cat mg400-microscope.service
systemctl show mg400-microscope.service -p FragmentPath -p DropInPaths -p ExecStart -p WorkingDirectory -p Environment
```

如果 `MainPID` 为 `0`，服务没有主进程。跳过 `/proc` 检查。

```sh
pid=$(systemctl show mg400-microscope.service -p MainPID --value)
readlink "/proc/$pid/cwd"
tr '\0' '\n' < "/proc/$pid/environ" | grep '^PYTHONPATH='
```

如果进程没有设置 `PYTHONPATH`，最后一条命令没有输出。
使用服务的解释器和导入环境检查模块位置，不打开设备。
候选目录或 Git 版本本身不能确定服务实际加载的源码。
已安装的 `mark-service-identity.conf` 可以替换 `mark-motion-v2.conf` 中的 `PYTHONPATH`。
它也可以独立于 `twin-transfer.conf` 中的工作目录选择位移台导入路径。机械臂覆盖文件可以替换 `ExecStart`。
分别检查每个受影响单元。保持其源码、共用 `labkit` 和接口要求兼容。
部署前保存生效配置及其引用的文件。恢复时，还原相互匹配的配置和运行目录。

## 前提条件

- 主机运行 Linux 和 systemd。
- `/usr/bin/python3` 为 Python 3.12 或更高版本。
- 主机已安装 Git、`runuser`（util-linux）、`curl` 和 [uv](https://docs.astral.sh/uv/getting-started/installation/)。
- 主机能访问 PyPI。`uv sync` 从 PyPI 下载依赖。
- 主机有一个网口直连机械臂，地址为 `192.168.1.10/24`。
- 该网口能连接机械臂的 TCP `29999`、`30003` 和 `30004`。
- 使用摄像头时，准备带 `deploy/go2rtc/` 中补丁的 go2rtc 1.9.14 Linux 程序。
  `aggregation-packets.patch` 让 go2rtc 拆分 H.265 的 RTP 聚合包。`v4l2-cut-jpeg.patch` 让 go2rtc 丢弃没有 JPEG 结束标记的帧。大于 `1280x720` 的摄像头必须用这 2 个补丁。
  在装有 Go 的电脑上构建：

  ```sh
  git clone --depth 1 --branch v1.9.14 https://github.com/AlexxIT/go2rtc.git
  git -C go2rtc apply /path/to/dobot_mg400/deploy/go2rtc/*.patch
  cd go2rtc && CGO_ENABLED=0 GOOS=linux GOARCH=amd64 go build -trimpath -ldflags "-s -w" -o go2rtc .
  ```

  没有大于 `1280x720` 的摄像头时，可以用 [go2rtc 发布页](https://github.com/AlexxIT/go2rtc/releases/tag/v1.9.14) 的 1.9.14 版。
- 使用显微镜录像、压缩视频预览或 Arducam B0497 采集时，请安装 `ffmpeg` 和 `ffprobe`。
  在 Debian 或 Ubuntu 上，运行 `apt-get install ffmpeg` 安装这两个程序。
  ffmpeg 必须为 5.1 或更高版本，因为预览编码使用 `-fps_mode passthrough`。
  使用 NVENC 时，ffmpeg 必须支持 `h264_nvenc` 和 `hevc_nvenc`，主机须安装 NVIDIA 驱动。

## 安装与更新

以 root 身份运行本节命令。
如果只更新 `8082` 上的测试 Console，改用[测试更新脚本](#从-windows-更新控制台测试实例)。
更新前，先停止服务：`labctl stop all`。

1. 获取代码。首次安装时运行：

   ```sh
   git clone https://github.com/shc0507/dobot_mg400.git /opt/mg400
   ```

   更新时，切换到目标提交：

   ```sh
   git -C /opt/mg400 fetch origin
   git -C /opt/mg400 switch --detach origin/main
   ```

   主机不能访问 GitHub 时，用 Git bundle 获取代码，见 [Olares 无法访问 GitHub 时](olares.md#无法访问-github-时)。

2. 运行安装器：

   ```sh
   /usr/bin/python3 /opt/mg400/deploy/install.py --caddy /path/to/caddy
   ```

   首次安装时必须用 `--caddy` 指定 Caddy 2 程序，因为 `proxy` 是必需服务。之后安装器复用已安装的程序。
   使用摄像头时，首次安装加 `--go2rtc PATH`，指定 go2rtc 程序。
   使用 Toupcam 时，加 `--toupcam PATH`，指定下文说明的已校验库文件。
   加 `--dry-run` 时，安装器只列出步骤，不修改主机。
   uv 不在 `PATH` 中时，加 `--uv PATH`。`--python PATH` 选择服务使用的 Python，默认为 `/usr/bin/python3`。

3. 首次安装后，按 [配置文件](#配置文件) 修改配置。
4. 启动或重启服务，见 [日常命令](#日常命令)。

安装器按以下顺序工作：

1. 检查 Python 版本、uv 和配置文件。
   同时检查服务清单、服务选择、所选单元和 udev 模板。
   如指定 `--toupcam`，检查源文件、目标路径和固定的 SHA-256。
   如指定资源或启用 `vision`，还检查资源清单、目标路径和本地文件。
   检查代理配置和 Caddy 程序。没有已安装的 Caddy 且未指定 `--caddy` 时，拒绝安装。
   配置了摄像头、没有已安装的 go2rtc 且未指定 `--go2rtc` 时，拒绝安装。
   在 systemd 服务的默认 `PATH` 中查找显微镜使用的 `ffmpeg` 和 `ffprobe`。配置了摄像头时，查找 `ffmpeg`。缺少时，只给出提示，继续安装。
   检查不通过时，安装器不修改主机。
2. 创建配置文件，或补全缺少的配置项。非空值保持不变。
   删除旧的服务 `*_TOKEN` 项，以及示例中没有的空项。
3. 创建 `/var/lib/mg400` 下的目录。安装器拒绝其中的符号链接。
4. 按服务清单运行 `uv sync`，只安装已启用服务的依赖组。
   `/opt/mg400/.venv` 含所有必需服务的依赖组。
5. 安装指定的外部资源。启用 `vision` 时，同时安装必需的权重。先校验大小和 SHA-256，再原子替换目标。
6. 配置了摄像头时，安装 go2rtc 并生成 `go2rtc.yaml`。未配置时，删除旧的 `go2rtc.yaml`。
   ffmpeg 能用 `h264_nvenc` 编码时，H.264 预览使用 NVENC，并另有 `hevc_nvenc` 编码的 H.265 预览；否则使用 `libx264`，没有 H.265 预览。
   写入 `/etc/mg400/Caddyfile`。如指定 `--caddy`，安装 `/usr/local/lib/mg400/caddy`。
   如指定 `--toupcam`，安装第 1 步已校验的库文件内容。
7. 如有所选服务的 udev 模板，渲染并安装规则，再重新加载规则并触发 USB 设备的 udev 事件。
8. 安装所选服务定义，重新加载 systemd。
9. 链接 `labctl`，删除旧的 `mg400ctl` 链接。

安装器不启动、不停止，也不重启服务。
更新代码前必须停止服务。运行中的服务可能读取新旧混合的文件。
更新后，启动服务，再重新加载已打开的 AI Chemistry Console。
不要在 `/opt/mg400` 修改文件。修改的文件可能让 `git switch` 中止更新。

## 从 Windows 更新控制台测试实例

`deploy/twin.py` 从 Windows 电脑更新 Olares 上已安装的控制台测试实例。
运行前，用 LarePass 开启 VPN。
电脑必须有 SSH 密钥 `~/.ssh/olares_ed25519`，项目内必须有 `work/olares-known_hosts`。

先完成[按修改影响范围要求的验证](development.md#开发检查)。
在两个 Console 上检查受影响设备的运行任务和控制租约。等待这些设备空闲。
即使使用 `--check`，远程状态检查也可能恢复中断的部署。
在项目根目录的 PowerShell 中，用 `git status --short --branch` 核对分支和工作区。
用 `git rev-parse HEAD` 记录提交。预览更新。

```powershell
.\.venv\Scripts\python.exe deploy/twin.py --check
```

核对文件清单，包含待删除的文件。更新脚本比较工作文件的 SHA-256 哈希值。
仅更改行尾符也会改变哈希值。如果预览中出现意外的依赖更改，运行 `git ls-files --eol pyproject.toml uv.lock`。
从 `main` 发布时，核对工作文件与目标提交是否一致。
另做发布归档包时，只在比较依赖文件时忽略行尾符差异。仅当内容相同时，才保留主机原有的依赖文件。
将旧文件和对应的部署清单一起保存，供更新成功后恢复旧版。

不加 `--check` 时，脚本部署更新：

```powershell
.\.venv\Scripts\python.exe deploy/twin.py
```

脚本按以下规则更新：

- 只传输更改的源文件，包括 Git 跟踪的未提交修改和未被忽略的新文件。
- 删除以前部署过、现已在本地删除的源文件。
- 只有 `pyproject.toml` 或 `uv.lock` 更改时才同步依赖，否则复用已安装的包。
- 只更改控制台静态 JavaScript/CSS 时，不重启服务。
- 后端代码、模板、配置、配方或依赖更改时，重启 `mg400-twin-test`。
- 下述相机覆盖配置已生效且通过检查时，相机代码或依赖更改会重启 `mg400-camera-preview.service`。
  此次重启会停止 go2rtc，并中断两个控制台的摄像头视频流。只在没有显微镜或视觉任务运行时部署此类更改。

脚本保留校准配置和运行数据目录。
脚本检查服务健康状态，不运行测试。
部署失败时，脚本回滚本次更新。部署成功后，脚本删除临时恢复文件。

### 验证测试 Console

1. 对照目标文件，核实 `/var/lib/mg400/twin-test/deployment-manifest.json` 中的文件哈希值。仅凭 `base_commit` 无法识别本地修改。
2. 打开[控制台测试实例](http://100.64.0.1:8082/lab/#motion)。检查受影响的视图和代理返回的文件。
3. 重启 Console 后，再次读取 `GET /lab/api/agent/control/status`。发送命令时使用当前的 `command_boot_id` 和 `control_epoch`。
4. 确认 `GET /lab/api/agent/emergency/status` 返回 `stop_enabled: true`。这项检查不会发送 Stop 命令。
5. 如果只重启测试 Console，确认主 Console 的 `boot_id` 保持不变。核对设备 `instance`、位移台 `reference_revision` 和已选配置是否与重启前一致。

### 可选的摄像头预览覆盖配置

共享预览服务可以从 `/opt/mg400` 启动，为两个 Console 提供视频。
如需测试部署目录中的预览代码，以 root 身份安装 `/etc/systemd/system/mg400-camera-preview.service.d/twin-sampling.conf`。

```ini
[Service]
WorkingDirectory=/opt/mg400-twin-test
ExecStart=
ExecStart=/opt/mg400-twin-test/.venv/bin/python /opt/mg400-twin-test/scripts/camera_preview.py
```

安装后，运行 `systemctl daemon-reload` 和 `systemctl restart mg400-camera-preview.service`。
更新脚本检查覆盖文件和 systemd 当前的 `ExecStart`，确认服务使用测试实例的代码。
恢复原相机预览时，只删除此覆盖文件：

```sh
rm /etc/systemd/system/mg400-camera-preview.service.d/twin-sampling.conf
systemctl daemon-reload
systemctl restart mg400-camera-preview.service
```

### 位移台测试后端

测试样品转移时，复用 `mg400-stage-panel.service`，保持 1 个设备所有者。
两个控制台均使用 `http://127.0.0.1:8767/` 的正式路由 `/api/*`。
兼容别名 `/contract/api/*` 供旧客户端使用，共用相同处理器和控制租约。
两个路径均使用圈数。服务拒绝旧脉冲运动参数，不转换单位。
仅在位移台空闲且无有效控制租约时重启。
重启后，检查服务保持断开连接且各轴参考已清除。

以下步骤仅适用于单独的位移台运行目录。更新 Console 不必设置此覆盖配置。
保留主机原包。按以下步骤准备编码器运行目录：

1. 保存 `/var/lib/mg400/twin-test/stage-runtime` 的当前链接目标和下述覆盖文件。文件不存在时，也记录此状态。
2. 把同一检出代码的完整 `src/stage_controller` 和匹配的 `src/labkit` 包复制到 `/var/lib/mg400/twin-test/<backup>/runtime`。
   此目录必须直接包含 `stage_controller/` 和 `labkit/`。
3. 针对此快照的源代码版本运行位移台测试。
4. 验证后，将 `/var/lib/mg400/twin-test/stage-runtime` 指向新运行目录。

由 root 安装 `/etc/systemd/system/mg400-stage-panel.service.d/twin-transfer.conf`：

```ini
[Service]
WorkingDirectory=/var/lib/mg400/twin-test/stage-runtime
ExecStart=
ExecStart=/opt/mg400/.venv/bin/python -m stage_controller
```

控制台使用固定设备端点。不要添加 `MG400_ORCH_STAGE_URL` 覆盖项。
旧文件 `/etc/systemd/system/mg400-twin-test.service.d/stage-api.conf` 不再需要。

按上述空闲条件执行：

```sh
systemctl daemon-reload
systemctl restart mg400-stage-panel.service
systemctl restart mg400-twin-test.service
```

轮询 `http://127.0.0.1:8767/` 的 `GET /api/describe` 和 `GET /api/state`，直到两者返回成功。
检查发现接口包含 `move_to_position_guarded`、`calibrate` 和 `connect`。
检查服务保持断开连接且各轴参考已清除。
检查兼容别名 `GET /contract/api/state` 返回成功。

`deploy/twin.py` 不管理此运行快照、链接或覆盖文件。
后续修改位移台时，从更新后的检出代码创建两个包的新快照。
重新测试后，按上述空闲条件切换链接。

恢复前一版后端时，还原保存的链接目标和覆盖文件。
仅当原配置中没有该文件时，删除覆盖文件。
重启前，检查恢复的后端支持正式根路径 API。
按相同空闲条件，重复上述重启命令和就绪检查。

### 显微镜测试后端

使用 `mg400-microscope.service`，保持 1 个显微镜设备所有者。
端口 `8080` 的主控制台和端口 `8082` 的测试控制台共用其端口 `8770` 的 API。
请使用 `8082` 的显微镜界面校准 AS5600 物镜转盘。物镜转盘不再使用侧视摄像头。

下方的历史覆盖配置示例选择 `/opt/mg400-microscope-v2-20261125`，并使用 `/opt/mg400/.venv/bin/python -m microscope`。
其他覆盖文件可以选择不同的导入路径。更新或恢复前，先[确认实际后端](#确认实际后端)。
先复制当前运行源码作为候选目录，再应用经过检查的显微镜修改。保留运行基线中其他开发者的修改。
主机配置仍位于 `/etc/mg400/mg400.env`。保留所选后端保存的操作设置和校准配置。
配置文件仍保存在 `/var/lib/mg400/calibration/microscope/turret_profiles`。重启清除调焦参考和未保存草稿，但保留已保存配置。
重启显微镜服务会重置 Arduino。选镜前，手动对准 5×，重新设置转盘零点。
此显微镜专用流程不更新其他设备服务。保留并核对已有的服务身份覆盖配置。

仅在显微镜空闲、无有效控制租约且未录像时重启。
手动上传固件前，停止 `mg400-microscope.service`，释放串口。
启动服务前，连接使用兼容固件的控制板，并完成接线。
准备候选目录后，由 root 安装 `/etc/systemd/system/mg400-microscope.service.d/mark-motion-v2.conf`：

```ini
[Service]
WorkingDirectory=/opt/mg400-microscope-v2-20261125
Environment=PYTHONPATH=/opt/mg400-microscope-v2-20261125/src
```

保持基础单元的 `ExecStart` 不变。按上述空闲条件，重新加载 systemd 并重启：

```sh
systemctl daemon-reload
systemctl restart mg400-microscope.service
```

启动后，检查 `http://127.0.0.1:8770/` 的 `GET /api/state` 和 `GET /api/turret-calibration`。
确认状态中的 `connected` 为 `true`，且 `fault` 为 `null`。
启动失败时，先检查服务日志和控制板连接，再重新启动。

`deploy/twin.py` 更新测试控制台，不更新此显微镜候选目录，也不管理其覆盖文件。
更新候选代码或共享依赖前，先按上述空闲条件停止显微镜。
更新后启动服务，重复 API 检查。控制台回滚不会回滚此共享后端。

恢复之前的后端时，还原保存的覆盖文件和运行目标。保留无关覆盖文件和配置数据。
仅当原配置没有 `mark-motion-v2.conf` 时才删除它。如果另有覆盖文件选择源码，仅删除此文件不会恢复基础导入路径。
恢复文件后，先重新加载 systemd，再读取生效配置：

```sh
systemctl daemon-reload
systemctl show mg400-microscope.service -p ExecStart -p WorkingDirectory -p Environment
```

检查这些属性是否选择预期的运行目录。再按上述空闲条件重启：

```sh
systemctl restart mg400-microscope.service
```

移动前，检查恢复后的 API 和配置兼容性。旧后端可能要求旧版配置格式。

## Toupcam 库

从 [Toupcam 59.30594.20260120 SDK 压缩包](https://www.touptekphotonics.com/downloads/software/toupcamsdk.20260120.zip)提取 `linux/x64/libtoupcam.so`。
压缩包和库文件都放在 Git 仓库外。把提取出的库文件路径传给安装器：

```sh
/usr/bin/python3 /opt/mg400/deploy/install.py --toupcam /path/to/linux/x64/libtoupcam.so
```

要求的 SHA-256 为 `5ba51b66bb9e2901e769fa1d5d5ae88c359269ea7fb20358335462c531a3e997`。
校验和不匹配、路径含符号链接或文件不是普通文件时，安装器拒绝安装，不修改主机。
安装器把已校验的内容原子写入 `/usr/local/lib/mg400/libtoupcam.so`，属主为 `root:root`，权限为 `0755`。
安装器不加载库，也不打开摄像头。加 `--dry-run` 可校验并列出步骤，不修改文件。
未指定 `--toupcam` 时，已有库文件保持不变。

没有此库时，安装器打印警告，仍安装显微镜服务。没有此库，显微镜服务无法启动。
已安装的库必须哈希匹配，且属主和权限安全。
修改主机前，安装器拒绝不可信的目标目录。
现有目标目录须归 root 所有，允许 UID `1000` 遍历，且不得允许服务或其他用户写入。
显微镜服务独占此摄像头，并负责炉控录像。其单元设置 `Environment=LD_LIBRARY_PATH=/usr/local/lib/mg400`。
已有的 `config/udev/70-mg400-microscope.rules.in` 模板以 `0660` 权限，向服务组开放 C3CMOS05100KPA 的 USB3 `0547:1375` 和 USB2 `0547:1376` 设备。
安装器为显微镜服务渲染此模板。
不要安装厂商的 `99-toupcam.rules`：它以 `0666` 权限，向所有用户开放厂商 `0547` 和 `04b4` 的设备。

## 服务清单

`deploy/services.toml` 保存每个已实现服务的 `[[service]]` 条目。
安装器和 `labctl` 共用此清单。
新增服务时，把条目与对应单元文件一起加入仓库。

| 字段 | 含义 |
| --- | --- |
| `name` | 命令使用的服务名称 |
| `units` | systemd 单元列表。启动第 1 项，其依赖关系启动其余单元 |
| `optional` | 可选服务为 `true`，必需服务为 `false` |
| `venv` | Python 环境，限 `.venv` 或 `.venv-vision` |
| `groups` | 此服务使用的 uv 依赖组 |
| `assets` | 此服务拥有的资源清单名称 |

`web`、`stage`、`camera`、`furnace`、`microscope`、`orch` 和 `proxy` 始终为必需服务。
可选服务为 `vision` 和 `thermal`。
`MG400_OPTIONAL_SERVICES` 接受清单中的服务名称，用逗号分隔。
默认值为空。未知、重复或空项会使安装器拒绝安装。必需服务名称不起作用。
可选服务 `thermal` 使用 `/opt/mg400/.venv` 中的 `thermal` 依赖组。
把 `thermal` 加入 `MG400_OPTIONAL_SERVICES`，保留其他选项，然后运行安装程序。
安装程序安装热像仪 USB 访问规则，并以 `1000:1000`、`0750` 创建 `/var/lib/mg400/thermal`。
它不创建区域坐标，也不启动摄像头。命名区域的配置见[热像仪说明](thermal.md)。
由所有者执行 `labctl start thermal` 启动服务。服务启动时自动打开摄像头。

用 `labctl logs thermal` 查看日志，用 `labctl stop thermal` 停止服务。
先关闭其他摄像头程序。P1 摄像头只能由 1 个进程独占。

服务 `furnace` 使用 `furnace` 依赖组。
真机使用前配置串口路径，再明确运行 `labctl start furnace`。
安装器不会启动炉控服务。

服务 `microscope` 在 `/opt/mg400/.venv` 中使用 `microscope` 依赖组。
配置[显微镜](microscope.md#主机托管服务)。
安装器准备默认的校准、录像和运行目录，不替换已导入的数据。
所有者先启动 `camera`，再启动 `microscope`。安装器不启动这两项服务。

可选服务 `vision` 在独立的 `/opt/mg400/.venv-vision` 环境中使用 `vision` 和 `vision-gpu` 依赖组。
把 `vision` 加入 `MG400_OPTIONAL_SERVICES`，保留其他选择。运行安装器。
安装器准备 `/var/lib/mg400/vision`，属主为 `1000:1000`，权限为 `0750`，并安装已校验的 `vision-weights` 资源。
未选中 `vision` 时，不准备该环境、目录、资源或单元。

首次安装、运行 `labctl start vision` 和在 Olares 检查 `labctl gpu` 均由所有者执行。
运行配置见[视觉服务](vision.md)，访问规则见 [Olares 网络](olares.md#网络)。

服务 `orch` 在 `/opt/mg400/.venv` 中使用 `orchestrator` 依赖组。
此组含 Flask、waitress，以及自有演示服务所需的 `stage`、`thermal` 和 `furnace` 组。
安装器准备 `runs` 和 `zones` 目录。它不会生成区域配置，也不会启动服务。
同一服务还提供主操作面板 [AI Chemistry Console](dashboard.md#ai-chemistry-console)。工作区包括 Overview、Motion、Cameras、Furnace、Sample Search、Sample Transfer、Twin、Agent Connect 和 Optional。Optional 包含 Position Finder (legacy)。运动、加热和气体各有停止操作。
控制台没有配方运行控制。启动、终止和恢复运行使用[配方服务接口](orchestrator.md#http-服务)。

服务 `proxy` 不增加 Python 依赖组。首次安装时通过 `--caddy PATH` 提供 Caddy 2，并配置[单端口入口](olares.md#单端口代理)。
安装器在改文件前检查代理配置，不会启动代理。

安装器按 `venv` 合并已启用服务的 `groups`，每个环境只同步 1 次。
同步显式使用 `--no-default-groups`，不安装项目的默认依赖组。
必需服务使用 `/opt/mg400/.venv` 中的 `tools`、`stage`、`furnace`、`microscope` 和 `orchestrator` 依赖组。
选择 `.venv-vision` 的服务使用 `/opt/mg400/.venv-vision`。
安装器显式设置 `UV_PROJECT_ENVIRONMENT`，不采用调用者指定的其他环境。

如服务有 udev 规则，模板路径为 `config/udev/70-mg400-<name>.rules.in`。
模板必须含 VID、PID、`MODE="0660"` 和 `@SERVICE_GROUP@`。
安装器把占位符替换为 GID 1000 的组名。
目标为 `/etc/udev/rules.d/70-mg400-<name>.rules`，所有者为 `root:root`，权限为 `0644`。
只有已启用服务的模板会安装。试运行只列出规则安装、重新加载和 USB 设备 udev 事件的触发步骤。

删除可选服务名称前，先停止该服务。
删除名称不会停止进程，也不会删除已有的文件或规则。
`start`、`restart` 和 `status` 只使用已启用服务。
`stop` 和 `logs` 仍可访问清单中已停用的服务，`stop all` 包含全部已登记服务。
systemd 报告某单元未安装且未运行时，`stop all` 跳过该单元并打印单元名称。

## 外部资源

`config/assets.toml` 为每项外部资源保存 1 个表。
字段为 `url`、`sha256`、`bytes`、`install`、`mode`、`service`、`source` 和 `license`。
可选字段 `auth = "github-token"` 表示私有资源。见[私有资源](#私有资源)。
`install` 是 `/var/lib/mg400/` 下的绝对目标路径。`mode` 只能是 `0640` 或 `0600`。
资源文件和目标目录归 `1000:1000` 所有，目标目录权限为 `0750`。
安装器拒绝源文件、目标文件或路径中的符号链接。

首项 `vision-weights` 对应本仓库 `vision-model-v1` 发布中的 `chip-arm-yolo26s-seg-v1.pt`。
大小为 23,393,117 字节，SHA-256 为 `0b684c470191540b0cfc8802b0d13149b47d7be76b901ad1dd59882297407a07`。
目标为 `/var/lib/mg400/models/chip-arm-yolo26s-seg-v1.pt`，权限为 `0640`。
清单按 Roboflow 声明记录许可证 `AGPL-3.0`。
发布中没有文件时，下载会失败。

`vision-wrist-weights` 对应私有资源仓库 `vision-wrist-model-v2` 发布中的 `chip-wrist-yolo26s-seg-v2.pt`。它是腕部相机的检测权重。
大小为 23,492,765 字节，SHA-256 为 `6edc5c963bd8c9cc3a3e8734d68dd4ae8d8c46535c8f779d4e40b65911fb03fc`。
目标为 `/var/lib/mg400/models/chip-wrist-yolo26s-seg-v2.pt`，权限为 `0640`。该资源属于 `vision`。
安装不必包含它。没有它时，视觉服务对腕部相机使用 `vision-weights`。见[配置](vision.md#配置)。

`twin-model` 对应私有资源仓库 `twin-model-v4` 发布中的 `twin.glb`。它是控制台实时台面工作区的 3D 台面模型。
大小为 3,952,092 字节，SHA-256 为 `88f96121a98f11209e32cd01048d85793e37689c5e1e2755072e1ccf7c2a7296`。
目标为 `/var/lib/mg400/twin/twin.glb`，权限为 `0640`。该资源属于 `orch`。
安装不必包含它。没有它时，实时台面工作区显示无法加载模型。

`twin-collision` 对应私有资源仓库 `twin-collision-v4` 发布中的 `collision.json`。它是台面孪生的碰撞模型：机械臂和台面的凸包与关节树。
大小为 4,385,047 字节，SHA-256 为 `a2649aff9666ade01c40646e174d66c0c674df627d4da8093fa691849e3f8b80`。
目标为 `/var/lib/mg400/twin/collision.json`，权限为 `0640`。该资源属于 `orch`。
没有它时，`labctl robot move` 拒绝每个不带 `--no-collision-check` 的移动。见[碰撞检查](agent-cli.md#碰撞检查)。

`trench-camera-base` 对应私有资源仓库 `trench-camera-v1` 发布中的槽相机（`camera4`）基准画面。槽相机的所有几何都属于这个视图。
大小为 617,961 字节，SHA-256 为 `83c8cc7a6d9e47065467607c38f0c4cada6a35843919720100f5535e8318d73e`。
目标为 `/var/lib/mg400/cameras/trench-base.jpg`，权限为 `0640`。该资源属于 `orch`。
没有它时，`chip_transfer.py to-crucible`、`to-tray` 和 `resume` 以 `TRENCH_CAMERA_NOT_INSTALLED` 拒绝。见[坩埚槽相机](vision.md#坩埚槽相机)。

资源必须属于已启用服务，并列在该服务的 `assets` 中。
启用 `vision` 时，安装必须包含 `vision-weights`，即使未指定 `--fetch-assets`。
用 `--asset vision-weights=PATH` 提供通过校验的本地文件，或让安装器下载清单中的资源。
停用 `vision` 时，`--fetch-assets` 跳过其权重，显式 `--asset vision-weights=PATH` 拒绝安装。
其他资源必须显式指定。下载已启用服务的资源：

```sh
/usr/bin/python3 /opt/mg400/deploy/install.py --fetch-assets
```

已安装文件的大小、SHA-256、所有者和权限都与清单一致时，安装器保留该文件，不再下载。
下载只使用 HTTPS，包括重定向。
安装器把内容写入目标目录的临时文件，再校验字节数和 SHA-256。
校验通过并设置所有者和权限后，安装器原子替换目标文件。
下载、校验或替换前的权限设置失败时，原文件不变。

离线安装时，按 [Olares 无法访问 GitHub 时](olares.md#无法访问-github-时) 的 Drive 传文件流程，把权重复制到主机。
本地文件路径不必与目标路径相同。启用 `vision` 后，以 `/tmp/chip-arm-yolo26s-seg-v1.pt` 为例：

```sh
/usr/bin/python3 /opt/mg400/deploy/install.py --asset vision-weights=/tmp/chip-arm-yolo26s-seg-v1.pt
```

`--asset NAME=PATH` 可重复使用，每项资源只能指定 1 次。
与 `--fetch-assets` 同时使用时，同名资源采用本地文件。
本地文件与下载文件执行相同的大小和 SHA-256 校验，不得修改清单来绕过校验。
加 `--dry-run` 只显示计划步骤，不下载、不写入，也不修改权限。
试运行仍校验指定的本地文件，不能确认远程资源是否可用。

运行 `labctl assets` 可检查清单中的每项资源：

- `present`：内容、大小、所有者和权限符合清单。
- `missing`：目标文件不存在。
- `mismatch`：内容或文件属性不匹配、路径不安全，或文件无法读取。

全部为 `present` 时退出码为 0，否则为 1。
此命令不下载资源、不修改文件，也不启动服务。

### 私有资源

台面几何和用台面画面训练的权重是私有仓库 `shc0507/dobot_mg400-assets` 的发布资源。
`vision-wrist-weights`、`twin-model`、`twin-collision` 和 `trench-camera-base` 带有 `auth = "github-token"`。
它们的 `url` 是 GitHub API 资源地址：`https://api.github.com/repos/shc0507/dobot_mg400-assets/releases/assets/ID`。
`auth` 配其他地址时，清单拒绝加载。

安装器用 `/etc/mg400/asset-token` 中的只读令牌下载私有资源。
令牌只发给 `api.github.com` 的第 1 个请求，不发给重定向地址。
只有需要下载私有资源时，安装器才读取令牌。已校验的已安装文件或 `--asset` 本地文件不需要令牌。
令牌文件不存在，或组用户、其他用户可读时，安装器在修改主机前停止。

使用细粒度个人访问令牌。只授权 `shc0507/dobot_mg400-assets`，仓库权限为 **Contents: Read-only**。
以 root 安装。不要把令牌写入仓库、日志或命令参数：

```sh
sudo install -m 0600 -o root -g root /dev/null /etc/mg400/asset-token
sudo nano /etc/mg400/asset-token
```

把令牌粘贴为唯一一行，然后保存。
令牌过期后，用新令牌替换文件内容。
`labctl backup` 不包含此文件。

## 配置文件

`/etc/mg400/mg400.env` 保存本主机的全部配置。
服务启动时读取该文件。修改后，重启对应服务。
值为空的项使用默认值。
除下述炉控 JSON 配置外，值不得含内部引号或反斜杠。
安装器和 `labctl` 拒绝 systemd 可能读成其他值的行。
只有 `MG400_FURNACE_GAS_MAP` 和 `MG400_FURNACE_IDLE_GAS` 接受单引号包围的 JSON 对象。
内部双引号原样保留。转义、撇号、控制字符、重复键和非有限数字均被拒绝。
语法及工艺限制见[炉控配置](furnace.md#配置)。
每次运行时，安装器把该文件恢复为 `root:root` 和 `0600`。

该文件只含硬件事实。监听地址、端口和服务 URL 是代码和单元中的固定默认值。
数据路径使用代码中的默认值。部分服务仍接受路径覆盖，例如 `MG400_ORCH_TOOL_FILE`。不要在此文件中设置路径覆盖。
基础设备服务监听 `127.0.0.1`，主 VPN 入口为代理端口 `8080` 和摄像头端口 `8081`。
测试 Console 和网关使用独立的[部署目标](#主控制台测试控制台与共享服务)。
VPN 是访问边界。设备服务不检查令牌。Agent Connect 会话检查和浏览器来源检查仍然生效。
机械臂连接锁目录为 `/var/lib/mg400/locks`。AI Chemistry Console 使用基础路径 `/lab/`。

| 配置项 | 默认值 | 用途 |
| --- | --- | --- |
| `MG400_PROXY_BIND` | `127.0.0.1` | 代理监听地址，使用数字形式 |
| `MG400_PROXY_PORT` | `8080` | 代理端口，范围为 `1024` 到 `65534`。摄像头端口为该值加 1 |
| `MG400_OPTIONAL_SERVICES` | 空 | 服务清单中的可选服务名称，用逗号分隔 |
| `MG400_ROBOT_HOST` | `config/robot.toml` 中的地址 | 机械臂地址 |
| `MG400_CAMERA_DEVICES` | 空 | 第 1、2、4、5 项填写 1 到 4 个不同的 USB 摄像头路径。第 3 项留空。列表为空时关闭 USB 摄像头 |
| `MG400_CAMERA_MODES` | 空 | 每台设备对应 1 个允许的 `WIDTHxHEIGHT@FPS` 模式。按设备列表顺序填写，第 3 项同样留空 |
| `MG400_STAGE_SERIAL` | 空 | Arduino 的串口路径，见 [位移台配置项](stage-panel.md#配置项) |
| `MG400_VISION_WEIGHTS` | `/var/lib/mg400/models/chip-arm-yolo26s-seg-v1.pt` | 已校验的本地模型权重 |
| `MG400_VISION_DEVICE` | 空 | CUDA 可用时选 `cuda`，否则选 `cpu` |
| `MG400_FURNACE_SERIAL` | 空 | 炉控串口设备 |
| `MG400_MFC_SERIAL` | 空 | 独立气控串口设备 |

按[炉控配置](furnace.md#配置)配置炉温上限和气体映射。
按[显微镜指南](microscope.md#契约服务)配置设备选择、调焦限位和相机视频流。

位移台（`camera1`）和插入导轨（`camera2`）使用 `/dev/v4l/by-path/` 下的路径。
Arducam 坩埚摄像头（`camera4`）和腕部摄像头（`camera5`）使用 `/dev/v4l/by-id/` 下的名称。
两个列表都用逗号分隔，第 3 项留空（`,,`）。后续各项保持原位。
服务会跳过旧列表中已停用的 `camera3`，并忽略 `MG400_MICROSCOPE_SIDE_STREAM`。

未指定模式或尺寸时，MJPEG 摄像头使用 `1280x720@30`，Arducam 使用 `1920x1080@30` YUYV。
设置 `MG400_CAMERA_MODES` 前，先删除 `MG400_CAMERA_CAPTURE_SIZES`。
两者同时设置时，安装器、`labctl` 和预览服务拒绝运行。
数量、路径或模式无效时，安装器在修改主机前退出。

Olares 使用 `MG400_CAMERA_MODES=3840x2160@30,1280x720@30,,1920x1080@30,3840x2160@30`。
go2rtc 持续打开不超过 `1280x720` 的流。无论分辨率多大，Arducam 和腕部摄像头也保持打开。
按上述配置，浏览器关闭后，`camera2`、`camera4` 和 `camera5` 继续采集。`camera1` 按需启动。
多台 MJPEG 摄像头使用大于 `640x480` 的模式时，先安装 [USB 带宽补丁](olares.md#usb-带宽补丁)。
修改设备或模式后，重新运行安装器，生成新的 `go2rtc.yaml`。
再运行 `labctl restart camera vision microscope orch`。未启用 `vision` 时，从命令中去掉 `vision`。`restart` 拒绝未启用的可选服务。
设备路径和支持的模式见[摄像头](olares.md#摄像头)。

## 日常命令

以 root 身份运行 `labctl`，例如 `sudo labctl status`。
配方命令 `run`、`rehearse`、`runs` 和 `station` 也可以由 UID/GID `1000` 直接运行，见[配方服务](orchestrator.md)。
`labctl` 使用相同的参数和行为：

| 命令 | 作用 |
| --- | --- |
| `labctl backup FILE.tar` | 私密备份主机配置和数据，排除进程锁 |
| `labctl assets` | 检查外部资源的内容、所有者和权限 |
| `labctl gpu` | 以 UID `1000` 读取 GPU 名称、已用内存和总内存 |
| `labctl status` | 显示已启用服务的状态 |
| `labctl start web stage camera` | 启动服务。名称为 `web`、`stage`、`camera`、`thermal`、`furnace`、`microscope`、`vision`、`orch`、`proxy` 或 `all` |
| `labctl stop all` | 停止服务。炉控检查拒绝时，先协调关闭加热和气体，再加 `--force`。见下文 |
| `labctl restart web` | 重启服务。炉控检查拒绝时，先协调关闭加热和气体，再加 `--force`。见下文 |
| `labctl logs web -n 100` | 显示服务日志。加 `-f` 持续显示 |
| `labctl mode` | 读取控制器模式，见 [切换 TCP/IP 模式](hardware.md#从服务器切换-tcpip-模式) |
| `labctl mode --switch-to-tcp` | 把控制器切换到 TCP/IP 模式 |
| `labctl calibrate ...` | 运行 [受监督的显微镜校准](microscope.md#受监督的校准) |
| `labctl calibration import microscope DIR` | 导入已有的显微镜校准数据，不覆盖已有文件，见[显微镜](microscope.md) |
| `labctl run`、`labctl rehearse`、`labctl runs`、`labctl station` | 运行、演练和查看配方，管理工位，见[配方服务](orchestrator.md) |
| `labctl robot state` | 智能体设备命令组，见[智能体命令行](agent-cli.md) |
| `labctl camera-url` | 为每台已启用的 USB 摄像头显示 1 个 `/camera/cameraN.mjpeg` 链接。链接使用代理地址 |
| `labctl camera-check` | 依次检查摄像头设备、服务和采集流，见 [摄像头故障](olares.md#摄像头故障) |

`gpu` 以 UID `1000` 运行 `nvidia-smi --query-gpu=name,memory.used,memory.total --format=csv`。
此诊断只读状态，不启动服务、不加载模型，也不修改 GPU 配置。
该命令不接收主机配置。
GPU 输出不能单独证明视觉服务选择了 CUDA。请检查 `labctl logs vision` 和服务状态。

炉控 `stop` 和 `restart` 在修改任何所选服务前，先读取实时状态。
检查覆盖混合列表及 `all`，也覆盖 `stop all` 选中的已停用炉控服务。
仅当 systemd 报告全部炉控单元未运行时，才跳过此检查：此时没有炉控进程。systemd 未给出明确结果时，仍执行检查。
活动序列或冷却气体计划必须使用 `--force`。状态不可用、格式错误、断开或锁定时也必须使用 `--force`。
使用 `labctl stop furnace --force` 或 `labctl restart furnace --force` 前，必须与所有客户端协调。
强制关闭请求服务停止加热和气体。必须核对停止结果。检查仅作提示性保护：状态读取与 systemd 操作之间仍可能启动序列。
检查读取 `http://127.0.0.1:8769/api/state`。
检查不使用代理或重定向。
套接字操作在 `2` s 后超时。每次收到数据块后检查 `2` s 的响应体截止时间。
标头和传输分块格式读取使用套接字超时，因此这不是整个请求的总时限。
超过 `262144` 字节的响应会被拒绝。

停止 `orch` 时，服务请求暂停，等待已接受的操作结束，记录最终状态，再释放服务租约。
单元使用 `TimeoutStopSec=infinity`，systemd 会等待清理完成，不另设停止期限。
重启服务不会恢复已保存的运行，也不会清除保留区域。请使用[恢复流程](orchestrator.md#http-服务)。

`terminal` 和 `mode` 用 `runuser --pty` 以 UID 1000 在独立的伪终端中运行。
它们读取配置文件，与机器人服务共用连接锁。
停止或重启机器人服务时，服务最长用约 60 秒确认机械臂停止。

## 面板连接锁

机器人服务和模式切换在连接机械臂前取得文件锁。
机器人服务的只读模式也使用此锁。
另一个程序持锁时，新连接返回 `Robot controlled by another panel`，`Disable` 也被拒绝。
此时 `Stop` 和 STOP ALL 仍发送 1 次 `ResetRobot()`，但不检查静止，结果为未确认。机器人服务锁定控制。锁空闲后，同步反馈并点击 Recover。
控制器只保留最新的 `29999` 连接。此停止会断开持锁程序的 `29999` 连接。
正常断开后，机器人服务等待反馈线程和命令任务结束，再释放锁。
停止状态无法确认时，机器人服务停止常规坐标查询，保留反馈和锁，并显示警告。
检查机械臂，再点击 Recover。重新加载 AI Chemistry Console 不会清除警告。

所有程序必须使用相同的机械臂地址和锁目录 `/var/lib/mg400/locks`。
此目录固定在代码中。它必须支持操作系统文件锁。
所有程序以 UID 1000 运行。锁文件权限为 `0600`。
以 root 运行时，程序拒绝使用属主不是 root 的锁目录。

不要删除锁文件来解除占用。进程退出时，操作系统释放该进程持有的锁。
进程退出不能确认机械臂已停止。
此锁不限制 DobotStudio 和其他主机，使用前须关闭其他控制程序。

## 备份

`labctl backup FILE.tar` 归档 `/etc/mg400/mg400.env` 和 `/var/lib/mg400`，保留数字属主和文件权限。
它排除存放进程连接锁的 `/var/lib/mg400/locks`，以及测试控制台部署状态 `/var/lib/mg400/twin-test`。
它也保留 `/var/lib/mg400/furnace` 下的炉控状态和 `.state.json.lock`。

仅凭该归档无法重建测试部署或单独选择的共享后端。请另行保存：

| 额外恢复材料 | 保存内容 |
| --- | --- |
| `/var/lib/mg400/twin-test` | 测试运行、Agent Connect 访问/命令/Stop 数据库、紧急历史、部署清单、更新事务、运行快照和恢复副本 |
| 当前源码和运行目标 | `/opt` 下的检出和候选目录、环境定义、本地修改以及运行链接的目标 |
| `/etc/systemd/system` 中的项目单元和覆盖文件 | 生效源码选择、服务参数、启动策略和覆盖文件 |
| 代理与摄像头配置 | `/etc/mg400` 下的两个 Caddyfile 和生成的 go2rtc 配置 |
| 部署记录 | 对应源码版本和 `/home/olares` 下的恢复记录 |

常规归档会包含已存在的 `/var/lib/mg400/calibration/sample-transfer` 和 `/var/lib/mg400/calibration/twin`。
运行链接与目标必须匹配。常规备份拒绝符号链接，不会自动归档已排除的测试运行目录。
备份须保持私有。访问数据库和主机配置可能包含凭据。不要提交到 Git 或作为 PR 附件。

另行复制数据前，停止所有写入这些数据的进程。`labctl stop all` 不会停止测试 Console 或紧急网关。
停止服务仍须遵循现有设备和炉控策略。备份请求不能证明设备空闲。
恢复后，读取最新进程标识、Console 控制标识和位移台参考。按设备当前状态核对保留的记录。
已存命令历史不得用于重放命令或恢复操作授权。Console 回滚不会恢复物理位置或独立后端。

备份前，按下方迁移步骤停止服务和其他数据写入程序。
备份命令不会代为停止它们。
输入缺失、符号链接、特殊文件、目录循环或读取时检测到变化，都会导致备份失败。
修复原因后再试。不要为通过备份而删除安全锁。

选择已存在、由 root 拥有的目标目录，组成员和其他用户不得有写权限。
目标必须在备份源路径之外，路径中不得有符号链接或 `..` 部分。
命令拒绝覆盖任何已有路径，包括断开的符号链接。
命令先写入私密临时归档，完整写入后才生成目标文件。

归档属主为 `root:root`，权限为 `0600`。
其中包含主机配置和数据。
存储或传输时保留这些权限，不要提交到 Git 或公开发布。

## 迁移到新主机

以下路径存在时，备份会包含它们：

| 路径 | 内容 |
| --- | --- |
| `/var/lib/mg400/models/` | 已安装的模型权重 |
| `/var/lib/mg400/calibration/cameras/` | 按相机路径保存的相机到机械臂单应矩阵 |
| `/var/lib/mg400/calibration/microscope/` | 物镜转盘、自动对焦和参考视图数据 |
| `/var/lib/mg400/robot/stations.toml` | 示教机械臂工位 |
| `/var/lib/mg400/robot/tool.toml` | 吸盘工具偏移 |
| `/var/lib/mg400/stage/stage.toml` | 保留的旧位移台几何，编码器移动不使用 |
| `/var/lib/mg400/thermal/rois.toml` | 命名热像区域 |
| `/var/lib/mg400/furnace/state.json` | 炉程序状态 |
| `/var/lib/mg400/runs/` | 运行文件和 SQLite 索引 |
| `/var/lib/mg400/recordings/` | 归档前的炉视频 |
| `/var/lib/mg400/work/` | 模式切换备份 |
| `/var/lib/mg400/zones/` | 区域配置和保留占用 |

安装器创建 `/var/lib/mg400/robot`，属主为 `1000:1000`，模式为 `0750`，用于工具和工位数据。
若 `/var/lib/mg400/tool.toml` 或 `/var/lib/mg400/stations.toml` 存在，安装器只打印移动提示，不修改该文件。
停止使用机器人数据的服务和 CLI 进程后，再手动将各旧文件移入 `/var/lib/mg400/robot`。
不得覆盖已有目标。保留 `1000:1000` 属主以及 `0600` 或 `0640` 文件模式。
安装器保留已有的 `MG400_ORCH_TOOL_FILE` 值。重新启动使用这些数据的进程前，更新旧的覆盖配置。

安装器创建 `/var/lib/mg400/stage`，所有者为 `1000:1000`，权限为 `0700`，用于写入位移台校准。
父目录 `/var/lib/mg400` 仍由 root 拥有，权限为 `0750`。
若 `/var/lib/mg400/stage.toml` 存在，安装器只打印移动提示，不修改文件。
停止位移台服务后，手动将旧文件移到 `/var/lib/mg400/stage/stage.toml`，不得覆盖已有目标。
保留所有者 `1000:1000` 和文件权限 `0600` 或 `0640`。重启前更新旧的 `MG400_STAGE_CONFIG` 覆盖配置。

在新主机上手动恢复：

1. 先让旧主机上的实验安全结束。停止服务：

   ```sh
   labctl stop all
   ```

   继续前，停止其他写入主机数据的进程。
2. 在旧主机创建备份：

   ```sh
   labctl backup /root/mg400-host.tar
   ```

3. 安全地把归档传到新主机的 `/root/mg400-host.tar`。保留属主 `root:root` 和权限 `0600`。
4. 按[前提条件](#前提条件)准备新主机，再按[安装与更新](#安装与更新)安装。
   恢复期间保持硬件断开。恢复数据前，停止新安装的服务：

   ```sh
   labctl stop all
   ```

5. 只恢复本命令生成的可信归档。先检查归档成员：

   ```sh
   tar --list --verbose --file /root/mg400-host.tar
   ```

   成员必须使用 `etc/mg400/mg400.env` 和 `var/lib/mg400` 的相对路径，不得含 `..`、链接、特殊文件或进程锁子目录。
   确认新主机的恢复路径中没有符号链接。
   恢复数字属主和权限：

   ```sh
   tar --extract --file /root/mg400-host.tar --directory / --numeric-owner --same-owner --same-permissions
   ```

6. 按新主机的摄像头设备路径修改 `/etc/mg400/mg400.env`。保留属主 `root:root` 和权限 `0600`。
   上述数据路径的属主为 `1000:1000`，文件权限为 `0640` 或 `0600`。
   目录权限保留 `0750`，但摄像头、位移台和 `calibration/cameras` 目录必须为 `0700`。保留归档中其他已有数据的属主和权限。
7. 启动服务前，按仪器实际状态核对待执行命令和已保存的运行／炉状态。恢复操作不得重放命令。
8. 修改摄像头设备后，再次运行安装器。
   运动前，核对恢复的工位、工具偏移、位移台配置和校准映射是否符合硬件。
9. 连接机械臂网络接口和 USB 设备，再按正常操作流程启动所选服务。
