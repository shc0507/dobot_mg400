[中文](sample-search.md)

# Sample Search: images, matching, and calibration

Sample Search in AI Chemistry Console captures raw images and saves XY calibration and lens-offset profiles.
Use **Test matching** to compare a saved reference with an image without moving the stage.
The Console checks calibration compatibility for each objective separately. It checks encoder readings for stability before capture.
The automatic 5x search sweeps a saved rectangular window, records view scores, and centers the marked target of the best match.
The separate 20x and 50x operations offer full-window search or current-view matching. The operator selects each method separately.
The 20x window comes from the selected 5x image. The 50x window comes from the selected 20x image.
`labctl search find` runs the searches from 5x to 50x as 1 command. See [Run the complete search with labctl](#run-the-complete-search-with-labctl).
Button names below use English UI text.

## Prepare and capture

Use physical commands only in a separately requested, supervised trial. Mark starts the physical commands.
Use simulated devices for development.
Check physical clearance before stage moves or lens changes. Image sharpness does not measure clearance.
Sample Search assumes that the operator has placed Insert fully in the furnace. The Console does not verify this starting position.
Keep Insert fixed. Check fresh encoder readings, valid stage references, and X/Y limits in Motion.
Select a ready turret profile. This workflow does not edit turret calibration.

1. Open the **Sample Search** workspace. For raw capture, open **Calibration**, then **XY Calibration** or **Lens Offsets**.
2. Take stage and microscope control. Do not take another client's lease.
3. Select the objective with **Select objective**. Changing the dropdown alone does not move the turret.
4. Run **Autofocus at current height**, then wait for its result.
5. Click **Capture raw frame**. Inspect the saved image and its measured position.

After releasing XY jog, you can request capture while the stage decelerates.
Capture reports waiting, settling, then capturing. It requires at least 3 distinct fresh telemetry and limit reports across a stable 0.5 s window.
Repeated copies of one report do not establish settlement. The wait times out after 10 s.
An active jog, native calibration or homing, or a stage fault blocks capture.
Capture starts no motion, lens change, or autofocus. Stop can cancel the wait.

The workspace has **Operation** and **Calibration** tabs.
In **Operation**, load the target under **Search image profiles**. Select the saved calibrations under **Calibration profiles**.
Use **Automatic search** to start each search and review its progress and results.
**Full automation** is a placeholder. It has no controls.

**Calibration** contains **5× Search Window**, **XY Calibration**, **Lens Offsets**, **Test Images**, and **Test matching**.
Raw frame evidence, the live microscope view, and microscope controls remain in **XY Calibration** and **Lens Offsets**.
**5× Search Window** also keeps its live view, X/Y controls, and microscope controls for recording the rectangle.
**Test matching** keeps its separate image capture.
Sample Search has no coordinate preview.
Live stage readings describe the current position. The saved image keeps its captured position separately.
In **XY Calibration** or **Lens Offsets**, clicking the live view requests a fresh raw capture.
If the displayed and captured image geometry matches, the click proposes a tentative feature selection. Otherwise, select the feature on the captured image.
The stream continues while you inspect the captured image. Video can lag behind the camera, so the live click does not identify a captured frame.
Refine the selection on the saved image before recording it.
XY Calibration uses **Mark point** without moving the stage.
Lens Offsets separates **Center feature**, which moves the stage, from **Record position**, which records the current encoder coordinates without movement.
You can adjust the stage manually between these actions.
A live click does not record a calibration point.

Autofocus starts at the current height. It keeps the native travel bounds and final focus checks.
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
7. Click **Save changes**. Select the saved window under **Operation → Calibration profiles**.

The Console calculates the other 2 corners by combining the recorded minimum and maximum X/Y values. It sends no movement or autofocus command when recording a corner.
Keep Insert and the stage reference unchanged between corner recordings. Recording requires fresh, healthy, stationary encoder readings.
Each corner keeps its measured Insert position, service identities, and stage reference as evidence.
A profile with missing corners can be saved as a draft. A search requires 2 valid corners with nonzero width and height, inside the current native stage limits.
Load a saved profile to replace either corner or rename it. **Save changes** updates that profile; **Save copy** keeps the original.
Upload and export use JSON. Delete removes the selected saved profile. Changing a profile does not rewrite existing search reports.
Window profiles remain under `/var/lib/mg400/calibration/sample-search/windows`.

## Manage search-image profiles

In **Operation**, use **Search image profiles** to save images of the same target at 5x, 20x, and 50x in 1 profile.
Each scan uses the image for its objective. The 20x scan follows 5x, and the 50x scan follows 20x. You can add each higher-magnification image before starting its scan.

1. Click **New profile**. Keep the date-based name or enter a different name.
2. Upload a PNG or JPEG in each objective's card. You can save a partial profile.
3. Click the target center in each image. The crosshair shows the selected point. An unmarked image uses its geometric center.
4. Click **Save changes** to store the images and marked points. Select the saved profile for the search.

For an existing profile, select its name and click **Load profile**. Check the preview for the objective you plan to use.
Click **Large view** to enlarge the previews together. Click **Small view** to restore the compact layout.
Use **+** and **−** to zoom each preview independently. Drag the enlarged image to inspect another area. The target stays on the same feature.
Click **Edit profile** to manage the images or change the name. Clicking a preview also opens the editor and marks the target.
Use **Save copy** to preserve the original or **Delete profile** to remove it.

The marked point identifies the feature that should finish at the center of the microscope view.
The matcher transforms this point from the reference image into each captured image. The selected XY calibration converts that displacement to stage rotations.

Replacing 1 image preserves the other images. Each upload is limited to 20 MiB and 40,000,000 decoded pixels.
Profiles remain under `/var/lib/mg400/calibration/sample-search/search-images`.
**Test Images** uses a separate library under Calibration. Those images do not appear in Operation and are not copied automatically.
Clearing or replacing a search preserves both image libraries and all calibration profiles.

## Run an automatic 5x search

The scan covers the saved rectangle in alternating rows with fixed spacing between captures.
It does not detect window edges or use scores to omit parts of the rectangle.
The fixed-window workflow has no dynamic edge, frontier, route-graph, or turnback logic.
The operator defines a rectangle that is appropriate for the sample and the current hardware setup.
This operation moves physical equipment. Check clearance and native X/Y travel limits before starting; keep Insert fixed.

1. In **Operation → Search image profiles**, load a profile with a 5x image. For a new target, upload and save its image first.
2. Under **Calibration profiles**, select a saved **5× search window** and a ready **5× XY profile**.
   A defined mapping with a high-residual warning remains usable.
3. Prepare the physical 5x objective, focus, and illumination. Take stage and microscope control.
   Search trusts the operator's preparation. It does not run autofocus, capture a startup focus image, or require reported 5x identity before starting.
4. Open **Automatic search → 5×**. Adjust **Movement per capture**. Check the estimated capture count. Click **Preview grid** to inspect the plan.
5. Click **Start search**. The stage moves directly to the first capture point at the rectangle's minimum X and Y.
   It then sweeps alternate rows in opposite directions. Do not jog or change profiles during the scan.
6. Wait for the rectangular sweep. The Console moves the marked point of the best match to the microscope view's center, even below the reporting threshold.
7. Inspect the final measured position and top 5 views. Save the report and any images you need before clearing or replacing the search.

### Set the distance between captures

Full-window scans at 5x, 20x, and 50x use the **Movement per capture** slider. Choose a whole percentage from 15% to 50%.
The percentage applies to the shorter side of the raw image. At the default 33%, a 1944 px side gives a requested gap of 642 px.
Increase the gap for fewer captures. Decrease it for more overlap. The browser remembers the setting for each objective.
This setting has no effect on **Match current view**.

To set the gap in pixels, open **Advanced settings**. Use **Scan spacing (pixels)**.
Enter an integer from 1 to 2000. It must not exceed half the shorter side of the raw image.
The Console shows the approximate overlap and capture count. It estimates scan time from completed full-window scans at the same objective when available.
It keeps only timing totals in memory. After restart, only current completed full-window results contribute to those totals.
During the scan, it estimates the time remaining.

The selected full XY matrix converts pixel spacing to encoder rotations, including camera rotation and cross-axis effects.
The 5x plan includes both rectangle boundaries. It divides each stage axis evenly, reducing spacing as needed to fit those boundaries.
The 20x and 50x plans follow the axes of the parent image and keep its rotation and shear. They use a small inward margin for encoder rounding. Their spacing can be slightly smaller to fit the footprint.
Encoder rounding can also make small spacing differences. Matching scores and the reporting threshold never change the grid or its spacing.
Before starting, the Console checks the planned count against the limit of 10000 points.
Increase spacing within its allowed range or reduce the window if the plan is too large.
This is a planning limit, not a storage guarantee. Each search retains at most 2 GiB of images and a 16 MiB report. A storage limit ends the search as incomplete and preserves its last valid report.
Scan spacing controls the distance between captures. It does not control motor velocity.
Movement uses existing absolute stage targets and native speed, limits, and faults.

The first positioning move and final best-view return use direct absolute targets through the existing stage handler.
Each moves Bottom (Y) before Top (X), without splitting travel into scan-spacing steps.
Native command completion and cooldown still apply to each axis.
After the full request, the Console waits for fresh stationary readings. It accepts the native stage handler's successful completion without an additional X/Y target comparison.
Regular travel between grid captures remains split when needed to respect the calibrated scan-spacing bound.
A full-window sweep captures and matches only planned fields. It does not require edge or route evidence from images taken during travel.

Before starting, **Preview grid** shows the planned capture count, rows, and columns without moving equipment.
Progress shows completed and remaining grid positions and the total planned count.
The Console saves the grid, spacing, completed views, scores, and next target for continuation.

The Console moves Bottom (Y) before Top (X). It does not move Insert or change the objective.
Each planned view waits for native movement completion and fresh, healthy, stationary encoder readings, then captures a raw image.
A capture uses the settled readings of the move before it. If the stage moved after them, the capture waits for new settled readings.
The Console compares each image while the stage moves to the next view. It finishes every comparison before it selects a target.
The first capture occurs at the first grid point. Search sends no autofocus or objective-selection commands.
Views and Resume retain the operator-prepared focus height with `height_retained` evidence.
Retaining height does not verify focus. Inspect sharpness if the sample surface height varies.
The report keeps the reported objective and focus state as evidence, separate from the search objective that the operator prepared.

Every processed view records its requested target, measured X/Y/Insert, image, score or unavailable score, and matching result.
An image without a geometric match remains a processed view. It does not cause edge turnback or block the remaining sweep.
The acceptance threshold is reporting information only. It cannot stop scanning or block the move to the best match.
The score describes matching quality, not the probability of target identity. Undefined or invalid geometric transforms do not receive a fabricated score.
If no view has a valid score, the scan finishes without a best-view return. Review the captured images and reference settings.

The highest score selects the target. Several views can show this target with nearly the same score.
Calibration errors grow with the distance from the image center. Therefore, the Console uses the view with the target closest to its image center.
This choice includes only views within 3 points of the highest score. Their calculated targets must agree within 10% of the shorter image side.

For new searches, the final target equals the winning capture position plus the calibrated movement from the matched point to the raw-image center.
The full XY conversion includes camera rotation and cross-axis effects. No final rematch or repeated correction is sent.
The winning card shows the saved image before centering. Its yellow circle marks the selected target, not the outlined window's geometric center.
The card lists the capture position, requested center, move status, and measured position after movement separately.
The report preserves the winning image's full footprint in stage rotations before this final move. By default, that footprint defines the 20x search area.
It does not shift with the final centering move. It does not expand to its bounding box or to the original whole rectangle. A completed sweep does not prove that it covered the whole physical chip.
The Console keeps partial results. A partial result does not prove that the target is absent or that the search covered the whole chip.
Search records requested targets and measured capture coordinates separately. It does not issue `stage_target_mismatch`, pause with `no_encoder_progress`, send additional corrections, or reject the final best-view return after the native handler reports success. Planned absolute segments advance by their requested endpoints, so a small encoder variation cannot cause an endless correction loop. Native errors, faults, limits, and sensor-readiness checks remain. Completion is recorded as `native_completed`, not verified exact arrival.

Automatic Sample Search assumes that nobody moves X/Y outside its commands during a run.
Differences from the last saved X/Y pose do not block capture, search continuation, or Resume.
The Console still requires fresh, healthy, stationary feedback.
Native faults, limits, Stop, control, identity, reference, profile, and Insert checks still apply.

Each of the top 5 captured views at 5x, 20x, and 50x has a **Center this target** button.
The run must be inactive. A partial run can supply a target, but it does not enable the next objective's search.
Prepare the result's objective and focus. Click the button on the image you want to use.
The Console converts that image's yellow-circle position to an absolute X/Y target with the scan's saved XY calibration.
It moves Y, then X, without moving Insert, changing lenses, refocusing, or capturing another image.
The score threshold does not block this move.

After the move succeeds, that image becomes the selected target.
A 5x choice supplies the window for new 20x searches. A 20x choice supplies the window for new 50x searches.
The original scores and automatic winner remain in the report. The report saves the choice separately as `target_choice`.
The selected image's window remains its original capture footprint, before centering.
Existing child reports keep their evidence. A different 5x choice requires a matching 20x result before a new 50x search.

**Pause** finishes the current bounded action and retains progress. **Resume** checks the saved setup and continues from the saved next target without autofocus.
The time limit pauses the scan. Resume grants another time interval while retaining the saved grid, spacing, completed views, scores, and total elapsed time.
**Stop search** cancels further work and requests stage and microscope stops. Read each device's result separately. A heavy stage can continue while decelerating.

### Keep or clear a search result

The Console keeps only the current search for each objective. It has no search history.
Before you clear a search or start another at the same objective, save any results you need.
Click **Download report JSON** for the report. Use **Open saved image** to save each image separately.

Stop an active search first. If a cancelled or interrupted capture is still writing, wait until its native snapshot writer is idle.
Click **Clear search** to delete the displayed search. Starting another search at the same objective replaces it.
Both actions delete that search's images, report, progress, and temporary capture files. You cannot resume the deleted search or open its links, even after a restart.
Deletion requires a valid search ID, file paths inside that search's folder, and no active search worker.

Searches at other objectives, image profiles, Test Images, calibration profiles and captures, settings, and aggregate fault counters remain.
Neither action removes loose files from the shared calibration folder or old archives. An upgrade does not delete old archives.
Direct links to archived files may work until a separate cleanup.

After a Console restart, no run resumes automatically. Compatible Operation searches resume with their saved grid and spacing after context checks.
For legacy searches that used calibration Test Images, dynamic search, or adaptive spacing (`adaptive_fixed_window_v1`), start a new search with an Operation image profile.
Resume does not convert these searches.
For compatibility, the API returns an empty `history` list.
The state API exposes `refinements_by_objective` for 20x and 50x. For existing clients, the legacy `refinement` field remains the 20x entry.
The API uses `fixed_window_v1` with `step_px`. If a new plan or search omits `step_px`, the Console uses 33% of the shorter raw image side.
The API rejects the removed `scan_pace` setting.
New runs record `reference_scope=search_images`. Legacy boolean `initial_autofocus` values are ignored and never start autofocus.
New defaults and requests omit this setting.

## Run the follow-up 20x search

The **20×** tab becomes available after a completed 5x scan has a winning image and a saved footprint.
Choose **Full window search** or **Match current view** in this tab.
Both methods use the selected 20x XY calibration and the saved 20x image.
Any full scan uses the selected 5x image footprint, preserving its rotation and shear.

1. Finish the 5x scan. Keep that result until you start the 20x search.
2. Save a 20x image and its marked center in the same search-image profile. You can add it after the 5x scan.
3. Under **Calibration profiles**, select a ready **20× XY profile**. Manually select and focus the 20x lens.
4. Open **Automatic search → 20×**. Select the search method.
5. For **Full window search**, adjust **Movement per capture**. Click **Preview grid** to inspect the plan.
6. Click **Start search**. Inspect the saved images, measured coordinates, and marked-center result when it finishes.

### Choose the search method

**Full window search** is the default. It scans every planned field in the selected 5x image footprint.
After the sweep, it centers the marked point of the best match.
The reporting threshold cannot stop the scan or block this move.

**Match current view** first captures at the current prepared stage position. It does not move to the first grid point.
If the image has a usable geometric match, the Console calculates 1 centering move with the full XY mapping.

After native completion and settled readings, it captures and matches a new image for review.
When the review has a geometric match, the report shows the remaining pixel offset.
A missing review match leaves alignment unverified. Neither review result triggers another move or a full-window scan.
Check the review image and measured result. The Console does not send repeated alignment corrections.

If the initial image has no usable geometric match, the operation ends with a no-match result and sends no stage movement.
It does not start a full-window or nearby search automatically. Select **Full window search** and start it separately to scan the parent window.
A no-match 20x result does not enable 50x.
Native motion errors and unavailable sensor feedback still use the existing recovery and stopping rules. They do not trigger a replacement scan.
The Console does not report these failures as no match.

The threshold remains reporting information for both methods. A below-threshold geometric match can still produce a centering move.
The report distinguishes current-view matching from a completed grid scan. It retains the chosen method, initial image, and any review evidence.
Completing current-view matching does not claim full-window coverage.
Each run pins `search_method=full_window` or `search_method=match_current_view`. 5x runs and older runs use `full_window`.
**Match current view** is available only at 20x and 50x.
Pause and Resume preserve the selected method and recorded progress.
Resume cannot continue legacy automatic-fallback scans.

The 20x scan uses the saved stage-coordinate footprint directly. Starting either method does not require or automatically apply a lens-offset profile.
Neither method moves the lens or focus motor.
The operator prepares the physical objective, focus, and illumination. Search trusts this preparation.
It does not run startup autofocus, capture a startup focus image, or require the reported objective to match before starting.
Native stage limits and existing command handling remain active.
The confidence threshold remains informational. Only 1 search runs at a time. Switching tabs does not start or stop movement.
The 20x report keeps the 5x search identifier and a copy of the selected footprint. Clearing or replacing 20x leaves the 5x result intact.
Clearing or replacing 5x preserves the current 20x result. You cannot use the deleted 5x result to start another 20x search.
New searches pin `finish_mode=marked_center_v1`. Older resumable searches retain their saved capture-position return behavior.
Both methods retain the winning 20x image's original footprint before centering.
By default, that footprint defines the follow-up 50x area. **Center this target** can select another ranked 20x image instead.

### Return to the parent target after changing lenses

The 20x tab offers **Return to 5× target**. The 50x tab offers **Return to 20× target**.
Use this separate move to compensate for the center shift after changing lenses.

1. Under **Calibration profiles**, select a ready saved **Lens offset profile**.
2. Manually select and focus the physical lens for the open 20x or 50x tab.
3. Click the return button for that tab. Wait for its result before starting a search.

The parent is the selected 5x result for 20x, and the selected 20x result for 50x.
Use its explicit target choice, or its automatic winner if you did not choose another image.
New profiles store sequential offsets: 20x relative to 5x, and 50x relative to 20x.

| Open tab | Absolute return target |
| --- | --- |
| 20x | Selected 5x center + 20x offset |
| 50x | Selected 20x center + 50x offset |

An explicit return from 5x to 50x adds both sequential offsets to the 5x target.
The Console converts older profiles' 5x-based offsets when calculating these moves. It preserves their stored values.

Repeated clicks request the same absolute target. They do not add offsets to the current stage position.

This button moves Y, then X. It does not move Insert, select a lens, autofocus, capture, or start a search.
Only this button requires the selected offset profile.
The move does not shift the saved search windows. The 50x window still comes from its matching 20x result.
Control, native bounds, faults, fresh healthy stationary feedback, and active setup checks remain.
The saved parent result must retain stage identity, reference, and Insert continuity with the current setup.
A saved Lens Offsets profile remains usable after a new turret calibration. A turret calibration that changes after the parent search still blocks the move.
A partial parent can supply this move, but it does not enable the next objective's search.
The result records the requested and measured positions separately, without an extra X/Y target comparison.
Readiness and results identify the parent objective with `source_objective`.
The `scan/center-parent` route takes the immediate parent run ID. The `scan/center-5x` route remains compatible and uses an explicit 5x source.

## Run the follow-up 50x search

The **50×** tab becomes available after either 20x method finishes with a winning image and a saved footprint.
Choose **Full window search** or **Match current view** independently of the 20x method.
Both use the selected 50x XY calibration and the saved 50x image.

1. Finish the 20x operation. Keep the matching 5x and 20x results until you start the 50x search.
2. Save a 50x image and its marked center in the same search-image profile. You can add it after the 20x operation.
3. Manually select and focus the 50x lens. Under **Calibration profiles**, select a ready **50× XY profile**.
4. Open **Automatic search → 50×**. Select the search method.
5. For **Full window search**, adjust **Movement per capture**. Click **Preview grid** to inspect the plan.
6. Click **Start search**. Inspect the saved images, measured coordinates, and marked-center result when it finishes.

**Match current view** uses the same initial comparison, centering move, and review capture as 20x.
If the initial image has no usable match, it ends with a no-match result without moving the stage or starting a scan.
Any full scan uses the selected 20x capture footprint, including rotation and shear. The preceding centering move does not shift it.
The 50x search does not reuse the larger 5x area.
Fixed spacing, the reporting-only threshold, native command handling, and manual lens/focus rules remain the same as 20x.
The 50x report keeps the 20x search identifier and footprint. Clearing or replacing 50x preserves the 20x and 5x results.
Clearing or replacing 20x preserves the current 50x result. You cannot use the deleted 20x result to start another 50x search.
A paused or interrupted 50x run can still resume from its own saved setup if it passes the existing resume checks.
Only 1 search runs at a time. Each objective keeps its own method, settings, progress, and results.
Start each objective separately. Finishing 20x does not start 50x, change the lens, or run autofocus.

### Read motion warnings and fault statistics

If readings are missing or stale, motion continues, or a status read fails, the Console retries reads for up to 10 s.
This deadline includes stage cooldown and settling before capture. All axes must report readiness after cooldown before the next axis command or capture.
The Console shows the cause and remaining time, including cooldown. On timeout, the search stops with an error.
The Console reports an axis that is not ready separately from a target outside the travel limits.

An accepted movement keeps its original command receipt. Missing feedback never authorizes a duplicate unknown command.
While that command awaits completion, recovery still retries reads only. It uses a fixed 10 s completion-feedback deadline and reports `stage_feedback_timeout` on expiry.
The Console retains the first and latest rejected snapshots, axis causes, report ages, and command identity.

The Console can retry the same absolute axis target only in these cases.

- The stage reports that the motor stopped without reaching its target. A difference in the settled reading alone does not trigger a retry.
- The stage explicitly refuses the command because of cooldown. The refusal can name the stage or the individual axis.
- The stage clears a recoverable fault. The Console verifies the result and checks that the reference did not change.

These cases share a limit of 10 retries after the initial attempt, for 11 attempts total. The Console never repeats completed axes or relative jogs.
Each retry requires matching command receipts, fresh healthy stationary readings, completed cooldown, unchanged context, and a target within calibrated limits.
The log keeps each attempt and the original failure. If all attempts fail, the search reports `stage_retry_exhausted` and the last cause.

Before recovery, the Console records the fault. It checks that all axes are stationary and encoder feedback is fresh and trusted.
It sends `clear_fault` with `preserve_reference=true`. Automatic search cannot set a new zero after tracking loss.
The Console updates the search context only if the receipt matches and the Stop revision increases exactly once.
Before work continues, all axes must report healthy stationary readings and readiness for positioning.
Firmware fault detection and manual [recovery in Motion](stage-panel.en.md#recover-a-lost-position) remain unchanged.

The following conditions interrupt the scan immediately.

- A Stop request, loss of control, or an unknown command outcome.
- A stage refusal for any reason other than cooldown.
- An unrecoverable fault, disconnected encoder, magnet fault, encoder hardware or reference fault, or untrusted encoder feedback.
- Failed or unconfirmed fault recovery.
- A change in identity, reference, profile, or limits.
- Insert movement.

Expand **Diagnostics** below **Full automation**. The panel starts collapsed.
The **Warnings and errors** log retains timestamps, severity, causes, retry counts, and measured position differences.
**Stage fault statistics** persists counts by axis, code, and recovery outcome across searches and restarts.
**Reset fault statistics** clears only those counters. It does not clear device faults, erase saved logs, or reset an active retry budget.

## Run the complete search with labctl

`labctl search find` looks for 1 feature at 5x, then at 20x and 50x. It uses the same searches, limits, and checks as the workspace.
This command moves physical equipment. Run it only at the operator's request.

Prepare the search:

1. Save the feature images in 1 search-image profile. Include an image for each lens from 5x to the last lens.
2. Under **Calibration profiles**, select the 5x search window, an XY profile for each lens, and a ready Lens Offsets profile.
3. Bring the sample under the microscope. `labctl transfer microscope` moves the stage to the saved position.
4. Check the physical clearance of each lens that the search uses.

Then run the command:

```bash
labctl search find --reference "NAME" --to 50x
```

The command does these steps in order:

1. Select the 5x lens. [Focus](#focus-in-the-complete-search) it.
2. Sweep the full 5x window and center the best match.
3. Select the 20x lens. Focus it.
4. Return to the 5x target with the saved lens offset.
5. Match the current view. If this view has no match, run a full-window search in the winning 5x image footprint.
6. Repeat steps 3, 4, and 5 for 50x with the 20x target.

`--to` names the last lens. With this option, the operator also states that each lens up to the last lens clears the sample. The system cannot check this clearance.
`--movement` sets the movement per capture for full-window searches. The default is 45%. The range is 15% to 50%.

This command treats a match below the reporting threshold as no match. The threshold still does not change the searches themselves.
If a full-window search finds no match, the command stops at that lens and reports `not_found`.
If a lens change, focus, or a move fails, the command stops and sends no further step.
If the stage is outside the 5x search window, the command sends no lens change and no movement.

The command takes stage and microscope control. At the end, it releases the devices that it took. After an unknown result or an interrupt, it keeps them.
Ctrl+C stops the search, the stage, and the microscope.
Each search replaces the saved search at the same lens.
The result lists each step with its lens, method, score, and duration.

For single steps and for images that you crop from 1 picture, see [Agent CLI](agent-cli.en.md#sample-search-and-sample-transfer).

### Focus in the complete search

The focus height changes by almost the same number of pulses at each change between 2 lenses. `find` uses this difference to shorten the focus:

1. After the lens change, it moves the focus motor by the measured difference between the 2 lenses.
2. It scans down through a short range around that height. It scores 3 new pictures at each stop with the sharpness score of the native autofocus.
3. It stops after the sharpness falls on both sides of a peak. It returns to the peak and checks the sharpness again.

| Lens | Range around the known height | Distance between stops |
| --- | --- | --- |
| 5x | ±750 pulses | 250 pulses |
| 20x | ±300 pulses | 60 pulses |
| 50x | ±250 pulses | 50 pulses |

The native autofocus runs from the height at the lens change in these cases:

- No difference is known for this change between lenses.
- The known height is outside the saved autofocus range of the lens.
- The short scan shows no clear peak, for example after a sample with another thickness.

All focus moves stay inside the saved autofocus range of the lens, measured from the height at the lens change.
For 5x, the command assumes that the lens in use at the start is in focus. If it is not, the short scan shows no clear peak.

Each focus at 20x and 50x saves the measured difference from the next lower lens. No calibration is necessary.
The file is `focus-heights.json` in `~/.local/state/labctl`. `MG400_AGENT_STATE_DIR` selects another folder. Delete the file to measure all differences again.

`labctl search focus --to 50x` runs only the lens changes and the focus, without a search or a stage move. As with `find`, `--to` states that each lens clears the sample.
In the result, `focused_by` is `known_height` or `autofocus`.

## Prepare calibration test images

Open **Calibration** → **Test Images** to prepare images for matching tests.
These sets are separate from Operation search-image profiles.
A reference set can contain separate images for 5x, 20x, and 50x. Partial sets are allowed.

The **Saved test image sets** list shows saved sets. Use **Load / Edit** to open a set or **Delete test image set** to remove it.
Create and edit reference sets in this tab. **Test matching** uses only saved revisions and does not edit them.

Edit one objective at a time. Updating its image does not replace the other objectives' images.
Changing the objective or set retains unsaved edits. **Unsaved drafts** lists these drafts separately from saved sets.
Use **Continue editing** to reopen a draft. Drafts remain in this page and are unavailable in **Test matching**.

1. Click **New test image set**. Enter a name and an optional chip ID.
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

Open **Calibration** → **Test matching** to compare one saved Test Images reference with one test image.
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
The loaded reference is independent of unsaved edits in **Test Images**.
To use those edits, save them in **Test Images**. Click **Load reference** again.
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
Another microscope can show the sample as a mirror image, which rotation cannot correct. Matching compares the saved reference and its mirror image, and keeps the orientation with the stronger evidence.
If the mirror image matched, the `mirrored` field in the result is `true`. A mirrored reference does not need a flip before the upload.
Candidate overlays show the transformed anchor, match-region polygon, and corresponding feature points.
Coordinates remain in the original image pixels after internal cropping, resizing, or mirroring.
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
**Test matching** compares images without moving equipment. The operator starts the fixed-window scan separately under **Automatic search → 5×**.

The JSON report records the exact reference revision, selected objective, algorithm identifier, input identities, and available capture evidence.
Completed image results include the OpenCV and Python versions. Input SHA-256 hashes identify the retained reference and test files.
Each **Test matching** job retains copies of the reference and test images used for matching.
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

**Automatic search → 5×** has a separate reporting threshold. Copy your tested value into that field before starting.
The browser stores separate preferences for Test matching and automatic search. Each search pins its threshold and score version with the reference and window profile.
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
Insufficient points, invalid geometry, or an undefined or nonfinite conversion leave an unready draft, which can be saved for later correction.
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
If the physical camera setup changed, create a new XY profile for the affected objective.
If the turret profile changed while you collected points, start a new calibration for that objective.
A service restart or stage recalibration alone does not require a new saved calibration. Do not combine calibration points collected across stage restarts or reference changes.

## Measure lens offsets separately

Open **Lens Offsets** and create an offset profile. Its draft and saved profiles are separate from XY Calibration.
The live microscope and compact controls are at the top. Profile controls and the 3 lens cards use the full width below.
Use the same physical chip feature at all 3 lenses. Keep Insert fixed. Take stage and microscope control.
Record 1 position at each lens. A second trial is not required.

1. Select 5x through **Microscope controls**. Focus on the feature. Place it at the crosshair, using manual adjustment or **Center feature**.
2. Make the final adjustment manually. Wait for the stage to stop. Click **Record position** to save the current 5x coordinates.
3. Select 20x and focus on the same feature. Center it, adjust manually, and click **Record position** after the stage stops.
4. Select 50x and repeat the same steps for the same feature.
5. After you record all 3 positions, save the profile.

The 20x offset equals its recorded position minus the 5x position.
The 50x offset equals its recorded position minus the 20x position.
A profile with all 3 recorded positions is ready.

**Center feature** is optional. Select the lens's ready XY profile, then click the feature in the live view.
Check or adjust the mark in the captured image. Click **Center feature** to request 1 absolute X/Y move using that profile's full mapping.
The Console moves Y, then X, through the existing stage handler. This gives a rough centered position and does not record calibration coordinates.
Use a fresh capture for each centering request. The Console uses each capture for only 1 centering request. It does not check the final image or repeat the correction.
The Console keeps the source image, mark, requested target, selected profile, and measured result as evidence.
The crosshair shows the image center. There is no 10 px center requirement. The human decides when alignment is satisfactory.

If only the turret profile or its revision differs from the saved XY calibration, **Center feature** shows a warning. You can use that conversion for rough centering. Check the crosshair and adjust by hand before you record.
The Console still blocks centering if the turret profile or its revision changes after capture. All other checks stay in effect. Rough centering does not change saved profiles.

**Record position** reads fresh, healthy, stationary encoder coordinates. It sends no movement, autofocus, or capture command.
Recording does not require an image, an XY profile, or a previous centering move.
Recording a lens again replaces only that lens's coordinates. The Console recalculates affected offsets without deleting the other lens positions.
Incomplete drafts remain saveable.
Lens Offsets keeps the existing checks for bounds, faults, control, Stop, and the active identity, reference, Insert, and applicable profiles.
Review tabs do not change the physical objective. Select the lens through **Microscope controls**. Focus success does not establish lens clearance.
Starting an automatic search does not require or automatically apply this offset profile.
The separate **Return to 5× target** and **Return to 20× target** buttons use the selected profile after an explicit click.
Save changes or save a copy as for XY Calibration.

### Edit recorded coordinates

Each lens shows its X/Y coordinates in rotations and its offset reference.
The 20x card shows its offset from 5x. The 50x card shows its offset from 20x.
To change an existing profile:

1. Select the saved profile. Click **Edit profile** to load its editing draft.
2. Click **Edit values** for 5x, 20x, or 50x. Enter **X (rot)** and **Y (rot)**.
3. Click **Apply** to update the draft. Click **Save changes** to save the profile.

For 20x or 50x, **Edit offset** edits the X/Y offsets directly in rotations.
Enter the offsets, then click **Apply**.
For 20x, the Console sets its coordinates to the 5x coordinates plus the entered offsets.
For 50x, it sets its coordinates to the 20x coordinates plus the entered offsets.
The selected lens and its reference lens both need recorded positions. The 5x offset remains 0 / 0 and has no offset editor.
Click **Save changes** to save the updated draft.

**Cancel** discards that lens's unapplied edits.
Apply recalculates offsets from the recorded positions.
Editing 5x coordinates changes only the 20x offset. Editing 20x changes both offsets. Editing 50x changes only the 50x offset.
Numeric editing sends no device commands and needs no image, XY calibration, or device control.
It is unavailable while another Sample Search operation or an automatic search is active.
The Console marks changed coordinates as **Operator-edited** with `source=operator_edit`. It preserves the original readings, Insert position, bindings, and setup evidence.
Repeated edits keep this provenance.
These edits are not new encoder measurements.
If a lens has no recorded coordinates, use **Record position** first.
Historical profiles with ambiguous coordinates also require a new record for that lens. The Console does not invent absolute coordinates from offset averages.

## Select, import, and retain profiles

In **XY Calibration** or **Lens Offsets**, select an XY profile separately for 5x, 20x, and 50x.
Select the lens-offset profile independently. Each XY selector accepts only a ready profile for its objective.
In **Operation → Calibration profiles**, select the search window, lens offsets and separate XY profiles for **5×**, **20×** and **50×**.
Switching search tabs keeps these selections.
Selection does not load or overwrite editing drafts. Clear a selection when that profile is not required.
The Calibration tab checks the raw image geometry and turret profile of the last capture for each objective.
Automatic search can reuse a saved XY profile even if the turret profile ID or revision has changed since calibration.
The Console ignores `turret_profile_id` and `turret_profile_revision` only when it compares the saved XY profile with the current setup.
Saved Lens Offsets profiles follow the same rule. Older offsets do not need a new recording after a turret calibration.
This exception does not change the manual calibration checks.
The Console keeps the original calibration records and bindings. It still checks the raw image dimensions and the XY conversion for the selected objective.
Saved-profile comparison ignores differences in `insert_rotations`, `camera_session`, `microscope_instance`, `stage_instance`, and `stage_reference_revision` against current state or raw observations.
This exception applies only to saved-profile compatibility.
Missing or invalid stage identities and reference revisions remain unready.
A capture at another objective does not replace that objective's evidence.
If no capture exists for an objective, its XY selector requests a fresh frame for that objective. **Record position** needs no image.
Import or export JSON for the relevant profile type. Imports must not exceed 256 KiB.
Existing combined XY profiles remain readable. Choose an objective and click **Edit profile** to create an unsaved copy containing that objective only.
Save that copy as an independent profile. The original combined profile remains unchanged.
Import an old combined registration profile as a new XY copy for the chosen objective, or as an offset copy.
The original remains unchanged. Imported delta measurements do not become fabricated absolute point records.
Affine profiles use schema 2 and remain editable, including earlier profiles.
Historical paired profiles use schema 3. They retain their recorded method, coefficients, and point identities without automatic migration.
Their geometry and binding checks still apply.
They remain readable and selectable when ready. Their point data is read-only and cannot be refitted.
To replace a paired profile, click **New 4-point calibration** and record a new set of observations.
New lens-offset profiles use schema 5 and store 1 position per lens with sequential offsets.
Older offset profiles remain readable, selectable, and exportable with their original stored convention. Saving alone does not convert them.
Use the updated Console to load schema 5 profiles.
The first position record, edit, or deletion converts an older draft to schema 5.
The complete original profile remains in `legacy_profile` as evidence.
Only unique recorded positions can populate the new position fields. Historical averages do not become measured positions.
Older profiles without a recorded Insert coordinate remain reusable when the other compatibility checks pass.
Delete only the intended saved profile. Deleting an old combined profile removes all its included objectives and clears their selections.

Saved XY and lens-offset profiles remain reusable after a camera, microscope-service, or stage-service restart, and after stage recalibration.
The human operator must check the physical setup before reuse. Profiles retain their original identities, reference revisions, coefficients, and point records as evidence.
Saved Insert positions remain evidence and do not restrict profile reuse. Keep Insert fixed while collecting calibration points and during an active search. Insert movement during an operation, including an active search, still blocks further work.
Each capture and Resume must match the turret profile and revision that were active when the run started.
If either changes during a search or while paused, start a new search.
Image-based operations still check raw image geometry and the bindings to the selected turret profile.
Capture a new raw image after a restart or stage reference change before marking an XY point or using **Center feature**.
**Record position** uses current device state without an image. Do not combine positions collected across a restart or stage reference change.
A restart or stage reference change during an operation, including an active search, still stops further work. New calibration points must retain matching stage identities and references.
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

Click **Stop search** in the scan panel or **STOP** in the workspace header.
Both buttons cancel further work and request stops for the stage and microscope.
Neither requires a control lease or an agent operator grant. You can request a stop while another request is pending.
During autofocus, **STOP** can cancel further work while the Console reads stage feedback.
The stage can continue moving while it decelerates. Wait for measured settlement before another operation.
Read each device result separately. One confirmed stop does not confirm the other device stopped.
If a result is pending, unconfirmed, or unknown, inspect device state before another operation.
Do not repeat motion because a response is missing. Resolve changed references or identities before continuing calibration.
Sample Search Stop does not change furnace heat or gas policy. Release control when finished.
