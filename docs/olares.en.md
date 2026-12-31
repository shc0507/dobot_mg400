[中文](olares.md)

# Olares configuration and maintenance

[Project home](../README.md) · [Network](#network) · [Disk usage](#disk-usage) · [Get the code](#get-the-code) · [Migration](#migrate-from-the-old-layout) · [Cameras](#cameras)

This page covers settings and troubleshooting specific to Olares.
See [Host deployment](deploy.en.md) for installation, updates, configuration, and daily commands.
Run the commands on this page as root in the Olares host terminal (Control Hub → Terminal → Olares).

## Network

Clients access Olares through the LarePass VPN. The Olares VPN address is `100.64.0.1`.
The VPN is the access boundary. Device services listen on `127.0.0.1` and do not check tokens, Host headers, or origins.
The browser control socket checks origin. Agent Connect uses its own session credentials and write rules. See the [communication contract](agent-connect/communication-contract.md#origins-routes-and-authentication).
The main [single-port proxy](#single-port-proxy) uses port `8080`. The test proxy uses `8082`, with separate Console and emergency processes on `127.0.0.2`.
See the [deployment map](deploy.en.md#main-test-and-shared-services) for units, ports, shared services, and startup scope.
The Olares network interface connected directly to the robot uses `192.168.1.10/24`. The robot address is `192.168.1.6`.

| Service | Loopback port |
| --- | --- |
| Robot | `8766` |
| Stage | `8767` |
| Thermal | `8768` |
| Furnace | `8769` |
| Microscope | `8770` |
| Vision | `8771` |
| AI Chemistry Console and recipe service | `8772` |
| AI Chemistry Console control socket and Agent Connect stream | `8774` |
| Camera streams | `1985` |

Add optional services such as `thermal` and `vision` to `MG400_OPTIONAL_SERVICES` before installation.
See [Host deployment](deploy.en.md#service-registry) for the service list and the vision runtime.
The owner installs and starts vision, then runs `labctl gpu` to read GPU memory as UID `1000`.

## Single-port proxy

The `proxy` service provides the AI Chemistry Console and the camera streams on the proxy port. The live video of the console uses the camera port, which is the proxy port plus 1.
It uses a Caddy 2 binary supplied through `--caddy PATH`.
The installer writes `/etc/mg400/Caddyfile` and installs `/usr/local/lib/mg400/caddy`.
It never downloads Caddy or starts the proxy.

Set these values in `/etc/mg400/mg400.env`:

```ini
MG400_PROXY_BIND=100.64.0.1
MG400_PROXY_PORT=8080
```

The proxy address must be 1 numeric loopback or VPN address, without a wildcard.
The proxy port must be from `1024` to `65534`. The proxy port and the camera port must differ from every upstream port.

The main proxy template has these routes:

| VPN path | Loopback upstream |
| --- | --- |
| `/lab/api/console/socket` | `127.0.0.1:8774`, the console control socket (WebSocket) |
| `/lab/api/agent/v1/stream` | `127.0.0.1:8774`, the Agent Connect read stream (WebSocket) |
| `/lab/` | `127.0.0.1:8772`, with the fixed base path `/lab/` |
| `/camera/<view>.mp4`, `/camera/<view>.mjpeg`, `/camera/<view>.jpg`, `/camera/<view>.full.jpg`, `/camera/microscope.png`, `/camera/fps.json` | `127.0.0.1:1985`, after removing only `/camera` |

`<view>` is `camera1`, `camera2`, `camera4`, or `camera5`. For `/camera/<view>.mp4` and `/camera/<view>.mjpeg`, `<view>` can also be `microscope`.
The proxy redirects the root path `/` to the AI Chemistry Console at `/lab/` with `302`. It redirects `/camera` and `/lab` to the same path with a trailing slash with `308`. Other paths return `404`. See the [AI Chemistry Console](dashboard.en.md#ai-chemistry-console).
The camera routes forward only video streams and single frames. The Cameras workspace of the console uses them.
The camera port (default `8081`) has only the `/camera/*` routes and permits cross-origin reads. The proxy adds `X-MG400-Camera-Port` to `/lab/` requests, and the console page loads its video from that port. Each live video holds 1 browser connection, and a browser opens at most 6 connections to 1 host and port. On a separate port, the video cannot block the console state, heartbeat and control requests. A page that does not come through the proxy loads its video from its own origin.
The proxy does not forward the robot, stage, thermal, furnace, microscope, or vision services.
The console, the command-line tools, and the recipe runner call them directly on `127.0.0.1`.

The test proxy adds `/lab/api/agent/emergency/*` for its independent Stop gateway. This route is not in the main proxy template.
Follow the [gateway guide](agent-connect.en.md#independent-stop-gateway) for its separate upstream and deployment. Do not send this route to the general Console HTTP server.

After configuration, install the supplied binary and check the generated configuration:

```sh
/usr/bin/python3 /opt/mg400/deploy/install.py --dry-run --caddy /path/to/caddy
/usr/bin/python3 /opt/mg400/deploy/install.py --caddy /path/to/caddy
/usr/local/lib/mg400/caddy validate --config /etc/mg400/Caddyfile --adapter caddyfile
```

Start the proxy explicitly with `labctl start proxy`.
Permit TCP `8080` and `8081` through the VPN, or the configured proxy port and the next port.
Open `http://100.64.0.1:8080/`. The proxy redirects it to the AI Chemistry Console.
After an update, the installer can reuse the installed binary without `--caddy`.

The proxy preserves the browser `Host`, including its port, and sets `X-Forwarded-Host` from that value.
It replaces incoming forwarded address headers and removes `Forwarded` and `X-Real-IP`.
Caddy forwards WebSocket `Upgrade` and `Connection` through its native reverse proxy, using HTTP/1.1 upstream.
The upstream connect timeout is `2` s. Upstream response-header and read timeouts are `60` s.
The proxy adds no request retry. It disables its admin API, configuration persistence, and request logs.
This HTTP entry uses the VPN connection. It does not enable public HTTPS.

## Disk usage

Use `df` to check available space on each filesystem. Use `du` to measure allocated space by directory.
Run the checks with read access to the directories. A permission error means the total is incomplete.

```sh
df -h /opt/mg400 /opt/mg400-twin-test /var/lib/mg400
du -xh --max-depth=1 /opt/mg400 /opt/mg400-twin-test /usr/local/lib/mg400 /var/lib/mg400
```

Count each filesystem once. Both Console installations can share the root filesystem while `/var` uses a separate volume.
Each parent total includes its subdirectories. The main and test directories include their own `.venv` environments.
The shared vision service uses `/opt/mg400/.venv-vision`. Models, profiles and run records use space under `/var/lib/mg400`.

To measure only the UI and backend files in each `src` directory, sum their file sizes in bytes.
This excludes Python caches and installed environments. Check [service overrides](deploy.en.md#identify-the-effective-backend) for additional source directories.

```sh
for dir in /opt/mg400/src /opt/mg400-twin-test/src
do
    find "$dir" -type f ! -path '*/__pycache__/*' ! -name '*.pyc' -printf '%s\n' |
        awk -v path="$dir" '{bytes += $1} END {print path, bytes}'
done
```

Measure development files separately. Use the directories that exist on the host.

```sh
du -xsh /home/olares/dobot_mg400 /home/olares/console-work/mark /var/lib/mg400-work /var/tmp/ai-chemistry-console/mark
```

These commands count hard-linked files once per `du` invocation. They do not follow symbolic links.
Preserve service paths, calibration data and [recovery files](deploy.en.md#backup) during cleanup.

## Get the code

The repository is public. Olares reads the code from GitHub through HTTPS without credentials.
Follow [Host deployment](deploy.en.md#installation-and-updates) to get the code and run the installer.
If `/opt/mg400` has no `origin`, add it first:

```sh
git -C /opt/mg400 remote add origin https://github.com/shc0507/dobot_mg400.git
```

`/opt/mg400` has no GitHub write credentials. Change the code in your own account, then push it to GitHub. See [Work with the lab on Olares](working-on-olares.en.md#change-the-code).

### When GitHub is unavailable

If Olares cannot access GitHub, transfer the code through a Git bundle:

1. Read the deployed commit on the Olares host:

   ```sh
   git -C /opt/mg400 rev-parse HEAD
   ```

2. Create a bundle in the local project root. Include only the history after that commit and record the target commit.
   Replace `HOST_SHA` with the commit from step 1:

   ```sh
   git bundle create /tmp/mg400-deploy.bundle main ^HOST_SHA
   git rev-parse main
   ```

   If `/opt/mg400` does not exist, use `--all` instead of `main ^HOST_SHA` to include the full history.

3. In Files on the Olares web interface, upload the bundle to `Home/Downloads` in Drive.
   This directory has the following path on the host:

   ```sh
   BUNDLE=/olares/rootfs/userspace/pvc-userspace-qumusphusis-8vsdwupyazk45sjv/Home/Downloads/mg400-deploy.bundle
   ```

4. If `/opt/mg400` does not exist, first run `git init -q /opt/mg400`.
   Replace `COMMIT_SHA` below with the target commit recorded in step 2:

   ```sh
   git -C /opt/mg400 bundle verify "$BUNDLE"
   git -C /opt/mg400 fetch "$BUNDLE" 'refs/heads/*:refs/remotes/bundle/*'
   git -C /opt/mg400 switch --detach COMMIT_SHA
   git -C /opt/mg400 rev-parse HEAD
   ```

   If `bundle verify` reports missing commits, create the bundle again with `--all`.

Then run the installer as described in [Host deployment](deploy.en.md#installation-and-updates).

## Migrate from the old layout

The old layout stores code and data in several directories. Some are in the IsaacLab application's storage.
Below, `$DOCS` means `/olares/userdata/Cache/pvc-appcache-qumusphusis-aah2phqnttncsxoh/isaaclab/documents`.

| Old location | Contents | New location |
| --- | --- | --- |
| `/opt/mg400-web-control` | Web panel code | `/opt/mg400`, `/etc/mg400/mg400.env` |
| `$DOCS/mg400-terminal`, `$DOCS/mg400-tools` | Interactive terminal code, startup scripts, and mode switch tools | `labctl mode` |
| `$DOCS/mg400-data` | Connection locks and mode switch backups | `/var/lib/mg400` |
| `/opt/mg400-camera-preview` | go2rtc, capture configuration, and preview program | `/usr/local/lib/mg400`, `/etc/mg400` |

Do this migration only once. Before migration, close all panel pages and interactive terminals, then disable the robot.

1. Stop the old services, copy the old service definitions as a backup, and disable the old terminal startup script.
   The old script uses the old lock directory. It cannot prevent concurrent control with the new services:

   ```sh
   DOCS=/olares/userdata/Cache/pvc-appcache-qumusphusis-aah2phqnttncsxoh/isaaclab/documents
   systemctl stop mg400-web-panel mg400-stage-panel mg400-camera-preview
   mkdir -p /root/mg400-old-units
   cp -a /etc/systemd/system/mg400-* /root/mg400-old-units/
   mv "$DOCS/mg400-tools/start-terminal.sh" "$DOCS/mg400-tools/start-terminal.sh.disabled"
   ```

2. Follow [Get the code](#get-the-code) to switch `/opt/mg400` to the target commit.
3. Enter the [camera devices and modes](#cameras) in `/etc/mg400/mg400.env`. Leave slot 3 empty in both lists.
4. Set the proxy address as described in [Single-port proxy](#single-port-proxy). The installer writes this address into the `Caddyfile` only during installation.
5. Run the installer. Reuse the existing go2rtc and give the Caddy 2 program:

   ```sh
   /usr/bin/python3 /opt/mg400/deploy/install.py --go2rtc /opt/mg400-camera-preview/go2rtc --caddy /path/to/caddy
   ```

6. Copy the mode switch backups:

   ```sh
   test -d "$DOCS/mg400-data/work/control-mode" && cp -a "$DOCS/mg400-data/work/control-mode" /var/lib/mg400/work/ && chown -R 1000:1000 /var/lib/mg400/work/control-mode
   ```

7. Remove the old service override files and boot autostart links, then start the services.
   Step 1 copied these files as a backup:

   ```sh
   rm -rf /etc/systemd/system/mg400-web-panel.service.d
   rm -f /etc/systemd/system/*.wants/mg400-*.service
   systemctl daemon-reload
   systemctl is-enabled mg400-web-panel mg400-stage-panel mg400-camera-preview
   labctl start web stage camera
   labctl status
   ```

   If `is-enabled` shows `static` for all 3 services, they will not start at boot.

8. Enable the [AI Chemistry Console](dashboard.en.md#ai-chemistry-console), then check the following:
   - The Cameras workspace shows all configured camera views.
   - The Motion workspace shows the robot state.
   - The stage card in the Motion workspace can connect to the Arduino.

Keep the old directories until you complete these checks.
To restore the old layout, first run `labctl stop all`.
Then copy the files from `/root/mg400-old-units` to `/etc/systemd/system/` and run `systemctl daemon-reload`.
Rename `start-terminal.sh.disabled` to its original name to restore the old terminal startup script.

## USB device layout

Lab USB devices use 2 hubs on controller `0000:80:14.0`.
The original self-powered hub uses USB 2 root port `12` and USB 3 root port `3`.
Its USB 2 connection serves `camera1`, the thermal camera, and the other lab devices.
Its USB 3 connection serves `camera4`, `camera5`, and the Toupcam.
The second hub uses USB 2 root port `6` for `camera2` only.
`camera1` and `camera2` connect at 480 Mbit/s. The crucible and wrist cameras connect at 5000 Mbit/s.

Keep the Toupcam camera on the original hub's USB 3 side. Never reset the original hub.
A reset disconnects its motor, furnace, gas, and camera connections together.

Keep each camera on its listed hub port.
The Angetube Live Camera (`camera1`, serial `HU1234567898`) shows the stage from above.
The AC410 (`camera2`, serial `HU12321178`) looks along the Insert rail, with the tray behind it.
The Arducam B0497 (`camera4`, serial `Arducam_20231205_0001`) looks along the crucible trench.
Keep it on a USB 3 port. On USB 2, it reports no serial number and supports only `1280x720@10`.
The wrist camera (`camera5`, serial `2023121018`) faces down from the robot wrist.
After changing a hub, identify each camera before assigning its path.
The microscope turret uses an AS5600 encoder. The camera service no longer opens the microscope side camera or publishes `camera3`.

| Device | VID:PID | Stable identity | Hub port | Service |
| --- | --- | --- | --- | --- |
| Stage Arduino Uno R3 | `2341:0043` | `/dev/serial/by-id/usb-Arduino__www.arduino.cc__0043_1453230313235111D1E0-if00` | `12.2.3` | `stage` (`MG400_STAGE_SERIAL`) |
| Turret and focus Arduino Uno R3 | `2341:0043` | `/dev/serial/by-id/usb-Arduino__www.arduino.cc__0043_035353433353512070D1-if00` | `12.2.2` | `microscope` |
| Furnace FT231X | `0403:6015` | `/dev/serial/by-id/usb-FTDI_FT231X_USB_UART_DU0DT9G8-if00-port0` | `12.3.2` | `furnace` (`MG400_FURNACE_SERIAL`) |
| Gas controller FT232R | `0403:6001` | `/dev/serial/by-id/usb-FTDI_FT232R_USB_UART_ABBCE4JW-if00-port0` | `12.3.1` | `furnace` (`MG400_MFC_SERIAL`) |
| Thermal Master P1 | `3474:45c2` | libusb, serial `P1016021DG040100208` | `12.1.1` | `thermal` |
| Angetube Live Camera, wide-angle 4K stage camera from above (`camera1`) | `eba4:1303` | `/dev/v4l/by-path/pci-0000:80:14.0-usb-0:12.1.2:1.0-video-index0` | `12.1.2` | `camera` |
| AC410 Insert rail camera (`camera2`) | `f326:1306` | `/dev/v4l/by-path/pci-0000:80:14.0-usb-0:6.4:1.0-video-index0` | `6.4` | `camera` |
| Arducam B0497 crucible camera (`camera4`), YUYV only | `04b4:0497` | `/dev/v4l/by-id/usb-Arducam_Arducam_B0497__USB3_8.3MP__Arducam_20231205_0001-video-index0` | `3.1.3` | `camera` |
| ELP-USB4KCAM30H-H120 wrist camera (`camera5`) | `32e4:3415` | `/dev/v4l/by-id/usb-HDMI_3.0_USB_Camera_HDMI_USB_Camera_2023121018-video-index0` | `3.1.4` | `camera` |
| ToupTek USB 3 camera | `0547:1375` (USB 3), `0547:1376` (USB 2) | Toupcam SDK, no serial number | `3.2.4` | `microscope`, shared with furnace recordings |

Use the full serial paths for controllers.
The thermal and Toupcam cameras use USB device nodes under `/dev/bus/usb`, without serial-port or video-device nodes.
The bus and device numbers can change. Let libusb or the SDK find the camera.

### USB access rules

The installer selects `config/udev/70-mg400-<name>.rules.in` only for registered, enabled services.
It replaces `@SERVICE_GROUP@` with the group name for GID `1000`, from the host group database.
Each rule matches a VID:PID and grants `MODE="0660"` to that group.
Serial rules also match the recorded device serial number and set `ENV{ID_MM_DEVICE_IGNORE}="1"`. Thus ModemManager does not probe these serial ports. Its AT probe bytes corrupt the next firmware command. Camera rules preserve the existing port-based names.
The thermal rule matches the recorded P1 serial number as a prefix. The P1 adds non-printing bytes after its serial number, and udev compares the whole value.
The templates create no new device aliases and run no reset helper.

The installer writes `/etc/udev/rules.d/70-mg400-<name>.rules` as root with mode `0644`.
It then runs `udevadm control --reload-rules` and `udevadm trigger --action=change --subsystem-match=usb --subsystem-match=tty --subsystem-match=video4linux`.
The change event applies the new rules to the connected USB, TTY, and video device nodes. It does not reset a hub or start a service.
Use the installer dry run to inspect the selected files and commands before installation.

The default services select the `stage`, `camera`, `furnace`, and `microscope` templates.
The `furnace` template has 2 serial-controller rules.
Enabling `thermal` selects the P1 template.
The microscope owns the Toupcam camera, including furnace recordings. The furnace rules do not grant separate access to it.
Templates do not select device paths in service settings. Keep those paths consistent with the table.

## Cameras

Set `MG400_CAMERA_DEVICES` to distinct paths separated by commas. Use the port paths for `camera1` and `camera2`.
Use the `/dev/v4l/by-id/` names for `camera4` and `camera5`.
Set `MG400_CAMERA_MODES` in the same order. Leave slot 3 empty (`,,`) in both lists to preserve stream numbers.
Older lists can retain a valid third entry. The service skips it and ignores `MG400_MICROSCOPE_SIDE_STREAM`.
Empty settings disable USB camera streams.

For MJPEG cameras, select a mode that both the camera and the software support. The software accepts these modes.

```text
1920x1080@60, 1920x1080@30, 4000x3000@15, 3840x2160@30,
2592x1944@30, 2560x1440@30, 2048x1536@30, 1600x1200@30,
1280x720@30, 1024x768@30, 1024x576@30, 800x600@30,
640x480@30, 640x360@30, 320x240@30
```

The crucible camera (Arducam B0497) sends only YUYV. Its by-id name starts with `usb-Arducam_Arducam_B0497_`.
go2rtc starts ffmpeg to convert YUYV to MJPEG (`-q:v 3`). A pipe carries frames wider than the 2040 pixel RTP limit.
MJPEG encoding at `3840x2160` uses about 1 CPU core. On USB 3, select a supported YUYV mode from this list.

```text
3840x2160@15, 3840x2160@10, 3840x2160@5,
1920x1080@60, 1920x1080@30, 1920x1080@15,
1280x720@90, 1280x720@60, 1280x720@30, 1280x720@15, 1280x720@10
```

The Angetube stage camera and the wrist camera support MJPEG at `3840x2160@30`.
Check the camera's modes with `v4l2-ctl --device <path> --list-formats-ext` from the `v4l-utils` package.
With no explicit modes or sizes, MJPEG cameras use `1280x720@30` and the Arducam uses `1920x1080@30`.
Remove `MG400_CAMERA_CAPTURE_SIZES` before setting `MG400_CAMERA_MODES`. When both are set, the installer, `labctl`, and preview service refuse to run.

Above `640x480`, the stock `uvcvideo` driver lets an AC410 reserve the largest isochronous slot.
A shared USB 2 link then holds only 1 such stream.
The [USB bandwidth patch](#usb-bandwidth-patch) reduces the bandwidth reservation for MJPEG streams at `1280x720@30`. Measure the actual frame rate.
Before raising a mode, check bandwidth with `labctl camera-check` and the kernel log.

Olares uses these settings for the 4 cameras in the table.

```ini
MG400_CAMERA_DEVICES=/dev/v4l/by-path/pci-0000:80:14.0-usb-0:12.1.2:1.0-video-index0,/dev/v4l/by-path/pci-0000:80:14.0-usb-0:6.4:1.0-video-index0,,/dev/v4l/by-id/usb-Arducam_Arducam_B0497__USB3_8.3MP__Arducam_20231205_0001-video-index0,/dev/v4l/by-id/usb-HDMI_3.0_USB_Camera_HDMI_USB_Camera_2023121018-video-index0
MG400_CAMERA_MODES=3840x2160@30,1280x720@30,,1920x1080@30,3840x2160@30
```

go2rtc keeps cameras open when the capture width is at most 1280 and the height is at most 720.
It also keeps the Arducam and wrist cameras open at all resolutions.
With these settings, capture continues on `camera2`, `camera4`, and `camera5` when the browser closes. `camera1` starts on demand.

A stream stop near the end of a frame can freeze the crucible camera's USB firmware until you reconnect the camera.
To stop this stream, go2rtc sends SIGTERM (`#killsignal=15`) to ffmpeg. This overrides the default SIGKILL. ffmpeg finishes reading the current frame before closing the camera. If ffmpeg still runs 5 s after SIGTERM, go2rtc sends SIGKILL (`#killtimeout=5`).
These events can still stop the stream at any point in a frame:

- `systemctl stop` or `restart` of `mg400-camera-capture`, and a host shutdown or reboot. ffmpeg then gets SIGTERM from systemd and again from the kernel each time an exiting go2rtc thread hands it on. ffmpeg exits at once after the 4th signal. To reload the go2rtc configuration, send `POST http://127.0.0.1:1984/api/restart` instead: ffmpeg then gets 1 or 2 signals.
- A crash of ffmpeg, a SIGKILL after the 5 s limit, and a USB disconnect.

After the last viewer leaves an on-demand stream, the preview service releases its upstream reader between reads.
The 2-second timeout applies to each socket operation. Total shutdown can take longer. Other consumers can keep the stream active.
The MJPEG preview limit is 30 fps, even at `1920x1080@60`.
A viewer can ask for a lower rate with `?fps=N`, from 1 to 30, for example `/camera/camera2.mjpeg?fps=5`. Other query values return 404.
USB streams up to `1280x720` have an H.264 preview at `/camera/<view>.mp4`, as fragmented MP4 at the camera frame rate.
Streams wider than 640 use at most 4 Mbit/s, or 3 Mbit/s with NVENC. Other streams use 2 Mbit/s.
This route accepts only the query `codec=h265`.
go2rtc reads native microscope frames from `http://127.0.0.1:8770/api/camera/microscope/full.mjpeg` over HTTP, at up to 15 fps. The configured frame size is `2592x1944`. It serves compressed video at `/camera/microscope.mp4`, with limits of 3 Mbit/s for H.264 and 2 Mbit/s for H.265 with NVENC.
go2rtc reads these frames only while a compressed-video viewer is open. If the microscope service has no frame, `/camera/microscope.mp4` returns 502, and the console uses `/camera/microscope.mjpeg`. This fallback still uses the reduced `1296x968` stream from `http://127.0.0.1:8770/api/camera/microscope/mjpeg` through go2rtc. The preview service also relays the full-size still `/camera/microscope.png` from the microscope service.
Both Consoles share these microscope streams. The video frame-rate limit does not change full-resolution capture, autofocus, or recording. Other cameras retain their capture modes, encoders, and bandwidth limits.
`/camera/fps.json` returns, for each MJPEG stream, the frames per second that each viewer got in the last 2 s. A stream with no viewer has `null`. The console reads these values for the camera status.
go2rtc starts an ffmpeg encoder when the first viewer opens an H.264 preview, and stops it after the last viewer leaves.
ffmpeg estimates the input frame rate from 2 frames (`-fpsprobesize 2`). It sends each source frame once with its source timestamp (`-enc_time_base:v 1/90000`), and 1 keyframe each 1 s. By default, the encoder rounds timestamps to a grid of the estimated rate. If the estimate is not 30 fps, about 8% of frames come in pairs 1 tick apart with a gap after them, and the view flickers. Thus a new view shows its first frame in about 1 s, also for the microscope at a low frame rate. `-fps_mode` needs ffmpeg 5.1 or later.
The installer runs ffmpeg to test `h264_nvenc`. If the test passes, the H.264 previews use the NVIDIA GPU encoder. If not, they use `libx264`. After you change the GPU or its driver, run the installer again.
With NVENC, each H.264 preview also has an H.265 version from `hevc_nvenc` at up to 2 Mbit/s.
A request for `/camera/<view>.mp4?codec=h265` gets H.265. If the host has no H.265 preview, it gets H.264.
If go2rtc has none of the requested previews, the route returns 404. If go2rtc does not answer, it returns 502.
With NVENC, USB camera streams above `1280x720` have only an H.265 preview at the capture resolution.
The wrist camera preview uses at most 6 Mbit/s. Other large previews use at most 3 Mbit/s.
With these caps, all previews and control traffic fit the relayed VPN link of about 22 Mbit/s.
RTP cannot carry a JPEG wider than 2040, so ffmpeg reads the MJPEG of this stream through HTTP.
A camera can send fewer frames than its mode. Each frame gets its arrival time as timestamp, so the preview frame rate is the real frame rate.
The go2rtc 1.9.14 release does not split RTP aggregation packets. When ffmpeg puts a small frame and its SEI into 1 packet, browser decoding stops after the first frame.
Thus the H.265 encoder removes SEI (`-bsf:v filter_units=remove_types=39|40`). The H.264 NVENC encoder also removes SEI (`-bsf:v filter_units=remove_types=6`). If not, the MP4 preview loses the 2 small frames after each keyframe.
NVENC cuts a `3840x2160` frame into 2 slices, and ffmpeg also puts them into 1 packet. Thus a large preview must use go2rtc with the patch `deploy/go2rtc/aggregation-packets.patch`.
ffmpeg returns encoded video through RTSP, which listens only on `127.0.0.1:8554`. It reads native microscope frames and large camera frames over HTTP. Other inputs use RTSP. If ffmpeg is not installed on the host, the H.264 preview returns 502.
Single-frame requests to `/camera/<view>.jpg` use the same go2rtc stream, at its configured resolution. They do not switch mode or open another device capture. Some cameras send cut frames first when capture starts. go2rtc with the patch `deploy/go2rtc/v4l2-cut-jpeg.patch` drops frames without a JPEG end marker.
For `/camera/<view>.full.jpg`, go2rtc captures only the requested camera. Other views pause.
The Arducam captures at `3840x2160@15`. MJPEG cameras above `1280x720` keep their capture mode.
At `1280x720` or below, the wrist camera switches to `3840x2160@30` and other MJPEG cameras use `4000x3000@15`.
The route returns 503 if another still does not finish within 45 s. See [Cameras workspace](dashboard.en.md#cameras-workspace).

`camera1` shares the original hub's USB 2 connection with the thermal camera and controllers.
`camera4` and `camera5` share the original hub's USB 3 connection with the Toupcam.
Large streams can exceed the periodic transfer budget of a shared connection.
Before simultaneous hardware use, open the required views together during a supervised bandwidth check. Check that several consecutive JPEG images decode completely.
Keep each camera on its listed USB port. After changing devices or modes, run the installer again.
Then run `labctl restart camera vision microscope orch`. If `vision` is disabled, omit `vision` from the command.
After a stream stops, the wrist camera can refuse to reopen. go2rtc retries only after a restart.
The preview service resets only the wrist camera through USB before each go2rtc restart. It leaves the hub running.
The camera service's udev rule lets the service group open the wrist camera's device node under `/dev/bus/usb`.
After replacing a camera, preserve the original calibration files. Recalibrate its image-coordinate mapping even if the mount stays the same.

Start the camera services:

```sh
labctl start camera
```

Use the Cameras workspace of the AI Chemistry Console to see the views.
The stream links use the proxy address: `http://<MG400_PROXY_BIND>:<MG400_PROXY_PORT>/camera/<view>.mjpeg`. `labctl camera-url` prints them.
Closing the terminal does not stop the preview service.
Stopping the preview service also stops the camera capture service.
If startup fails, run `labctl logs camera`.

The server keeps only the latest pending frame. It discards queued frames when the network slows.
The server send timeout is 1.5 seconds. For an H.264 preview, it is 5 seconds.

### USB bandwidth patch

`deploy/uvcvideo/` contains a patch for the `uvcvideo` driver. The patch adds the module parameter `mjpeg_bpp`, in 1/1000 byte per pixel. `0` turns it off.
For MJPEG modes, the driver estimates the transfer size of each microframe from the width, height, frame rate and `mjpeg_bpp`. If the estimate is smaller than the camera request, the driver uses the estimate.
With `mjpeg_bpp=200`, an AC410 at `1280x720@30` uses alt 5 (800 bytes per microframe). The stock driver uses alt 11 (3072 bytes per microframe).

Before you install it, make sure that the host has `dkms` and the `linux-headers` of the running kernel, and that Secure Boot is off. The patched module is not signed.

1. Build and install the module:

   ```bash
   sudo /usr/bin/python3 /opt/mg400/deploy/uvcvideo/install.py
   ```

   The script downloads the upstream driver source of the running kernel series, for example `v6.14`, applies the patch, and builds and installs the module through DKMS.
   Then the script writes `/etc/modprobe.d/mg400-uvcvideo.conf` with `options uvcvideo mjpeg_bpp=200`.
2. Reboot the host, or load the driver again:

   ```bash
   sudo labctl stop camera thermal
   sudo rmmod uvcvideo
   sudo modprobe uvcvideo
   sudo labctl start camera thermal
   ```

3. Make sure that `cat /sys/module/uvcvideo/parameters/mjpeg_bpp` prints `200`.
   In `/sys/kernel/debug/usb/devices`, a camera at `1280x720@30` uses `Alt= 5`.

Limits:

- DKMS builds the module again for each new kernel of the same series. When the host starts a kernel of a different series, it uses the stock driver and ignores `mjpeg_bpp`. Then run the script again.
- If the build fails, the script removes the new DKMS package. The installed driver stays. The script removes older patched versions only after the new version builds.
- On 1 shared USB 2 link, 4 streams at `1920x1080@30` are near the link limit. Do not use this configuration on that link.

### Camera failures

If an image looks wrong, first run `labctl camera-check`.
It checks each configured device path, both services, and the go2rtc streams that must stay open.
It reports on-demand streams separately and does not start them.
It exits with code 0 if all checks pass. If a check fails, it exits with code 1 and shows the next action.
If a camera is missing, it does not check the services.

If all streams stop together, first use `lsusb -t` and `ls -l /dev/video*` to check that the host still recognizes the devices.
An `active` service status only means that the process is alive.
When an image request returns `200`, also check that the image is not empty and can be decoded.
If the host recognizes neither the hub nor the cameras, a preview service restart cannot replace a USB connection check.

If the host recognizes the cameras but the stream frame rate is very low, run
`curl -s http://127.0.0.1:1984/api/preload` on the Olares host.
With the Olares settings above, check that the output includes `camera2`, `camera4`, and `camera5`.
If an expected preload is missing, run `labctl restart camera`, wait 2 seconds, and query again.
Preloading might not start if a device is missing when the capture service starts.
The console video streams reconnect automatically. The configured `camera<N>.jpg` single-frame endpoints can be slow when a stream starts on demand.

After increasing the resolution, check all required views together under supervision. Check that several consecutive JPEG images decode completely.
The resolution and frame rate shown by the browser do not rule out corrupted images or partial image damage.
If these problems occur, select a lower supported mode. For MJPEG, use `640x480@30` if available.
Check the USB capture path and the [USB bandwidth patch](#usb-bandwidth-patch).

Never reset a shared upstream hub to recover a camera.
Check the affected camera's port and logs. Follow the supervised hardware procedure before changing a device connection.
A restored USB connection does not authorize robot, stage, furnace, or gas commands.
