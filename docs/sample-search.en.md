[中文](sample-search.md)

# Sample Search: capture and calibration

Sample Search in AI Chemistry Console captures raw images and saves XY calibration and lens-offset profiles.
Phase 1 does not scan chips, match targets, or expose agent commands.
Button names below use English UI text.

## Prepare and capture

Use physical commands only in a separately requested, supervised trial. Mark starts the physical commands.
Use simulated devices for development.
Check physical clearance before stage moves or lens changes. Image sharpness does not measure clearance.
Keep Insert fixed. Check fresh encoder readings, valid stage references, and X/Y limits in Motion.
Select a ready turret profile. This workflow does not edit turret calibration.

1. Open the **Sample Search** workspace and its **Sample Search** tab.
2. Take stage and microscope control. Do not take another client's lease.
3. Select the objective with **Select objective**. Changing the dropdown alone does not move the turret.
4. Run **Autofocus at current height**, then wait for its result.
5. Click **Capture raw frame**. Inspect the saved image and its measured position.

The live microscope view stays visible in Sample Search, XY Calibration, and Lens Offsets.
Live stage readings describe the current position. The saved image keeps its captured position separately.
In a calibration tab, clicking the live view requests a fresh raw capture.
If the displayed and captured image geometry matches, the click proposes a tentative feature selection. Otherwise, select the feature on the captured image.
The stream continues while you inspect the captured image. Video can lag behind the camera, so the live click does not identify a captured frame.
Refine the selection on the saved image before clicking **Mark point** or **Record center**. A live click does not record calibration evidence automatically.

Current-height autofocus skips rough 5x positioning. It keeps the native travel bounds and final focus checks.
The optional focus region uses normalized raw coordinates from 0 to 1.
Left, top, width, and height default to 0.1, 0.1, 0.8, and 0.8.
Keep a positive-size region inside the image, excluding sharp window marks and the chamber rim.

The saved image is raw, not a stabilized preview. Pixel coordinates use its original dimensions.
X is Top, Y is Bottom, and Insert carries the sample. Positions use measured encoder rotations, shown as rot.
They are not millimeters, radians, or 3D Twin coordinates.
Frame coordinates describe the captured position, not a later position.
The timestamp records frame receipt, not exposure time. Camera settings sampled around receipt do not prove exact exposure settings.
Prior autofocus evidence does not verify each new frame. Missing readings and unverified focus are not success.
**DEMO** identifies simulated evidence.

See [stage controls](stage-panel.en.md), [microscope controls](microscope.en.md), and [Sample Transfer](dashboard.en.md).

## Measure XY calibration manually

Open **XY Calibration** and create a profile. The default name includes the date. Rename it for the optical setup.
Choose a clear feature on the chip. Mark the same physical feature in every image for that objective.
Avoid window scratches, chamber edges, glare, and features on another focal plane.

1. Position the feature roughly near the image center. Capture a frame in **XY Calibration**.
2. Click the feature in the raw image, then click **Mark point**.
3. Use the X/Y hold controls to move X a small distance. Keep the feature visible and Insert fixed.
4. Capture again, click the same feature, then click **Mark point**.
5. Move Y manually to obtain a position outside the line through the first positions. Capture and mark the same feature.
6. Add a diagonal position, capture, and mark the feature again. Spread the positions while keeping the feature visible.

Set low speeds in **X · Jog speed (rot/s)** and **Y · Jog speed (rot/s)** beside the live view.
Hold **← X**, **X →**, **Y ↑**, or **Y ↓** while watching the image, then release it.
Wait for the stage to stop before capturing. These controls keep Insert fixed.
XY jog needs the stage lease only; image capture and calibration recording still need both stage and microscope control. Disabled arrows show whether control is missing, an operation is active, or an axis is not ready. Check axis feedback and faults in Motion. Keep holding the arrow for continuous motion; release it to stop.
Higher magnification usually needs smaller moves. Use Motion for relative-distance moves, limits, and reference calibration.
In Motion, open **Stage view**, then **Moves, limits and calibration**.
Set small **Relative rotations** for **Top (X)** or **Bottom (Y)** and check the axis speed in rot/s.
Motion uses **Move Left** / **Move Right** for X and **Move Up** / **Move Down** for Y.
Moves must stay within the configured stage limits.

These are suggested positions, not automatic steps. The Console requests no calibration distance and performs no automatic return.
Each marked point stores the captured encoder coordinates and raw pixel coordinates.
The Console automatically fits a 2 × 2 affine mapping, including rotation and effects across axes.
It does not divide image X by stage X and image Y by stage Y separately.

3 noncollinear positions can estimate the mapping. At least 4 suitable points and passing quality checks are required for readiness.
Fit quality reports reprojection error: the difference between fitted and recorded pixels.
The same points determine this fit and its error. This is not an independent validation measurement.
If quality fails, check the feature selections and position spread. Add or correct points before using the profile.
Repeat at 20x and 50x. Ordinary objective selection still permits any supported lens order.

## Edit and save XY points

Loading a profile restores its complete point data. Edit its name or pixel selections, remove incorrect points, or add new captures.
Click **Edit profile** to load it. Click **Edit point** and select the feature in that saved image.
Click **Save point** to apply the correction.
An edit recalculates the fit. Do not change a pixel selection to represent a different chip feature.
Use **Save changes** to update the loaded profile. The saved revision must still match the loaded revision.
If another edit changed it, reload before saving. Use **Save copy** to create a separate profile.
Incomplete profiles can be saved, but remain unready. Loading or saving a profile causes no motion.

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

In the **Sample Search** tab, select an XY profile and a lens-offset profile independently.
Selection does not load or overwrite either editing draft. Clear a selection when that profile is not required.
Import or export JSON for the relevant profile type. Imports must not exceed 256 KiB.
Import an old combined registration profile as a new XY or offset copy. The original remains unchanged.
Older profiles do not record the fixed Insert coordinate. If that reference is missing, create a new profile and repeat calibration.
Delete only the intended saved profile.

Profiles bind measured references, service and camera identities, turret revision, and raw image geometry.
Exposure and gain remain observation evidence, not geometry bindings.
Brightness changes can still affect feature selection. Check the image before marking a point.
If a binding changes, inspect compatibility before reuse. Do not combine incompatible observations.
An unchanged encoder reference cannot detect a chip moved by hand.
Saved data survives a Console restart. In-memory operations do not resume automatically.
The deployed data root is `/var/lib/mg400/calibration/sample-search/`.
Raw images and evidence remain in `/var/lib/mg400/runs/sample-search/`.
The local preview uses temporary directories.

## Stop and resolve unknown results

Click **STOP** to cancel further work and request stage and microscope stops. Stop requires no control lease and remains available while another request is pending.
Read each device result separately. One confirmed stop does not confirm the other device stopped.
If a result is pending, unconfirmed, or unknown, inspect device state before another operation.
Do not repeat motion because a response is missing. Resolve changed references or identities before continuing calibration.
Sample Search Stop does not change furnace heat or gas policy. Release control when finished.
