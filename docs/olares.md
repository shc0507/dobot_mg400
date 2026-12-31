[English](olares.en.md)

# Olares 配置与维护

[项目首页](../README.ch.md) · [网络](#网络) · [磁盘用量](#磁盘用量) · [获取代码](#获取代码) · [迁移](#从旧布局迁移) · [摄像头](#摄像头)

本页只说明 Olares 特有的设置和故障排查。
安装、更新、配置和日常命令见 [主机部署](deploy.md)。
本页命令以 root 身份在 Olares 宿主机终端运行（Control Hub → Terminal → Olares）。

## 网络

客户端通过 LarePass VPN 访问 Olares。Olares 的 VPN 地址为 `100.64.0.1`。
VPN 是访问边界。设备服务监听 `127.0.0.1`，不检查令牌、Host 标头或来源。
浏览器控制套接字检查来源。Agent Connect 使用独立的会话凭据和写入规则，见[通信契约](agent-connect/communication-contract.md#origins-routes-and-authentication)。
主[单端口代理](#单端口代理)使用端口 `8080`。测试代理使用 `8082`，其独立 Console 和紧急进程监听 `127.0.0.2`。
单元、端口、共享服务及启动范围见[部署索引](deploy.md#主控制台测试控制台与共享服务)。
Olares 直连机械臂的网口地址为 `192.168.1.10/24`，机械臂地址为 `192.168.1.6`。

| 服务 | 回环端口 |
| --- | --- |
| 机器人 | `8766` |
| 位移台 | `8767` |
| 热像仪 | `8768` |
| 炉控 | `8769` |
| 显微镜 | `8770` |
| 视觉 | `8771` |
| AI Chemistry Console 和配方服务 | `8772` |
| AI Chemistry Console 控制套接字与 Agent Connect 数据流 | `8774` |
| 摄像头视频流 | `1985` |

安装前，把 `thermal`、`vision` 等可选服务加入 `MG400_OPTIONAL_SERVICES`。
服务列表和视觉运行环境见[主机部署](deploy.md#服务清单)。
所有者安装并启动视觉服务后，运行 `labctl gpu`，以 UID `1000` 读取 GPU 内存。

## 单端口代理

服务 `proxy` 用代理端口提供 AI Chemistry Console 和摄像头视频流。控制台的实时视频使用摄像头端口，即代理端口加 1。
通过 `--caddy PATH` 提供 Caddy 2 二进制文件。
安装器写入 `/etc/mg400/Caddyfile`，并安装 `/usr/local/lib/mg400/caddy`。
安装器不会下载 Caddy，也不会启动代理。

在 `/etc/mg400/mg400.env` 中设置以下值：

```ini
MG400_PROXY_BIND=100.64.0.1
MG400_PROXY_PORT=8080
```

代理地址必须是 1 个数字形式的回环或 VPN 地址，不得使用通配地址。
代理端口必须在 `1024` 到 `65534` 之间。代理端口和摄像头端口都必须不同于所有上游端口。

主代理模板包含以下路由：

| VPN 路径 | 回环上游 |
| --- | --- |
| `/lab/api/console/socket` | `127.0.0.1:8774`，控制台控制套接字（WebSocket） |
| `/lab/api/agent/v1/stream` | `127.0.0.1:8774`，Agent Connect 只读数据流（WebSocket） |
| `/lab/` | `127.0.0.1:8772`，固定基础路径为 `/lab/` |
| `/camera/<view>.mp4`、`/camera/<view>.mjpeg`、`/camera/<view>.jpg`、`/camera/<view>.full.jpg`、`/camera/microscope.png`、`/camera/fps.json` | `127.0.0.1:1985`，仅移除 `/camera` |

`<view>` 为 `camera1`、`camera2`、`camera4` 或 `camera5`。`/camera/<view>.mp4` 和 `/camera/<view>.mjpeg` 的 `<view>` 还可以是 `microscope`。
代理用 `302` 把根路径 `/` 重定向到 AI Chemistry Console `/lab/`，用 `308` 把 `/camera` 和 `/lab` 重定向到带末尾斜杠的路径。其他路径返回 `404`。参见[AI Chemistry Console](dashboard.md#ai-chemistry-console)。
摄像头路由只转发视频流和单帧图像，供控制台的 Cameras 工作区使用。
摄像头端口（默认 `8081`）只提供 `/camera/*` 路由，并允许跨源读取。代理在 `/lab/` 请求中加入 `X-MG400-Camera-Port`，控制台页面从该端口加载视频。每路实时视频占用 1 个浏览器连接，而浏览器对同一主机和端口最多打开 6 个连接。视频放在单独端口后，不会阻塞控制台的状态、心跳和控制请求。不经过代理打开的页面从本源加载视频。
代理不转发机器人、位移台、热像仪、炉控、显微镜和视觉服务。
控制台、命令行工具和配方运行器在 `127.0.0.1` 直接调用它们。

测试代理为独立 Stop 网关添加 `/lab/api/agent/emergency/*`。主代理模板没有此路由。
独立上游和部署方式见[网关指南](agent-connect.md#独立-stop-网关)。不要把此路由转发到普通 Console HTTP 服务。

配置完成后，安装提供的二进制文件并检查生成的配置：

```sh
/usr/bin/python3 /opt/mg400/deploy/install.py --dry-run --caddy /path/to/caddy
/usr/bin/python3 /opt/mg400/deploy/install.py --caddy /path/to/caddy
/usr/local/lib/mg400/caddy validate --config /etc/mg400/Caddyfile --adapter caddyfile
```

明确运行 `labctl start proxy` 启动代理。
在 VPN 规则中允许 TCP `8080` 和 `8081`，或已配置的代理端口及其下一个端口。
打开 `http://100.64.0.1:8080/`。代理把它重定向到 AI Chemistry Console。
后续更新可复用已安装的二进制文件，不必再次传入 `--caddy`。

代理保留浏览器 `Host` 的端口，并用该值设置 `X-Forwarded-Host`。
它替换请求中的转发地址标头，并移除 `Forwarded` 和 `X-Real-IP`。
Caddy 原生反向代理转发 WebSocket 的 `Upgrade` 和 `Connection`，上游使用 HTTP/1.1。
上游连接超时为 `2` s，响应头和读取超时均为 `60` s。
代理不新增请求重试，并禁用管理 API、配置持久化和请求日志。
此 HTTP 入口使用 VPN 连接，不启用公共 HTTPS。

## 磁盘用量

用 `df` 查看各文件系统的可用空间。用 `du` 查看各目录占用的磁盘空间。
使用有权读取这些目录的账户。如果出现权限错误，统计结果就不完整。

```sh
df -h /opt/mg400 /opt/mg400-twin-test /var/lib/mg400
du -xh --max-depth=1 /opt/mg400 /opt/mg400-twin-test /usr/local/lib/mg400 /var/lib/mg400
```

同一文件系统只统计一次。主 Console 和测试 Console 可能共用根文件系统，`/var` 则可能位于单独的卷上。
父目录的用量包含子目录。主部署目录和测试部署目录都包含各自的 `.venv` 环境。
共享视觉服务使用 `/opt/mg400/.venv-vision`。模型、配置和运行记录存放在 `/var/lib/mg400` 下。

如果只统计各 `src` 目录中的界面与后端文件，按字节累加文件大小。
下列命令排除 Python 缓存和已安装的运行环境。检查[服务覆盖配置](deploy.md#确认实际后端)，确认是否另有源码目录。

```sh
for dir in /opt/mg400/src /opt/mg400-twin-test/src
do
    find "$dir" -type f ! -path '*/__pycache__/*' ! -name '*.pyc' -printf '%s\n' |
        awk -v path="$dir" '{bytes += $1} END {print path, bytes}'
done
```

单独统计开发文件。只使用主机上已有的目录。

```sh
du -xsh /home/olares/dobot_mg400 /home/olares/console-work/mark /var/lib/mg400-work /var/tmp/ai-chemistry-console/mark
```

每次运行上述 `du` 命令时，硬链接指向的同一文件只统计一次。命令不跟随符号链接。
清理时保留服务路径、校准数据和[恢复文件](deploy.md#备份)。

## 获取代码

仓库公开。Olares 通过 HTTPS 从 GitHub 读取代码，不需要凭据。
按 [主机部署](deploy.md#安装与更新) 获取代码并运行安装器。
`/opt/mg400` 没有 `origin` 时，先添加：

```sh
git -C /opt/mg400 remote add origin https://github.com/shc0507/dobot_mg400.git
```

`/opt/mg400` 没有 GitHub 写入凭据。在你自己的账户中修改代码，再推送到 GitHub。见[在 Olares 上使用实验室](working-on-olares.md#修改代码)。

### 无法访问 GitHub 时

如果 Olares 不能访问 GitHub，通过 Git bundle 获取代码：

1. 在 Olares 宿主机读取已部署的提交：

   ```sh
   git -C /opt/mg400 rev-parse HEAD
   ```

2. 在本地项目根目录生成 bundle，只包含该提交之后的历史，并记录目标提交。
   将 `HOST_SHA` 替换为第 1 步的提交：

   ```sh
   git bundle create /tmp/mg400-deploy.bundle main ^HOST_SHA
   git rev-parse main
   ```

   `/opt/mg400` 不存在时，用 `--all` 代替 `main ^HOST_SHA`，生成包含完整历史的 bundle。

3. 在 Olares 网页的 Files 中，把 bundle 上传到 Drive 的 `Home/Downloads`。
   该目录在宿主机的路径为：

   ```sh
   BUNDLE=/olares/rootfs/userspace/pvc-userspace-qumusphusis-8vsdwupyazk45sjv/Home/Downloads/mg400-deploy.bundle
   ```

4. `/opt/mg400` 不存在时，先运行 `git init -q /opt/mg400`。
   将下列 `COMMIT_SHA` 替换为第 2 步记录的目标提交：

   ```sh
   git -C /opt/mg400 bundle verify "$BUNDLE"
   git -C /opt/mg400 fetch "$BUNDLE" 'refs/heads/*:refs/remotes/bundle/*'
   git -C /opt/mg400 switch --detach COMMIT_SHA
   git -C /opt/mg400 rev-parse HEAD
   ```

   如果 `bundle verify` 报告缺少提交，用 `--all` 重新生成 bundle。

然后按 [主机部署](deploy.md#安装与更新) 运行安装器。

## 从旧布局迁移

旧布局把代码和数据放在多个目录，部分位于 IsaacLab 应用的存储中。
下文的 `$DOCS` 为 `/olares/userdata/Cache/pvc-appcache-qumusphusis-aah2phqnttncsxoh/isaaclab/documents`。

| 旧位置 | 内容 | 新位置 |
| --- | --- | --- |
| `/opt/mg400-web-control` | 网页面板代码 | `/opt/mg400`，`/etc/mg400/mg400.env` |
| `$DOCS/mg400-terminal`、`$DOCS/mg400-tools` | 交互终端代码、启动脚本、模式切换工具 | `labctl mode` |
| `$DOCS/mg400-data` | 连接锁、模式切换备份 | `/var/lib/mg400` |
| `/opt/mg400-camera-preview` | go2rtc、采集配置和预览程序 | `/usr/local/lib/mg400`、`/etc/mg400` |

迁移只做一次。迁移前，关闭所有面板页面和交互终端，下使能机械臂。

1. 停止旧服务，备份旧的服务定义，并停用旧的终端启动脚本。
   旧脚本使用旧的锁目录，与新服务不互斥：

   ```sh
   DOCS=/olares/userdata/Cache/pvc-appcache-qumusphusis-aah2phqnttncsxoh/isaaclab/documents
   systemctl stop mg400-web-panel mg400-stage-panel mg400-camera-preview
   mkdir -p /root/mg400-old-units
   cp -a /etc/systemd/system/mg400-* /root/mg400-old-units/
   mv "$DOCS/mg400-tools/start-terminal.sh" "$DOCS/mg400-tools/start-terminal.sh.disabled"
   ```

2. 按 [获取代码](#获取代码) 把 `/opt/mg400` 切换到目标提交。
3. 在 `/etc/mg400/mg400.env` 中填写[摄像头设备和模式](#摄像头)。两个列表的第 3 项都留空。
4. 按 [单端口代理](#单端口代理) 设置代理地址。安装器只在安装时把该地址写入 `Caddyfile`。
5. 运行安装器，复用已有的 go2rtc，并指定 Caddy 2 程序：

   ```sh
   /usr/bin/python3 /opt/mg400/deploy/install.py --go2rtc /opt/mg400-camera-preview/go2rtc --caddy /path/to/caddy
   ```

6. 复制模式切换备份：

   ```sh
   test -d "$DOCS/mg400-data/work/control-mode" && cp -a "$DOCS/mg400-data/work/control-mode" /var/lib/mg400/work/ && chown -R 1000:1000 /var/lib/mg400/work/control-mode
   ```

7. 删除旧服务的附加配置和开机自启链接，再启动服务。
   第 1 步已备份这些文件：

   ```sh
   rm -rf /etc/systemd/system/mg400-web-panel.service.d
   rm -f /etc/systemd/system/*.wants/mg400-*.service
   systemctl daemon-reload
   systemctl is-enabled mg400-web-panel mg400-stage-panel mg400-camera-preview
   labctl start web stage camera
   labctl status
   ```

   `is-enabled` 对 3 个服务都显示 `static`，表示服务不会开机自启。

8. 启用[AI Chemistry Console](dashboard.md#ai-chemistry-console)后，核对以下各项：
   - Cameras 工作区显示所有已配置的画面。
   - Motion 工作区显示机械臂状态。
   - Motion 工作区的位移台卡片能连接 Arduino。

旧目录保留到核对完成。
要恢复旧布局，先运行 `labctl stop all`，再把 `/root/mg400-old-units` 中的文件复制回 `/etc/systemd/system/` 并运行 `systemctl daemon-reload`。
然后把 `start-terminal.sh.disabled` 改回原名，恢复旧的终端启动脚本。

## USB 设备布局

实验室 USB 设备通过 2 个集线器连接到控制器 `0000:80:14.0`。
原自供电集线器使用 USB 2 根端口 `12` 和 USB 3 根端口 `3`。
原集线器的 USB 2 端连接 `camera1`、热像仪和其他实验室设备。
USB 3 端连接 `camera4`、`camera5` 和 Toupcam。
第二个集线器使用 USB 2 根端口 `6`，只连接 `camera2`。
`camera1` 和 `camera2` 的连接速率均为 480 Mbit/s。坩埚摄像头和腕部摄像头的连接速率为 5000 Mbit/s。

Toupcam 摄像头保持连接在原集线器的 USB 3 侧。不得复位原集线器。
复位会同时断开其电机、炉子、气体和摄像头的连接。

每台摄像头保持连接在表中的集线器端口。
Angetube Live Camera（`camera1`，序列号 `HU1234567898`）从上方拍摄位移台。
AC410（`camera2`，序列号 `HU12321178`）沿插入导轨拍摄，后方可见托盘。
Arducam B0497（`camera4`，序列号 `Arducam_20231205_0001`）沿坩埚槽拍摄。
请将它接到 USB 3 端口。接到 USB 2 端口时，它不报告序列号，只支持 `1280x720@10`。
腕部摄像头（`camera5`，序列号 `2023121018`）装在机械臂腕部，镜头朝下。
更换集线器后，先识别每台摄像头，再分配路径。
显微镜物镜转盘使用 AS5600 编码器。摄像头服务不再打开显微镜侧视摄像头，也不再提供 `camera3` 视频流。

| 设备 | VID:PID | 稳定标识 | 集线器端口 | 服务 |
| --- | --- | --- | --- | --- |
| 位移台 Arduino Uno R3 | `2341:0043` | `/dev/serial/by-id/usb-Arduino__www.arduino.cc__0043_1453230313235111D1E0-if00` | `12.2.3` | `stage`（`MG400_STAGE_SERIAL`） |
| 转盘与调焦 Arduino Uno R3 | `2341:0043` | `/dev/serial/by-id/usb-Arduino__www.arduino.cc__0043_035353433353512070D1-if00` | `12.2.2` | `microscope` |
| 炉子 FT231X | `0403:6015` | `/dev/serial/by-id/usb-FTDI_FT231X_USB_UART_DU0DT9G8-if00-port0` | `12.3.2` | `furnace`（`MG400_FURNACE_SERIAL`） |
| 气体控制器 FT232R | `0403:6001` | `/dev/serial/by-id/usb-FTDI_FT232R_USB_UART_ABBCE4JW-if00-port0` | `12.3.1` | `furnace`（`MG400_MFC_SERIAL`） |
| Thermal Master P1 | `3474:45c2` | libusb，序列号 `P1016021DG040100208` | `12.1.1` | `thermal` |
| Angetube Live Camera 广角 4K 位移台俯视摄像头 (`camera1`) | `eba4:1303` | `/dev/v4l/by-path/pci-0000:80:14.0-usb-0:12.1.2:1.0-video-index0` | `12.1.2` | `camera` |
| AC410 插入导轨摄像头 (`camera2`) | `f326:1306` | `/dev/v4l/by-path/pci-0000:80:14.0-usb-0:6.4:1.0-video-index0` | `6.4` | `camera` |
| Arducam B0497 坩埚摄像头 (`camera4`)，仅 YUYV | `04b4:0497` | `/dev/v4l/by-id/usb-Arducam_Arducam_B0497__USB3_8.3MP__Arducam_20231205_0001-video-index0` | `3.1.3` | `camera` |
| ELP-USB4KCAM30H-H120 腕部摄像头 (`camera5`) | `32e4:3415` | `/dev/v4l/by-id/usb-HDMI_3.0_USB_Camera_HDMI_USB_Camera_2023121018-video-index0` | `3.1.4` | `camera` |
| ToupTek USB 3 摄像头 | `0547:1375`（USB 3），`0547:1376`（USB 2） | Toupcam SDK，无序列号 | `3.2.4` | `microscope`，与炉子录像共享 |

控制器必须使用完整串口路径。
热像仪和 Toupcam 使用 `/dev/bus/usb` 下的 USB 设备节点，没有串口或视频设备节点。
总线和设备编号可能变化。让 libusb 或 SDK 查找摄像头。

### USB 访问规则

安装程序只为已注册且启用的服务选择 `config/udev/70-mg400-<name>.rules.in`。
它从主机用户组数据库获取 GID `1000` 的组名，替换 `@SERVICE_GROUP@`。
每条规则匹配 VID:PID，并以 `MODE="0660"` 授予该组访问权限。
串口规则还匹配表中的设备序列号，并设置 `ENV{ID_MM_DEVICE_IGNORE}="1"`。ModemManager 因此不探测这些串口。它的 AT 探测字节会破坏下一条固件命令。摄像头规则保留现有端口路径名称。
热像仪规则按前缀匹配表中的 P1 序列号。P1 在序列号后附加不可打印字节，而 udev 比较完整的值。
模板不创建设备别名，也不执行复位程序。

安装程序以 root 身份写入 `/etc/udev/rules.d/70-mg400-<name>.rules`，权限为 `0644`。
随后执行 `udevadm control --reload-rules` 和 `udevadm trigger --action=change --subsystem-match=usb --subsystem-match=tty --subsystem-match=video4linux`。
change 事件把新规则应用到已连接的 USB、TTY 和视频设备节点。它不会复位集线器或启动服务。
安装前，用安装程序的 dry run 检查所选文件和命令。

默认服务选择 `stage`、`camera`、`furnace` 和 `microscope` 模板。
`furnace` 模板含 2 条串口控制器规则。
启用 `thermal` 后会选择 P1 模板。
显微镜独占 Toupcam，也提供炉子录像。炉子规则不另行授予该摄像头的访问权限。
模板不选择服务配置中的设备路径。保持这些路径与表格一致。

## 摄像头

在 `MG400_CAMERA_DEVICES` 中填写不同的设备路径，用逗号分隔。`camera1` 和 `camera2` 使用端口路径。
`camera4` 和 `camera5` 使用 `/dev/v4l/by-id/` 下的名称。
按相同顺序填写 `MG400_CAMERA_MODES`。两个列表的第 3 项都留空（`,,`），保持视频流编号不变。
旧列表可保留有效的第 3 项。服务会跳过该项，并忽略 `MG400_MICROSCOPE_SIDE_STREAM`。
配置为空时，服务关闭 USB 摄像头视频流。

为 MJPEG 摄像头选择设备和软件都支持的模式。软件接受以下模式。

```text
1920x1080@60, 1920x1080@30, 4000x3000@15, 3840x2160@30,
2592x1944@30, 2560x1440@30, 2048x1536@30, 1600x1200@30,
1280x720@30, 1024x768@30, 1024x576@30, 800x600@30,
640x480@30, 640x360@30, 320x240@30
```

坩埚摄像头（Arducam B0497）只输出 YUYV。它的 by-id 名称以 `usb-Arducam_Arducam_B0497_` 开头。
go2rtc 启动 ffmpeg 将 YUYV 转为 MJPEG（`-q:v 3`）。管道可传输宽度超过 RTP 上限 2040 像素的帧。
`3840x2160` 流的 MJPEG 编码约占 1 个 CPU 核。使用 USB 3 时，从下表选择支持的 YUYV 模式。

```text
3840x2160@15, 3840x2160@10, 3840x2160@5,
1920x1080@60, 1920x1080@30, 1920x1080@15,
1280x720@90, 1280x720@60, 1280x720@30, 1280x720@15, 1280x720@10
```

Angetube 位移台摄像头和腕部摄像头支持 `3840x2160@30` 的 MJPEG。
用 `v4l-utils` 软件包中的 `v4l2-ctl --device <path> --list-formats-ext` 查询摄像头模式。
未指定模式或尺寸时，MJPEG 摄像头使用 `1280x720@30`，Arducam 使用 `1920x1080@30`。
设置 `MG400_CAMERA_MODES` 前，先删除 `MG400_CAMERA_CAPTURE_SIZES`。两者同时设置时，安装器、`labctl` 和预览服务拒绝运行。

模式大于 `640x480` 时，原版 `uvcvideo` 驱动允许 AC410 占用最大的同步传输时隙。
此时，每条共享 USB 2 链路只能容纳 1 路这样的流。
[USB 带宽补丁](#usb-带宽补丁) 可减少 `1280x720@30` MJPEG 流的预留带宽。须测量实际帧率。
提高模式前，先用 `labctl camera-check` 和内核日志检查带宽。

Olares 对表中的 4 台摄像头使用以下配置。

```ini
MG400_CAMERA_DEVICES=/dev/v4l/by-path/pci-0000:80:14.0-usb-0:12.1.2:1.0-video-index0,/dev/v4l/by-path/pci-0000:80:14.0-usb-0:6.4:1.0-video-index0,,/dev/v4l/by-id/usb-Arducam_Arducam_B0497__USB3_8.3MP__Arducam_20231205_0001-video-index0,/dev/v4l/by-id/usb-HDMI_3.0_USB_Camera_HDMI_USB_Camera_2023121018-video-index0
MG400_CAMERA_MODES=3840x2160@30,1280x720@30,,1920x1080@30,3840x2160@30
```

采集宽度不超过 1280 且高度不超过 720 时，go2rtc 持续打开摄像头。
无论分辨率多大，go2rtc 也持续打开 Arducam 和腕部摄像头。
按上述配置，浏览器关闭后，`camera2`、`camera4` 和 `camera5` 继续采集。`camera1` 按需启动。

接近帧末尾时停止视频流，可能使坩埚摄像头的 USB 固件卡死。此时须重新插拔摄像头才能恢复。
go2rtc 停止该流时，向 ffmpeg 发送 SIGTERM（`#killsignal=15`），不用默认的 SIGKILL。ffmpeg 收到后先读完当前帧，再关闭摄像头。SIGTERM 后 5 s ffmpeg 仍在运行时，go2rtc 发送 SIGKILL（`#killtimeout=5`）。
以下情况仍可能在帧内任意时刻停止该流：

- `systemctl stop` 或 `restart` `mg400-camera-capture`，以及主机关机或重启。此时 ffmpeg 先收到 systemd 的 SIGTERM，go2rtc 的线程每退出 1 个、把它交给下一个线程时，内核再发 1 次。第 4 个信号到达时，ffmpeg 立即退出。要重新加载 go2rtc 配置，改为发送 `POST http://127.0.0.1:1984/api/restart`：此时 ffmpeg 只收到 1 或 2 个信号。
- ffmpeg 崩溃、超过 5 s 后的 SIGKILL、USB 断开。

按需启动的流失去最后 1 个观看者后，预览服务在读取间隙释放上游连接。
每次套接字操作的超时为 2 秒。关闭连接的总耗时可能更长。其他读取者可使该流继续运行。
即使采集模式为 `1920x1080@60`，MJPEG 预览的帧率上限仍为 30 fps。
观看者可以用 `?fps=N` 请求更低的帧率，N 为 1 到 30，例如 `/camera/camera2.mjpeg?fps=5`。其他查询值返回 404。
不超过 `1280x720` 的 USB 视频流提供 H.264 预览，地址为 `/camera/<view>.mp4`，格式为分段 MP4，帧率与摄像头相同。
宽度大于 640 的流码率上限为 4 Mbit/s，使用 NVENC 时为 3 Mbit/s。其他流为 2 Mbit/s。
该路由只接受查询参数 `codec=h265`。
go2rtc 通过 HTTP 从 `http://127.0.0.1:8770/api/camera/microscope/full.mjpeg` 读取显微镜原尺寸帧，最高 15 fps。配置的帧尺寸为 `2592x1944`。`/camera/microscope.mp4` 提供压缩视频。H.264 码率上限为 3 Mbit/s，使用 NVENC 的 H.265 上限为 2 Mbit/s。
go2rtc 只在有压缩视频观看者时读取这些帧。显微镜服务没有画面时，`/camera/microscope.mp4` 返回 502，控制台改用 `/camera/microscope.mjpeg`。此回退仍通过 go2rtc 使用 `http://127.0.0.1:8770/api/camera/microscope/mjpeg` 的 `1296x968` 缩小流。预览服务还从显微镜服务转发 `/camera/microscope.png` 原尺寸静帧。
两个控制台共用这些显微镜流。视频帧率上限不改变全分辨率采集、自动对焦或录像。其他摄像头保留原有采集模式、编码器和带宽上限。
`/camera/fps.json` 返回每路 MJPEG 流在最近 2 s 内发送给每个观看者的帧率。没有观看者的流为 `null`。控制台在摄像头状态中读取这些值。
go2rtc 在第 1 个观看者打开 H.264 预览时启动 ffmpeg 编码，在最后 1 个观看者离开后停止。
ffmpeg 用 2 帧估计输入帧率（`-fpsprobesize 2`），每个源帧只发送 1 次，并保留源时间戳（`-enc_time_base:v 1/90000`），每 1 s 发送 1 个关键帧。编码器默认按估计帧率的网格取整时间戳；估计值与 30 fps 不同时，约 8% 的帧成对相差 1 tick，随后有间隙，画面闪动。因此新画面在约 1 s 内显示首帧，低帧率的显微镜也一样。`-fps_mode` 需要 ffmpeg 5.1 或更新版本。
安装器运行 ffmpeg 测试 `h264_nvenc`。测试通过时，H.264 预览用 NVIDIA GPU 编码，否则用 `libx264`。更换 GPU 或驱动后，重新运行安装器。
使用 NVENC 时，每路 H.264 预览另有 `hevc_nvenc` 编码的 H.265 版本，码率上限为 2 Mbit/s。
请求 `/camera/<view>.mp4?codec=h265` 得到 H.265。主机没有 H.265 预览时返回 H.264。
go2rtc 没有所请求的预览时，该路由返回 404。go2rtc 没有应答时返回 502。
使用 NVENC 时，大于 `1280x720` 的 USB 摄像头流只有 H.265 预览，分辨率与采集模式相同。
腕部摄像头预览码率上限为 6 Mbit/s。其他大尺寸预览码率上限为 3 Mbit/s。
这些上限使全部预览和控制流量能通过约 22 Mbit/s 的中继 VPN 链路。
RTP 不能传输宽度大于 2040 的 JPEG，因此 ffmpeg 通过 HTTP 读取该流的 MJPEG。
摄像头实际发送的帧率可以低于模式帧率。每帧以到达时间为时间戳，因此预览帧率与实际帧率相同。
go2rtc 1.9.14 发布版不拆分 RTP 聚合包。ffmpeg 把小帧和 SEI 合成 1 个包时，浏览器解码在第 1 帧后停止。
因此 H.265 编码器去掉 SEI（`-bsf:v filter_units=remove_types=39|40`）。H.264 NVENC 编码器也去掉 SEI（`-bsf:v filter_units=remove_types=6`），否则 MP4 预览在每个关键帧后丢失 2 个小帧。
NVENC 把 `3840x2160` 的帧分成 2 个 slice，ffmpeg 也把它们合成 1 个包。大尺寸预览因此必须用带补丁 `deploy/go2rtc/aggregation-packets.patch` 的 go2rtc。
ffmpeg 通过只监听 `127.0.0.1:8554` 的 RTSP 返回编码视频。显微镜原尺寸帧和大尺寸摄像头帧通过 HTTP 读取。其他输入使用 RTSP。主机未安装 ffmpeg 时，H.264 预览返回 502。
单帧请求 `/camera/<view>.jpg` 从同一 go2rtc 流读取配置尺寸的图像，不切换模式，也不另行打开设备采集。有的摄像头启动采集后先发出截断的帧。带补丁 `deploy/go2rtc/v4l2-cut-jpeg.patch` 的 go2rtc 丢弃没有 JPEG 结束标记的帧。
请求 `/camera/<view>.full.jpg` 时，go2rtc 只采集指定摄像头。其他画面暂停。
Arducam 使用 `3840x2160@15`。模式高于 `1280x720` 的 MJPEG 摄像头保持原采集模式。
分辨率不超过 `1280x720` 时，腕部摄像头切换为 `3840x2160@30`，其他 MJPEG 摄像头使用 `4000x3000@15`。
另一张单帧 45 s 内未完成时，该路由返回 503。参见[相机工作区](dashboard.md#相机工作区)。

`camera1` 与热像仪和控制器共用原集线器的 USB 2 连接。
`camera4` 和 `camera5` 与 Toupcam 共用原集线器的 USB 3 连接。
多路大尺寸流可能超过共享连接的周期传输预算。
同时使用真实设备前，在有人监督下打开所需画面以检查带宽。检查连续多张 JPEG 图像均能完整解码。
保持摄像头连接表中的 USB 端口。修改设备或模式后，重新运行安装器。
再运行 `labctl restart camera vision microscope orch`。未启用 `vision` 时，从命令中删除 `vision`。
视频流停止后，腕部摄像头可能拒绝再次打开。go2rtc 只在重启后重试。
每次重启 go2rtc 前，预览服务仅通过 USB 复位腕部摄像头。集线器继续运行。
摄像头服务的 udev 规则让服务组能打开 `/dev/bus/usb` 下的腕部摄像头设备节点。
更换摄像头后，保留原校准文件。即使安装位置不变，也必须重新校准图像坐标映射。

启动摄像头服务：

```sh
labctl start camera
```

在 AI Chemistry Console 的 Cameras 工作区查看画面。
视频流链接使用代理地址：`http://<MG400_PROXY_BIND>:<MG400_PROXY_PORT>/camera/<view>.mjpeg`，`labctl camera-url` 会列出这些链接。
关闭终端不会停止预览服务。
停止预览服务时，摄像头采集服务也停止。
启动失败时，运行 `labctl logs camera`。

服务端只保留最新待处理帧，网络变慢时丢弃积压帧。
服务端发送超时为 1.5 秒。H.264 预览的发送超时为 5 秒。

### USB 带宽补丁

`deploy/uvcvideo/` 包含 `uvcvideo` 驱动的补丁。补丁添加模块参数 `mjpeg_bpp`，单位为 1/1000 字节每像素，`0` 表示关闭。
对 MJPEG 模式，驱动按宽度、高度、帧率和 `mjpeg_bpp` 估算每个微帧的传输量。估算值小于摄像头请求值时，驱动使用估算值。
`mjpeg_bpp=200` 时，AC410 在 `1280x720@30` 下使用 alt 5（每微帧 800 字节）。原版驱动使用 alt 11（每微帧 3072 字节）。

安装前，确认主机已安装 `dkms` 和当前内核的 `linux-headers`，并且 Secure Boot 已关闭。补丁模块没有签名。

1. 构建并安装模块：

   ```bash
   sudo /usr/bin/python3 /opt/mg400/deploy/uvcvideo/install.py
   ```

   脚本下载当前内核系列的上游驱动源码，例如 `v6.14`，应用补丁，再通过 DKMS 构建和安装模块。
   然后脚本写入 `/etc/modprobe.d/mg400-uvcvideo.conf`，内容为 `options uvcvideo mjpeg_bpp=200`。
2. 重启主机，或重新加载驱动：

   ```bash
   sudo labctl stop camera thermal
   sudo rmmod uvcvideo
   sudo modprobe uvcvideo
   sudo labctl start camera thermal
   ```

3. 确认 `cat /sys/module/uvcvideo/parameters/mjpeg_bpp` 输出 `200`。
   在 `/sys/kernel/debug/usb/devices` 中，`1280x720@30` 的摄像头使用 `Alt= 5`。

限制：

- DKMS 为同一内核系列的每个新内核重建模块。启动其他内核系列时，主机使用原版驱动，并忽略 `mjpeg_bpp`。此时再次运行脚本。
- 构建失败时，脚本删除新的 DKMS 包，已安装的驱动保持不变。新版本构建成功后，脚本才删除旧的补丁版本。
- 在 1 条共享 USB 2 链路上，4 路 `1920x1080@30` 接近链路上限。不要在该链路上使用此配置。

### 摄像头故障

画面异常时，先运行 `labctl camera-check`。
它检查每个已配置的设备路径、2 个服务和应保持打开的 go2rtc 流。
它单独列出按需启动的流，不会启动这些流。
全部正常时，退出码为 0。有问题时，退出码为 1，并显示下一步操作。
有摄像头缺失时，它不再检查服务。

所有流同时断流时，先用 `lsusb -t` 和 `ls -l /dev/video*` 检查设备是否仍被识别。
服务显示 `active` 只说明进程存活。取图返回 `200` 时，还须确认图片非空且能解码。
若集线器和摄像头都未被识别，重启预览服务不能代替 USB 连接检查。

若摄像头已被识别，但视频流帧率很低，在 Olares 主机运行
`curl -s http://127.0.0.1:1984/api/preload`。
使用上述 Olares 配置时，确认输出包含 `camera2`、`camera4` 和 `camera5`。
若应预加载的流缺失，运行 `labctl restart camera`，等待 2 秒后再次查询。
采集服务启动时若设备缺失，预加载可能未建立。
控制台的视频流会自动重连。已配置的 `camera<N>.jpg` 单帧接口在流按需启动时可能较慢。

提高分辨率后，须在有人监督下同时检查所需画面，并验证连续多张 JPEG 能完整解码。
浏览器显示分辨率和帧率不能排除花屏或部分图像损坏。
若出现这类问题，请选择设备支持的较低模式。若 MJPEG 摄像头支持 `640x480@30`，请切换到该模式。
再检查 USB 采集链路和 [USB 带宽补丁](#usb-带宽补丁)。

不得通过复位共用上游集线器恢复摄像头。
检查故障摄像头的端口和日志。改变设备连接前，遵守有人监督的硬件操作流程。
USB 重新连接不代表允许发送机械臂、位移台、炉子或气体指令。
