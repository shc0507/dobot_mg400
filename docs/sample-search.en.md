[中文](sample-search.md)

# Sample Search: images, matching, and calibration

Sample Search in AI Chemistry Console captures raw images and saves XY calibration and lens-offset profiles.
Phase 0 adds saved reference images and image-only test matching.
Phase 1 adds measured capture settlement and independent compatibility checks for each objective.
The automatic 5x search sweeps a saved rectangular window, records all view scores, and returns to the best-scoring captured view.
Automatic 20x and 50x refinement and agent commands remain outside the current scope.
Button names below use English UI text.

## Prepare and capture

Use physical commands only in a separately requested, supervised trial. Mark starts the physical commands.
Use simulated devices for development.
Check physical clearance before stage moves or lens changes. Image sharpness does not measure clearance.
Sample Search assumes that the operator has placed Insert fully in the furnace. The Console does not verify this starting position.
Keep Insert fixed. Check fresh encoder readings, valid stage references, and X/Y limits in Motion.
Select a ready turret profile. This workflow does not edit turret calibration.

1. Open the **Sample Search** workspace. For raw capture, open **XY Calibration** or **Lens Offsets**.
2. Take stage and microscope control. Do not take another client's lease.
3. Select the objective with **Select objective**. Changing the dropdown alone does not move the turret.
4. Run **Autofocus at current height**, then wait for its result.
5. Click **Capture raw frame**. Inspect the saved image and its measured position.

After releasing XY jog, you can request capture while the stage decelerates.
Capture reports waiting, settling, then capturing. It requires at least 3 distinct fresh telemetry and limit reports across a stable 0.5 s window.
Repeated copies of one report do not establish settlement. The wait times out after 10 s.
An active jog, native calibration or homing, or a stage fault blocks capture.
Capture starts no motion, lens change, or autofocus. Stop can cancel the wait.

The **Sample Search** operation tab contains automatic search controls, progress, and results.
Raw frame evidence, the live microscope view, and microscope controls remain in **XY Calibration** and **Lens Offsets**.
**5× Search Window** also keeps its live view, X/Y controls, and microscope controls for recording the rectangle.
**Test matching** keeps its separate image capture.
Live stage readings describe the current position. The saved image keeps its captured position separately.
In **XY Calibration** or **Lens Offsets**, clicking the live view requests a fresh raw capture.
If the displayed and captured image geometry matches, the click proposes a tentative feature selection. Otherwise, select the feature on the captured image.
The stream continues while you inspect the captured image. Video can lag behind the camera, so the live click does not identify a captured frame.
Refine the selection on the saved image before recording it.
XY Calibration uses **Mark point**. Lens Offsets uses **Record center**.
A live click does not record a calibration point.

Current-height autofocus skips rough 5x positioning. It keeps the native travel bounds and final focus checks.
The optional focus region uses normalized raw coordinates from 0 to 1.
Left, top, width, and height default to 0.1, 0.1, 0.8, and 0.8.
Keep a positive-size region inside the image, excluding sharp window marks and the chamber rim.

The saved image is raw, not a stabilized preview. Pixel coordinates use its original dimensions.
X is Top, Y is Bottom, and Insert carries the sample. Positions use measured encoder rotations, shown as rot.
They are not millimeters, radians, or 3D Twin coordinates.
Frame coordinates describe the captured position, not a later position.
The timestamp records frame receipt, not exposure time. Camera settings sampled around receipt do not prove exact exposure settings.
Capture retains prior autofocus evidence separately.
A verified focus result requires completed native autofocus with sharpness evidence and matching service identities, camera session, objective, stage encoder position, and intervening-command evidence.
Releasing the focus motor after successful autofocus does not invalidate that result. The relative focus position can be unknown after release; this evidence does not measure absolute height.
The command, setup, and encoder continuity checks still apply. They cannot detect someone turning the released focus mechanism or moving the chip by hand.
Otherwise, the frame reports unverified focus. Missing readings and unverified focus are not success.
**DEMO** identifies simulated evidence.

See [stage controls](stage-panel.en.md), [microscope controls](microscope.en.md), and [Sample Transfer](dashboard.en.md).

