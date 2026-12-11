[中文](microscope.md)

# Microscope service and algorithms

The `microscope` package provides autofocus, objective switching, image calibration, and side-camera capture on Linux.
It runs without a desktop or Tk.
The contract service checks the selected profile and objective identity before a turret switch.
The Furnace workspace of the AI Chemistry Console uses the service for daily controls. Direct algorithm calls do not acquire the service lease or provide its interlocks.
Before real motion, an operator must establish safe focus travel and clearance from the furnace window.

## Linux environment

Use Python 3.12 or later.
Install the locked dependencies from the repository root:

```sh
uv sync --locked
```

The default `microscope` group contains NumPy, opencv-python-headless, pyserial, Flask, waitress, and minimalmodbus.
Package imports do not open cameras or serial ports.
The Toupcam adapter is `toupcam_camera.MicroscopeCamera`.
Real Toupcam capture requires the matching Linux vendor library and device permissions.
See the [deployment guide](deploy.en.md) for host configuration.

## Managed host service

The installer installs the `microscope` service by default.
Install the pinned [Toupcam library](deploy.en.md#toupcam-library) and configure the settings below before starting the service.
The installer prepares the `microscope` group in `/opt/mg400/.venv`, the USB access rule, and the default data directories.
It does not start devices or create calibration values.

The unit runs as `1000:1000` with `dialout` and `video` access.
It sets `LD_LIBRARY_PATH=/usr/local/lib/mg400` and listens on `127.0.0.1:8770`.
It reads furnace metadata from `http://127.0.0.1:8769/`.
`--bind`, `--port`, and `--base-path` (default `/`) change the listen defaults. The furnace address is fixed.

Stop conflicting camera and motor programs before use.
Start the configured side-camera service with `labctl start camera`, then start `labctl start microscope`.
The microscope unit does not start the camera service automatically.
Use `labctl logs microscope` to inspect failures and `labctl stop microscope` to stop the service.
The unit permits cleanup to finish without a systemd stop timeout. A cleanup error requires inspection before restart.
An operator must complete `H-21` before routine hardware use.

## Contract service

Display service options without opening devices, or start the simulator:

```sh
uv run python -m microscope --help
uv run python -m microscope --demo --bind 127.0.0.1 --port 8770
```

Demo mode uses simulated motors and generated microscope and ArUco frames.
It uses synthetic focus limits and clearance. These values do not establish safe settings for hardware.
The service opens its devices only when it starts. Invalid configuration exits with status `2`, and systemd does not restart the service.
A device or serving failure exits with status `1`, and systemd restarts the service after 10 s. Each start resets the controller board.
On `SIGINT`, `SIGTERM`, or `SIGHUP`, it cancels work, stops and disables the motors, closes devices, and exits.
Cleanup failures produce a nonzero exit status.

| Setting | Configuration |
| --- | --- |
| `MG400_MICROSCOPE_SERIAL` | The controller's stable `/dev/serial/by-id/` path. |
| `MG400_MICROSCOPE_SIDE_STREAM` | The stream owned by go2rtc for the side camera. |
| `MG400_TOUPCAM_SERIAL` | Optional camera serial. Set this or the index, never both. |
| `MG400_TOUPCAM_INDEX` | Optional nonnegative camera index. With both selectors empty, the index is `0`. |

Objective IDs: `0` = 5x, `1` = 10x, `2` = 20x, `3` = 50x.

Real startup requires reference-aware firmware.
The supervised command-line tools use these fixed values from `src/microscope/calibrate.py`:

| Constant | Value | Meaning |
| --- | --- | --- |
| `FOCUS_LIMITS` | `0,10000` | Legacy tool focus bounds in `MICRO 4` pulses; these do not measure the current Console's physical position |
| `SWITCH_FOCUS` | `0` | Legacy tool clearance origin; the Console switches at the current focus height |
| `HOME_SWITCH` | `False` | No focus home switch |
| `NUDGE_WINDOW` | `20` | Turret window for `objective_nudge`, in full steps from `0` through `20`. When it is `0`, the service refuses every nudge |

Verify the legacy tool measurements before using those tools. The Console uses an operator-set cumulative focus travel budget instead.
For each Console operation, the service sets a relative pulse origin and firmware bounds at plus or minus the budget. These bounds are not measured mechanical endpoints.

Do not copy demo limits to hardware.
Route paths below are relative to the base path `/`.
The service checks no token, `Host`, or `Origin`. The VPN is the access boundary.
POST requests require `Content-Type: application/json` and `X-MG400-Client`.
The control lease lasts 3 seconds and must be renewed during work.

| Route | Use |
| --- | --- |
| `GET /api/describe` | Contract version, supported commands, objective IDs and names, and lease behavior. |
| `GET /api/state` | Focus position and reference, limits, objective ID, turret offset, selected profile, visual alignment, motor power, cameras, faults, and command result. |
| `GET /api/camera/microscope/settings` | Read current exposure and gain, hardware ranges, supported controls, and errors without acquiring control. |
| `GET /api/events` | Service event history. |
| `GET /api/turret-calibration` | Manual calibration session, draft, saved profiles, and selection. |
| `POST /api/turret-calibration/<action>` | `begin`, `record`, `finish`, `cancel`, `save`, `load`, `select`, `delete`, or `upload`, with microscope control. Calibration does not drive motors. |
| `GET /api/turret-calibration/profile/<id>` | Download a saved profile as JSON. |
| `GET /api/focus-travel-limit`, `POST /api/focus-travel-limit` | Read `focus_travel_limit_pulses`. A human or authorized agent can set it with `{"pulses": 20000}` while holding an idle microscope lease. This changes no motor position. |
| `GET /api/autofocus-settings`, `POST /api/autofocus-settings` | Read the 4 search half-ranges. With an idle microscope lease, a human or authorized agent can set any nonempty subset of `five_x_half_range_pulses`, `ten_x_half_range_pulses`, `twenty_x_half_range_pulses`, and `fifty_x_half_range_pulses`. All supplied values must be valid; the service then saves them together and leaves omitted fields unchanged. |
| `POST /api/heartbeat`, `POST /api/renew`, `POST /api/release` | Acquire, renew, or release ordinary control. |
| `POST /api/command` | Submit an action and its parameters. A `202` response returns a command ID, not a completion proof. |
| `POST /api/stop` | Stop from any client with an `X-MG400-Client` header, without a controlling lease. Read its `confirmed`, `pending`, or `unconfirmed` result. |

`set_camera_settings` accepts a nonempty subset of `auto_exposure`, `exposure_us`, and `gain` through `POST /api/command`.
Exposure uses integer microseconds. Gain uses the SDK's integer percent value.
Manual exposure or gain requires automatic exposure off. The same request can disable automatic exposure and set the manual values.
`auto_white_balance` accepts no parameters and requests 1 automatic white-balance adjustment. Its completion reports the request, not color convergence.
Both actions use the ordinary control lease and idle admission checks. Use the camera's reported ranges and support flags.
After a failed write, refresh the settings because some values may differ from their previous values.

The motion actions include `select_objective` with `id`, `objective_nudge` with `steps`, `autofocus` with `mode` (`full` or `local`), and `focus_move` with relative `steps`.
`autofocus_sequence` runs 5x → 10x → 20x → 50x and stops on failure. It has no parameters and requires a freshly identified 5x objective before movement. Autofocus starts at the current height. `snapshot` accepts an optional `path`.
All 5 motion actions require a selected profile with 4 X records that matches the configured side camera. New profiles use `schema_version: 6`. Compatible older profiles remain usable without an initial 5x record.
Read the command ID in `last_command` and its result before the next action.
`select_objective` accepts any objective in any order. It requires neither prior autofocus nor a fresh sharpness check.
Before it moves, `select_objective` checks the current objective marker against the selected profile. The marker must be clear and fully visible.
It keeps the current focus height while aligning the target objective by its recorded X. It commands no focus movement. It does not restore a per-lens camera Y or run autofocus on the target lens.
If an image check fails, the command stops before its next move. `last_command.message` gives the cause.
The turret has a gap between objective `3` and objective `0`.
`select_objective` can pass intermediate objectives without autofocus. It never turns across the gap.
After each turn, the motor holds the turret while the side camera measures and corrects the position. The service then releases the turret and checks the position again.
Each measurement waits until 2 consecutive side-camera frames agree on the marker position, for a maximum of 3 s.
If the side camera loses the marker during a turn, the service stops and disables the turret motor. Cleanup releases focus and clears its temporary reference. Successful cleanup does not latch a fault.
The service starts each turn from the number of steps that the same objective pair needed last time. A service restart clears these numbers.
If a turret turn fails, `objective_id` is `null`.

`objective_nudge` turns the turret `steps` full steps at the current focus position. It does not move to the clearance position first. The `steps` value is `-10`, `-1`, `1`, or `10`.
A nudge uses the turret call of the supervised setup console: `MICRO 4`, turret speed `40` pulses/second, and `4` pulses for each full step.
The service checks the end position, then disables the turret motor.
A nudge requires a ready profile and a known turret offset. Before movement, the service checks the current marker and establishes a relative focus reference.

In `GET /api/state`, `objective_offset_steps` is the turret offset: the full steps of nudges after `select_objective` aligned an objective.
`objective_offset_limit_steps` is the value of `NUDGE_WINDOW`.
The allowed offset is inclusive, from minus the limit to plus the limit. Outside this range, the service refuses the nudge with HTTP 409 before motion.

When `select_objective` turns the turret, the side camera aligns the turret on the target objective. The offset is then `0`.
If the target objective is already in place, `select_objective` does not turn the turret, and the offset does not change.
If the identified objective differs from the objective of the offset, the offset becomes `null`.

The offset is `null` when the service starts, and after a nudge or a turret turn fails or stops.
While the offset is `null`, the service refuses nudges. First select an objective other than the current one.

Focus moves and autofocus use a fresh relative pulse reference. Autofocus starts at the current operator-prepared height. It does not use camera Y or an initial-height record.
Autofocus uses microscope-image sharpness. Each objective has its own configurable search half-range in quarter-step pulses. Defaults are `5000` for 5x, 10x and 20x, and `3000` for 50x. Saved settings override these defaults. Neither the search range nor the cumulative travel budget proves a physical travel range.
Autofocus fails when the focus scores are flat or the best score is at a window edge that is not a focus limit.
During a recording, autofocus does not change stabilization.
Snapshot creates a new PNG under the run root. It refuses an existing destination with HTTP 400 before dispatch.
Its returned `captured_at` preserves the source clock. Real and demo main-camera frames use host wall time. Side-camera frames use monotonic receive time.
These values do not measure sensor exposure time.

## Focus reference and control handoff

The Console uses 4 turret X records. It has no **Set focus zero** or rough-position button.
The operator prepares the current height. Autofocus uses image sharpness within the selected lens's range.
Select objectives directly in any order. Run **Autofocus** separately when needed. The operator is responsible for physical clearance and selection order.
The optional combined sequence starts at the current 5x height and verifies autofocus before each next objective. It keeps focus powered between objectives and checks the final lens again after releasing focus. Failure or Stop prevents further steps.
Focus pulse counts are relative measurements. The gears can slip, and the released focus motor does not hold position.
The service checks fresh camera observations before profile-based movement. `focus_reference: "relative_command"` means the pulse position belongs to the current command, not an absolute physical coordinate.
The manual budget defaults to `20000` quarter-step pulses. It must be an integer from `1` to `2147483647`. Choose a value suitable for the mechanism. The service saves it in `/var/lib/mg400/calibration/microscope/focus-travel-limit.json`.
Each autofocus half-range accepts integers from `4` to `1000000`. The service saves all ranges in `/var/lib/mg400/calibration/microscope/autofocus-settings.json`. An older file with only the 5x setting keeps that value and uses the defaults for the other lenses. A single autofocus command has a cumulative budget of `16` times its half-range, with no additional positioning budget. The combined budget is `16` times the sum of the 4 half-ranges, with no additional positioning budget. Each command freezes its settings when accepted. The service does not silently shrink the search to the manual budget.

After work, release control through `POST /api/release` before another client acquires control.
Release does not extend the lease. A later operation must check the current reference again.

Successful motion releases focus and clears its internal pulse reference. Autofocus success also requires a final sharpness check after release. The next motion requires a new camera observation.
Explicit stop, lease expiry, firmware reset, and focus-reference changes also invalidate the reference.
The service checks each requested focus move against the active firmware bounds before sending its movement pulses.
A command can pass admission with HTTP `202`, then fail an image or travel check in its worker. Read `last_command.result` and `last_command.message`.
Accepted visual commands that fail request Stop/Disable cleanup and clear the reference. Failure to identify an objective does not preserve that reference.
A request rejected during admission starts no command. For example, a missing ready profile or a known out-of-range turret nudge returns HTTP `409`.
A refused or failed camera-only command (snapshot, recording, stabilization, camera settings, white balance) does not stop the motors, change the reference, or lock the service.
Unknown command or stop outcomes latch a fault and lock ordinary commands.
Stop remains available, but successful stop does not clear that fault.
`stop_recording` and `record_with_sequence` with `enabled: false` also remain available.
After resolving the cause, reconnect through a controlled service restart and check the selected profile and current camera view.
Never retry unknown motion automatically or establish a reference from a cached position.

## AI Chemistry Console operation

The microscope service has no web page. Operate the microscope in the Furnace workspace of the AI Chemistry Console:

1. On the microscope card, select **Take control**. If another client holds the lease, the console cannot get control. It does not take over automation control.
2. Open **Operation**. Read the selected profile, autofocus status, and motor power state.
3. Choose a saved complete profile in **Lens calibration** beside the objective buttons. The 5x, 10x, 20x and 50x buttons use its recorded X. The selection persists after a service restart. Buttons show the objective magnifications from `id.names` of `select_objective` in `GET /api/describe`. An objective without a name shows its ID.
4. At working focus, open **Turret** and use **−10**, **−1**, **+1**, or **+10** to turn the turret in full steps. The text beside them shows the turret offset and its limit.
5. Use **Autofocus** for the current lens. It uses the configured half-range and the service's `local` mode. It starts at the current height for every lens. To run the full order automatically, seat 5x, then select **Focus 5× → 50×**.
6. Enter a pulse count between **−** and **+**, then use **−** or **+** to jog within the limits.
7. Open **Recording** and use **Save snapshot** to save a snapshot.

When no ready profile is selected, the objective, nudge, jog, and autofocus buttons are unavailable. With a ready profile and control, any objective can be selected while idle, without prior autofocus.
A nudge button is unavailable when the turret offset is unknown, or when the nudge would move the offset outside its limit.
When `objective_offset_limit_steps` is `0`, the card shows no nudge buttons.
When a microscope command fails, the card shows the command and its cause until the next command result.
The console sends each command 1 time and does not retry it. Read the command result before the next action.
**Stop** does not require control.
When the console stops renewing, lease expiry stops and disables both motors and invalidates the reference.

Set **Manual travel limit** with a custom whole number or a preset: `200`, `500`, `1000`, `2000`, or `20000`. Select **Apply** while idle. This limits cumulative manual focus pulses, not absolute position. For autofocus, select **Lens**, enter **Search half-range**, then select **Apply**. Presets are `100`, `300`, `500`, `1500`, `3000`, `5000`, and `10000`. A half-range of `5000` means ±`5000`, a total span of `10000`. The page shows all 4 saved ranges. Switching the lens retains unsaved edits; Apply saves only the selected lens. An authorized agent can change these operating settings. Calibration editing remains human-only.
**Autofocus status** shows the lens, phase, scan stage, score, verified steps, actual scan half-range, total movement budget, and failure cause. `autofocus_run.search_half_range_pulses` reports the range frozen for the active or last scan. The total movement budget shows cumulative pulses used and allowed, not the search span. Completed steps come from service verification. During the combined sequence, intermediate steps are verified while powered; the final lens also receives a release check.
**Calibration** contains the human calibration procedure and profile management. **Stop** remains visible in both subsections.
Motor power shows whether each motor is enabled, released, or asleep. Movement wakes a sleeping driver before pulses start.
Retained marker observations are not continuous tracking while the service is idle. Marker Y does not control autofocus.
The focus motor releases after a completed visual operation. It stays enabled between moves within that operation, including an autofocus scan.
Long inactivity puts the drivers to sleep. See [motor firmware](../firmware/microscope-motion-v2/README.en.md).

### Camera settings

In **Furnace**, open the microscope's **Operation** tab, then **Camera settings**.
Opening the panel reads the current camera values. **Refresh** updates these readings and preserves unsaved edits.

1. Take microscope control and wait until the service is idle.
2. Set **Auto exposure**. The checkbox changes the draft until you select **Apply**.
3. For manual control, turn **Auto exposure** off. Enter **Exposure (ms)** and **Gain (%)** within the camera's displayed ranges.
4. Select **Apply**. Inspect the returned values and live image after the command finishes.
5. To adjust color automatically, select **Auto white balance**. This requests 1 adjustment, not continuous white balance.

Manual fields are available when the draft has automatic exposure off and the camera reports support and valid ranges.
Read errors or unsupported controls remain visible. After a failed write, use **Refresh** to inspect the actual settings before another change.
The panel reads settings on demand, not during routine dashboard polling.
These runtime settings affect the shared microscope feed in both Consoles. They do not change other cameras.
The Console does not save or reapply these settings on service restart.

| Preview route | Result |
| --- | --- |
| `GET /api/camera/microscope/mjpeg`, `GET /api/camera/side/mjpeg` | MJPEG views from the existing camera owners. They send each new frame at the camera frame rate. The image shrinks by a whole factor to fit in `1296x972`, and each side is cut to a multiple of 8. A `2592x1944` frame becomes `1296x968`. |
| `GET /api/camera/microscope/full.mjpeg` | Native-size MJPEG for compressed video, at up to 15 fps. The configured frame size is `2592x1944`. It reads the existing camera owner without resizing or cropping. |
| `GET /api/camera/microscope/diagnostics` | Read-only camera timing and SDK settings. It takes no query parameters and does not acquire control or change camera settings. |
| `GET /api/camera/microscope/frame.jpg`, `GET /api/camera/side/frame.jpg` | One JPEG at the full camera size, or `204` when no newer frame is available. |
| `GET /api/camera/microscope/still.png`, `GET /api/camera/side/still.png` | The latest frame as a lossless PNG at full size, or `204` when no frame is available. It takes no query parameters. |

Diagnostics report exposure, gain, camera speed, SDK frame rate, acquisition counts, and processing time. Unsupported readings remain unknown with an error description. Read this route when diagnosing performance; normal dashboard state polling does not query the SDK. The preview limit is a ceiling, not a guaranteed camera frame rate. Encoding time counts within its frame interval.

The side reader runs during objective switching, visual focus operations, and calibration captures. Outside these operations, the side routes can return `503`.
Preview requests accept an optional nonnegative `after_id` cursor.
Each JPEG carries `X-Frame-Id` and `X-Captured-At` headers. Main-camera timestamps use host wall time, while side-camera timestamps use monotonic receive time.
Do not compare timestamps across cameras or treat them as sensor exposure times.
All viewers of an MJPEG view share 1 JPEG encode of each frame.
go2rtc reads `/api/camera/microscope/full.mjpeg` over HTTP for both Consoles. It encodes H.264 at up to 3 Mbit/s and, with NVENC, H.265 at up to 2 Mbit/s. The reduced `/api/camera/microscope/mjpeg` fallback remains unchanged. The video frame-rate limit does not change full-resolution capture, autofocus, or recording. See [Cameras](olares.en.md#cameras).
At most 4 MJPEG responses can remain open. Extra streams return `503`. Close another preview before reconnecting.
This limit leaves workers available for control requests, but does not guarantee a stop response time.
Preview reads do not acquire or renew control, and shutdown waits for accepted reads before closing camera owners.

## Recording and furnace sequences

Use the Furnace workspace to record from the camera that this service already owns.
Recording commands require live ordinary control and an idle service. They do not acquire furnace control or start a furnace sequence.
While a console page holds the microscope lease for an active recording, the console renews the lease itself and waits 120 seconds for a page heartbeat. A hidden tab, a laptop sleep, or a network loss shorter than 120 seconds does not end the recording.
After 120 seconds without a heartbeat, the console stops the recording, keeps the lease until finalization ends, and then releases it. The page notice shows why the control ended. An armed sequence recording that has not started ends without a summary.
The other devices that the page holds keep the 3-second heartbeat timeout. **Release**, **Release all**, and a page close end the recording without finalization.

| Action | Parameters and result |
| --- | --- |
| `start_recording` | Supply a new `recording_id` containing exactly 32 lowercase hexadecimal characters. Optional fields are `run_name`, `mode`, `capture_interval_seconds`, and `output_fps`. |
| `stop_recording` | Supply the active `recording_id` owned by the same client. Completion includes capture shutdown, summary compilation, and the archive copy when `MG400_FURNACE_ARCHIVE_DIR` is set. |
| `record_with_sequence` | Use `enabled: true`, a new `recording_id`, and optional recording fields to arm once. Use `enabled: false` with that ID to cancel. |
| `set_stabilization` | Supply the boolean `enabled` to change camera stabilization. Stabilization is off when the service starts. |

The console offers **Start recording** and **Stop recording**. **Record next furnace sequence** arms sequence recording, and **Cancel sequence recording** cancels it.
The **Image stabilization** toggle in **Furnace > Operate** shows the current state and changes camera stabilization. Take microscope control to use it.
Keep stabilization off while moving the stage. When enabled, it shifts preview and recording images and fills exposed edges with mirrored pixels. Sample Search raw frames bypass stabilization.
The card sends **Run name**, **Mode**, **Interval s** and **Output fps** as `run_name`, `mode`, `capture_interval_seconds` and `output_fps`. In **Live** mode it sends no interval.
An optional run name contains at most 80 printable characters. It does not select a file path.
The `time_lapse` defaults are a 30-second capture interval and 1 output frame per second.
The `live` default is 30 output frames per second, with no capture interval.
Explicit `capture_interval_seconds` values range from 0.1 to 3600. Explicit `output_fps` values range from 0.1 to 120.
`live` refuses `capture_interval_seconds`. A `live` recording stops when free disk space falls below 2 GB. A recording fails after 1024 segments (about 170 hours).

Read `recording`, `recording_sequence`, and `last_result` with the matching `last_command` receipt.
Check the recording ID, command ID, action, client, and expected result before claiming success.
Do not retry an unknown result automatically.
During motion or finalization, the ordinary recording controls in the console are unavailable, but Stop remains available.

Sequence recording requires fresh, healthy, idle furnace state when armed.
It waits for a new sequence `started_at`, then records only that sequence.
The same sequence must finish in `complete` or `cooling` before normal finalization.
Arming applies once. The watcher cannot acquire or renew a control lease.

The service polls furnace state at 1 Hz and reads cached values for frame metadata.
The columns in `video.timestamps.csv` remain unchanged.
Demo mode uses generated frames without a furnace connection. Its metadata stays blank unless an embedding supplies fake readings.

Unavailable furnace readings leave metadata fields blank and add a service event while capture continues.
After 1 failed read, the service keeps the last healthy sample. After 2 consecutive failed reads, the fields are blank. The event includes the error text.
A missing reply does not mean sequence completion. A changed sequence identity or an unhealthy sequence refuses normal completion.

The service reserves recording IDs exclusively under `/var/lib/mg400/recordings/`.
It creates private output files and refuses existing or unsafe destinations.
Finalized recordings retain video segments, `video.timestamps.csv`, and a summary targeting 3 minutes. Shorter clips are not lengthened.
Cancelled or failed recordings retain their local partial files without a promised summary.
Finalization requires recorded frames and valid media. It requires FFmpeg and ffprobe on the host.
If `ffmpeg` or `ffprobe` is missing, the recording fails, and its error names the missing program.
The service log records the cause of each failed recording. Use `labctl logs microscope` to read it.
Finalization keeps the recordings in `/var/lib/mg400/recordings`.
Each recording is the directory `/var/lib/mg400/recordings/<recording_id>/`. It holds `run.json`, the 10-minute segments `video_0001.mp4`, `video_0002.mp4` and so on, `video.timestamps.csv`, and `<recording_id>_shortened_3_min.mp4`.
When `MG400_FURNACE_ARCHIVE_DIR` is set, finalization copies the directory to `<archive>/<recording_id>/` and never replaces an existing copy.

Stop, release, lease expiry, and shutdown revoke recording authority immediately. The service sends the motor stop commands without waiting for the encoder.
A refused or failed motor command and a latched fault stop the motors, but they do not end a recording. Use `stop_recording` to finalize the recording.
The optional `wait_s` observes motor and recording cleanup within one budget of `0..15` seconds.
`pending` means accepted cleanup remains. `unconfirmed` reports a cleanup failure.
The service remains busy until accepted recording work ends. Check the stop result before new work.
Compiler and archive callbacks check cancellation before publishing success. Revoked work cannot resume or automatically retry.

The orchestrator skill `microscope.record(chip_id, seconds, run_name='', mode='time_lapse')` uses the same owned command flow.
Use a finite positive duration and a step deadline that also permits finalization.
It stores a bounded JSON intent before dispatch and a completed manifest only after an exact finalization receipt.
The manifest links the chip, run, step, recording ID, and media basenames. Media and per-frame CSV data stay in the recording directory.
The chip passport can download the manifest. It does not follow its filenames or serve the video through the run store.
Cancellation or an unknown outcome leaves the intent without a false completed artifact.

## Python interfaces

Pass camera and motor objects explicitly to the algorithm classes.
Use simulated objects for software tests.

| Interface | Purpose |
| --- | --- |
| `microscope.autofocus.AutoFocuser` | Continuous coarse focus scan and adaptive fine focus scan. |
| `microscope.aruco_locator.Locator` | Measure marker displacement from supplied reference images. |
| `microscope.aruco_switch.ArucoObjectiveSwitcher` | Switch or align an objective using side-camera markers. |
| `microscope.objective_calibration.ObjectiveCalibrator` | Calibrate objective motion against an image displacement map. |
| `microscope.light_calibration.LightObjectiveCalibrator` | Align a known reference view with a short scan and autofocus. |
| `microscope.motors.MotorController` | Manage explicit serial connections and command replies. |
| `cameras.uvc.USBCamera` | Read side-camera frames from the local go2rtc owner. |
| `cameras.usb.enumerate_usb_cameras` | List Linux camera metadata and stable device paths without opening capture. |

Image displacement, commanded motor travel, and firmware position are separate values.
A marker reference does not prove mechanical seating or clearance.
The caller must handle cancellation, close camera connections, and stop or disable motors when work ends.

## Calibration and run files

| Directory | Contents |
| --- | --- |
| `/var/lib/mg400/calibration/microscope` | Calibration CSV files, reference images, and side-camera calibration captures. |
| `/var/lib/mg400/runs` | Autofocus curves, objective-switch logs, and image analysis outputs. |

Use `microscope.paths.calibration_path()` for calibration paths and `microscope.paths.run_path()` for run paths.
Relative paths resolve under the corresponding root.
Absolute output paths must remain inside that root.
The roots must be absolute and must not contain parent traversal.
Resolving a path creates no files.

Keep `objective_views/`, `objective_reference.png`, and `side_camera_images/` under the calibration root.
The locator reads the filenames in `microscope.aruco_locator.REFERENCES` from `side_camera_images/`.
It requires matching image dimensions and the expected marker IDs.
Recalibrate after changing the camera position or markers.
Historical CSV files and images are not included with the package.

Output helpers create directories with mode `0750` and files with mode `0640`.
The process umask can make these modes more restrictive.
Existing output directories and files must belong to the current user and retain private permissions.
Writers reject parent traversal, symbolic links, and files with multiple hard links.
Do not substitute repository paths or shared public directories for the configured roots.

## Side-camera stream

The microscope side camera is the AC410 on fixed hub port `6.1`. It watches the objective turret.
Set `MG400_MICROSCOPE_SIDE_STREAM=camera3` for the current stream order.
For the service and preview, go2rtc owns its V4L2 capture.
During a camera-guided operation, `USBCamera` keeps 1 connection to `http://127.0.0.1:1984/api/stream.mjpeg` open.
The reader closes after the operation. The preview relay does not serve a side stream above `1280x720`.
It uses the newest complete JPEG, drops incomplete frames, and reconnects after a connection failure.
It rejects redirects and ignores environment proxy settings.
Keep the cameras on their fixed ports and never reset the shared USB hub.

| Setting | Configuration |
| --- | --- |
| `MG400_CAMERA_DEVICES` | Stable device paths in the order used by the camera preview installer. |
| `MG400_MICROSCOPE_SIDE_STREAM` | The configured go2rtc stream for the side camera. There is no default stream. |
| `MG400_CAMERA_MODES` | Optional comma-separated `WIDTHxHEIGHT@FPS` values, with 1 value for each configured device. |
| `MG400_CAMERA_CAPTURE_SIZES` | Optional older `WIDTHxHEIGHT` list at 30 fps. Do not set it with `MG400_CAMERA_MODES`. |

Map the side-camera device path to its stream before enabling capture.
Configure only one mode or size list. The installer rejects configurations with both lists.
Explicit values control each stream. When both lists are empty, the selected side stream uses `3840x2160@30`.
Other camera streams retain `1280x720@30`. Large streams start on demand.
The microscope service expects the side stream's configured mode and rejects frames with a different size. Without camera settings, it expects `3840x2160`.
The side reference images are `3840x2160`. A side stream with the same aspect ratio, for example `1280x720@30`, uses these references directly.
The locator converts marker positions to reference pixels. Other aspect ratios need new reference images. `H-21` checks objective switching at the configured mode.
Set the side stream to `1280x720@30`. Offsets, `near_px`, and the switch tolerance use reference pixels.
While the side stream runs at `3840x2160`, the shared USB 2 link truncates `camera2` frames.
`cameras.side` in `GET /api/state` is `true` only while the side reader runs without an error.
The supervised `H-21` checks must cover USB 2 bandwidth and microscope operation before lab use.

`USBCamera.get_frame_packet()` returns a frame ID, a monotonic receive time, and an image.
The receive time is not a sensor exposure timestamp.
Use `after_id` when a calculation requires a newer frame.
Capture errors stop acquisition and remain visible to the caller.

## Motor compatibility

Set `MG400_MICROSCOPE_SERIAL` to the board's `/dev/serial/by-id/` path.
`MotorController.connect()` explicitly opens the port at `115200` baud and asks `VERSION`.
The `VERSION microscope-axes 1.x.y` and `VERSION microscope-axes 2.x.y` replies enable waits for focus completion replies.
Modern focus moves wait for `DONE FOCUS POS` after command acceptance.
Only the exact `ERR UNKNOWN_COMMAND` reply selects the legacy computed wait.
An unknown version or failed handshake refuses the connection.

`focus_move_async()` returns a move ticket so autofocus can sample images during motion.
`wait_focus_done()` waits for completion using that ticket.
`focus_move()` combines these operations.
`objective_move()` waits for command acceptance, while the calling algorithm retains its objective travel estimate.
Stop requests can interrupt a completion wait.
Unknown transport or completion outcomes latch a fault and require an explicit reconnect.
See the [firmware guide](../firmware/legacy-firmware/microscope-motion-v1/README.en.md) for commands, wiring, and firmware limits.

The [motion firmware](../firmware/microscope-motion-v2/README.en.md) adds timer pulses, speed ramps, and sleep outputs on D6 and D7.
It releases idle focus after 30 seconds and sleeps each inactive axis after 120 seconds. The service can release focus earlier after an operation.
Autofocus with this firmware samples settled positions because speed changes during a move. The search is centered on the current focus position.

## Guided turret calibration

Open **Furnace → Microscope → Calibration** and take microscope control. Objective markers use `DICT_4X4_50` and have sides of about `8 mm`: `0` = 5x, `1` = 10x, `2` = 20x, and `3` = 50x.

1. Select **New profile**. Keep the date-based default name or enter another name, then select **Start calibration**. The service releases both motors and checks that they are disabled. All calibration adjustment is by hand.
2. Choose any objective in the page, then turn that lens into its detent by hand. Use Camera3 to check the marker. Select **Record** to save its turret X after checking a short burst of fresh frames. No motor moves.
3. Repeat for all 4 objectives, with 1 X record per lens. A retake replaces only that lens's turret record.
4. Select **Finish calibration**, then **Save & use**. No initial focus-height capture is required.
5. To stop early, select **End session**, then **Save profile**. Use **Load for editing** to resume. **Upload JSON**, **Download**, and **Delete** manage profiles. Uploads must match the format and stay within `2 MiB`. Each accepted upload receives a new profile ID.

To change a saved profile, find it in **Saved profiles** and select **Load for editing**. This loads all its records into the workflow without changing the active profile selection. Select the lens to update, then **Start calibration**. Retake only that lens's X. The other records stay unchanged. Select **Finish calibration**, then **Save & use** to update the same profile and select it for operation. Loading and retaking do not change the saved file until you save. You can also edit the name and save without starting calibration.

New names use the browser's local date. A numbered suffix distinguishes names already in the saved list. You can edit the default name.

The service stores profiles under `/var/lib/mg400/calibration/microscope/turret_profiles`. A ready profile needs all 4 turret X records. The service checks 3 fresh frames for each capture and stores marker corners and a preview. The selected profile persists after restart.

The selected profile must match the configured side camera. Marker X aligns the turret. Autofocus uses the microscope image from the current height. Image coordinates are not a physical height measurement.

Keep the camera position, orientation, focus, and zoom fixed. After changing any of them, repeat all 4 turret records. A profile does not prove mechanical clearance. The operator must check that the mechanism permits the autofocus search and the chosen objective switches.

The format uses `schema_version: 6` and `dictionary: "DICT_4X4_50"`. `captures` stores the 4 turret X records. Each capture has `shape`, `objective_corners`, and `preview_jpeg`. Reference coordinates use a width of `3840` pixels. Both X and Y scale by the image width, so the reference height follows the actual aspect ratio. Older profiles remain readable, uploadable, and editable. Their historical height evidence is preserved but does not control readiness or movement. No new initial-height record is required.

Only a human operator creates, edits, uploads, or deletes turret profiles. An agent can select a saved ready profile and use the commands in **Operation**. Selecting a profile starts no motion.

## Supervised calibration

These commands require a person at an interactive terminal. Both input and output must be TTYs.
Do not run them from an agent, service contract, orchestrator, AI Chemistry Console, or unattended script.
They do not stop other services automatically.
An operator must release conflicting microscope and camera owners before starting them.
Run them with `sudo labctl calibrate`. It runs the tool as UID `1000` with the `MG400_*` settings of the host.

Set `MG400_MICROSCOPE_SERIAL` to the stable controller path.
Calibration selects the main camera with `MG400_TOUPCAM_SERIAL` or `MG400_TOUPCAM_INDEX`, never both.
Their motion also requires the measured `H-06` limits, clearance, and home-switch configuration listed above.
Missing measurements refuse startup. Do not substitute demonstration values.

Calibration acquires the main camera, any required side camera, and exclusive serial access before motion.
Each required camera must supply a valid first frame.
Side capture uses `MG400_CAMERA_DEVICES`, `MG400_CAMERA_MODES`, and `MG400_MICROSCOPE_SIDE_STREAM` to select the physical device and mode.
The supervised adapter opens the stable device directly through `CAP_V4L2` and requires the `uvcvideo` driver.
It retains the same MMAP capture queue until cleanup. An occupied go2rtc capture queue refuses startup.
It never changes the format, reopens the device, or reconnects after capture starts.
This ownership excludes competing capture on that device. It does not exclude unrelated control-only ioctls.

### Reference and motion rules

These rules apply to the interactive command-line calibration tools below. The Console's guided turret calibration uses its own procedure above.
The supervised setup console has separate manual measurement rules below.

The measured limits and clearance use `MICRO 4` coordinates.
At active microstep `m`, the lower limit is `ceil(MIN * m / 4)` and the upper limit is `floor(MAX * m / 4)`.
This inward rounding must leave usable travel. Clearance and requested absolute positions must convert exactly.
The tools refuse fractional or out-of-range coordinates.

Without a home switch, the operator establishes zero at clearance. `SWITCH_FOCUS` must be `0`.
With a configured switch, `FOCUS HOME` establishes the home origin. It never falls back to `FOCUS ZERO`.
The measured limits and clearance must use that same home origin.
Every focus move requires a current reference and measured limits.
Every turret move also requires stationary focus at clearance, except the bounded calibration moves described below.

The first motion requires explicit reference confirmation.
An actual microstep change or focus disable first moves focus to clearance with the current valid reference.
After that event, the tool stops both motors and requests another confirmation:

1. Look at the focus and objectives.
2. Check that focus is at clearance and the objectives are clear of the window.
3. Type `CLEAR` and press Enter within 60 seconds.

Each prompt discards earlier input and requires a new answer.
After confirmation, the tool uses `FOCUS ZERO` or `FOCUS HOME` and sends the converted limits.
Any other answer, end of input, timeout, reset, disconnect, or failed frame starts Stop/Disable cleanup for both motors.
The command then ends with a nonzero status. It cannot retry or restore a reference automatically.
Cleanup errors report failure. They do not prove that hardware stopped.
Cancellation and `SIGINT`, `SIGTERM`, or `SIGHUP` use the same cleanup rule.

### Calibration commands

Display options without opening devices:

```sh
sudo labctl calibrate --help
```

Run calibration commands only under the supervision rules above:

| Command | Operation and default output |
| --- | --- |
| `sudo labctl calibrate reference` | Capture a raw PNG as `objective_reference.png`. It does not home, set zero, or move focus. |
| `sudo labctl calibrate objective` | Run objective calibration and write `objective_calibration.csv`. |
| `sudo labctl calibrate light` | Run light-objective calibration and write `light_objective_calibration.csv`. |

`--reference` selects the private calibration PNG for objective or light calibration. Its default is `objective_reference.png`.
`--output` selects a file beneath `/var/lib/mg400/calibration/microscope`.
Calibration can replace an existing owned private output file. Select another output name to retain the previous result.
A failed or stopped run keeps the existing file and writes its log to `<name>.failed.csv`.
A run that ends with an unstable result writes the file and exits with status `1`.
Reference capture requires terminal and device ownership checks, but does not require motion measurements or a reference confirmation.
It accepts camera dimensions in `[focus]` and still stops and disables motors during cleanup.

`--settings FILE` reads a TOML document.
For calibration, `[focus]` supplies focus settings, `[calibrator]` supplies algorithm options, and `[scan]` supplies scan options.
The tools refuse unknown sections, names, or invalid values.
Defaults preserve the original GUI settings. The accepted names and defaults are in [calibrate.py](../src/microscope/calibrate.py).
Camera dimensions default to `2592x1944`.

### Calibration at working focus

`NUDGE_WINDOW` is the measured turret window in full steps.
`0` keeps the clearance behavior above. Values from `1` through `20` enable bounded moves at working focus.
Other values refuse startup. In the calibration tool, this mode applies only to objective and light calibration. The service uses the same window for `objective_nudge`.

Use the value measured in `H-06` at the window-side focus limit, with every objective in its working position.
The window must preserve the physical margin in both directions for every objective.
Do not estimate this value from calibration data or use another microscope's measurement.

With a positive window, both commands require `--focus-start N` in measured `MICRO 4` coordinates, inside the focus limits:

```sh
sudo labctl calibrate objective --focus-start N
sudo labctl calibrate light --focus-start N
```

Replace `N` with the measured starting focus coordinate.
Before the first `CLEAR`, check focus at clearance and the objective in its working position.
The tool then moves focus to `N` and runs local autofocus once with the `[focus]` settings.
If `N` is nearer than `local_half_range` to a limit, focus moves inward until the local window fits inside the limits.
Light calibration runs a second local autofocus at its coarse microstep. It converts the `[focus]` pulse values from `MICRO 4` to that microstep and moves the window inside the limits in the same way.

Each turret move requires a current reference, measured limits, and stationary focus.
The tool counts commanded turret displacement from the position at the first confirmation, in `1/16` full steps.
The allowed displacement is inclusive, from minus the configured window to plus that window.
Microstep changes and later `CLEAR` answers do not reset this origin.
A move beyond the window stops and disables both motors and ends the command before dispatch.

A microstep change still moves focus to clearance before the reference becomes invalid.
The prompt states the focus return before requesting a new `CLEAR` answer.
After zero or home and converted limits, focus returns to its earlier position at the new microstep.
This return rounds to the nearest pulse and must stay inside the limits.
In this mode only, a calibration request to disable focus uses `STOP FOCUS` and preserves the reference.
Full objective switches still turn the turret only at clearance.

### Supervised setup console

Use this console for the `H-06` clearance, travel-limit, and turret-window measurements:

```sh
sudo labctl calibrate setup
```

Stop the microscope service first. Keep a person at the emergency stop who can see the focus and every objective.
The console requires interactive input and output plus exclusive serial access.
It needs no `H-06` values and opens no camera.
It accepts no `--settings`, `--output`, or `--focus-start` option. It also refuses a custom `--reference`.
It writes no settings file and never sends `FOCUS LIMIT`.

The console uses `MICRO 4`, with focus speed `200` pulses/second and turret speed `40` pulses/second.
The console completes each move before it accepts the next move key.
Press a single key without Enter. The `0` confirmation requires `CLEAR` followed by Enter within 60 seconds.
Enter a fresh key within 300 seconds. Earlier queued input does not authorize another move.

| Key | Action |
| --- | --- |
| `a` / `z` | Focus `+1` / `-1` pulse. |
| `s` / `x` | Focus `+10` / `-10` pulses. |
| `d` / `c` | Focus `+100` / `-100` pulses. |
| `f` / `v` | Focus `+1000` / `-1000` pulses. |
| `j` / `l` | Turret `-1` / `+1` full step. |
| `u` / `o` | Turret `-10` / `+10` full steps. |
| `m` | Mark the current turret count as the display origin. |
| `0` | Request a fresh typed `CLEAR`, then send `FOCUS ZERO`. |
| `q` | Stop and disable both motors, then quit. |

Any key without an action stops both motors, including during a move.
During a move, `q` and end of input stop and quit.
The console discards motion keys, `m`, and `0` pressed during a move.
End of input, refusal, timeout, reset, or disconnect stops and disables both motors and ends the console.
The console prints the focus count and turret displacement from completed actions, during use and at the end.
An interrupted move can leave the current position unknown.
These counts do not measure physical position or prove clearance.
Observe each move and record the measured values separately. The console does not install them.

### Import existing calibration data

The operator runs the import on Olares after reviewing the source data:

```sh
sudo labctl calibration import microscope DIR
```

Replace `DIR` with the data directory from Objective-Control `3a2dad0`.
The importer selects `objective_views/`, `side_camera_images/`, `objective_reference.png`, and root-level CSV files.
It copies directory contents, refuses symbolic links and unsafe selected files, and lists each copied path.
It refuses existing destinations instead of overwriting them.
Destination directories use owner `1000:1000` and mode `0750`. Files use owner `1000:1000` and mode `0640`.
Completed copies remain if a later copy fails. Inspect them before another attempt.
The importer opens no devices. Run the import on Olares.

## Offline checks

Run the microscope tests with simulated serial transport, generated images, and temporary data directories:

```sh
uv run pytest -q tests/test_microscope_*.py
```

These tests do not connect lab motors, open native cameras, or send commands to lab hardware.
Passing them does not establish physical travel limits, safe clearance, or real camera bandwidth.
