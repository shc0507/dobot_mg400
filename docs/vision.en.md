[中文](vision.md)

# Vision service

YOLO detects unlabeled chips and the robotic arm in camera frames.
Chip identity comes from its slot and run record. QR and Micro QR readers remain available for labels on the wafer side.
Camera calibration uses ArUco markers on the arm and tray, independently of chip detection.
go2rtc owns the cameras. The vision service reads its JPEG endpoint and does not open a camera device.
Model loading and inference start only when the service starts or receives a request.

## Runtime and startup

The live service requires the `vision` and `vision-gpu` dependency groups and verified local model weights.
Use the runtime described in [Vision runtime and GPU use](adr/0006-vision-runtime.en.md).
The service never downloads a model during prediction.
Before it loads Ultralytics, the service sets `YOLO_OFFLINE=1`. Ultralytics then sends no usage events or error reports and runs no package update checks, whatever its `settings.json` says.
Deployment remains a separate procedure in [Host deployment](deploy.en.md).

For an offline demo from the repository root:

```sh
uv sync
uv run python -m vision --demo
```

Demo mode reads `tests/fixtures/vision/scene.ppm` and `tests/fixtures/vision/detections.json`.
Demo cameras 1, 2, and 4 use the same image and detections.
The demo uses the real QR reader and a fake localizer. It does not import torch or access cameras.
Demo results do not validate the live model or camera geometry.
Demo cameras have no stable port path. `calibrate_camera`, `check_calibration`, and `observe_slots` return 400, and `read_markers` returns `camera_device=null`.
The demo service reports `connected=true` from startup.

Startup loads the model and performs 1 warm-up prediction on a synthetic image.
It does not request a camera frame for warm-up.
GPU memory configuration runs before model loading.
The service then starts a lease poller, which checks expiry even without HTTP requests.
Importing modules or constructing a service starts no threads, loads no model, and reads no frames.
Failed or cancelled startup closes the service instance. Create a new instance before another startup attempt.

## Settings

Command-line options override environment settings. Empty environment values use their defaults.

| Setting | Option | Default and meaning |
| --- | --- | --- |
| None | `--bind` | `127.0.0.1` |
| None | `--port` | `8771`. Range `1` to `65535` |
| None | `--base-path` | `/`. Prefix for all routes |
| `MG400_VISION_WEIGHTS` | `--weights` | `/var/lib/mg400/models/chip-arm-yolo26s-seg-v1.pt` |
| `MG400_VISION_DEVICE` | `--device` | `cuda` when available, otherwise `cpu`. Explicit `cuda:N` selects a device |
| `MG400_VISION_GPU_FRACTION` | `--gpu-fraction` | `0.15`. Finite value greater than 0 and at most 1 |
| `MG400_VISION_FRAME_TIMEOUT` | `--frame-timeout` | `2` seconds for each HTTP socket operation and the body-read deadline. Finite and greater than 0 |
| None | `--demo` | Use offline fixtures without the detector runtime |
| `MG400_VISION_CALIBRATION_DIR` | None | `/var/lib/mg400/calibration/cameras`. Camera-model directory |
| `MG400_VISION_TAG_HEIGHT_MM` | None | `100`. Nominal arm-tag height above the flange, in mm. Must be greater than 0 and at most 1000 |
| `MG400_VISION_CALIBRATION_RMS_MM` | None | `1`. Calibration acceptance limit, in mm RMS. Must be greater than 0 and at most 1 |
| `MG400_VISION_CACHE_DIR` | None | `/var/lib/mg400/vision/yolo`. Used as the Ultralytics `YOLO_CONFIG_DIR` |