## Calibrate the 5x search window

The window profile records absolute X/Y encoder coordinates. It is separate from the XY profile, which converts pixels to rotations.
The recorded rectangle defines the permitted image-center positions for the scan. Camera views extend beyond their centers.
Check the window against the current stage reference and physical setup before reusing a saved profile.

1. Open **5× Search Window** and take stage and microscope control. Select the physical 5x objective before recording.
2. Select **New profile**. The default name includes today's date; change it if needed.
3. Use the live microscope view and X/Y hold controls to move to 1 corner of the desired scan rectangle. Set the jog speed beside the controls.
4. Release the control and wait for stationary readings. Click **Record Corner A**.
5. Move to the diagonally opposite corner, changing both X and Y. Wait for settlement, then click **Record Corner B**.
6. Review both coordinates and the rectangle bounds. Either diagonal and either recording order are accepted.
7. Click **Save changes**. Select this saved window in the automatic search controls.

The Console calculates the other 2 corners by combining the recorded minimum and maximum X/Y values. It sends no movement or autofocus command when recording a corner.
Keep Insert and the stage reference unchanged between corner recordings. Recording requires fresh, healthy, stationary encoder readings.
A profile with missing corners can be saved as a draft. A search requires 2 valid corners with nonzero width and height.
Load a saved profile to replace either corner or rename it. **Save changes** updates that profile; **Save copy** keeps the original.
Upload and export use JSON. Delete removes the selected saved profile. Changing a profile does not rewrite existing search reports.
Window profiles remain under `/var/lib/mg400/calibration/sample-search/windows`.

## Run an automatic 5x search

The scan covers the saved rectangle in alternating rows with fixed spacing between captures.
It does not detect window edges or use scores to omit parts of the rectangle.
The operator defines a rectangle that is appropriate for the sample and the current hardware setup.
This operation moves physical equipment. Check clearance and native X/Y travel limits before starting; keep Insert fixed.

1. In **Reference images**, save the 5x reference, anchor, match region, and exclusions.
2. In the **Sample Search** operation tab, select a ready saved **5x** XY calibration profile.
   A defined mapping with a high-residual warning remains usable.
3. In a calibration tab, select the physical 5x objective and prepare focus and illumination. Take stage and microscope control.
4. In **Automatic 5× search**, select the saved reference and **5× search window** profile.
5. Set **Scan spacing (pixels)**, then click **Preview grid**. The default is 200 raw-image pixels.
   Larger spacing reduces capture stops and scan time. Smaller spacing produces a denser scan.
6. Review **Initial autofocus**, which defaults to on. On runs autofocus once at the starting position, before travel. Off uses the current manual focus.
7. Click **Start search**. The stage moves directly to the first capture point at the rectangle's minimum X and Y.
   It then sweeps alternate rows in opposite directions.
   Do not jog or change profiles during the scan.
8. Wait until the whole rectangular sweep finishes. The Console then returns to the highest-scoring captured view, even below the reporting threshold.
9. Inspect the final measured position, top 5 views, and saved images. Download the report when needed.

The selected full XY matrix converts pixel spacing to encoder rotations, including camera rotation and cross-axis effects.
Spacing accepts integers from 1 to 2000. It must not exceed half the smaller raw image dimension.
The plan includes both rectangle boundaries. It divides each axis evenly, reducing spacing as needed to fit those boundaries.
Encoder rounding can also make small spacing differences. Matching scores never change the grid or its spacing.
Before starting, the Console checks the planned count against the limit of 10000 points.
Increase spacing within its allowed range or reduce the window if the plan is too large.
This is a planning limit, not a storage guarantee. Each search retains at most 2 GiB of images and a 16 MiB report. A storage limit ends the search as incomplete and preserves its last valid report.
Scan spacing controls the distance between captures. It does not control motor velocity.
Movement uses existing absolute stage targets and native speed, limits, and faults.

The first positioning move and final best-view return use direct absolute targets through the existing stage handler.
Each moves Bottom (Y) before Top (X), without splitting travel into scan-spacing steps.
Native command completion and cooldown still apply to each axis.
After the full request, the Console checks final arrival and settlement once.
Regular travel between grid captures remains split when needed to respect the calibrated scan-spacing bound.

