[中文](sample-search.md)

# Sample Search: images, matching, and calibration

Sample Search in AI Chemistry Console captures raw images and saves XY calibration and lens-offset profiles.
Phase 0 adds saved reference images and image-only test matching.
Phase 1 adds measured capture settlement, independent compatibility checks for each objective, and read-only coordinate previews.
Phase 2 adds a bounded automatic 5x search with image-based rim estimates, saved progress, full-area exploration, and ranked candidate return.
Automatic 20x and 50x refinement and agent commands remain outside the current scope.
Button names below use English UI text.

## Prepare and capture

Use physical commands only in a separately requested, supervised trial. Mark starts the physical commands.
Use simulated devices for development.
Check physical clearance before stage moves or lens changes. Image sharpness does not measure clearance.
Sample Search assumes that the operator has placed Insert fully in the furnace. The Console does not verify this starting position.
Keep Insert fixed. Check fresh encoder readings, valid stage references, and X/Y limits in Motion.
Select a ready turret profile. This workflow does not edit turret calibration.

1. Open the **Sample Search** workspace and its **Sample Search** tab.
2. Take stage and microscope control. Do not take another client's lease.
3. Select the objective with **Select objective**. Changing the dropdown alone does not move the turret.
4. Run **Autofocus at current height**, then wait for its result.
5. Click **Capture raw frame**. Inspect the saved image and its measured position.

After releasing XY jog, you can request capture while the stage decelerates.
Capture reports waiting, settling, then capturing. It requires at least 3 distinct fresh telemetry and limit reports across a stable 0.5 s window.
Repeated copies of one report do not establish settlement. The wait times out after 10 s.
An active jog, native calibration or homing, or a stage fault blocks capture.
Capture starts no motion, lens change, or autofocus. Stop can cancel the wait.

The live microscope view stays visible in Sample Search, XY Calibration, and Lens Offsets.
Live stage readings describe the current position. The saved image keeps its captured position separately.
In a calibration tab, clicking the live view requests a fresh raw capture.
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

## Run an automatic 5x search

This search moves physical equipment. Prepare the chip, lighting, clearance, and control leases before starting.
Start with a focused chip view inside the furnace window. The opening can be circular or oval and larger than the camera view.
The Console estimates the visible rim from images. It does not require a trained model or a separate rim calibration.
Keep the existing XY calibration and turret profile ready. Image quality and actual rim recognition still require supervised physical validation.

1. In **Reference images**, save the 5x image, anchor, match region, and exclusions for the target.
2. Return to **Sample Search**. Below the automatic search card, select the saved **5x** XY profile. A ready mapping with a high residual warning remains usable.
3. Select the physical 5x objective and focus on a clear view inside the opening. Keep Insert fixed.
4. Take stage and microscope control. In **Automatic 5× search**, select the **5× reference**.
5. Open **Search settings**. The defaults are a 200 raw px scan step, 100 views, 30 min, and a 10 px center tolerance. **Initial autofocus** is on by default and runs only at the beginning. Turn it off to use manual focus throughout the search. For the first physical trial, use a small view budget.
6. Click **Start search**. Watch the activity, search map, and latest search image. Do not jog the stage or change profiles during the search.
7. Review **Top 5 candidate areas** as exploration continues. After the survey finishes, the Console returns to the highest-scoring eligible area if it meets the saved threshold. Inspect the final position and image-check result. Download the report if needed.

