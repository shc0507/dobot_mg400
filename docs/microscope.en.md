[中文](microscope.md)

# Microscope service and algorithms

The `microscope` package provides autofocus, encoder-based objective switching, calibration profiles, and microscope capture on Linux.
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
Start the microscope with `labctl start microscope`. The service uses the Toupcam for images and the AS5600 encoder for turret positions.
Use `labctl logs microscope` to inspect failures and `labctl stop microscope` to stop the service.
The unit permits cleanup to finish without a systemd stop timeout. A cleanup error requires inspection before restart.
An operator must complete `H-21` before routine hardware use.

## Contract service

Display service options without opening devices, or start the simulator:

```sh
uv run python -m microscope --help
uv run python -m microscope --demo --bind 127.0.0.1 --port 8770
```

Demo mode uses simulated encoder motors and generated microscope frames.
It uses synthetic focus limits and clearance. These values do not establish safe settings for hardware.
It keeps calibration, snapshots, and recordings in a private temporary directory and deletes that directory when it closes. It does not read or write the host data directories under `/var/lib/mg400`.
The service opens its devices only when it starts. Invalid configuration exits with status `2`, and systemd does not restart the service.
A device or serving failure exits with status `1`, and systemd restarts the service after 10 s. Each start resets the controller board.
On `SIGINT`, `SIGTERM`, or `SIGHUP`, it cancels work, stops and disables the motors, closes devices, and exits.
Cleanup failures produce a nonzero exit status.

| Setting | Configuration |
| --- | --- |
| `MG400_MICROSCOPE_SERIAL` | The controller's stable `/dev/serial/by-id/` path. |
| `MG400_TOUPCAM_SERIAL` | Optional camera serial. Set this or the index, never both. |
| `MG400_TOUPCAM_INDEX` | Optional nonnegative camera index. With both selectors empty, the index is `0`. |

Objective IDs: `0` = 5x, `1` = 10x, `2` = 20x, `3` = 50x.

Encoder operation requires microscope-motion-v3 firmware.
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
| `GET /api/state` | Focus position and reference, limits, objective ID, turret offset, selected profile, turret encoder reference, motor power, cameras, faults, and command result. |
| `GET /api/camera/microscope/settings` | Read current exposure and gain, hardware ranges, supported controls, and errors without acquiring control. |
| `GET /api/events` | Service event history. |
| `GET /api/turret-calibration` | Manual calibration session, draft, saved profiles, and selection. |
| `POST /api/turret-calibration/<action>` | `begin`, `zero`, `record`, `finish`, `cancel`, `save`, `load`, `select`, `delete`, or `upload`, with microscope control. Calibration does not drive motors. |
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
`autofocus_sequence` runs 5x → 10x → 20x → 50x and stops on failure. It has no parameters and requires an encoder-identified 5x objective before movement. Autofocus starts at the current height. `snapshot` accepts an optional `path`.
Objective selection, nudges, and lens-specific autofocus require a complete schema-7 encoder profile and a current turret zero. Manual `focus_move` keeps its relative pulse limits and requires no encoder profile.
Read the matching `last_command` result before another action. `select_objective` accepts any lens in any order and keeps focus at its current height. It sends `OBJ GOTO` with the saved shaft rotation and waits for measured completion. Movement does not wrap across the unused gap between 50x and 5x.

The Uno reads the AS5600 on A4/SDA and A5/SCL while the motors are released as well as during movement. A restart invalidates the accumulated rotation reference. `turret_encoder` reports `boot_id`, `reference_revision`, `referenced`, current and target rotations, health, and sample age. Align 5x manually and set its zero after restart. This does not change saved lens positions.

The Console and autofocus recognize a stationary lens within ±100 accumulated encoder counts of its saved position. If more than 1 lens matches, the objective is unknown. Selecting the lens again uses the firmware positioning tolerance of ±5 counts at quarter stepping.