Before starting, **Preview grid** shows the planned capture count, rows, and columns without moving equipment.
Progress shows completed and remaining grid positions and the total planned count.
The Console saves the grid, spacing, completed views, scores, and next target for continuation.
The Console moves Bottom (Y) before Top (X). It does not move Insert or change the objective.
Each planned view waits for native movement completion and fresh, healthy, stationary encoder readings, then captures and compares a raw image.
There is no intermediate edge-detection capture or automatic focus correction. Later views and Resume retain the initial focus height with `height_retained` evidence.
Retaining height does not verify focus. Inspect sharpness if the sample surface height varies.

Every processed view records its requested target, measured X/Y/Insert, image, score or unavailable score, and matching result.
An image without a geometric match remains a processed view. It does not cause edge turnback or block the remaining sweep.
The acceptance threshold is reporting information only. It cannot stop scanning or block return to the highest-scoring view.
The score describes matching quality, not the probability of target identity. Undefined or invalid geometric transforms do not receive a fabricated score.
If no view has a valid score, the scan finishes without a best-view return. Review the captured images and reference settings.

The return target is the winning image's measured capture position, not an estimated feature center. No final rematch or automatic centering is required.
The report saves that image's full footprint in stage rotations as the future 20x search window. It does not use the original whole rectangle for that later search.
Automatic 20x and 50x refinement are not implemented. A completed rectangular sweep does not prove that the rectangle covered the whole physical chip.
Position discrepancies remain warnings with measured coordinates; the report must not claim exact arrival when the measurements disagree.

**Pause** finishes the current bounded action and retains progress. **Resume** checks the saved setup and continues from the saved next target without autofocus.
The time limit pauses the scan. Resume grants another time interval while retaining the saved grid, spacing, completed views, scores, and total elapsed time.
**Stop search** cancels further work and requests stage and microscope stops. Read each device's result separately. A heavy stage can continue while decelerating.
**Clear search** removes the inactive run from the panel and cancels its continuation. Settings, profiles, saved images, and reports remain.
After a Console restart, no run resumes automatically. Existing fixed-spacing searches resume with their saved grid and spacing.
Older dynamic-search and adaptive-spacing reports remain readable and downloadable, but cannot resume. Start a new search to use fixed spacing.
The API uses `fixed_window_v1` with `step_px`. It rejects the removed `scan_pace` setting.
The Console retains the latest 32 search reports. Export evidence before older reports are removed.

### Read motion warnings and fault statistics

Transient missing or outdated readings, unsettled motion, cooldown, and status-read failures trigger read-only checks for up to 10 s.
The same deadline includes capture settlement. An accepted movement keeps its original command receipt; missing feedback never authorizes a duplicate unknown command.
For a confirmed position miss or explicit cooldown refusal, the existing handler can retry the same absolute axis target up to 10 times after the initial attempt, for 11 attempts total. Completed axes are not repeated.
Recoverable faults use the existing stage service `clear_fault` handler after fresh trusted feedback and stopped axes are established.
Recovery checks the exact command receipt and its expected Stop revision change. Any additional Stop remains blocking.
After recovery, all axes must report healthy stationary readings and positioning readiness before work continues.
Unknown outcomes, untrusted encoder feedback, failed clearing, changed identities or references, changed profiles or limits, active Insert movement, loss of control, and Stop still interrupt the scan.
This recovery changes neither firmware fault detection nor manual Motion behavior.

The bottom **Warnings and errors** log retains timestamps, severity, causes, retry counts, and measured position differences.
**Stage fault statistics** persists counts by axis, code, and recovery outcome across searches and restarts.
**Reset fault statistics** clears only those counters. It does not clear device faults, erase saved logs, or reset an active retry budget.

## Save reference images

Open **Reference images** to prepare images from another microscope.
A reference set can contain separate images for 5x, 20x, and 50x. Partial sets are allowed.

The **Saved reference sets** list shows saved sets. Use **Load / Edit** to open a set or **Delete set** to remove it.
Create and edit reference sets in this tab. **Test matching** uses only saved revisions and does not edit them.