After optional initial autofocus, each view uses a bounded move and measured settlement, then raw capture and matching at the retained initial focus height.
With **Initial autofocus** off, the search sends no autofocus commands. The starting view records **Operator assumed** focus. Later views, centering corrections, and Resume keep the initial height and report **Initial height retained · focus not rechecked**, with `verified: false`.
Keeping the height does not measure focus again or prove an absolute height. Inspect image sharpness if the chip surface height varies.
The Console moves Bottom (Y) before Top (X). It does not move Insert or change the objective.
Settlement checks use fresh encoder reports; releasing a movement command does not mean the heavy stage stopped immediately.
**Scan step (raw px)** accepts an integer from 1 to 2000, no larger than half the smaller raw image dimension. The selected XY calibration converts this pixel spacing through its full matrix into fixed encoder-rotation targets, including camera rotation and cross-axis effects.
This sets movement distance, not velocity. The native move must complete successfully, with fresh, healthy encoder readings that show settlement, before capture. The configured motion speed is unchanged.
If a post-move X/Y position differs from the target beyond tolerance, the search records a warning and continues using the measured position. Capture still requires measured settlement.
Usable, overlapping views can retain an approximate route connection despite that warning. The route uses actual measured positions; it does not assume the requested target was reached.
When current readings agree with the accepted image but differ from an old route position, the Console retains the measured anchor.
If route evidence needs repair, it takes at most 1 fresh image at that position and checks overlap. This check sends no movement or autofocus command.
Outside edge return, an unusable or non-overlapping anchor-check image pauses the search. Actual movement away from the accepted run position still blocks recovery.
Transient missing or outdated readings, unfinished settlement, unavailable encoder feedback, or status-read failures trigger read-only readiness checks for up to 10 s.
Checks run at 0.1 s intervals. The same deadline includes capture settlement. Sensor recovery repeats reads, not movement or autofocus commands.
Before the next axis move or image capture, all axes must report positioning readiness after the stage cooldown. This wait uses the same deadline.
The status and log show remaining cooldown and positioning readiness. An out-of-bounds error identifies the axis, target, and calibrated range.
During an accepted stage move, temporary feedback gaps also trigger read-only recovery for up to 10 s. The Console continues waiting for the original command.
Recovery checks that command's result before another move can start. Missing feedback does not consume a movement retry or authorize a duplicate command.
The status area shows the affected axis and remaining time. The report retains the first and latest rejected readings, their ages, and the command identity.
If feedback does not recover, the search stops with `stage_feedback_timeout`. Encoder hardware or reference faults and Stop remain immediate blockers.
The activity area shows the check count, remaining time, and cause. If readings recover, the search continues. Otherwise it stops with an error.
Stop, cancellation, device locks, unknown command outcomes, and changes to control, identities, profiles, limits, or Insert remain blocking.
For a confirmed position miss, automatic search retries the same failed axis target up to 10 times after the initial attempt. This permits 11 attempts per axis target. Completed axes are not repeated.
An explicit cooldown refusal or a successfully cleared axis fault can use the same retry budget. Other refusals and unknown command outcomes are not retried.
Before another attempt, the Console waits for fresh, healthy, stationary readings and cooldown completion, then checks the saved target and search context again.
Retries preserve absolute rotation targets, calibrated step bounds, and the original search time budget. They do not run autofocus or create extra scored views.
The activity message and log show the axis, attempt count, and cause. Successful recovery continues the survey. Exhausted retries stop the search and retain the original movement error.

Automatic search records recoverable stage faults and clears them through the existing stage service's `clear_fault` command.
Supported fault codes are `direction`, `stall`, `tracking`, `timeout`, and `encoder`. An `encoder` fault requires current trusted feedback before clearing.

Before clearing, the Console requires stopped axes, fresh trusted encoder readings, and unchanged search context, calibration, and travel limits.
It checks the exact clear-command receipt and the single expected Stop revision change. Any additional Stop still cancels the search.
After clearing, all axes must report healthy, stationary readings and positioning readiness before the search continues or retries the same absolute target.

Encoder disconnection, magnet faults, untrusted positions, or changed stage references prevent recovery. Failed or unconfirmed clearing stops the search with an error.
This recovery applies only to automatic Sample Search. Firmware fault detection, Motion controls, and manual calibration behavior remain unchanged.

Views extend from the starting view within native X/Y limits. Small steps do not guarantee that the next view is inside an unknown opening.
The search explores toward the left, right, top, and bottom of the opening in raw-image directions, even when matching candidates are found.
The opening can be circular or oval. These directions do not define straight walls, and edge evidence in all 4 directions does not prove complete coverage.
The view budget includes transit, centering, and Resume verification images. The initial survey and optional autofocus count as 1 processed view. Saved searches with older overlap-based spacing retain their original plans; new searches use pixel steps.
Repeated rim evidence can limit exploration. A broad dark region connected to the image border can trigger an inferred edge detection.
A blurred border can qualify when a wider band retains a strong, localized brightness change. Detection tries a bounded sequence of wider bands; gradual lighting changes alone do not qualify.
Saved view data include `edge_diagnostics` with tested contrast scales and rejection reasons. These details explain edge detection separately from image usability.
The edge direction limits travel toward the dark side. A usable side-edge view can still support movement along the edge or away from it.
When turnback is required and a recorded interior route exists, the Console abandons the current target and returns along that route in calibrated, bounded steps.
Each return step waits for measured settlement and captures another image. It does not run autofocus.
An edge view can be unusable for matching without causing an immediate pause. Blur, glare, or a blank image alone does not establish an edge.
A usable starting view can contain a partial edge; a visible side edge alone does not require turnback.