The firmware retries isolated encoder-read glitches. It stops objective pulses if fresh feedback is absent beyond its configured grace period. Invalid magnet feedback and lost reference are explicit faults. The service does not replay an unknown movement outcome.

`objective_nudge` retains `steps` values `-10`, `-1`, `1`, and `10`, in full motor steps. The service converts these to an encoder target at 200 full steps per shaft rotation. The existing `NUDGE_WINDOW` limits cumulative nudges. `objective_offset_steps` reports this relative adjustment and becomes unknown after a failed or interrupted turn. Selecting a lens restores its saved encoder target, including when that lens was manually moved away.

Focus moves and autofocus use a fresh relative pulse reference. Autofocus starts at the current height that the operator prepares. It requires no initial-height record.
Autofocus uses microscope-image sharpness. Each objective has its own configurable search half-range in quarter-step pulses. Defaults are `5000` for 5x, 10x and 20x, and `3000` for 50x. Saved settings override these defaults. Neither the search range nor the cumulative travel budget proves a physical travel range.
Autofocus fails when the focus scores are flat or the best score is at a window edge that is not a focus limit.
During a recording, autofocus does not change stabilization.
Snapshot creates a new PNG under the run root. It refuses an existing destination with HTTP 400 before dispatch.
The snapshot's `captured_at` uses host wall time for both live and simulated microscope frames.
This timestamp does not measure sensor exposure time.

## Focus reference and control handoff

The Console uses 4 turret encoder positions. It has no **Set focus zero** or rough-position button.
The operator prepares the current height. Autofocus uses image sharpness within the selected lens's range.
Select objectives directly in any order. Run **Autofocus** separately when needed. The operator is responsible for physical clearance and selection order.
The optional combined sequence starts at the current 5x height and verifies autofocus before each next objective. It keeps focus powered between objectives and checks the final lens again after releasing focus. Failure or Stop prevents further steps.
Focus pulse counts are relative measurements. The gears can slip, and the released focus motor does not hold position.
The service checks the current encoder reference before objective movement. `focus_reference: "relative_command"` means the pulse position belongs to the current command, not an absolute physical coordinate.
The manual budget defaults to `20000` quarter-step pulses. It must be an integer from `1` to `2147483647`. Choose a value suitable for the mechanism. The service saves it in `/var/lib/mg400/calibration/microscope/focus-travel-limit.json`.
Each autofocus half-range accepts integers from `4` to `1000000`. The service saves all ranges in `/var/lib/mg400/calibration/microscope/autofocus-settings.json`. An older file with only the 5x setting keeps that value and uses the defaults for the other lenses. A single autofocus command has a cumulative budget of `16` times its half-range, with no additional positioning budget. The combined budget is `16` times the sum of the 4 half-ranges, with no additional positioning budget. Each command freezes its settings when accepted. The service does not silently shrink the search to the manual budget.

After work, release control through `POST /api/release` before another client acquires control.
Release does not extend the lease. A later operation must check the current reference again.

Successful motion releases focus and clears its internal pulse reference. Autofocus success also requires a final sharpness check after release. The next objective move uses fresh encoder readings.
Explicit stop, lease expiry, firmware reset, and focus-reference changes also invalidate the pulse reference.
The service checks each requested focus move against the active firmware bounds before sending its movement pulses.
A command can pass admission with HTTP `202`, then fail an image or travel check in its worker. Read `last_command.result` and `last_command.message`.
Accepted visual commands that fail request Stop/Disable cleanup and clear the reference. Failure to identify an objective does not preserve that reference.
A request rejected during admission starts no command. For example, a missing ready profile or a known out-of-range turret nudge returns HTTP `409`.
A refused or failed camera-only command (snapshot, recording, stabilization, camera settings, white balance) does not stop the motors, change the reference, or lock the service.
If an idle status read fails, the service retries on the open serial connection.
It checks `VERSION` before requesting a fresh `STATUS`. It never repeats a move.
If the encoder goes offline, the Arduino continues to check it.
When readings resume, check the 5x reference. If the reference is lost, align 5x by hand and select **Set 5x zero**.