Edit one objective at a time. Updating its image does not replace the other objectives' images.
Changing the objective or set retains unsaved edits. **Unsaved drafts** lists these drafts separately from saved sets.
Use **Continue editing** to reopen a draft. Drafts remain in this page and are unavailable in **Test matching**.

1. Click **New reference set**. Enter a name and an optional chip ID.
2. Select 5x, 20x, or 50x.
3. Click **Upload reference image**. Choose a single-frame PNG or JPEG.
4. Select **Anchor**. Click the target point in the image.
5. Select **Match region**. Drag a rectangle around the target and useful surrounding features.
6. Select **Exclude region**. Drag rectangles over labels, scale bars, glare, or unrelated features.
7. Click **Save changes**. Repeat for other objectives when their images are available.

Keep the anchor inside the match region and outside all exclusions.
**Use full image** resets the match region. **Clear exclusions** removes the exclusion rectangles.
If another edit changes the saved revision, use **Reload saved set** before saving again.
In **Test matching**, use **Load reference** to load the saved revision for comparison.

Each upload must be at most 20 MiB and 40,000,000 decoded pixels. The same limits apply to uploaded test images.
The Console applies EXIF orientation and saves normalized image pixels without the upload metadata.
Mark the displayed, orientation-corrected image. Coordinates use its full pixel dimensions, not the browser display size.
The anchor uses `[x, y]`. Rectangles use `[x, y, width, height]` in those same pixels.
Reference sets remain separate from XY calibration, lens offsets, and turret calibration.

## Test matching without motion

Open **Test matching** to compare one saved reference image with one test image.
The matching computation does not move the stage, change the objective, capture a frame, or run autofocus.
Uploaded-image matching requires no device control. It does not require XY or lens-offset calibration.

**Capture microscope image** requests a new raw frame under the normal capture control rules.
It uses the current physical objective without moving the stage, changing the objective, or running autofocus.
Select the physical objective and focus separately when necessary.

1. Select a saved reference set and its 5x, 20x, or 50x objective.
2. Click **Load reference**. Check the saved reference image on the left.
3. Click **Upload test image** to upload an image. For a new microscope image, click **Capture microscope image**.
4. Check the displayed image and its source. A captured image must use the selected reference objective.
5. Click **Test matching**. Wait for the image result.
6. Inspect each candidate overlay. Use **Export result** to download the JSON report.

The test image appears on the right when ready.
The loaded reference is independent of unsaved edits in **Reference images**.
To use those edits, save them in **Reference images**. Click **Load reference** again.
A changed or deleted saved set invalidates its loaded reference. Load a saved reference again before matching.

Selecting another set or objective clears the active result and overlays.
Loading a reference or replacing the test image also clears them.
An earlier result remains separate as **Previous result (earlier inputs)**. Use **Export previous result** to download it.
The selected capture remains fixed until you choose another image or change the matching objective.
Its saved position does not describe a later stage position.

Matching runs asynchronously in a CPU subprocess with a 60 s timeout.
**Cancel matching** cancels this image computation. It does not send equipment commands.

## Read and retain image results

The prototype uses SIFT feature correspondences and a geometric similarity fit.
Candidate overlays show the transformed anchor, match-region polygon, and corresponding feature points.
Coordinates remain in the original image pixels after internal cropping or resizing.
Positive rotation is clockwise in image coordinates. Scale describes the fitted target size relative to the reference target.
Inliers are feature matches that agree with the fitted transform.
The inlier ratio and reprojection error describe that fit. They are not probabilities of physical sample identity.
Reprojection error is the RMS distance between matched test points and transformed reference points, in test-image pixels.

`matched` means exactly 1 geometric candidate meets the acceptance threshold and candidate enumeration is complete. Inspect its overlay before accepting the correspondence.
`ambiguous` means multiple candidates meet the threshold. It also applies when an accepted candidate exists but candidate enumeration is incomplete. Test matching displays this evidence; automatic exploration records it and continues.
`low_confidence` means geometric candidates exist, but none meets the threshold. Their overlays and scores remain available.
`no_match` means no candidate passes the geometry checks. It does not prove that the target is absent.
Blur, glare, changed illumination, occlusion, and repeated patterns can prevent a useful result.
Additional cross-microscope image tests are deferred. They remain necessary before relying on automatic physical alignment.
**Test matching** compares images without moving equipment. The separate **Automatic 5× search** controls provide the human-started fixed-window scan.
Agent search commands remain planned for a later phase.

