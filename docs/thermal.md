[English](thermal.en.md)

# Thermal Master P1 热像仪

热像仪包为 Thermal Master P1 提供 Python 控制器和采集服务，USB ID 为 `3474:45C2`。
原生温度数组为 160 × 120 像素。
FastAPI 和 uvicorn 提供 HTTP API。服务没有网页。
AI Chemistry Console 的 Cameras 工作区显示热像画面。Furnace 工作区显示坩埚区域读数。

## 主机托管服务

可选单元 `mg400-thermal.service` 以 `1000:1000` 运行 `thermal-cam`，使用 `UMask=0077`，不添加设备附加组。
它读取 `/etc/mg400/mg400.env`，并在启动时打开 P1 摄像头。
CLI 配置无效时以状态码 `2` 退出，不自动重启。
`rois.toml` 无效时，服务在打开端口前同样以状态码 `2` 退出。用 `labctl logs thermal` 查看错误，改正文件后再启动服务。
安装程序不启动此服务，单元也不随主机开机启动。

把 `thermal` 加入 `MG400_OPTIONAL_SERVICES`，保留其他已选服务。
按[主机部署](deploy.md)安装。安装程序以 `0750`、`1000:1000` 创建 `/var/lib/mg400/thermal`。
它保留现有 `rois.toml`，不创建区域坐标。
区域文件权限使用 `0640` 或 `0600`。配方使用读数前，先配置坩埚区域。

USB 规则匹配 `3474:45c2` 和序列号前缀 `P1016021DG040100208*`。
前缀匹配允许 P1 序列号末尾的不可打印字节。安装程序以 `0660` 授予 GID `1000` 对应组访问权限。
设备通过 libusb 访问 `/dev/bus/usb`。摄像头保持连接在文档中的集线器端口，不得复位共用集线器。

只有所有者能在实验室主机安装或启动服务。先关闭其他 P1 摄像头程序。
安装和配置后，使用以下命令：

```sh
labctl start thermal
labctl logs thermal
labctl stop thermal
```

读数用于实验室自动化前，必须完成有人监督的热像验证。软件安装不能确认测量准确度或数据是否新鲜。

## Linux 环境准备