Unknown command or stop outcomes latch a fault and lock ordinary commands.
Stop remains available, but successful stop does not clear that fault.
`stop_recording` and `record_with_sequence` with `enabled: false` also remain available.
After resolving the cause, reconnect through a controlled service restart and check the selected profile and current camera view.
Never retry unknown motion automatically or establish a reference from a cached position.

## AI Chemistry Console operation

The microscope service has no web page. Operate the microscope in the Furnace workspace of the AI Chemistry Console:

1. On the microscope card, select **Take control**. If another client holds the lease, the console cannot get control. It does not take over automation control.
2. Open **Operation**. Read the selected profile, autofocus status, and motor power state.
3. Choose a complete saved profile in **Lens calibration** beside the objective buttons. The 5x, 10x, 20x and 50x buttons use the recorded motor shaft rotations. The selection persists after a service restart. Buttons show the objective magnifications from `id.names` of `select_objective` in `GET /api/describe`. An objective without a name shows its ID.
4. At working focus, open **Turret** and use **−10**, **−1**, **+1**, or **+10** to turn the turret in full steps. The text beside them shows the turret offset and its limit.
5. Use **Autofocus** for the current lens. It uses the configured half-range and the service's `local` mode. It starts at the current height for every lens. To run the full order automatically, seat 5x, then select **Focus 5× → 50×**.
6. Enter a pulse count between **−** and **+**, then use **−** or **+** to jog within the limits.
7. Open **Recording** and use **Save snapshot** to save a snapshot.

After switching between 5×, 20×, and 50×, use **Lens offset** in **Operation** to bring the same feature back toward the center.
Keep microscope control and select **Take stage control**. Choose a complete [Lens Offsets profile](sample-search.en.md) and the **Lens change** direction.
Check the signed X/Y shifts in rotations. Select **Apply offset** once per change.
Each application adds the shift to the current encoder position and moves Y, then X. The objective, focus, and Insert stay unchanged. Use **Stop stage** to interrupt the move.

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
Long inactivity puts the drivers to sleep. See [motor firmware](../firmware/microscope-motion-v3/README.en.md).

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
| `GET /api/camera/microscope/mjpeg` | The service sends new MJPEG frames at the camera frame rate. It reduces each image by an integer factor to fit within `1296x972`. It crops the width and height to multiples of 8. A `2592x1944` frame becomes `1296x968`. |
| `GET /api/camera/microscope/full.mjpeg` | Native-size MJPEG for compressed video, at up to 15 fps. The configured frame size is `2592x1944`. It reads the existing camera owner without resizing or cropping. |
| `GET /api/camera/microscope/diagnostics` | Read-only camera timing and SDK settings. It takes no query parameters and does not acquire control or change camera settings. |
| `GET /api/camera/microscope/frame.jpg` | One JPEG at the full camera size, or `204` when no newer frame is available. |
| `GET /api/camera/microscope/still.png` | The latest frame as a lossless PNG at full size, or `204` when no frame is available. It takes no query parameters. |

Diagnostics report exposure, gain, camera speed, SDK frame rate, acquisition counts, and processing time. Unsupported readings remain unknown with an error description. Read this route when diagnosing performance; normal dashboard state polling does not query the SDK. The preview limit is a ceiling, not a guaranteed camera frame rate. Encoding time counts within its frame interval.