The JSON report records the exact reference revision, selected objective, algorithm identifier, input identities, and available capture evidence.
Completed image results include the OpenCV and Python versions. Input SHA-256 hashes identify the retained reference and test files.
Each job retains copies of the reference and test images used for matching.
The latest 64 jobs remain under `/var/lib/mg400/runs/sample-search/matching/jobs`.
Export results before older jobs are removed.
Reference sets remain under `/var/lib/mg400/calibration/sample-search/references`.

### Set and inspect matching confidence

Set **Acceptance threshold (0–100)** before clicking **Test matching**. The default is 60. Decimal values are allowed.
Lower values accept weaker matching evidence. Compare known matching and nonmatching images before choosing a threshold for automatic search.
Changing the field does not recalculate an existing result. Click **Test matching** again to use the same loaded images with the new threshold.
The result displays its saved threshold and the server's acceptance decision. Display rounding does not determine acceptance.

The confidence score combines 4 factors. Each factor ranges from 0 to 100.
This is a matching-quality measure, not a probability that the physical target is correct.

| Factor | Weight | Meaning |
| --- | --- | --- |
| Consistent matches | 35% | Fraction of local feature matches that agree with the fitted transform. |
| Number of supporting points | 20% | Support grows with the number of inliers and reaches its maximum at 20. |
| Geometric accuracy | 25% | Lower reprojection error relative to the fit tolerance gives a higher score. |
| Feature spread | 20% | Wider, non-collinear support in the reference region gives a higher score. |

**Score breakdown** shows each factor and its weight. JSON exports retain `confidence_version`, `confidence_threshold`, `confidence_score`, `confidence_factors`, and `accepted`.
The current score version is `geometric-quality-v1`. Older reports without these fields show unavailable confidence, not a reconstructed score.
Geometry checks still reject undefined or degenerate transforms. Lowering the threshold cannot make those transforms usable.

**Automatic 5× search** has a separate reporting threshold. Copy your tested value into that field before starting.
The browser stores separate preferences for Test matching and automatic search. Each search pins its threshold with the reference and window profile.
Below-threshold scores remain in the ranking. The threshold does not block the fixed-window sweep or return to the best-scoring captured view.
Changing the field does not alter saved reports or an active search. Start a new search to use a different threshold.

## Measure XY calibration manually

Open **XY Calibration**. Under **Calibration objective**, choose 5x, 20x, or 50x.
Each objective has independent profiles, an editing draft, and a saved selection.
Create a profile for the chosen objective. The default name includes the objective and date.
Changing this choice does not turn the turret. Use **Select objective** to match the physical objective before capturing.
Changing a profile for one objective does not change the other objectives' profiles.
Record at least 4 raw images at distinct stage positions spread across X and Y, not along one line.
Mark the same physical chip feature in every image for that objective.
Avoid window scratches, chamber edges, glare, and features on another focal plane.

1. Position a clear feature roughly near the image center. Wait for the stage to settle.
2. Capture a frame. Select the feature in the raw image, then click **Mark point**.
3. Move X manually by a small amount. Keep the same feature visible and Insert fixed.
4. Release the movement controls. Wait for the heavy stage to settle, then capture and mark the same feature.
5. Move Y manually to a position outside the line through the previous positions. Wait, capture, and mark the same feature.
6. Record another position spread across both axes. Wait for settlement before capturing and marking the same feature.
7. After recording at least 4 points, click **Calibrate**. This button calculates the mapping without moving equipment.
8. Inspect the conversion and any warning. Click **Save changes** to keep the profile.