At a reached return anchor, the Console takes 1 additional fresh image if the received view is unusable.
If that view remains unusable, it can continue along recorded route links to earlier usable anchors away from the edge.
An unusable intermediate image or a missing edge detection does not alone end this return.
These images do not establish a usable route anchor or a searched area.
Other pending views resume only after a fresh, usable measured image supports the return anchor.
A usable return view can retain a partial side edge.

The return does not retry failed anchors as destinations. It can cross them as intermediate waypoints on a recorded route without loops.
Each failed anchor remains unavailable for normal routing until a fresh usable observation restores it.
The search pauses if no recorded return route remains, return motion makes no measured progress, or bounded recovery finds no usable anchor.
If no fresh image arrives, existing capture and sensor-read timeouts still apply.
Native limits, faults, control checks, and budgets still apply. Return travel can end as incomplete when the time or view budget expires.
Detected edges remain inferred coverage gaps. They do not prove a physical window boundary or target absence.
Destinations without a supported approach are deferred while other ready views continue. New supporting route evidence can make a deferred destination eligible for another attempt.
Repeated captures at the same known position do not reopen deferred destinations. Each evidence revision permits a bounded retry, still subject to view and time budgets.

Matching during exploration records candidates without centering them or pausing for multiple accepted matches. Repeated observations of the same target area are grouped. The best observation represents each area in **Top 5 candidate areas**; below-threshold candidates remain visible.
Each card separates the measured **Captured X / Y (rot)** from the calculated **Estimated target X / Y (rot)**. The score describes image matching, not a probability. **Open saved image** opens the original evidence without moving equipment.
Automatic return requires a finished survey: all 4 edge directions have inferred evidence, and no reachable unsearched area or unresolved interior gap remains. Edge-excluded areas remain inferred boundaries, not proof of complete physical chip coverage.
After that survey, the Console selects the highest-scoring eligible area that meets the saved threshold. It returns along recorded routes and makes bounded positioning steps to the fixed target. A fresh image checks the selected location; the Console does not chase a changed match or silently choose another candidate when that check fails.
**Best candidate positioned and checked**, **Best candidate return · unconfirmed**, and **Best candidate not positioned** report different outcomes. An unconfirmed return can mean an arrival discrepancy or a failed image check. Read the last measured coordinates; neither target identity nor arrival is assumed. If no eligible candidate meets the threshold, no candidate-return move starts.
An incomplete survey retains its ranking but does not select a final destination. Time, view, route, or limit constraints can prevent automatic return. Increase an appropriate budget or inspect unresolved areas before a new search.
Expand **Captured views and scores** for each processed capture's measured X/Y/Insert coordinates, purpose, and matching result. A missing score means no geometric candidate was available; it is not a score of 0. Older reports without this evidence do not acquire a new ranking.
The result does not start 20x or 50x refinement.

**Pause** finishes the current bounded action and saves progress. **Resume** checks the saved identities, references, position, and a fresh chip image before continuing.
If the initial focus reference was not established, Resume is unavailable. Start a new search. **Last requested step** shows requested pixel displacement and encoder targets, not proof of arrival.
To continue existing work, use **Resume**. A validated **Start search** cancels older paused or interrupted continuations; their reports and images remain subject to the 32-search retention limit.
To start again with an empty panel, select **Clear search**, then **Start search**. Stop an active search first.
Clear removes the current map, results, and messages from the panel. It retains settings, selected profiles, reference images, and saved reports.
Clearing a paused or interrupted search cancels its continuation. Clear sends no equipment commands and does not clear device faults.
The new search begins from the current stage position. It does not return to the previous starting position.
**Stop search** is always available. It cancels further work and requests stage and microscope stops; read each stop result separately.
The stage can continue while it decelerates. Closing the browser or changing tabs is not Stop.
After a Console restart, saved active work becomes interrupted. Nothing resumes automatically.
If a command outcome is unknown or the setup changed, inspect the equipment and start a new search instead of repeating the old move.