Use `labctl microscope frame microscope [--png] [--out PATH]` to save a frame. The default format is JPEG.
Preview requests accept an optional nonnegative `after_id` cursor.
Each JPEG carries `X-Frame-Id` and `X-Captured-At` headers. The timestamp uses host wall time.
Do not compare timestamps across cameras or treat them as sensor exposure times.
All viewers of an MJPEG view share 1 JPEG encode of each frame.
go2rtc reads `/api/camera/microscope/full.mjpeg` over HTTP for both Consoles. It encodes H.264 at up to 3 Mbit/s and, with NVENC, H.265 at up to 2 Mbit/s. The reduced `/api/camera/microscope/mjpeg` fallback remains unchanged. The video frame-rate limit does not change full-resolution capture, autofocus, or recording. See [Cameras](olares.en.md#cameras).
At most 4 MJPEG responses can remain open. Extra streams return `503`. Close another preview before reconnecting.
This limit leaves workers available for control requests, but does not guarantee a stop response time.
Preview reads do not acquire or renew control. During shutdown, the service waits for accepted reads to finish before it closes the camera.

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

To show the furnace temperature on a recorded video, run `uv run python scripts/recording_overlay.py <run-directory> --out <file>.mp4`.
The script draws PV and SV from `video.timestamps.csv` in the lower-left corner of each frame and writes 1 new MP4. It refuses an existing output file and does not change the files of the run directory.
`--minutes` sets the curve window (default 30). `--speed` multiplies the playback rate. The run directory must be readable by the user that runs the script; otherwise use a copy or the archive copy.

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
| `microscope.aruco_locator.Locator` | Measure marker displacement in historical images. |
| `microscope.encoder_control.EncoderTurretMixin` | Position an objective using the AS5600 reference and saved shaft rotations. |
| `microscope.aruco_switch.ArucoObjectiveSwitcher` | Historical camera-guided algorithm, not used by the v3 service. |
| `microscope.objective_calibration.ObjectiveCalibrator` | Calibrate objective motion against an image displacement map. |
| `microscope.light_calibration.LightObjectiveCalibrator` | Align a known reference view with a short scan and autofocus. |
| `microscope.motors.MotorController` | Manage explicit serial connections and command replies. |
| `cameras.usb.enumerate_usb_cameras` | List Linux camera metadata and stable device paths without opening capture. |

Image displacement, commanded motor travel, and firmware position are separate values.
A marker reference does not prove mechanical seating or clearance.
The caller must handle cancellation, close camera connections, and stop or disable motors when work ends.

## Calibration and run files

| Directory | Contents |
| --- | --- |
| `/var/lib/mg400/calibration/microscope` | Turret encoder profiles, calibration CSV files, and reference images. |
| `/var/lib/mg400/runs` | Autofocus curves, objective-switch logs, and image analysis outputs. |

Use `microscope.paths.calibration_path()` for calibration paths and `microscope.paths.run_path()` for run paths.
Relative paths resolve under the corresponding root.
Absolute output paths must remain inside that root.
The roots must be absolute and must not contain parent traversal.
Resolving a path creates no files.

The v3 service uses encoder profiles in `turret_profiles/`. Removing the side camera does not change these profiles.
For offline analysis, the legacy locator reads the files in `microscope.aruco_locator.REFERENCES` from `side_camera_images/` under the calibration root.
The images must match the expected dimensions and marker IDs.
Historical CSV files and images are not included with the package.

Output helpers create directories with mode `0750` and files with mode `0640`.
The process umask can make these modes more restrictive.
Existing output directories and files must belong to the current user and retain private permissions.
Writers reject parent traversal, symbolic links, and files with multiple hard links.
Do not substitute repository paths or shared public directories for the configured roots.

## Motor compatibility

Set `MG400_MICROSCOPE_SERIAL` to the Uno's stable `/dev/serial/by-id/` path. The service opens it at `115200` baud and queries `VERSION`. Encoder positioning requires `VERSION microscope-axes 3.x.y`. The protocol parser retains old focus-protocol support, but old firmware cannot perform the new encoder calibration or positioning.

`OBJ ZERO` establishes the manually aligned 5x origin. `OBJ GOTO <rotations>` requests a signed absolute shaft position. `OBJ_REF` status reports boot identity, zero revision, raw angle, accumulated counts, health and target. The controller waits for measured objective completion. Stop can interrupt completion waits; an unknown result requires explicit recovery, not command replay.

Focus retains the existing relative pulse protocol, timer-driven pulses, speed ramps, D6/D7 sleep outputs, 30-second focus release and 120-second inactive-axis sleep. Autofocus samples settled positions from the current height. See the [v3 firmware guide](../firmware/microscope-motion-v3/README.en.md) for wiring, commands, timing and manual upload. V2 remains under `firmware/legacy-firmware/microscope-motion-v2/`.

The Python helpers retain `focus_move_async()`, `wait_focus_done()`, and `focus_move()`. Modern focus commands wait for `DONE FOCUS POS`; only the exact legacy `ERR UNKNOWN_COMMAND` version response selects a computed wait.

## Guided turret calibration

Open **Furnace → Microscope → Calibration** and take microscope control.

1. Select **New profile** and keep or edit the date-based name. Select **Start calibration**. Both motors remain released.
2. Turn to 5x by hand. Select **Set 5x zero** to reset the encoder rotation count and record 5x.
3. Turn by hand to 10x, 20x and 50x in order. Record each position once. The service reads shaft rotations and sends no movement or image-capture command.
4. Select **Finish calibration**, then **Save & use**. Load a saved profile to edit it. Incomplete drafts remain saveable. The list supports selection, upload, download and deletion.

JSON uploads must match schema 7 and stay within `2 MiB`. Each upload receives a new profile ID.

After an Arduino restart, align 5x by hand and use **Set 5x zero** in Operation. This restores the live reference without rewriting the saved profile. A zero change during an operation invalidates that operation's reference.

Profiles live in `/var/lib/mg400/calibration/microscope/turret_profiles`. Schema 7 stores `positions` for IDs `0`, `1`, `2`, and `3`, with measured `rotations` and recording evidence. The `simulated` flag distinguishes preview profiles from hardware measurements; a live service cannot select a simulated profile. 5x is zero; the remaining positions follow one signed, non-wrapping sequence. No side-camera images, marker coordinates or focus-height records are required.

The migration deletes only retired side-camera turret profiles and their embedded calibration images. Sample Search XY and Lens Offsets profiles are preserved. Their old turret-profile bindings remain recorded and are not silently relabelled. A profile bound to the deleted turret profile can show a compatibility mismatch.

Stop profile writers before using `scripts/remove_legacy_turret_profiles.py --profiles-dir <turret_profiles-directory>`. It previews the exact legacy files and embedded image count. Add `--apply` to delete those files. It preserves encoder profiles and other directories, and refuses unknown or linked files. No cleanup runs automatically at service startup.

Only a human creates, records, edits, uploads, deletes or zeroes turret calibration. Agents can select saved ready profiles and use the published Operation commands. The human remains responsible for mechanical clearance. Autofocus starts at the current prepared height.

## Supervised calibration

The following tools use microscope images for the legacy calibration procedure. They do not create v3 encoder profiles. For the v3 controller, use the guided turret calibration above.

These commands require a person at an interactive terminal. Both input and output must be TTYs.
Do not run them from an agent, service contract, orchestrator, AI Chemistry Console, or unattended script.
They do not stop other services automatically.
An operator must release conflicting microscope and camera owners before starting them.
Run them with `sudo labctl calibrate`. It runs the tool as UID `1000` with the `MG400_*` settings of the host.

Set `MG400_MICROSCOPE_SERIAL` to the stable controller path.
Calibration selects the main camera with `MG400_TOUPCAM_SERIAL` or `MG400_TOUPCAM_INDEX`, never both.
Their motion also requires the measured `H-06` limits, clearance, and home-switch configuration listed above.
Missing measurements refuse startup. Do not substitute demonstration values.

Before motion, the calibration tool must receive a valid first frame from the microscope camera. It must also obtain exclusive serial access.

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