Set low speeds in **X · Jog speed (rot/s)** and **Y · Jog speed (rot/s)** beside the live view.
Hold **← X**, **X →**, **Y ↑**, or **Y ↓** while watching the image, then release it.
Wait for the stage to stop before capturing. These controls keep Insert fixed.
XY jog needs the stage lease only. Image capture and calibration recording need both stage and microscope control.
Disabled arrows explain whether control is missing, an operation is active, or an axis is not ready. Check axis feedback and faults in Motion.
Keep holding the arrow for continuous motion. Release requests a stop, but the heavy stage continues moving while it decelerates.
Leave space for braking before the feature reaches the image edge.
Higher magnification usually needs smaller moves. Use Motion for relative-distance moves, limits, and reference calibration.
In Motion, open **Stage view**, then **Moves, limits and calibration**.
Set small **Relative rotations** for **Top (X)** or **Bottom (Y)** and check the axis speed in rot/s.
Motion uses **Move Left** / **Move Right** for X and **Move Up** / **Move Down** for Y.
Moves must stay within the configured stage limits.

These are manual measurements. The Console requests no calibration distance and performs no automatic return.
Each marked point stores the captured encoder coordinates and raw pixel coordinates.
The Console fits a full 2 × 2 affine mapping with an offset, including camera rotation and effects across axes.
It uses all recorded points with equal weight. It does not average separate X and Y ratios.
Recording points alone does not calculate the mapping. Click **Calibrate** after completing the points.

The result shows RMS error and maximum error in pixels.
Reprojection error is the distance between each recorded pixel and the pixel predicted by the fitted mapping.
The same points determine the mapping and its error. This is not an independent validation measurement.
Maximum error above 2 px shows a warning. A defined, invertible mapping that passes geometry checks remains saveable and selectable.
Insufficient points or invalid geometry leave an unready draft, which can be saved for later correction.
You can add more points if necessary. The minimum remains 4 suitable points.
Repeat only for the other objectives that need calibration. Ordinary objective selection still permits any supported lens order.

## Edit and save XY points

Loading an affine profile restores its complete point data. Edit its name or pixel selections, remove incorrect points, or add captures.
Click **Edit profile** to load it. Click **Edit point** and select the feature in that saved image.
Click **Save point** to apply the correction.
Adding, editing, or deleting a point clears the previous calibration result. Click **Calibrate** again after the correction.
Do not change a point to represent a different chip feature from the other points.
Use **Save changes** to update the loaded profile. The saved revision must still match the loaded revision.
If another edit changed it, reload before saving. Use **Save copy** to create a separate profile.
Incomplete or undefined profiles can be saved, but remain unready and cannot be selected for Sample Search.
High error alone does not prevent saving or selection.
Loading or saving a profile causes no motion. Switching the calibration objective retains each objective's draft.

## Resolve calibration warnings and errors

**Usable with warning** permits saving and selection. An unready result retains a saveable draft but prevents selection.
The result shows the type, code, and **How to fix**. Both outcomes retain all recorded points.
Correct the affected points, then click **Calibrate** again.

| Result / code | Meaning | Corrective action |
| --- | --- | --- |
| Not enough points / `insufficient_points` | Fewer than 4 suitable points are recorded. | Record the same chip feature at more distinct X/Y positions. |
| Insufficient X/Y movement / `insufficient_axis_spread` | Positions lie along a line or do not constrain both axes reliably. | Add or replace points with positions spread across both axes. |
| Unstable image mapping / `unstable_mapping` | The mapping is singular or unstable. | Check that every mark identifies the same chip feature. Avoid stationary window marks. Record clear movement across both axes. |
| Point mismatch / `residual_too_large` | Maximum reprojection error exceeds 2 px. | Inspect the largest errors. Correct marks or recapture after settlement if necessary. The mapping remains usable when geometry checks pass. |

High error alone does not block the mapping. Insufficient points and invalid geometry still prevent selection.
Capture errors, such as a changed objective or stage reference, must be resolved before recording more points.
If the physical camera setup or turret profile changed, create a new profile for the affected objective.
A service restart or stage recalibration alone does not require a new saved calibration. Do not combine calibration points collected across stage restarts or reference changes.

## Measure lens offsets separately

Open **Lens Offsets** and create an offset profile. Its draft and saved profiles are separate from XY Calibration.
Use the same chip feature throughout both trials. Keep Insert fixed.