The wrist camera has weights of its own: `/var/lib/mg400/models/chip-wrist-yolo26s-seg-v2.pt`, with a 1280x1280 model input.
When a wrist camera is configured and this file is there, startup also loads it, and `detect` uses it for the wrist camera.
Without the file, `detect` uses the main weights for all cameras. The `weights` field of a `detect` result shows the file that the service used.
The file is the `vision-wrist-weights` asset. To install it, run `install.py --fetch-assets` (see [External assets](deploy.en.md#external-assets)).

The nominal tag-to-tip distance is the nominal tag height plus `tool_dz_mm`.
The service checks no token, `Host`, or `Origin`. The VPN is the access boundary.
Invalid configuration exits with status 2, and systemd does not restart the service. A model load, camera or serving failure exits with status 1, and systemd restarts the service after 3 s.

For CUDA, the service calls `torch.cuda.set_per_process_memory_fraction` before loading the localizer.
The fraction limits PyTorch allocations for this process. Other CUDA allocations can use additional memory.
An explicitly requested but unavailable CUDA device fails startup.
The service does not silently change an explicit CUDA request to CPU.

## Frame sources and coordinates

Live cameras keep their slot numbers. Stage uses 1, Insert rail uses 2, Crucible uses 4, and Wrist uses 5. Slot 3 is retired.
The service uses the same `MG400_CAMERA_DEVICES` and `MG400_CAMERA_MODES` settings as the installer and preview.
See [Cameras](olares.en.md#cameras) for allowed modes and defaults. Empty device settings disable live frame commands.
The command schema lists only configured camera numbers. The service rejects unconfigured numbers before requesting a frame.
The live source uses this fixed endpoint, replacing `N` with the camera number:

```text
http://127.0.0.1:1984/api/frame.jpeg?src=cameraN
```

The source bypasses environment proxies and refuses redirects.
It checks elapsed body-read time before and after each read.
A socket read already in progress can continue until its socket timeout before the service checks the body deadline again.
Connection, response-header, and HTTP transfer-framing reads use the socket timeout, without a separate total deadline.
The source accepts frames of at most 8 MiB and 16,000,000 pixels.
The decoder checks JPEG data, applies EXIF orientation, and produces RGB pixels.
The resulting dimensions must equal the configured capture mode. A mismatch fails without resizing.
`vision.frames.still(camera)` and service reads request 1 frame from this same go2rtc stream.
They do not change capture mode or start a separate device capture.
Source failures return 503. Requests do not retry automatically.

Results report `coordinate_system` as `oriented_original_image_pixels`.
Detection fields such as `xyxy`, `center_xy`, `polygon`, and `size_px` refer to that image.
`angle_deg` follows the localizer's OpenCV rectangle convention.
QR results contain `corners_px`, `center_px`, and `bounds_px` in full-frame coordinates.
An unreadable label has `decoded=false`. Its text is not a verified identity.

For a valid camera model, detections and QR labels include `robot_mm` with `x` and `y` at their center.
The service undistorts the pixel and intersects its ray with the stored horizontal tray plane.
`calibrated_cameras` identifies cameras with valid loaded models. Missing calibration produces `calibrated=false` and no `robot_mm`.
A camera-port or image-size change invalidates the calibration. The service does not reuse another port's file or resize a model.
An image-size mismatch fails the operation without publishing robot coordinates.
Robot motion targets still require a validated calibration on the applicable plane and the normal motion guards.

## Routes and commands

Routes are relative to `--base-path` and use the [service contract](adr/0001-instrument-service-contract.en.md).
Only 1 operation runs at a time, including detection, QR reading, marker reading, calibration, drift checks, and slot observations.
A command that overlaps another command returns 409. The service does not queue extra commands.
A read route waits for the running operation and does not make the service busy. A command that arrives during a read waits for the read.

| Read route | Result |
| --- | --- |
| `GET api/detect?camera=N` | Fresh frame detection as JSON |
| `GET api/labels?camera=N` | Fresh full-frame QR and Micro QR results as JSON |
| `GET api/annotated.jpg?camera=N` | Fresh detection rendered as JPEG |
| `GET api/state` | Model, device, connection, busy state, fault, lease, and latest result summary |
| `GET api/describe` | Contract version and command parameter descriptions |
| `GET api/events?since=0` | Service events, also written to the journal |
| `GET api/results/<job_id>?instance=...` | Result for the specified service process and job, without starting inference |

Read routes need no lease and no request headers.
Supply `camera` exactly once and no other query parameter on the 3 inference routes.
Responses use `Cache-Control: no-store`.
Each request body must fit within 16 KiB.

Commands require `Content-Type: application/json`, `X-MG400-Client`, and a control lease acquired through `POST api/heartbeat`.
The lease lasts 3 seconds. While a command runs, the client must renew it through `POST api/renew`.
Release the lease through `POST api/release`. A release by the holder cancels its running command.
Send commands to `POST api/command`:

```json
{"action":"detect","camera":1}
```

```json
{"action":"read_labels","camera":1,"region":[10,20,80,60]}
```

`region` is optional. It contains integer pixel bounds `[x0,y0,x1,y1]`, with exclusive right and bottom edges.
Bounds must increase, be nonnegative, and fit inside the frame.
Returned label coordinates include the crop offset and refer to the full image.

Calibration uses 3 leased commands:

| Command | Parameters and result |
| --- | --- |
| `read_markers` | `camera`. Returns `markers` with `id`, `center_px`, and `corners_px`, plus `camera`, `calibrated=false`, `coordinate_system`, `image_size`, `camera_device`, `frame_sha256`, and `read_at`. `camera_device` is `null` when the camera has no stable port path. For the wrist camera, the optional `flange_mm` (the flange pose `[x, y, z, r]`) and `touch_z_mm` add `robot_mm` to each marker: the arm x and y of the marker center, for markers on 1 level surface. `detect` accepts the same 2 parameters. The result then has `calibrated=true`. See [Wrist camera calibration](#wrist-camera-calibration). |
| `calibrate_camera` | `camera`, `tag_points`, `tag_pixels`, `tray_points`, `tray_pixels`, `image_size`, `scan_r_deg`, and `tool_dz_mm`. Fits and stores the model through the owned lease. Returns `camera`, `calibrated=true`, and the stored model as `calibration`. |
| `check_calibration` | `camera`, `flange_mm`, and optional `limit_px`. Returns the marker 4 check from the same frame. |

`tag_points` contains 24 uncorrected flange XYZ rows. `tag_pixels` contains their 24 pixel XY rows.
The fitter applies the nominal tag height to these grid points.
`scan_r_deg` is the flange R of all 24 grid points, in degrees.
`tool_dz_mm` is the measured tool Z offset from the tool file, in millimeters. The nominal tag height plus `tool_dz_mm` must be greater than 0 and at most 1000 mm.
`tray_points` contains 2 to 4 rows with transformed fingertip XY and original contact flange Z.
The skill rotates the configured tool XY offset by each recorded R, then adds it to the reference flange XY.
It preserves flange Z for the unknown-distance fit, without applying the tool Z offset.
`tray_pixels` contains the matching pixel XY rows.
`image_size` is `[width, height]`.
Use the guarded calibration skill below to collect these arrays. Do not convert historical contact data into robot move commands.

A command returns 202 and `command_id` before completion.
Read `state.last_command` for `result`, `message`, and `finished_at`.
A successful command includes full JSON metadata in `last_command.output`.
Metadata must contain finite JSON values and fit within 256 KiB when encoded as compact ASCII JSON.
Invalid or oversized metadata fails with 503 and is not published.
Failed or stopped commands have `output=null`.
`last_result` holds `instance`, `job_id`, `camera`, `action`, `count`, and `finished_at` of the latest successful operation.
A live service reports `connected=false` until its first successful frame operation.
Each failed command sets `fault`. The next successful command or read clears it. Only a command failure with 503 sets `connected` to `false`. A failed read returns its error and changes no state.
While `fault` is set, the calibration skill and the drift check refuse to run. First complete 1 successful read, for example `GET api/detect`.

### Final events and result lookup

`state.instance` identifies the current service process and matches `instance` in events and results. A service restart changes this value. Identify a job by `(instance, job_id)`. For asynchronous commands, `job_id` equals the response `command_id`.

Each accepted job, including inference reads, generates exactly 1 final event after completion and the cancellation decision. Event `result` and `status` both contain `ok`, `failed` or `stopped`. Cancelled jobs publish no successful result. Event fields also include `instance`, `job_id`, `source`, `action`, `camera` and `finished_at`, without images or full detection arrays. `source` is `vision`. `finished_at` records job completion in Unix seconds, and `observed_at` is `null` when capture time is unknown.

Result lookup requires exactly 1 `instance` query parameter and accepts no other query parameters. It requires no lease. Responses are:

| HTTP status | Lookup result |
| --- | --- |
| 200 | `available=true`, with `status` equal to `ok`, `failed` or `stopped`. Successful results contain `output`. Failed or stopped results have `output=null`. |
| 202 | `available=false`, `status=pending`, `reason=pending`. |
| 404 | `available=false`, `status=unavailable`, `reason=not_found`. |
| 410 | `available=false`, `status=unavailable`. Expiration or eviction gives `reason=expired_or_evicted`. A process mismatch gives `reason=restarted`. |

The cache retains at most 100 results for at most 600 s each, with at most 8 MiB of compact ASCII JSON records. It retains no images. If a result is missing, lookup never substitutes the latest result from another job. In unavailable responses, `instance` identifies the current process and `requested_instance` preserves the query value.

## Camera-to-robot calibration

Recalibrate after moving a camera, changing its USB port, changing capture dimensions, or changing the arm-tag or tray geometry.
An operator must prepare trusted references and taught stations before calibration.
Review the change and complete the applicable hardware gates before deployment or a real scan.
Software checks and rehearsal do not validate physical clearance or camera geometry.

### Prepare references and safe entry

The arm tag uses `DICT_4X4_50` ID `4` on the J4 axis.
Tray references use distinct IDs from `0`, `1`, `2`, and `7` in the same dictionary.
Configure 2 to 4 measured tray references in a private TOML file.
The orchestrator reads `/var/lib/mg400/calibration/cameras/references.toml`. When `MG400_CAMERA_CALIBRATION_REFERENCES` is set, it reads that path instead.
The file must be trusted, without links, and at most 4 KiB.

This is a template, not measured coordinates. Replace `X`, `Y`, `Z`, and `R` with operator-recorded flange values:

```text
[[references]]
id = 1
flange_mm = [X, Y, Z, R]
```

XYZ values use millimetres. R uses degrees.
The reference contacts in `references.toml` remain calibration data, even when a contact lies outside the current automatic motion limits.
The routine never moves to those contact poses.

Teach 2 grid-corner stations with distinct X and Y, the same R, and the same explicit zone.
Configure that zone with owner `robot`.
Stations describe the fingertip. The skill converts them to flange poses through the existing tool definition.
Choose 2 reachable flange heights at least 40 mm apart.
Existing workspace, joint, path, feedback, and control checks remain in force.

Before the scan, reach the first corner at the lower flange height through an approved operator or taught route.
The robot must already be enabled, idle, freshly observed, and owned by the run at that pose.
The calibration skill does not enable the robot, enter the zone from another pose, or recover a stopped run automatically.

The scan requires the vision service to report `connected=true`. A live service initially reports `connected=false`.
A successful frame operation for the selected camera, for example `GET api/detect?camera=N`, sets `connected=true`.
The scan refuses unknown vision health. It does not silently issue a preview request or move to establish health.

### Run the guarded scan

The typed recipe skill takes scalar parameters:

```text
vision.calibrate(camera: int, corner_a: str, corner_b: str,
                 low_flange_z_mm: float, high_flange_z_mm: float)
```

`camera` selects a configured camera. `corner_a` and `corner_b` name the taught stations.
The routine samples a 3-row by 4-column grid at both heights, for 24 tag points.
At each point, a stationarity guard remains active while the service reads 5 sequential ArUco frames.
The guard requires flange XYZ within 0.1 mm and R within 0.1 degrees of the expected pose.
The routine uses the median marker center. Missing or ambiguous required markers abort the scan.

Each sample must have a different RGB SHA256 from the other samples at that point. The first frame of a point must also differ from the last frame of the previous point.
This rejects identical image content. It does not prove sensor freshness.
go2rtc supplies neither a capture timestamp nor a sensor frame ID. `read_at` is the service read time.
Camera path and image size must remain unchanged throughout acquisition.

The skill reads the visible tray markers after the grid, while the robot remains stationary.
It submits the collected points in 1 request and accepts only the exact owned command receipt.
Loss of control, cancellation, or an unknown outcome causes no retry or authority reacquisition.
The run stores the accepted calibration as an artifact.

The routine ends inside the calibration zone. Completion does not prove departure.
Zone occupancy remains until a later explicit departure or supervised recovery establishes clearance.

### Offline calibration rehearsal

The public rehearsal CLI `labctl rehearse` (see [orchestrator](orchestrator.en.md)) and demo registry use owned synthetic robot and vision services from the same rehearsal pool.
The synthetic camera follows that robot and renders ArUco images for camera `1` at `1920x1080`.
They generate their own synthetic reference data and do not read the host reference file or camera-model files.
Rehearsal opens no camera device or native capture.

Use the synthetic tool offset `[0, 0, 146]` and prepare the grid in flange coordinates:

| Parameter | Synthetic value |
| --- | --- |
| X range | 200 to 260 mm |
| Y range | 0 to 40 mm |
| Lower and upper Z | 50 and 90 mm |
| R | 0 degrees |

Define the corresponding fingertip corner stations with this tool offset and the same explicit `robot`-owned zone.
Earlier recipe steps must enable the synthetic robot and reach the first lower corner before the scan.
The calibration skill does not silently enable the robot or acquire extra authority.
A successful rehearsal validates the software flow, not hardware reachability, measured camera geometry, or physical clearance.

### Fit, acceptance, and limits

The fitter starts with normalized direct linear transform (DLT) and RANSAC at a 2-pixel threshold.
At least 12 of the 18 training tag points must be inliers.
It uses `cv2.calibrateCamera` with `CALIB_USE_INTRINSIC_GUESS` and radial `k1` and `k2` only.
The remaining 6 tag points never participate in fitting.

The joint fit also uses the tray references to recover `D`, the vertical tag-to-tip distance.
Its nominal value is the nominal tag height plus `tool_dz_mm`, with a fixed permitted difference of 10 mm.
After a tool change, write the measured offset first, then calibrate.
The nominal tag height above the flange defaults to 100 mm.
The fit reports `distance_mm` and separate `rms_mm.held_out` and `rms_mm.tray` values.

RMS is the root mean square of horizontal position errors.
Held-out tag RMS measures unused tag points. Tray RMS is a fitted-reference residual, not an independent holdout result.
Each error uses that point's own height. Both RMS values must meet the configured limit, at most 1 mm.
The mapping plane uses the mean recovered tray height in model coordinates.
`tray_height_mm` depends on the nominal tag height and is not an independently measured physical robot Z.
Never use it as a robot motion height. The service returns XY only.
A tilted tray remains a limitation: this model uses a horizontal plane and does not model tilt.
Passing RMS checks does not remove that limitation or establish a safe motion path.

### Stored models and invalidation

The service stores bounded JSON under `/var/lib/mg400/calibration/cameras/`.
The filename is SHA256 of the full `/dev/v4l/by-path/` device path, followed by `.json`.
The document also stores that full path and its image size.
It retains the camera matrix, distortion, rotation, translation, tray height, recovered distance, scan R, sample points, split indices, errors, and creation time.
Model points store transformed tray XY with original flange Z under `tray_tip_xy_flange_z_mm`.
The run artifact stores the original reference flange poses, marker IDs, and configured tool offset under `reference_provenance`.
The calibration JSON does not contain this original-reference provenance.

New models use `schema` 2 and store the scan R as `scan_r_deg`.
Coordinate mapping also accepts a `schema` 1 model without `scan_r_deg`. The drift check refuses a `schema` 1 model.
Recalibrate the camera before you use the drift check.

The installer creates the directory with owner `1000:1000` and mode `0700`. See [Host deployment](deploy.en.md).
The directory must belong to the service account and use mode `0700` or `0750`.
Model files must be private regular files with mode `0600` or `0640`, without symbolic or multiple hard links.
New model files use `0600` and an atomic replacement after the final authority check. Each document is at most 64 KiB.
Stop, lease release, or lease expiry rejects later publication.

A new USB-port path selects a different calibration key. Changing image size also prevents coordinate use.
Do not rename an old file to bypass these checks. Recalibrate with the intended camera and capture mode.
The service cannot detect every physical camera movement from its port name alone.
Keep the camera fixed and revalidate after physical changes.

## Calibration drift check

The vision-guided skills `vision.slot_state`, `vision.find_chip`, `vision.pick_chip`, and `vision.tray_transfer` run this check before they observe the tray. Use `vision.check_calibration(camera)` for a standalone check.
This typed skill requires the robot and vision services under the run's existing ownership.
It reads the measured robot pose. It does not move or enable the robot.
The check uses the existing workspace, suction cup, feedback, and ownership requirements.

The vision service must already report `connected=true` with no fault.
For a cold live service, first complete 1 successful frame operation, as described above.
The drift check does not acquire a separate preview lease or automatically restore service health.

Run the check with the robot stationary at a pose inside the calibration grid:

- Flange X and Y are between the 2 grid corners.
- Flange Z is between the 2 scan heights.
- R is within 0.1 degrees of the scan R. R values that differ by a multiple of 360 degrees count as equal.

The service refuses other poses. Outside the grid, the held-out points do not test the model.
An arm tag that is not exactly on the J4 axis moves when R changes.

### Limit and command data

The default pixel limit is `3`. Set `MG400_ORCH_DRIFT_LIMIT_PX` to lower the limit that the skill uses. The value must be greater than `0` and at most `3`. The skill sends it as `limit_px`.

The skill sends the leased `check_calibration` command with these fields:

| Field | Meaning |
| --- | --- |
| `camera` | Configured camera number. |
| `flange_mm` | Measured `[X,Y,Z,R]`. XYZ uses millimetres and R uses degrees. |
| `limit_px` | Optional pixel limit, greater than `0` and at most `3`. The command default is `3`. |

The service reads 1 current frame and loads 1 model for that camera path. It detects the `DICT_4X4_50` markers in that frame once.
It uses the same model and frame for the expected and the detected center. It does not run the chip detector, reuse cached results, or rewrite the calibration.
The skill does not load a separate host model.

### Geometry and result

The expected marker 4 center uses flange X and Y, and flange Z plus `nominal_tag_height_mm`. The calibration fit uses the same marker center.
The service projects this center with the stored camera matrix, distortion, rotation, and translation.
The projected center must have positive camera depth and lie inside the calibrated image.
The live camera path and image size must match the stored model.
A missing model, a changed image size, or a `schema` 1 model fails the command. The message starts with `camera moved, recalibrate:`.

The frame must contain exactly 1 marker 4. A missing marker 4 fails the check. Duplicate marker IDs in the frame fail the command.
The check passes only when the distance from the detected center to the expected center is at most the limit.

A successful command receipt contains `camera`, `calibrated=true`, and these check fields:

| Field | Meaning |
| --- | --- |
| `passed`, `reason` | Boolean result and failure reason, or `null` when no reason applies. |
| `detected_center_px` | Detected marker 4 center `[x,y]`, or `null` when unavailable. |
| `expected_center_px` | Projected marker 4 center `[x,y]`, or `null` when unavailable. |
| `distance_px` | Distance between the 2 centers in pixels, or `null` when unavailable. |
| `limit_px` | Applied pixel limit. |
| `camera_device`, `image_size` | Camera path and `{width,height}` for this frame and model. |
| `model_created_at` | Creation time of the model used for this check. |

`reason` is one of `expected_behind_camera`, `expected_outside_image`, `marker_missing`, `marker_beyond_limit`, or `marker_detection_malformed`.

A successful command receipt alone is insufficient. The skill requires a valid positive check result.
The skill calculates the distance again from the 2 reported centers. That distance must agree with `distance_px` and be at most the limit.
It accepts only the exact command, action, and controlling-client receipt.
A guard checks stationary flange XYZ and R (change at most 0.1 mm and 0.1 degrees) plus unchanged robot owner and instance before, during, and after the marker read.

A negative or malformed check result raises `camera moved, recalibrate`. The run enters `held` before the next step.
A failed command raises `Vision calibration failed:` with the service message. The run also enters `held`.
An earlier Stop, lease loss, or robot-motion error keeps its original cause.
The Runner stops and drains accepted work and retains occupied zones.
The skill does not retry, reacquire authority, clear a zone, or recalibrate automatically.

1 marker gives 1 image point. Some camera movements move other image points more than the marker point.
An example is a rotation about the lens axis when the marker is near the image center.
A pass does not detect every camera movement. It does not replace physical clearance, joint and workspace limits, or the applicable hardware checks.

## Tray geometry and cross-checks

`vision.tray` locates a tray from a supplied RGB image and a validated camera model.
It does not acquire images, issue robot commands, or determine chip identity.
Use [grooved-platform-v2.toml](../config/trays/grooved-platform-v2.toml) for `Grooved Platform V2`.
`load_tray` reads the bounded TOML file. `validate_tray` checks an in-memory configuration.
The library accepts supplied data. The leased `observe_slots` command combines it with current frame and detector evidence.

### Guarded slot evidence

Send `observe_slots` through the existing `POST api/command` route with the normal client and lease checks.
It uses these fields:

| Field | Requirement |
| --- | --- |
| `camera` | Configured camera number. The camera must have a stable port path and an installed calibration model. |
| `tray` | Validated tray-model document, not a host file path. |
| `targets` | Requested slot IDs mapped to their exact taught robot XY pairs. A `null` value means that the slot has no taught station. Then only the chip is checked. |
| `axis` | `long` or `short`, according to the explicit suction convention. Use `null` only when no target has a taught station (cup pick). Then each `angle_deg` is `null`, and a square chip is accepted. |

The complete JSON command must fit within 16 KiB. A valid tray file does not guarantee that its command fits.
Each observation uses 1 current frame and the camera-bound calibration model.
The service locates the tray and maps detector evidence from that frame into robot XY.
An empty result requires successful inference and valid tray, target, and calibration evidence.
Missing data or ambiguous chip association does not establish an empty slot.
The entire requested groove must be inside the detector region (the centered 4:3 crop). Either arm occlusion or a clipped chip mask prevents conclusive evidence.
Chip evidence for a requested groove must not overlap another configured groove.
Chip association uses the groove width without `tolerance_mm`. Groove visibility and arm occlusion use the groove width plus `tolerance_mm`.
With `axis` set to `long` or `short`, the axis is ambiguous when mask side lengths differ by at most 1% of the longer side.

Output contains `camera`, `camera_device`, `calibrated`, `image_size`, `model_created_at`, `frame_sha256`, `read_at`, and `axis`.
Each slot reports `state`, `center_xy_mm`, `angle_deg`, and `reason`. Position and angle can be null.
The angle describes the selected chip axis in robot XY. It is not a raw image angle or a flange R command.
Stop, lease loss, invalid metadata, or revoked publication prevents the service from publishing a successful result.

The `vision.find_chip(slot)` and `vision.slot_state(slot)` skills require fresh owned stationary robot state and a calibration drift check.
The composite `vision.tray_transfer` also requires a measured suction convention and exact taught slot targets.
The cup skill `vision.pick_chip(slot)` does not require slot stations. See [cup chip pick](orchestrator.en.md#cup-chip-pick).
It keeps observation results within the guarded step and checks camera, image dimensions, and calibration identity across the observations.
See [vision-guided tray transfer](orchestrator.en.md#vision-guided-tray-transfer) for configuration and the supervised workflow.

### Bounded groove geometry

The tray has 32 named grooves, `groove_00` through `groove_31`.
The origin is the plate corner beside marker ID `1`. The marker center has the offset shown below.
All configured coordinates use millimetres in the tray frame.

| Marker ID | Center XY |
| --- | --- |
| `1` | `(15.15, 15.0)` |
| `0` | `(162.65, 15.0)` |
| `7` | `(15.15, 162.8)` |
| `2` | `(162.65, 162.8)` |

For groove index `k = 0..31`, its centerline is at `x = 5.975 + 5.35 * k`.
Grooves `k = 5..26` extend from `y = 0.0` to `y = 177.8`.
The remaining grooves extend from `y = 30.0` to `y = 147.8`.
Each `centerline_mm` is a bounded segment. Its `reference_mm` is the nominal midpoint, used only to describe geometry.
A chip can occupy any valid position along its groove. Obtain its actual Y from vision.
Do not substitute the midpoint for a chip observation or assume that it is a taught motion target.
These chips have no label area or QR label.

### Locate the tray

Supply a current RGB image and chip centers mapped from that same image through the same camera model.
The Python interfaces accept supplied data:

```text
locate_tray(image, calibration, tray, *, device, tolerance_mm=None)
cross_check_slots(location, *, taught_stations, chips,
                  same_location_slots=(), tolerance_mm=None)
```

`device` must match the calibration's full stable camera path. Image dimensions must also match.
The reader uses `DICT_4X4_50` ArUco markers. It requires at least 3 unique observed corner IDs.
Any duplicate `DICT_4X4_50` ID in the frame refuses it before fitting, also for an ID that is not a corner.
Keep repeated tags of any ID, such as turret tags and spare prints, out of the tray image.
The arm marker ID `4` is not a tray corner.

The function maps measured centers through the camera model and fits a similarity transform to the configured tray geometry.
Localization fails when any corner residual exceeds `tolerance_mm`.
It also fails when the fitted scale moves the corner farthest from the corner centroid by more than `tolerance_mm`. For the supplied TOML with 4 corners, the scale limit is about 1 ± 1.9%.
A scale error means that the tray model or the calibrated tray height is wrong. Recalibrate the camera when a new tray moves the tray surface.
It returns the transform, measured marker residuals, and `slots` in `robot_xy_mm` coordinates.
Each slot contains `centerline_xy_mm` and `reference_xy_mm`, plus its transformed `width_mm`.
The output supplies XY geometry only. It does not establish a physical Z or a safe robot path.
The calibration's horizontal-plane assumption also applies here. Tray tilt and chip height above that plane can affect mapped XY.

With only 3 observed corners, `missing_marker` reports sampled cells at the predicted fourth-marker position.
This result is diagnostic. It does not add an observed marker, replace missing evidence, or gate the accepted 3-marker fit.
With all 4 corners observed, `missing_marker` is `null`.
The diagnostic reports `match`, `mismatch`, or `unavailable`, with `used_for_pose=false`.
The supplied tray uses a 24 mm black marker square. Sampling assumes that its edges are parallel to the tray axes.
The comparison tests only rotations in multiples of 90 degrees. It does not test reflected candidates.
Low resolution, occlusion, or tilt can prevent a conclusive comparison.

### Check station and chip evidence

Call `cross_check_slots` with explicit evidence keyed by slot ID.
`taught_stations` maps each slot to a taught robot XY pair. A `None` value checks only the chip.
`chips` supplies one of these observations for each slot:

| Observation | Meaning |
| --- | --- |
| `{"state":"present","center_xy_mm":[x,y]}` | An observed chip center in robot XY millimetres. |
| `{"state":"empty"}` | The caller explicitly establishes that the slot is empty. |
| `{"state":"unknown"}` | The caller has no conclusive chip observation. |

An omitted chip entry is unknown. Missing detection data never establishes an empty slot.
Each groove requires a `taught_stations` entry (an XY pair or `None`) and conclusive chip evidence for a complete check.
Unknown slot IDs or malformed evidence refuse the request.

The check measures each taught station and observed chip against its bounded groove segment.
The residual includes perpendicular distance and any distance beyond either end.
`tolerance_mm` must be finite, greater than 0, and at most 2 mm. The supplied TOML uses 2 mm.
With `tolerance_mm=None`, `locate_tray` inherits the tray setting and `cross_check_slots` inherits the location setting.
A residual equal to the tolerance passes. A larger residual fails.

`station_chip_distance_mm` reports the full XY distance when both positions exist.
Different valid Y positions along the groove do not indicate tray drift.
Add a slot to `same_location_slots` only when its taught station targets that same actual chip position.
For those slots, the full XY distance must also meet the tolerance. Both positions must exist.

Each slot reports `status` as `ok`, `incomplete`, or `failed`, with `missing` and `failures` details.
The result's `ok` is true only when every slot passes.
An incomplete or failed check raises `TrayCheckError`. Inspect `TrayCheckError.report` for the complete per-slot report.
In `observe_slots`, the error message names each slot that did not pass, with its failures, missing evidence, and residuals.
Do not treat incomplete evidence as permission for motion. Normal robot limits, clearance checks, leases, and zone rules still apply.

## Wrist camera calibration

The wrist camera (`camera5`) is on the wrist bracket of the arm. This link stays level and turns with J1 only. The tool rotation R does not move the camera.

`config/cameras/wrist.json` stores the calibration for `3840x2160` frames:

- The camera matrix and the 8 distortion coefficients of the OpenCV rational model.
- `mount.offset_xy_mm` gives the camera's X and Y offsets from the tool axis in the wrist link frame, in mm. `mount.rotation_link_to_camera` gives the rotation from the link frame to the camera frame. The calibration does not give the camera height above the flange.
- `arm_radial_scale` and `calibration_radius_mm`: the board run uses the real places of the flange, from `ERROR` in `src/mg400/kinematics.py`. It gives the radial moves that remain different from the board this scale factor about this radius. The factor is valid only near the run poses, from X -79 to 41 and from Y -316 to -236. The mapping functions do not use it.
- `camera_above_tip_mm`: the height of the lens above the tip of the suction cup.
- `arm`: along the reach, the arm reports a longer move than the real one between a look pose and a touch. In the link frame, the mapping multiplies the reach part of the vector from the flange to the point by `radial_scale`. It adds `radial_drift` times the flange radius of the look pose minus `radius_mm`. Sideways moves of the arm are true. These terms are the part of the arm error that `ERROR` in `src/mg400/kinematics.py` does not have.
- `tool.offset_xy_mm` gives the cup center's X and Y offsets from the flange axis in the flange frame, in mm. Keep this value when correcting only the camera mount.
- `touch_fit`: the data counts and the errors of the touch fit.
- The fit error in pixels.

`vision.wrist_camera.load()` reads the file. The `read_markers` and `detect` commands of the vision service use it for the wrist camera.
`surface_points()` gives the arm x and y of image points on a level surface. A move to the result puts the cup over the point. Keep the tool rotation R of the look pose for that move: the cup offset turns with R. `surface_pixels()` is the reverse of `surface_points()`.
`locate()` gives the arm x and y and the touch Z of 1 point that 2 or more poses see. The touch Z is the flange Z at which the tip of the cup touches the surface.
For `surface_points()`, use a pose with the lens 170 mm or more above the surface. A view from a shorter distance can be 2 mm off.
Calibrate again after a change of the lens focus, the camera mount, or the capture size.

### Calibrate with the printed board

1. Write the board: `uv run python scripts/wrist_camera_calibrate.py board work/wrist-camera/board.pdf`. Print it on A4 at 100%.
2. Measure the long side of the printed pattern, from edge to edge of the 11 squares. It is 264 mm at 100%.
3. Attach the print to a stiff backing and put it on the tray table. The board must not move during the run. Do not move the stage during the run.
4. Park the arm at X -39, Y -236, Z 163.8, within 5 mm. The board must be 160 to 190 mm below the camera. The script checks these 2 conditions and refuses to start if one is not met.
5. Make sure that the space around the arm is clear. From the start pose, the arm moves from -40 to 80 mm in X, from 0 to -80 mm in Y, and from 0 to -38 mm in Z, at speed 15.
6. Run `uv run python scripts/wrist_camera_calibrate.py run --board-mm 264 --principal-point 1907.08,1151.67` with the measured length. Monitor the arm. `sudo labctl robot stop` stops it.
7. Commit the new `config/cameras/wrist.json`.

The script takes control of the robot with the session `wrist-calibration`. It records 50 poses, moves the arm back to the start pose, and releases the robot.
It stores the result only if the fit error is at most 1 pixel.
It writes the recorded poses and board corners to `work/wrist-camera/run.json`.
To repeat the fit without motion, run `uv run python scripts/wrist_camera_calibrate.py fit work/wrist-camera/run.json --board-mm 264 --principal-point 1907.08,1151.67`.
`--principal-point` holds the principal point of the lens at the given pixel. The board does not give this point.

### Fit the cup offset and the arm scales with touches

The board run does not see the tool. The touch fit compares the camera with the flange places at which the cup had a seal on a chip.

1. Put 8 or more chips on a level surface. Find the touch Z of a chip top: the touch Z of the surface plus the chip thickness. Do not use the Z of the first seal with suction on. Suction lifts a thin chip to the cup before the cup touches it.
2. Take looks of the chips from 8 or more poses.
3. Pick each chip and put it down at a different place, with a turn of the tool of up to 60 degrees. Take a look from the same pose before and after each move. Make 12 or more moves.
4. Write the records to a JSON file with `touch_z`, `looks` and `moves`. The docstring of `vision.wrist_camera.fit_touch()` gives the fields.
5. Run `uv run python scripts/wrist_camera_calibrate.py touch work/wrist-camera/touch.json`.
6. Commit the new `config/cameras/wrist.json`.

The command stores the result only if the error of the sealed places is at most 0.4 mm.
A new board fit sets the arm scales to 1 and the cup offset to 0. Run the touch fit again after a board fit.
The touch fit does not measure the cup offset well. If a seal-edge scan of a fixed part measured it, give it with `--cup-offset X,Y`, in mm in the flange frame. The fit then keeps this value.

### The camera height above the tool tip

The touch fit gives `camera_above_tip_mm`. It takes the sideways moves of the arm as true distances, so the touch Z of the chip tops must be correct.
Do not take the value from a height that `locate()` gives from moves along the reach. That height has the scale error of the arm.
The same rule applies to the touch Z of `surface_points()`: for a chip, give the touch Z of the surface plus the chip thickness.
The `run` and `fit` commands keep the stored value. Fit it again after a change of the camera mount or the cup.

### Limits of the wrist calibration

- The board points are in the middle of the image. The left edge and the area where the arm is in view have no points.
- Each board corner is a free point, so the board does not have to be flat. The measured length gives the scale.
- The camera does not tilt during the board run, so the board does not give the principal point. The stored point comes from seal scans with the cup: from 1 pose, the mapping has the same error for holes on 2 surfaces with a height difference of 127 mm. A point that is 1 pixel off moves the result of `surface_points()` by 0.08 mm for each 100 mm of distance from the lens to the surface.
- The fit uses the Z steps of the arm as true distances.
- The camera place on the wrist is a part of the calibration. If the camera sits 2 mm from that place, each result of `surface_points()` is 2 mm off, on every surface. After work on the camera, its cable or its mount, do the touch fit again.
- The arm terms are valid near the looks and the touches of the touch fit: look poses from X -79 to 41 and from Y -316 to -236, at Z 126 to 164, and touches near Z 23. There the result of `surface_points()` is within 0.5 mm of the place where the cup has a seal.
- On the stage plate, the result is within 0.5 mm from a pose with the lens 200 mm or more above the surface.
- The wrist camera weights know chips on the tray plate and on the bare stage plate. On a surface that the training did not get, `detect` can miss a chip or find a chip that is not there.
- `detect` can find a chip in an object that is not on the pick surface, such as a dark gap between cables. Use only the detections on the surface that the arm picks from.
- The pad of the cup is 4 mm wide. A chip that is narrower than about 4 mm needs the cup within 0.2 mm of the middle of its width, so a pick routine must be able to touch again 0.5 mm to the side.

## Trench camera

The trench camera (`camera4`, Arducam B0497) looks along the crucible trench. `src/vision/trench_camera/` measures the trench, a chip in the trench, the cup and a held chip for the chip transfer (`scripts/bench/chip_transfer.py`). The settings are in `config/trench_camera.toml`. The chip transfer reads the path of this file from `[paths] trench_camera` in `config/chip_transfer.toml`.

- Frames come from the go2rtc stream of `camera4`. During a transfer, the module keeps 1 stream reader open. It does not open the camera device for capture.
- Before the stream opens, the module sets the V4L2 controls in `[camera] controls`: manual exposure 8 ms, gain 100, white balance 4500 K and low-light compensation off. The reference frames use these settings.
- The module scales each 1920x1080 frame to 3840x2160. All search bands and masks are in these pixels.

### Base view and turn correction

All trench camera geometry belongs to 1 view: the base frame. The base frame is the asset `trench-camera-base`, installed at `/var/lib/mg400/cameras/trench-base.jpg`. `config/cameras/trench.json` holds the SHA-256 of the base frame, its trench detection and the seed homography. The module refuses a base frame with a different SHA-256.

- The module warps each raw frame into the base view with the current homography H. The current view is `view.json` in `[paths] state_dir`. Earlier views are in `archive/` in the same directory. When `view.json` is missing, the seed homography is the current view.
- The drift check compares a raw frame with the base frame. It does not use the crucible area, because the crucible moves between stage-outs. Take the check frame with the stage out and the arm at PARK or at the tray look pose.
- The check gives 1 of 4 results:
  - `ok`: the drift at the trench is 10 px or less.
  - `turned`: the camera turned. 1 homography corrects the turn.
  - `moved`: parallax remains after the warp. The camera moved, and a turn correction is not valid.
  - `no_fit`: the scene is not the base scene, for example with the stage in or a hand in the view.
- On `turned`, the chip transfer stores the new H and archives the old view. With `--no-auto-camcal`, it stops with `CAMERA_TURNED`. On `moved` and `no_fit`, it stops with `CAMERA_MOVED` or `CAMERA_VIEW`.

View commands on saved raw frames (`t_<tag>_raw.jpg` of a transfer run). They do not use the camera:

| Command | Work |
| --- | --- |
| `uv run python -m vision.trench_camera status` | Current view and archive names |
| `uv run python -m vision.trench_camera check FRAME` | Drift check, no change |
| `uv run python -m vision.trench_camera recalibrate FRAME [--force]` | Store the new H after `turned`, or after `ok` with `--force` |
| `uv run python -m vision.trench_camera rollback [NAME]` | Restore an archived view; the default is the newest |

### Trench camera measurements

All positions are in the controller frame on the wall-top plane of the trench. The trench model is in `[trench]`.

- Trench reference: the 2 outer long edges, the rims, the near end and the step give a homography from the image to the wall-top plane. A chip in the trench is the largest dark area inside the rims. The module corrects the chip position for its depth under the wall tops.
- Crucible shift: a template match of the trench against the last reference, in the base view. The chip transfer stops with `CAMERA_BUMPED` when the trench is not near the last reference.
- Landing check: the chip in a frame after the release, with its centre, yaw, length and width, its offset from the trench centre, and its gaps to the rims, the step and the near end.
- Cup: the lip of the cup over the trench, from the dark area where the reference shows the white crucible.
- Held chip: the 2 long edges of the chip under the cup give its yaw to the trench axis and its midline Y.
- Lifted chip: the brightness in the box of the trench chip, before and after a lift.
- Wrist registration: from 8 wrist frames at the registration pose, the trench centre, axis and width at this stage-out. The centre Y is the -Y outer edge + 3.03 mm. The result is not valid when the centre Y is more than 0.7 mm from the trench model.

### Limits of the trench camera

- The search bands in `[detect]` and the base frame are for the current camera mount. After a mount change, set new bands and make a new base frame.
- The crucible moves 0.3 to 0.45 mm in Y between stage-outs. Positions in the controller frame are as good as the trench model at this stage-out. The wrist registration measures the centre again. Gaps to the rims and to the step do not depend on the trench model.
- The midline Y of a held chip is on the wall-top plane, without parallax correction. The chip transfer corrects it with `sy` of `config/chip_transfer.toml`.
- No service owns the camera controls. The module writes them to the device node. A replug of the camera resets them.
- The installed base frame is readable by the service account and root. A run from the checkout as another user refuses with `TRENCH_CAMERA_NOT_INSTALLED`. For that run, give a settings file with a readable copy of the base frame in `[paths] base_frame`.
- The cup reading needs 15 lip rows or more with white crucible on both sides.

## Arm kinematic error

The controller calculates the flange pose from its joint angles. Its model has a rear arm (the link that J2 moves) of 174.208 mm and a forearm (the link that J3 moves) of 175.070 mm. The real arm is different from this model. `src/mg400/kinematics.py` stores the difference as `ERROR`:

- `j3_zero_deg`: 0.37 degrees. The real J3 angle is the reported angle plus this value.
- `j2_scale`: -0.0115. The real J2 angle is the reported angle multiplied by 0.9885.

`true_pose()` gives the real place of the flange at a reported pose. `reported_pose()` gives the pose to command for a real place.
The wrist camera mapping uses these functions. The camera is at the real place of the flange, and `surface_points()` and `locate()` return the pose to command.
The robot service, `labctl robot move`, the stored positions and the recipes use the reported coordinates. They have no correction.

The stored values come from contacts of the suction cup, not from the camera:

- Touches on parts of a measured height, 10 to 127 mm above the table, give the height error.
- Seal scans give the reach error. The cup finds the centre of 4 table holes. Then it finds the centre of 4 pockets of a part that stands on these holes, 127 mm above them. A second scan with the part turned 180 degrees removes the lean of the part.

The tools for the contact measurements are not in the repository.

### Check the arm error with the table holes

The wrist camera takes views of the threaded holes of the optical table. The hole pitch of 25.4 mm is the length reference. The run makes no touch and needs no board. It is a check of the stored values at the look poses of the camera.

1. Make sure that the tray table is at its usual place. Remove items from the tray that are higher than 20 mm.
2. Park the arm at X -39, Y -236, Z 163.8, within 5 mm. The script refuses a different start pose. It also refuses to start if the camera sees fewer than 10 holes of the table.
3. Make sure that the space above the tray is clear. The arm moves to 75 poses in a fan, at speed 10. The fan has J1 at -99, -91 and -83 degrees and a reach of 236 to 316 mm. The flange Z goes from 163.8 down to 50. At Z 50, the tip of the cup is 28 mm above the tray plate.
4. Run `uv run python scripts/arm_calibrate.py run work/arm-calibration/run`. Monitor the arm or the camera views. `sudo labctl robot stop` stops it.
5. Run `uv run python scripts/arm_calibrate.py fit work/arm-calibration/run/frames.json`.
6. Compare the printed `ERROR` line with the stored `ERROR`. The values of the views agree with the stored values within 0.2 degrees for `j3_zero_deg` and within 0.5% for `j2_scale`.

Do not store the values of the views. The views do not separate `j3_zero_deg` from the principal point of the wrist camera, and they do not separate a J2 angle scale from a short rear arm.
After a change of `ERROR`, fit the wrist camera again: first the board fit, then the touch fit. Commit `src/mg400/kinematics.py` and `config/cameras/wrist.json` in the same change.

The script takes control of the robot with the session `arm-calibration`. Each move goes through the collision check of `labctl robot move`.
The script writes 1 still for each pose and `frames.json` to the output directory. Then it moves the arm back to the start pose and releases the robot.
After a failed move or an alarm, the script sends no more moves and releases the robot. The release disables the arm, and the arm stays where it is.

The `fit` command prints these values:

- `error` and `sigma`: the fitted terms and their 1-sigma values.
- `left_out`: the smallest and the largest value of each term when the fit does not use the views of 1 J1 direction.
- `before` and `after`: the pixel error of the holes, and the camera shift that the views ask for along the reach, sideways and in height. `before` is without the fitted error, and `after` is with it.

`--terms` selects the terms. The default is `j3_zero_deg,j2_scale`. The other terms are `j2_zero_deg`, `rear_arm_mm`, `forearm_mm` and `j3_scale`.
The views give a term only if its value is more than 3 times its `sigma` and its `left_out` values have the same sign.
The fit does not change with the stored `ERROR`: it matches the holes again with the fitted error.

### Limits of the arm error

- The contacts cover J2 from 37 to 83 degrees and J3 from 46 to 102 degrees, at a reach of 245 to 358 mm. There, the correction makes a height difference at 1 place correct within 0.4 mm, up to 127 mm above the table. Without the correction, a height difference is 2% too large.
- With the correction, the reach of a point 127 mm above the table agrees within 0.4 mm with the reach of the point below it on the table.
- With the correction, the real height of the table changes by 0.3 mm between a reach of 305 mm and a reach of 354 mm. Do not use the real places to compare touch heights at different reaches.
- No contact covers the look poses of the wrist camera, with J2 from -16 to 43 degrees and J3 from -16 to 67 degrees. There, the views agree with the stored values within 0.2 degrees and 0.5%.
- The views do not separate `j3_zero_deg` from the principal point of the wrist camera. An error of 1 pixel changes `j3_zero_deg` by 0.05 degrees.
- The heights do not separate a J2 angle scale from a short rear arm. The seal scans do: a rear arm of -2.9 mm gives the same heights, but it puts a point 127 mm above the table 1.4 mm too far out.
- The contacts do not give `j2_zero_deg`, `forearm_mm` and `j3_scale`.
- The error has no constant part of the reach or of the height. Use the real places for the difference between 2 poses, for example a look pose and a touch pose. Do not use them as an absolute height.
- J1 and the tool rotation have no correction.
- A place outside the reach of the arm gets the error of the stretched arm that points at it.
- A change of `ERROR` makes the board fit and the touch fit of the wrist camera invalid. Fit them again.

## Stop and shutdown

Any client can call `POST api/stop` without holding the lease.
Include `X-MG400-Client` and a JSON body, such as `{"wait_s":0}`.
`wait_s` accepts values from 0 to 15 seconds.
The response is `confirmed` after work finishes or `pending` while it still runs.
Repeated stop requests are safe.

Stop requests cancel the active operation and discard its late results.
During startup, stop cancels model publication and reports `pending` until loading or warm-up finishes.
QR processing checks cancellation between stages.
An active model prediction cannot be forcibly interrupted. It must return before stop becomes confirmed.
Lease expiry or a release by the holder cancels the controlling client's command. It does not cancel an independent read request.

SIGINT, SIGTERM, and SIGHUP request cancellation during shutdown.
Shutdown waits up to 15 seconds for active inference or startup and ends lease polling.
The service controls no robot, stage, suction cup, or camera device.

## Detector evaluation

`scripts/vision_eval.py` evaluates chip detection on a labeled dataset. It does not train a model and does not read a camera.
Do not put datasets or weights in Git.
The H-22 evaluation set is in Olares Files at `Home/Datasets/h22-tray-eval-v1/`. Its tray scale is 1.554 px/mm.

The dataset directory contains `images/` and `labels/`. Each label file has the name of its image and contains YOLO polygons.
Class `0` is Chip. Other classes only put the frames into groups.

On Linux, run from the repository root:

```bash
uv run --group vision-gpu python scripts/vision_eval.py ~/datasets/h22-tray-eval-v1 --weights chip-arm-yolo26s-seg-v1.pt --px-per-mm 1.554 --device cuda
```

The locked `torch` has no macOS wheel. On macOS, install the locked `ultralytics` version in a separate environment. Before you run the script, set `PYTHONPATH=src`.

Evaluation rules:

- The script sends each frame to `Localizer.predict`, as the vision service does. That function crops an image that is wider than 4:3 to its centered 4:3 region (1280x720 becomes 960x720). Then it stretches the region to 640x640. Detection coordinates stay in full original-image pixels.
- The script reads only `.jpg`, `.jpeg`, and `.png` files in `images/`.
- `--weights` defaults to `MG400_VISION_WEIGHTS`. `--device` defaults to `cpu`. To use the GPU, set `--device cuda`.
- `--input-size` sets the model input and defaults to `640`. For the wrist camera weights, set `--input-size 1280`.
- The script uses the default confidence threshold of `Localizer.predict`, `0.39`, as the service does. To evaluate a different threshold, set `--confidence`.
- A detection box and a label box match when their IoU (intersection over union) is at least 0.5. The script matches in descending confidence. Each label matches at most 1 detection.
- An unmatched detection is a false detection. An unmatched label is a missed label.
- Precision is the matches divided by the detections. Recall is the matches divided by the labels.
- The center error is the distance between the box centers of a match. `--px-per-mm` converts pixels to millimetres.

The output is a Markdown report. It shows the counts per frame group, the Chip precision and recall, the center errors, and the frames with false or missed detections.

### Labeled frames from the wrist camera

`scripts/wrist_chip_dataset.py` makes a labeled set from wrist camera frames of the tray. No person marks a chip, and the script uses no trained detector.
The outline of a chip does not change. The script takes the outline of each chip 1 time, from several views of 1 layout. For a later layout, the script moves and turns each stored outline until it agrees with the object in each frame.

```bash
python scripts/wrist_chip_dataset.py OUT LAYOUT [LAYOUT ...] --shapes SHAPES --sam SAM
```

- Each `LAYOUT` folder contains the `3840x2160` frames of 1 layout of the chips and `frames.json`. This file is a list of `{"image": "name.jpg", "pose": [x, y, z, r]}` with the flange pose of each frame. Do not move a chip between the frames of a layout.
- `OUT` gets `images/` and `labels/`, which `scripts/vision_eval.py` can read. Each label is the stored outline of 1 chip at its place in that frame. It is a YOLO polygon of class `0` with 32 corners or fewer. The file name starts with the name of the `LAYOUT` folder.
- `SHAPES` is a JSON file with the outline of each chip in mm. If the file does not exist, the script makes the outlines from `LAYOUT` number 1 and writes the file. The script does not change a file that exists.
- `SAM` is a Segment Anything weights file of `ultralytics`, for example `sam2.1_l.pt`. You must run the script in an environment that has `ultralytics`, such as the vision environment.
- The tray plate is plain grey. The script finds each object that differs from the tray around it, and Segment Anything gives the outline of that object.
- The script finds the tray from its corner markers `0`, `1` and `2`. Each marker must be in 2 frames or more of a layout.
- A chip is an object that is at the same place on the tray in 60% of the frames of a layout or more. Use 3 views or more from different sides. The top face of a chip is the area that 80% of the views have in common.
- The script does not write a frame that has an object which is not a known chip. It also does not write a frame that has a chip in view without an object. It prints the counts and the place of each chip in each layout.
- An object must be 3 mm or more from the edge of the tray and from the corner tiles. Its color must be different from the grey of the tray.

### New chip layouts with the arm

`scripts/wrist_chip_shuffle.py` moves the chips on the tray to new places with the arm and takes the frames of each layout. No person moves a chip.

```bash
uv run python scripts/wrist_chip_shuffle.py OUT --layouts N --move K
```

- Before the run, put the chips flat on the tray plate, not on the corner tiles. Move the arm to the tray look pose: X `-39`, Y `-236`, Z `163.8`, R `-25.2`.
- For each layout, the script moves `K` chips. Then it takes 16 frames from look poses at the height of the tray look pose. `OUT` gets 1 folder for each layout, `L000`, `L001` and so on, with the frames and `frames.json`. Each folder is 1 `LAYOUT` for `scripts/wrist_chip_dataset.py`. `OUT/shuffle.json` is the record of the picks.
- The pick point of a chip is `robot_mm` from `labctl vision locate chips 5 TOUCH_Z`. `--chip-mm` sets the chip thickness and defaults to `0.51`.
- The cup touches the chip with suction off. Then the script sets suction on and reads the line pressure. If there is no full seal, the cup touches the chip again at steps of 0.5 mm across the chip width, to 1.5 mm on each side.
- The script puts the chip at a random free place on the tray and turns the tool by 60 degrees or less. Before a pick, the script checks the full path against the collision world and the joint ranges. It keeps J4 at 130 degrees or less.
- `--world` sets the collision world file. The default is the installed `twin-collision` asset. If your account cannot read that file, give a copy.
- The moves in the last 14 mm above the tray plate use `--no-collision-check`, because `labctl robot move` refuses a move that near to the tray. The owner must monitor the run.
- The script stops and sends no further move after an alarm, a refused or failed move, a chip that is not found, a chip that moved without a pick, or 2 failed picks in a row. If the cup holds a chip at that time, suction stays on.
- To stop a run, make a file with the name `STOP` in `OUT`. The run stops before the next chip.
- `--no-looks` takes no frames from the look poses, for a pick test. `--sim` uses a simulated bench and sends no command to the arm.

### Pasted chips on frames of other surfaces

`scripts/wrist_chip_paste.py` makes labeled frames of a surface that has no labeled frames. It cuts the labeled chips out of tray frames and pastes them onto frames that show no chip. No person marks a chip.

```bash
python scripts/wrist_chip_paste.py OUT --chips DATASET [DATASET ...] --empty DIR [DIR ...]
```

- Each `DATASET` is a labeled set of the tray that `scripts/wrist_chip_dataset.py` made. Each `DIR` contains `3840x2160` wrist camera frames that show no chip.
- `OUT` gets `images/` and `labels/`. Each label is the outline of 1 pasted chip. The script pastes each chip fully in the region that the detector gets.
- For each frame, the script changes the brightness of the frame and pastes 10 chips or fewer. The place, turn, size and brightness of each chip are random.
- `--scale MIN MAX` sets the size of a pasted chip against its size on the tray and defaults to `0.55 1.15`. `--bare SHARE` sets the share of frames with no chip and defaults to `0.15`.
- `--count` sets the number of frames and defaults to `600`. `--prefix` sets the start of each file name. `--seed` makes a run repeatable.
- Take the frames that show no chip from the look poses of a pick. Keep the lens 170 mm to 270 mm above the surface. A chip that is smaller than 0.6 of its size on the tray looks like a scratch.
- Pasted frames alone are not sufficient. Weights that get only pasted frames of a bright surface miss many real chips on that surface. Add real frames of the surface to the training set. Measure new weights only on real frames.

### Training of the wrist camera weights

`scripts/wrist_chip_train.py` trains the wrist camera weights further on labeled sets.

```bash
python scripts/wrist_chip_train.py DATASET OUT --weights WEIGHTS --val PREFIX [PREFIX ...] [--add DATASET ...]
```

- `DATASET` contains `images/` and `labels/`. `OUT/data` gets each frame as the detector gets it: the centered 4:3 region, stretched to 1280x1280. The labels move with the frame. The script does not keep a label that is not fully in that region.
- A frame goes to the validation part if its file name starts with a `PREFIX`. The other frames go to the training part. A file name starts with the name of its layout folder, so use the names of layouts as `PREFIX`.
- `--add` adds more labeled sets, for example pasted frames or frames of a different surface. Each set must have file names of its own. `PREFIX` applies to all sets.
- The training starts from `WEIGHTS` and keeps the 2 classes Chip and Robotic Arm. `OUT/runs/weights/` gets the new weights. `--epochs` defaults to `60` and `--batch` to `4`. `--prepare-only` writes `OUT/data` and does not train.
- You must run the script in an environment that has `ultralytics` and a GPU, such as the vision environment.
- To measure the new weights, run `scripts/vision_eval.py` with `--input-size 1280` on layouts that the training did not get.