使用 Python 3.12 或更高版本，以及 [uv](https://docs.astral.sh/uv/getting-started/installation/)。
在仓库根目录安装锁定版本的依赖：

```sh
uv sync --locked
```

默认的 `thermal` 依赖组包含 FastAPI、uvicorn、NumPy、PyUSB 和随包提供的 libusb 运行库。
`dev` 组包含 httpx，用于离线 API 测试。
安装运行库不会授予 USB 访问权限。

管理员必须允许相机用户组访问 USB 厂商 `3474`、产品 `45c2` 的设备。
用该设备专用的 udev 规则，设置模式 `0660` 和预定的本地用户组。
修改权限后，重新加载规则并重新连接相机。
连接前，关闭其他相机应用。
同一时间只能有 1 个进程占用相机。

检查相机时，通过服务连接相机，再读取状态：

```sh
sudo labctl thermal call connect
sudo labctl thermal state
```

收到第 1 帧后，`connect` 返回 `ok`。连接失败时，`connect` 返回 `failed`，状态显示 `error` 和 `diagnostics`：USB 后端和设备访问情况。

## 启动服务

没有相机时，使用合成数据：

```sh
uv run thermal-cam --demo
```

演示模式下，`GET /api/state` 报告 `demo: true`。
相机连接失败时，程序不会切换到演示数据。

使用真实相机时，默认命令会自动启动采集：

```sh
uv run thermal-cam
```

启动时先占用 HTTP 端口，再创建相机应用。
如果端口已占用，程序会退出，不打开相机。
服务运行期间，保持终端打开。
在原终端按 Ctrl+C，停止服务器并释放相机。

其他启动选项：

```sh
uv run thermal-cam --no-connect
uv run thermal-cam --demo --bind 127.0.0.1 --port 8768
uv run thermal-cam --help
```

使用 `--no-connect` 时，服务器等待 `connect` 命令。在控制台中，用热像画面上的 **Connect camera** 发送该命令。
只运行 1 个服务器进程和 1 个工作进程。
采集相机数据时，不要启用开发模式的自动重载。

### 配置与访问

服务监听 `127.0.0.1:8768`，基础路径为 `/`。`--bind`、`--port` 和 `--base-path` 可改变它们。
配置或区域文件无效时，程序以状态码 2 退出，不打开监听端口或相机。
服务不检查令牌、`Host` 或 `Origin`。VPN 是访问边界。

## 控制台热像画面

在 AI Chemistry Console 的 Cameras 工作区选择热像画面。

| 控件或显示 | 行为 |
| --- | --- |
| 实时画面 | 颜色及最低、最高、中心标记使用同一温度帧。画面不旋转。 |
| 读数 | 最高值和平均值使用完整的原生温度矩阵。最低值和中心值显示在色条和图像标记上。 |
| 调色板与色标 | 修改颜色或自动／固定范围，不改变测量温度。 |
| 单位 | 显示摄氏、华氏或开尔文。CSV 使用所选单位。API 温度始终使用摄氏度。 |
| Freeze view | 保留显示帧供检查和导出，采集继续。 |
| 导出 | 把当前帧保存为 CSV、原始 JSON 或 PNG。 |
| Draw region | 在画面上拖出坩埚区域并显示边界。把边界写入 `rois.toml`，见下文。 |
| Connect camera | 发送 `connect` 命令，启动采集。只在相机未连接时显示此按钮。 |
| Calibrate shutter | 确认后发送 `shutter` 命令，请求传感器非均匀性校正（NUC）。 |

Connect 和快门校正不要求热像仪控制权。
增益固定为高增益，没有增益控件。低增益的 P1 温度换算尚未验证。

坐标采用原始传感器方向：`x` 是列，`y` 是行。
中心值来自 `x=80, y=60` 的单个像素，不是中央 4 个像素的平均值。
冻结帧或断开连接后保留的图像不是当前测量值。
控制台显示过期和离线状态。

## 分辨率与温度含义

P1 以约每秒 25 帧提供完整的原生 160 × 120 数据流。
[厂商的 320 × 240 Super IR 图像](https://thermalmaster.com/products/thermal-master-p1)来自该传感器。
[上游 USB 协议](https://github.com/jvdillon/p3-ir-camera/blob/e3205dca5727682ff2d903585d1dce5a1d19f1f6/P3_PROTOCOL.md#supported-devices)没有更高分辨率的测量模式。

控制台把每个传感器像素放大显示，不使用厂商的 X³IR 处理。
显示像素不会增加温度采样点。

CSV 和 JSON 导出及探测命令的 NPZ 文件保留 120 行 × 160 列的原生测量数据。

上游协议用无符号 16 位数表示每个热像素，单位是 1/64 开尔文：

```python
temperature_c = raw.astype("float32") / 64.0 - 273.15
```

单独的 8 位红外亮度图是帧数据，不是温度测量值。
读数是相机报告的表观温度。
应用不增加发射率、反射温度、距离或大气校正。
表面发射率、反射、相机状态和测量条件都会影响读数。
依赖绝对测量值前，先与合适的温度参考比较。

解释测量值前，让已连接的相机预热约 5 分钟。
然后校正快门（NUC）。
[上游故障排查指南](https://github.com/jvdillon/p3-ir-camera/blob/e3205dca5727682ff2d903585d1dce5a1d19f1f6/P3_PROTOCOL.md#troubleshooting)建议通过预热和快门校正减轻漂移。
快门校正改善传感器均匀性和运行稳定性。
它不能确立绝对温度精度，也不能代替已知温度参考。

## Python 集成

直接适配器的 USB 操作会阻塞。
在 1 个工作线程中使用它，用完后关闭：

```python
import numpy as np
from thermal_cam.camera import P1Camera

camera = P1Camera()
try:
    device = camera.open()
    ir, raw = camera.read()
    temperatures_c = raw.astype(np.float32) / 64.0 - 273.15
    print(device, temperatures_c[60, 80])
finally:
    camera.close()
```

`read()` 返回 `(ir, raw)` 数组，形状均为 `(120, 160)`，类型依次为 `uint8` 和 `uint16`。
`open()` 返回设备信息。
适配器还提供 `shutter()`、`set_gain("high")` 和 `stats()`。
请求低增益会报错。
不要让并发读取方共用适配器，也不要在热像服务占用相机时使用它。

导入应用工厂不会打开相机。
应用生命周期负责启动和停止采集：

```python
import uvicorn
from thermal_cam.app import create_app

app = create_app(auto_connect=True)

if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=8768, workers=1)
```

使用 `create_app(demo=True)` 生成合成数据，或用 `create_app(auto_connect=False)` 等待 `connect` 命令。
命令行用 `--bind` 和 `--port` 设置监听地址和端口。嵌入式服务器自行提供。
挂载 ASGI 应用时，父应用必须管理采集生命周期。
[FastAPI 不会自动运行已挂载应用的生命周期钩子](https://fastapi.tiangolo.com/advanced/events/#sub-applications)。

读取已保存的帧，不打开相机：

```python
import json
import numpy as np

with np.load("captures/probe.npz", allow_pickle=False) as frame:
    raw = frame["raw"]
    ir = frame["ir"]
    temperatures = frame["temperatures_c"]
    metadata = json.loads(frame["metadata"].item())
    print(metadata["timestamp"], temperatures[60, 80])
```

## HTTP API

| 方法 | 路径 | 结果 |
| --- | --- | --- |
| `GET` | `/api/frame` | 1 个内部一致的帧，含序号、时间戳、尺寸、统计、摄氏温度、原始值和亮度矩阵。 |
| `GET` | `/api/frame?summary=1` | 来自同 1 帧的元数据和具名区域统计，不含矩阵。 |

连接、快门校正、状态和区域读数使用下文的契约路由。

读取 1 帧：

```sh
curl --fail http://127.0.0.1:8768/api/frame
```

温度数组使用 `temperatures_c[y][x]`。
每个响应内部一致，但分别请求的响应可能来自不同帧。
用序号和时间戳关联测量值。
帧不可用或过期时，返回 HTTP 503，不编造读数。
采集工作线程负责 USB 读取和命令，HTTP 查看者读取快照。

### 帧摘要

不要求矩阵时，使用 `/api/frame?summary=1`。响应省略 `temperatures_c`、`raw` 和 `ir`。
默认 `/api/frame` 响应保持不变。摘要使用 1 个已有帧，不另行读取相机。

| 字段 | 含义 |
| --- | --- |
| `instance`、`sequence`、`source` | 服务进程、帧序号和来源（`camera` 或 `demo`）。`instance` 与契约状态和事件一致。 |
| `width`、`height`、`temperature_unit`、`raw_unit` | 原生尺寸，以及与完整响应相同的单位元数据。 |
| `stats` | 全帧的 `min`、`max` 和 `center` 点，各含 `celsius`、`x` 和 `y`。另含 `mean_celsius`、`stddev_celsius` 和 `range_celsius`。 |
| `timestamp`、`timestamp_basis`、`capture_timestamp` | 读取完成后的 UTC 帧时间。`timestamp_basis` 为 `read_completed`。传感器采集时间未知，因此 `capture_timestamp` 为 `null`。 |
| `frame_age_s` | 读取完成后的秒数，使用单调时钟计算。重复请求不会重置帧龄。 |
| `regions` | 具名区域对应的 `x0`、`y0`、`x1`、`y1`，以及同帧的摄氏统计值 `min_c`、`mean_c`、`max_c`。未配置区域时为空。 |

帧不可用或帧龄超过 3 秒时，摘要返回 HTTP 503 和 `{"error":"..."}`。
相机断开、采集失败，或传感器稳定期间没有新帧时，同样返回此错误。错误响应不含温度值。

## 自动化契约与测温区域

[仪器契约](adr/0001-instrument-service-contract.md)的基地址为 `http://127.0.0.1:8768`。
以下路由与 `/api/frame` 并存：

| 方法 | 路径 | 结果 |
| --- | --- | --- |
| `GET` | `/api/describe` | 契约版本、演示标志、区域定义和最大帧龄。`commands` 列出 `connect` 和 `shutter`，两者都标记 `any_client: true`。 |
| `GET` | `/api/state` | 契约字段，以及相机状态（`state`、`source`、`error`、`device`、`frames`、`fps` 和 `camera_stats`）、`frame_sequence` 和 `frame_age_s`。`fps` 是平滑后的实测采集帧率。温度按帧给出，不做平滑。 |
| `GET` | `/api/events?since=0` | 指定序号之后的活动，以及 `next` 游标。同一事件也写入服务日志。 |
| `POST` | `/api/heartbeat` | 获取或续期仅作信息记录的租约。 |
| `POST` | `/api/renew` | 仅续期调用者当前持有的租约。租约缺失、过期或由其他客户端持有时，返回 HTTP 409。 |
| `POST` | `/api/release` | 释放调用者的租约。 |
| `POST` | `/api/stop` | 返回 `stop: "confirmed"`。此操作不改变采集状态，采集继续。 |
| `POST` | `/api/command` | 用 `{"action":"connect"}` 启动采集，或用 `{"action":"shutter"}` 请求快门校正。返回 HTTP 202 和 `command_id`。 |
| `GET` | `/api/roi` | 读取具名区域或指定的传感器矩形。 |

租约持续 3 秒。读取、停止和命令请求都不要求持有租约。

发现接口用 `renew_only_heartbeat: true` 提供支持专用 `/api/renew` 路由的信息。
续期将检查持有者与延长租约作为原子操作，不会获取缺失或过期的租约。
客户端可直接调用 `/api/renew`。
旧版服务没有此路由时返回 HTTP 404，续期失败且不会获取租约。
续期失败时，客户端不得退回 `/api/heartbeat`。

命令不接受其他参数。未知动作或带参数的命令返回 HTTP 400。相机未在采集时，`shutter` 返回 HTTP 409。
`connect` 在采集已运行时不做任何操作。
在 `GET /api/state` 的 `last_command` 中读取命令结果。

租约到期或释放时，采集继续。
没有断开命令。停止服务即可停止采集并释放相机。
契约不控制输出，所以状态中的 `busy: false` 和 `locked: false` 固定不变。
使用读数前，检查 `connected`、`fault` 和帧龄。

契约 POST 请求必须包含 `Content-Type: application/json`，并且只能有 1 个 `X-MG400-Client` 请求头。
客户端 ID 必须包含 1–128 个可打印 ASCII 字符。
发送不超过 4096 字节的 JSON 对象。`/api/stop` 接受 `{"wait_s":0}`，其值必须是 0–15 的有限数值。
因为没有输出可停止，此请求立即返回。
所有错误使用 `{"error":"..."}`。
输入无效为 HTTP 400，租约冲突为 409，非 JSON 输入为 415。

### 具名传感器区域

将具名区域保存在 `/var/lib/mg400/thermal/rois.toml`：

```toml
[regions.crucible]
x0 = 60
y0 = 40
x1 = 100
y1 = 80
```

这些示例边界不代表任何具体视图中的坩埚位置。
根据原生传感器图像设置边界。
名称包含 1–64 个 ASCII 字母、数字、`_` 或 `-`。
每个区域必须恰好定义 `x0`、`y0`、`x1` 和 `y1`，且各值为整数。
边界必须满足 `0 <= x0 < x1 <= 160` 和 `0 <= y0 < y1 <= 120`。
服务拒绝空矩形、反向矩形和越界矩形。
服务不会截断边界或旋转坐标。

这里 x 是传感器列，y 是传感器行。
矩形为 `temperatures_c[y0:y1, x0:x1]`：包含下界，不包含上界。
显示画面使用传感器原生方向。
例如，`x0=159, y0=119, x1=160, y1=120` 选择传感器的最后 1 个像素。

服务构造时读取此文件 1 次，此时尚未启动相机。
编辑文件后，重启服务。
文件不存在时，具名区域映射为空，仍可按坐标查询。
文件无效时，服务无法启动：命令行以状态码 2 退出一次，托管单元不重启。服务不会改用示例区域。
嵌入式应用可以用 `CameraService(roi_path=...)` 选择其他路径。

### 区域读数

只能使用 1 种选择方式：`name`，或完整的 `x0`、`y0`、`x1` 和 `y1`。
不得混用两者，也不得重复查询参数。
例如：

```sh
curl --fail 'http://127.0.0.1:8768/api/roi?name=crucible'
curl --fail 'http://127.0.0.1:8768/api/roi?x0=60&y0=40&x1=100&y1=80'
```

响应包含以 °C 表示的 `min_c`、`mean_c` 和 `max_c`，以及边界和 `name`（按坐标查询时为 `null`）。
所有统计值、`frame_sequence`、`timestamp`、`source`、`demo` 和 `frame_age_s` 来自同 1 个内部一致的帧。
帧龄使用单调时钟，以秒为单位。
帧龄超过 3 秒时，返回 HTTP 503，不包含温度值。
相机断开、发生错误，或快门与增益稳定期间没有帧时，同样返回此错误。
区域无效或名称未知时，在读取帧之前返回 HTTP 400。

这些读数与完整帧具有相同的表观温度限制。
相机预热约 5 分钟后，先校正快门，再解读测量值。
快门校正后，等待新帧。不得将保留的显示图像用作当前读数。
快门校正不能替代与合适温度参考的比较。

## 检查与故障排查

运行离线测试：

```sh
uv run pytest -q tests/test_thermal_*.py
```

测试使用合成数组、模拟 USB 访问、ASGI 客户端和假监听器。
它们不能认证相机或绝对温度精度。

| 现象 | 处理 |
| --- | --- |
| 找不到相机 | 检查 USB 数据线和供电。确认设备 USB ID 为 `3474:45C2`。 |
| 访问遭拒或设备忙 | 检查 Linux USB 用户组权限。连接前，关闭其他占用相机的程序。 |
| 反复超时或数据流错误 | 停止热像服务。重新连接 USB 线，再启动服务。检查线缆和端口。 |
| 温度停止变化 | 检查错误和帧龄。如果控制台画面已冻结，选择 Resume view。 |
| 温度不合理 | 检查目标覆盖的像素及发射率／反射。与已知参考比较。修改调色板不会校准温度。 |
| HTTP 端口已占用 | 先停止原进程再重启。修改端口不会允许其他程序同时占用相机。 |
| HTTP 400 | 检查请求正文和查询参数。 |

## 来源说明

本包来自 Chemistry-Integration 的热像仪控制器。
未修改的第三方驱动来自 [jvdillon/p3-ir-camera](https://github.com/jvdillon/p3-ir-camera)，提交为 `e3205dca5727682ff2d903585d1dce5a1d19f1f6`。
协议来自社区逆向研究，本应用独立于 Thermal Master。
分发本包时，保留 [Apache 许可证](../src/thermal_cam/_vendor/LICENSE-p3-ir-camera)和[第三方声明](../src/thermal_cam/_vendor/NOTICE.md)。