1. Select 5x and autofocus. Use small manual X/Y moves to center the feature.
2. Capture in **Lens Offsets**, click the feature, then click **Record center**.
3. Select 20x, autofocus, and manually center the same feature. Capture, mark, and record its center.
4. Repeat at 50x.
5. Start another trial with a new 5x center record. Repeat the 20x and 50x records.

Each selected center must be within 10 px of the raw image center.
Each trial uses its own 5x baseline. Complete at least 2 trials and inspect offset repeatability.
Recording a center does not move the stage. Focus success does not establish lens clearance.
You can delete incorrect pairs and add new trials. Save changes or save a copy as for XY Calibration.

## Select, import, and retain profiles

In **XY Calibration** or **Lens Offsets**, select an XY profile separately for 5x, 20x, and 50x.
Select the lens-offset profile independently. Each XY selector accepts only a ready profile for its objective.
The **Sample Search** operation tab also has a **5x** XY selector for automatic search.
Selection does not load or overwrite editing drafts. Clear a selection when that profile is not required.
Compatibility uses the last capture for each objective and checks raw image geometry and the turret profile.
Saved-profile comparison ignores differences in `insert_rotations`, `camera_session`, `microscope_instance`, `stage_instance`, and `stage_reference_revision` against current state or raw observations.
Missing or invalid stage identities and reference revisions remain unready.
A capture at another objective does not replace that objective's evidence.
If no capture exists for an objective, its selector requests a fresh frame for that objective.
Import or export JSON for the relevant profile type. Imports must not exceed 256 KiB.
Existing combined XY profiles remain readable. Choose an objective and click **Edit profile** to create an unsaved copy containing that objective only.
Save that copy as an independent profile. The original combined profile remains unchanged.
Import an old combined registration profile as a new XY copy for the chosen objective, or as an offset copy.
The original remains unchanged. Imported delta measurements do not become fabricated absolute point records.
Affine profiles use schema 2 and remain editable, including earlier profiles.
Historical paired profiles use schema 3. They retain their recorded method, coefficients, and point identities without automatic migration.
They remain readable and selectable when ready. Their point data is read-only and cannot be refitted.
To replace a paired profile, click **New 4-point calibration** and record a new set of observations.
Older profiles without a recorded Insert coordinate remain reusable when the other compatibility checks pass.
Delete only the intended saved profile. Deleting an old combined profile removes all its included objectives and clears their selections.

Saved XY and lens-offset profiles remain reusable after a camera, microscope-service, or stage-service restart, and after stage recalibration.
The human operator must check the physical setup before reuse. Profiles retain their original identities, reference revisions, coefficients, and point records as evidence.
Saved Insert positions remain evidence and do not restrict profile reuse. Keep Insert fixed while collecting calibration points and during an active search. Insert movement during an active search still blocks further work.
Turret revision and raw image geometry remain binding checks. Capture a new raw image after a restart or stage reference change.
A restart or stage reference change during an active search still stops further work. New calibration points must retain matching stage identities and references.
Exposure and gain remain observation evidence, not geometry bindings.
Brightness changes can still affect feature selection. Check the image before marking a point.
If a binding changes, inspect compatibility before reuse. Do not combine incompatible observations.
An unchanged encoder reference cannot detect a chip moved by hand.
Saved data survives a Console restart. In-memory operations do not resume automatically.
The deployed data root is `/var/lib/mg400/calibration/sample-search/`.
Raw images and evidence remain in `/var/lib/mg400/runs/sample-search/`.
The local preview uses temporary directories.
In the local **DEMO**, **Take stage control** acquires the simulated stage lease. The microscope images and operations are synthetic.
Live calibration still requires both stage and microscope control.

## Stop and resolve unknown results

Click **STOP** to cancel further work and request stage and microscope stops. Stop requires no control lease and remains available while another request is pending.
The stage can continue moving while it decelerates. Wait for measured settlement before another operation.
Read each device result separately. One confirmed stop does not confirm the other device stopped.
If a result is pending, unconfirmed, or unknown, inspect device state before another operation.
Do not repeat motion because a response is missing. Resolve changed references or identities before continuing calibration.
Sample Search Stop does not change furnace heat or gas policy. Release control when finished.