The map shows measured image footprints and thumbnails. Green marks usable image evidence; yellow means **Usable · window uncertain**; red means **Image unusable**; gray marks a usable image with a suspected rim; blue marks a candidate.
Gray diamond markers and thick dashed outlines show **Dark edge detected**, including edge observations between grid views. The latest-image note reports edge evidence and image usability separately.
The activity area shows edge detection, turnback, movement along the observed route, and fresh anchor checks. The saved log retains edge and anchor-recovery events.
Usable means the image can be used for matching under its recorded focus evidence. It does not prove that the view lies inside the opening. Read **Image focus** beside the latest image to distinguish verified autofocus, an operator assumption, retained height without a new focus check, and unverified focus.
These are inferred classifications, not a stitched image or proof of complete coverage.
The latest search image is a saved raw image. The live stream remains below the search card.
View and time limits, travel limits, uncertain boundaries, or unusable images can end the search with unvisited areas.
**Search incomplete** does not mean the target is absent. The report retains observations, candidates, gaps, settings, and pinned profile revisions.
The progress row separates **Searched fields**, **Ready**, **Deferred**, and **Edge-limited fields**. Searched fields counts usable grid views compared with the reference, including comparisons that found no match.
Edge-limited fields is an inferred subset of Deferred, not an additional count. Processed views also include travel and verification captures. Missing counts in older reports remain unavailable.
**Window edge evidence** shows each direction as observed, not yet observed, or unavailable. These directions follow the raw camera image, not the stage diagram.
The remaining directions stay visible when a budget expires or no supported route remains. Finding a candidate does not end exploration. Observing all 4 edges does not alone finish the survey.
When deferred areas remain but no supported approach is available, the result explains this instead of reporting completed coverage. A budget limit or an exhausted queue has its own reason.
Use **Saved searches** to download previous reports or resume an eligible paused or interrupted search.
The bottom **Warnings and errors** log retains timestamps, severity, type, and messages for the displayed search.
Each readiness wait records its start and recovery or timeout. Individual status polls do not add log entries.
Position warnings also show each axis's target, measured position, difference, and tolerance in rotations. Difference means measured position minus target.
The log remains in the saved report after reload. It retains the latest 1000 entries and shows the number of omitted entries. Older reports without a log show their final reason and message.

**Stage fault statistics** shows recorded faults across automatic searches, with counts by axis and fault code, plus recovery outcomes.
The Console saves these statistics across reloads and restarts. Each recovery remains in its search log.
**Reset fault statistics** resets only these counters. It does not clear device faults, erase saved search logs, or reset an active movement's retry budget.

## Preview coordinates without motion

In **Sample Search**, select a ready XY profile for the captured objective before capture.
For conversion between objectives, also select a ready lens-offset profile.
Each capture records the selected profile IDs and revisions. If a selection or saved revision changes, capture again before calculating.

1. Capture a raw frame at the required objective.
2. Click the feature on that captured frame, or enter its raw pixel coordinates.
3. Under **Coordinate preview**, choose **Destination objective** if a different objective is required.
4. Click **Calculate adjustment**.

The result shows the capture ID, frame identity, captured position, calculated centering adjustment, target position, and image spans.
Positions and adjustments use encoder rotations. Image spans are the axis-aligned extents of the mapped raw image.
With a compatible offset profile, the result can also show the equivalent 5x position and the selected destination position.
Review warnings beside the result. Targets are predictions in the captured stage reference, without travel-limit or clearance checks.
A calculation does not verify physical arrival.
The calculation requires no device lease and sends no movement, objective, focus, or capture command.
Changing the feature, frame, destination, selected profile, or profile revision clears the displayed result.
Coordinate preview remains separate from **Test matching** and calibration point editing.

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
**Test matching** compares images without moving equipment. The separate **Automatic 5× search** controls provide the bounded human-operated scan and image-based rim estimates.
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

**Automatic 5× search** has a separate acceptance threshold. Copy your tested value into that field before starting a search.
The browser stores separate preferences for Test matching and automatic search. Each search saves its threshold for target matching, including centering, verification, and target matching after Resume. Separate scene-continuity checks retain their fixed rules.
During exploration, below-threshold and multiple accepted candidates remain visible while the search continues. Candidate ranking compares distinct target areas after exploration.
If the selected candidate cannot be confirmed during final positioning, the result reports unconfirmed or unpositioned evidence instead of claiming success. This does not erase the survey or its ranking.
Changing a threshold does not change saved reports or an existing search. Start a new search to use a different threshold.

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

In the **Sample Search** tab, select an XY profile separately for 5x, 20x, and 50x.
Select the lens-offset profile independently. Each XY selector accepts only a ready profile for its objective.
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
