# AGENTS.md

Development instructions for **AI Chemistry Console**. Use this file for workflow and operating boundaries, not session history.

## Read first

| Document | Purpose |
| --- | --- |
| [README.md](README.md) | Project overview and documentation index |
| [PRODUCT.md](PRODUCT.md) | Users, capabilities, constraints, and product scope |
| [DESIGN.md](DESIGN.md) | UI layout, themes, controls, and feedback conventions |
| [GLOSSARY.md](GLOSSARY.md) | Shared English and Chinese terms |
| [System design](docs/system-design.en.md) | Console and agent responsibilities, communication, and independent development |

Read [domain guidance](docs/agents/domain.md) and the relevant [architecture decisions](docs/adr/) before exploring an unfamiliar area.
Use the area map below to select code, tests, and detailed guides. Do not read the whole repository.

## Architecture boundaries

- The Console owns hardware drivers, device services, reusable programmed operations, records, the human dashboard, and Agent Connect.
- An external agent owns interpretation, reasoning, and experimental planning. It combines code, optional language models, and human direction.
- Improve Console tools and agent operation independently. Keep the Console authoritative for its published interfaces, units, and command rules.
- Adapt external agents before operation. Follow [project knowledge](docs/agent-connect/project-knowledge.md), then the [communication contract](docs/agent-connect/communication-contract.md).
- Runtime compatibility checks must report unsupported interfaces. They must not rewrite agent code during an experiment.
- Keep reusable device operations in the existing services and Console handlers. Do not add direct device access to bypass those handlers.
- Keep uncertain, missing, outdated, simulated, and measured state distinct. Command acceptance is not verified physical completion.
- Preserve technical identifiers during product renaming. Package names, API fields, firmware protocol strings, and font filenames are not product labels.

## Development workflow

1. Inspect the current branch and working tree. Preserve unrelated edits and the other developer's changes.
2. Read the relevant instructions and search for the implementation before editing.
3. Make the smallest change that completes the requested behavior. Reuse existing services, profiles, controls, and interface conventions.
4. Select validation by the change's impact. Test during development and reuse those results when committing.
5. Use the local preview for UI work and simulated adapters for control logic.
6. Deploy to Olares when requested. Identify the target Console and shared services before deployment.

### Validation and Git

- For minor changes without structural or device-behavior impact, run affected-area checks. UI, documentation, and isolated maintenance changes do not require the full suite.
- For major structural, shared-interface, underlying device-mechanics, or firmware code changes, use full validation: all Python and JavaScript tests, Ruff checks, and format checks.
- Firmware code changes also require the relevant native tests and a build for the target board. Follow that firmware's guide.
- Classify the change by its effect, not its directory. A firmware documentation edit alone remains a documentation change.
- If the PC cannot run a required check, use a compatible isolated environment. Report any checks still incomplete. Do not describe a skipped check as passed.
- For documentation changes, check links, paired documents, technical claims, and applicable documentation checks.
- For appearance-only changes, check the changed views locally. Do not rerun unrelated functional tests.
- When Mark asks for a commit, write the commit message and commit to the current branch. Do not rerun tests at commit time.
- Push or publish a PR only when requested. A commit request alone does not authorize either action.
- Keep changes minimal. Do not add unrequested settings, credentials, approval layers, or process documents. Preserve the configured features and access rules described here.
- Ask the user before adding required calibration steps or repetitions that change the agreed operating workflow.
- Use the available session tools.

### Olares development files

For Mark's Console tasks, store development files outside the checkout under `/home/olares/console-work/mark/`.
Reserve sibling contributor directories under `/home/olares/console-work/` for other developers.
The paths below are relative to Mark's directory.

| Directory | Contents |
| --- | --- |
| `deployments/<feature>/<task>/` | Deployment staging and rollback files |
| `investigations/<feature>/<task>/` | Investigation files and evidence |
| `worktrees/<task>/` | New Mark-owned Git worktrees |
| `tools/` | Reusable helpers and virtual environments |
| `scratch/<task>/` | Temporary files owned by the task |
| `manifests/` | Move and cleanup records |

- Mark is the responsible author and owner of artifacts generated for Mark's tasks.
- Record `Author: Mark` in the task manifest or README. Where practical, add the same field to new standalone generated reports and scripts.
- Treat archives stored under `mark/` as Mark's responsibility. Preserve their historical records.
- Preserve authorship for copied source and third-party files. Do not rewrite Git history or change operating-system ownership for this labeling.
- Preserve other developers' existing worktrees and defaults.
- Keep `/home/olares/dobot_mg400`, system and application directories, and shared `YYYY-MM-DD.en.md` logs in their existing locations. Retain existing repository `work/` evidence.
- Before moving files, check ownership, active processes, service paths, Git registration, virtual environment paths, and symbolic links.
- Use `git worktree move` for registered worktrees. Check registration and required paths after the move. Keep a compatibility symbolic link only when an identified reference requires it.
- Large scratch files can use `/var/tmp/ai-chemistry-console/mark/<task>/`. Keep a pointer or manifest under `/home/olares/console-work/mark/scratch/<task>/`.
- On the PC, keep new temporary project files under repository `work/mark/<task>/`. Apply the same ownership and cleanup rules.
- Delete disposable task-owned caches after verification. Do not delete files based only on age. Preserve data, rollback files, other developers' files, and files with uncertain ownership.

### Host access and deployment

| Target | Address or location | Scope |
| --- | --- | --- |
| Local preview | See [development](docs/development.en.md) and preview script options | Simulated devices, UI review |
| Local agent portal | `python scripts/agent_portal.py`, `http://127.0.0.1:8792/` | Separate client with access to configured live equipment |
| Main Console | `http://100.64.0.1:8080/` | Existing Olares deployment |
| Test Console | `http://100.64.0.1:8082/` | Feature testing on the same physical equipment |

- Enable LarePass VPN to reach Olares at `100.64.0.1`. Use an available SSH connection or the required browser tab.
- For browser access, reuse the relevant Olares tab. Control only that tab, not the whole Chrome application.
- If browser access requires login, ask the user to open [Olares Desktop](https://desktop.qumusphusis.olares.com/) and sign in.
- Do not require owner sign-in, passwords, owner codes, or an SSH tunnel for Console operation or agent management.
- Before shared-service changes, read Mark's newest backend log. Inspect the actual deployed paths and versions.
- Main and test Consoles share devices and services. An 8082 UI change can be isolated. A shared-service change can affect both Consoles.
- For an authorized deployment, check that affected equipment is idle. Preserve configuration, calibration profiles, saved records, and recovery paths.
- Verify deployed files and interfaces before reporting deployment. A local commit does not prove the host uses that code.
- Firmware upload is separate from service deployment. Do not flash an Arduino unless the user requests it.
- Active firmware is in `firmware/stage-controller-v3/`, `firmware/microscope-motion-v3/`, and `firmware/pressure-sensor/`.
- Historical firmware is under `firmware/legacy-firmware/`. Read each firmware guide before wiring or upload work.
- Before deployment, reconcile service `instance`, Console `boot_id`, client identity, `control_epoch`, and stage `reference_revision` where used.
- Keep missing identities explicit. Never infer continuity across a restart or a stage reference change.
- Read [deployment](docs/deploy.en.md) for installation and [Agent CLI](docs/agent-cli.en.md) before using `sudo labctl <device> ...`.

## Device operation boundaries

The lab is a development bench. Preserve existing protections and expose requested operations without adding unrelated approval steps.

- Stop and STOP ALL require no control lease. Keep their paths independent of normal command admission.
- Show each Stop result separately. Do not infer that every device stopped from 1 successful response.
- Keep 1 controller per device through its lease. Do not take another holder's lease.
- Preserve furnace temperature and ramp caps, explicit heat/gas stops, and native run, recovery, and orphan behavior.
- Preserve the robot speed cap and refusal to move while the controller reports an alarm.
- The robot service does not check obstacles. `labctl robot move` checks the bench twin. Read [collision checks](docs/agent-cli.en.md#collision-check) before planning arm motion.
- For path checks, use `tools/pyc tools/collide.py` (`line`, `descend`, `pose`) in `/home/olares/dobot_mg400/work/setup-scan/twin` on Olares.
- Use `--no-collision-check` only for a taught move that the owner monitors.
- Before investigating robot alarms or collisions, read [alarm history](docs/hardware.en.md#alarms-and-historical-logs). Prefer the controller SMB history logs.
- Check whether the robot is connected. Do not assume that a saved position is a current measurement.
- Mark sends the first physical commands during supervised trials. Development checks use simulated adapters or live read-only requests.
- A physical test requires a separately requested action with a concrete target. Report tests that still require the owner.

### Stage and Sample Transfer

- Active stage coordinates use measured encoder rotations. Preserve configured limits, axis faults, and native reference checks.
- An explicit **Clear fault** on a stopped axis with lost tracking permits the firmware to establish a new zero without motion. Only that axis loses its limits and calibration. With valid tracking, keep the reference and limits. **Auto calibrate** can recover lost tracking and start the switch search directly. Automatic Sample Search must send `preserve_reference=true` with `clear_fault` and must never establish a new zero.
- Sample Transfer uses encoder coordinates and saved stage positions. Keep sequential multi-axis moves in the established bottom, top, then insert order.
- Direct X/Y motion does not require a fully extracted insert. Do not restore that removed interlock.
- Keep the camera-based Position Finder in **Optional**, dormant until enabled. Do not use it for active stage or Sample Transfer control.
- Use the Twin's calibrated mapping for stage geometry. When an axis position is unknown, preserve the collision check across its travel range.

### Microscope

- Keep the microscope side camera retired. USB views use stable IDs `camera1`, `camera2`, `camera4`, and `camera5`. Skip slot 3 in legacy settings and keep the main Toupcam and thermal feeds independent.

- **Lens Offsets → Center feature** can use an otherwise compatible saved XY conversion from a different turret profile or revision. Show a warning before rough centering. Require the current turret identity and revision to match the fresh capture. Preserve the original profiles and all other checks.
- Automatic Sample Search can reuse a saved XY conversion when only the recorded turret profile ID or revision differs. Ignore `turret_profile_id` and `turret_profile_revision` only when comparing the saved XY profile with the current setup. Preserve the original bindings. Check raw image geometry and the conversion for the selected objective. Require each capture and Resume to match the active turret profile and revision from the start of the run. Keep manual calibration and lens-offset checks unchanged.

- Turret positioning uses the Uno R3 AS5600 encoder on A4/SDA and A5/SCL. With both motors released, a human aligns 5x and sets encoder zero, then records motor-shaft rotations at 10x, 20x, and 50x. Profiles use schema 7. Objective selection sends an absolute, non-wrapping encoder target through the microscope service. No side camera or marker images are used for positioning or autofocus. After Arduino restart or lost reference, the human aligns 5x and sets zero again; saved lens offsets do not change. Track Arduino boot identity and zero-reference revision independently of the saved profile. Delete only retired side-camera turret profiles and their embedded calibration images during the explicit migration. Preserve Sample Search XY and Lens Offsets data and their recorded bindings.
- Calibration must not power either motor. Agents cannot create, capture, edit, upload, or delete turret calibration.
- Agents can select saved profiles, operate, and edit supported per-lens search ranges and the manual travel limit.
- Autofocus starts at the current operator-prepared height and uses microscope-image sharpness. Do not run rough 5x positioning or require an initial-height calibration. Remove its action and calibration capture. Preserve native pulse bounds, per-lens search ranges, and final focus verification.
- Direct lens selection permits any objective at the current focus height. It requires neither prior autofocus nor a fixed lens order.
- The human establishes physical clearance. Image sharpness does not measure clearance. Do not require user-set focus zero.
- The optional 5x/10x/20x/50x sequence advances only after verified autofocus at each lens.
- Preserve bounded pulse travel and separate search ranges for all 4 lenses. Show search range separately from cumulative movement budget.
- Relative pulse limits are not physical end stops or absolute height measurements.
- Sample Search XY calibration uses at least 4 manually marked raw images per objective at 5x, 20x, and 50x. Mark the same chip feature at distinct stage positions spread across both axes, not along one line. Explicit Calibrate fits a full 2 × 2 affine mapping with an offset. Do not move the stage automatically while collecting XY calibration points.
- Lens Offsets records 1 centered X/Y position for each of 5x, 20x, and 50x. The human uses the same physical feature at all lenses. Separate optional **Center feature** from **Record position**. For centering, use a fresh marked image and that objective's selected ready XY profile. Calculate 1 absolute target with the full mapping. Move Bottom (Y), then Top (X), through the existing handler. This is rough centering only and must not record a calibration position. Keep its source image, mark, requested target, selected profile, and measured result as evidence. Consume each centering capture once. Let the human adjust the stage manually, then record fresh, healthy, stationary encoder coordinates. Recording sends no movement, autofocus, or capture command. It requires no image, XY profile, previous centering move, repeated trial, or optical-center verification. Show a fixed image-center guide. A profile with all 3 recorded positions is ready. Calculate the 20x offset as recorded 20x minus 5x coordinates. Calculate the 50x offset as recorded 50x minus 20x coordinates. Re-recording replaces only that lens's position and recalculates the offsets. Keep incomplete drafts saveable. Preserve bounds, faults, control, Stop, and active identity, reference, Insert, and applicable profile checks. Existing profiles remain readable. Preserve their original evidence when editing them into the new format. Do not infer measured positions from historical averages. Starting a search does not automatically apply lens offsets. The separate **Return to 5× target** and **Return to 20× target** buttons apply the selected offset profile only after an explicit click.
- Lens Offsets permits explicit X/Y rotation edits for existing unambiguous records at 5x, 20x, and 50x. **Edit values** opens per-lens fields. **Edit offset** at 20x uses the recorded 5x position as its reference. At 50x, use the recorded 20x position. Require recorded positions for both the selected lens and its reference. Set the selected lens's coordinates to its reference coordinates plus the entered X/Y offsets in rotations. Keep the 5x offset at 0 / 0 without an offset editor. **Apply** updates the draft and recalculates sequential offsets. Editing 5x coordinates changes only the 20x offset. Editing 20x changes both offsets. Editing 50x changes only the 50x offset. **Cancel** discards unapplied edits. **Save changes** persists the profile. Numeric editing sends no device commands and requires no control lease, image, or XY calibration. Preserve busy exclusion, Insert, bindings, original coordinates, and measurement evidence. Mark edits with `source=operator_edit` and preserve their provenance across repeated edits. Preserve an edited legacy profile's original evidence. Missing or ambiguous coordinates require **Record position** first. Do not infer absolute coordinates from historical averages.
- New lens-offset profiles use schema 5 with sequential offsets. Preserve older profiles' stored conventions on load, select, save, and export. The first position record, edit, or deletion promotes an older draft to schema 5. Retain the complete original profile in `legacy_profile`. Show each offset with its reference objective. Keep the live view and compact controls above full-width profile management and the 3 lens cards.
- Show maximum reprojection error above 2 px as a warning without blocking a defined, invertible mapping that passes geometry checks. Insufficient points, invalid geometry, or undefined or nonfinite conversion remain unready, saveable drafts. Keep earlier affine profiles editable. Preserve historical paired profiles' method, coefficients, point identities, geometry checks, and binding checks. Keep those profiles readable and selectable when ready, but disable point edits and refitting. Replacement requires a new 4-point calibration without automatic migration.
- Keep Insert fixed while collecting calibration points and during an active search. Sample Search assumes that the human operator places Insert fully in the furnace. It does not check this starting position. Retain saved Insert positions and camera/service identities as measurement evidence. Saved Sample Search XY and lens-offset calibration ignores recorded `insert_rotations`, `camera_session`, `microscope_instance`, `stage_instance`, and `stage_reference_revision` differences against current state or raw observations. A service restart or stage recalibration alone does not require a new saved profile. The human operator checks the physical setup before reuse. Keep original identities, reference revisions, coefficients, and point records unchanged. Missing or invalid stage identities and reference revisions remain unready. Apply this exception only to saved-profile compatibility. Keep strict stage identity and reference matching while collecting calibration points. Preserve selected turret-profile bindings and raw image geometry for image-based operations. Require a fresh raw image after restart or reference change before marking an XY point or using **Center feature**. Lens-offset **Record position** uses current device state without requiring an image. Keep strict restart, reference-change, applicable fresh-frame, and active Insert movement checks during an operation.
- Manual Sample Search autofocus in Calibration can start at the current height with a selected raw-image region. Keep it separate from automatic scanning, which uses operator-prepared focus.
- The 5x Search Window is a separate human-managed calibration profile. Record 2 fresh stationary stage X/Y positions at opposite corners; normalize their min/max values into an axis-aligned rectangle. Do not move or autofocus while recording. Preserve measured Insert, identities, and stage references as evidence. Keep Insert and the reference unchanged between recordings. Drafts remain saveable; a search needs 2 valid corners with nonzero width and height and current native bounds. The operator checks absolute-coordinate reuse after recalibration. Support create, load/edit, select, save, upload, export, and delete with date-based names. Do not resume old dynamic searches under the fixed-window workflow. Remove dynamic edge, frontier, route-graph, and turnback logic. A time-budget pause retains scan progress. Resume starts a new time interval without refocusing.
- Automatic Sample Search trusts human preparation of the selected 5x, 20x, or 50x objective, focus, and illumination. Do not run startup autofocus, capture a startup focus image, or require reported objective identity to match before starting. For full-window scanning, capture only after reaching the first grid field. Current-view matching captures at the operator-prepared position first. Preserve reported objective and focus state as evidence, distinct from the operator-assumed search objective. Active context changes remain blocking. Views and Resume retain the prepared height with `height_retained` evidence, not focus verification. Legacy boolean `initial_autofocus` requests are ignored and can never start autofocus; omit that setting from new defaults and requests. Manual autofocus and calibration capture rules are unchanged.
- Full-window scans use `fixed_window_v1`. At 5x, 20x, and 50x, **Movement per capture** sets a fixed gap from 15% to 50% of the shorter raw image side. Use integer percentages. Default to 33% for new plans and searches (642 px for a 1944 px side), including requests that omit `step_px`. Remember the setting per objective in the browser. Keep **Scan spacing (pixels)** under **Advanced settings** for exact input. Accept integer `step_px` values from 1 to 2000, up to half the shorter raw image side. Show approximate overlap and capture count. Estimate duration from completed scans at the same objective when available. Show estimated remaining time during the scan. Keep **Match current view** independent of spacing.
- Use the selected objective's full XY calibration matrix to convert gaps into encoder rotations. The 5x grid divides each stage axis evenly and includes both rectangle boundaries. The 20x and 50x grids follow their parent image's axes, preserving rotation and shear, with a small inward margin for encoder rounding. Actual gaps may be slightly smaller to fit the bounds, with small encoder-rounding differences. Matching scores and the reporting threshold never change the grid or its spacing. Check the fixed planned count against 10000 points before allocation. Show planned, completed, and remaining positions, plus rows and columns. Persist the grid, spacing, completed views, scores, and next target for Pause and Resume. Compatible fixed-spacing runs resume their original grid and settings. Require a new search for runs that used calibration Test Images or `adaptive_fixed_window_v1`. Do not convert them on Resume. Reject the removed `scan_pace` setting. Segment longer regular scan travel to preserve the calibrated spacing bound. During a full-window sweep, capture and match only planned fields. Do not require transit-image edge or route evidence.
- Use the existing absolute-position handler for direct positioning before and after the scan. For full-window scanning, start at the first planned grid point. For 5x, this is the rectangle's minimum X and Y. New runs finish at the calculated marked-center target; legacy runs retain their saved capture-pose return. Move Bottom (Y) before Top (X), without splitting these positioning trips into scan-spacing steps. Preserve per-axis native completion and cooldown. After the full request, require fresh stationary readings without an additional X/Y target comparison.
- Wait for native command success and fresh, healthy, stationary encoder readings before each capture. Trust a successful native stage result for X/Y arrival. Do not compare requested X/Y targets with settled readings to emit `stage_target_mismatch`, pause with `no_encoder_progress`, repeat a correction, or reject the final best-view return. Advance through finite planned absolute segments by requested endpoints. Preserve measured encoder coordinates separately for capture evidence and context; do not label assumed arrival as verified exact positioning. Native handler failures, receipts, retries, faults, bounds, and sensor readiness remain authoritative. Recheck transient missing, outdated, non-idle, or unavailable encoder readings and status-read failures for up to 10 s. Capture settlement shares that deadline. Before the next axis command or capture, require positioning readiness on all axes after any native stage cooldown. Include cooldown in the same readiness deadline and diagnostics. Distinguish unavailable readiness from actual target bounds errors. Sensor recovery retries reads only, including while an accepted stage command awaits completion. Preserve that receipt and use a fixed 10 s completion-feedback recovery deadline. Do not resend an unknown command. Retain first/latest rejected snapshots, axis causes, report ages and command identity; report stage_feedback_timeout on expiry. Explicit encoder hardware/reference faults remain immediate blockers. Automatic search can retry a confirmed terminal position miss or explicit cooldown refusal up to 10 times after the initial attempt for the same absolute axis target (11 attempts total). Do not repeat completed axes or relative jogs. Require matching command receipts, fresh healthy stationary readings, cooldown completion, unchanged context, and calibrated travel bounds before each retry. Unknown outcomes, other refusals, unrecoverable faults and Stop remain blocking. Keep each attempt and original failure in the log; exhaustion must not become a generic cancellation. Show the cause and remaining time, then stop with an error on timeout. Preserve immediate blocking checks for Stop, unrecoverable faults, unknown outcomes, control, identity, profile, limits, and Insert changes. Scan spacing controls capture distance, not motor velocity. Preserve native speed, limits, and faults.
- Automatic Sample Search assumes that no other operator moves X/Y during a run. Do not require current X/Y coordinates to match the last saved pose during capture, search continuation, or Resume. Keep measured X/Y coordinates as evidence. Preserve native faults, travel bounds, Stop, control, identity, reference, profile, Insert, and fresh, healthy, stationary feedback checks.
- Automatic Sample Search can recover clearable stage faults through the existing service `clear_fault` handler. Do not change firmware fault detection or manual Motion behavior. Record the fault before recovery. Require stopped axes, fresh trusted encoder feedback, and unchanged control, identities, references, profiles, limits, and Insert context. Verify the exact clear-command receipt and only its expected single Stop revision increment before updating the search context. An additional Stop or an unknown command outcome remains blocking. After clearing, require fresh healthy stationary readings and positioning readiness on all axes. Reuse the existing 10-retry budget for the same absolute axis target (11 attempts total). Do not repeat completed axes. Encoder disconnection, magnet faults, untrusted positions, reference changes, failed clearing, and unconfirmed clearing remain blocking. Persist aggregate Sample Search fault statistics by axis, fault code, and recovered or unresolved outcome. Resetting statistics clears counters only. Preserve search audit records and active retry budgets.
- Sample Search has **Operation** and **Calibration** tabs. Operation contains automatic search, image profiles, selected calibration profiles, progress, and results. Calibration contains 5x Search Window, XY Calibration, Lens Offsets, Test Images, and Test matching. Keep their live views and controls in these calibration sections. Operation image profiles group 5x, 20x, and 50x images in a separate store from calibration Test Images. Save a marked target center for each image, defaulting to its geometric center. Use the matching objective image for each scan: 5x, then a separately started 20x follow-up, then a separately started 50x follow-up. Support date-based names, loading, editing, saving copies, deleting profiles, and replacing each image independently. Do not copy existing Test Images into Operation automatically. Preserve Test matching capture. Keep Coordinate preview removed.
- Keep only the current automatic search per objective. Do not keep a search history. **Clear search** deletes only the displayed inactive run. Starting a new search replaces the previous run for that objective. In both cases, delete the run's images, report, progress, and temporary capture files. Block access to deleted images and reports, including after restart. Keep downloads available for the current run before clearing or replacing it.
- Return an empty `history` list for existing API clients. Removing history from the panel does not delete pre-existing archives. Direct links to those files may work until an explicit cleanup. Do not delete archives on upgrade or loose legacy captures through the UI.
- Require valid IDs, confined paths, and no active worker before deletion. For an interrupted capture, also wait for its native snapshot writer to become idle. Preserve current runs for other objectives, saved image and calibration profiles, calibration captures, settings, and aggregate fault statistics.
- For time estimates, keep only in-memory totals for completed full-window scans by objective. After restart, rebuild totals from the current completed full-window results only. Keep no personal data or individual run history for estimates.
- Sample Search image matching exposes a combined 0–100 confidence score and an operator-set threshold, default 60. Preserve geometric validity checks and all valid candidates, including those below threshold. The score describes matching quality, not a probability. Test matching and automatic search have separate preferences. Pin the threshold and score version with each result. For automatic fixed-window search the threshold is reporting information only: it cannot block scanning or best-view return. In full-window mode, complete the planned sweep before choosing the highest-scoring captured view. New runs pin `finish_mode=marked_center_v1`: transform the saved reference anchor into the winning raw image, then add inverse XY mapping times (raw image center minus matched anchor) to that image's measured capture pose. Send that absolute target through the existing native handler. Full-window scans require no final rematch or repeated target correction. Older resumable runs keep their saved capture-pose return behavior. Record every view's score or unavailable score, pose, image, and match status. Show the top 5 scored views. If no view has a valid score, finish without a best-view return. Preserve the winning frame's calibrated footprint in rotations before the centering move. Automatic 20x follows a completed 5x run with a winning footprint; Automatic 50x follows a completed 20x run with a winning footprint. Each is started separately. For a full scan, use the immediate parent's chosen capture footprint with the child objective's XY mapping and saved image in the same Operation profile. By default, the chosen 5x or 20x image is its automatic winner. A successful explicit choice replaces it for new child searches. The operator may add that image after the parent finishes. Preserve the footprint's rotation and shear; do not expand it to its bounding box or shift it with the parent's final centering move. The 50x scan uses the selected 20x area, not the larger 5x area. Keep native travel bounds. Do not require lens-offset calibration or send autofocus/lens-selection commands. Store parent identity and footprint evidence in the child report. Only 1 scan runs at a time. Switching 5x/20x/50x views starts no work. Keep each objective's settings, progress, and results separate. Clearing or replacing a child keeps its parent. Clearing or replacing a parent prevents new searches from using that parent. Keep the existing child's own evidence. The state API exposes `refinements_by_objective` for 20x and 50x; keep legacy `refinement` as the 20x entry for existing clients. Preserve partial results without claiming target absence or complete physical-chip coverage.

- Each top 5 captured view from an inactive 5x, 20x, or 50x run offers **Center this target**. Use the saved matched anchor, measured capture pose, and pinned XY mapping to calculate an absolute target. Send 1 native X/Y operation: Bottom (Y), then Top (X). Do not move Insert, select a lens, autofocus, or capture. A score below the reporting threshold does not block this move.

  After success, save the explicit `target_choice` separately from the automatic ranking and winner. Use the selected 5x target and original capture footprint for new 20x searches. Use the selected 20x target and original capture footprint for new 50x searches. Partial runs permit this move but remain ineligible as parents for the next objective's search. Existing child reports retain their evidence. A new 50x search requires a completed 20x result with the same 5x ancestry and target choice as the current selection.
- Automatic 20x offers **Return to 5× target**. Automatic 50x offers **Return to 20× target**. Use the immediate parent's explicit choice, or its automatic winner when no explicit choice exists. Require a selected ready Lens Offsets profile. New profiles use sequential offsets. The 20x target equals the selected 5x center plus the 20x offset. The 50x target equals the selected 20x center plus the 50x offset. An explicit 5x-to-50x return adds both offsets to the selected 5x target. Convert legacy 5x-based offsets for these moves without changing stored values. Repeated clicks request the same absolute target. Partial parents permit this explicit move without becoming eligible for a child search.

  Do not move Insert, select a lens, autofocus, capture, start a search, or shift the saved search windows. Require the offset profile only for these explicit return buttons. Both positioning actions require control, native bounds, healthy stationary feedback, and fresh operation context. Preserve stage identity, reference, and Insert continuity with the saved source result. During movement, preserve Stop, profile, identity, reference, and Insert checks. Record requested and measured positions separately without an extra X/Y target comparison. Identify the source with `source_objective` in readiness and results. The `scan/center-parent` route uses the immediate parent run ID. Keep `scan/center-5x` compatible with its explicit 5x source.

- Automatic 20x and 50x each offer **Full window search** and **Match current view**. Start each objective separately, without an automatic multi-objective sequence. Persist `search_method` as `full_window` or `match_current_view` with each run. Default to `full_window`, including older runs and 5x. The current-view method is available only at 20x and 50x. Preserve each objective's method, settings and progress during Pause and Resume.
- Current-view matching starts with a fresh stationary capture at the operator-prepared position. A valid scored geometric candidate supplies the marked-center target through the existing XY mapping and native handler. The reporting threshold cannot block that move. Send 1 centering move. After native completion and settlement, capture and match a review image. When available, report the remaining pixel offset without another correction or a fallback scan.
- A missing review match leaves alignment unverified. If the initial image has no usable candidate, finish with a clear no-match result without moving the stage. Do not start a full-window or nearby search automatically. Let the operator select **Full window search** and start it separately. Hardware faults and unavailable sensor feedback retain their existing recovery and stopping rules. Do not report these failures as no match.
- Keep the initial matching view, review evidence, and method distinct in the report. A completed current-view result does not claim grid coverage. A successful match retains the winning initial capture footprint before centering. A completed 20x current-view result with this footprint can enable a separately started 50x operation. A no-match 20x result cannot enable 50x. Resume must not continue a legacy automatic fallback. Neither method automatically applies lens offsets or sends lens-selection or autofocus commands.

## Agent Connect control

- Trust direct Console access through the lab network. A valid short, single-use invitation grants connection access immediately.
- A connection starts as an observer. Normal equipment commands require an explicit operator grant. Keep 1 agent operator per Console.
- Scope development control to 8082. Mark coordinates testing so no one operates through 8080 or another client during agent control.
- Keep existing per-device leases. The 8082 operator lock is not lab-wide authority. Do not require a shared cross-Console lock for this test phase.
- The intended final deployment combines main and test features in 1 Console.
- Live dispatch includes furnace actions through reviewed catalog entries and existing handlers. Connecting or granting control must not start equipment.
- The library defaults physical dispatch to disabled. The server enables it at construction, never through a request flag.
- Preserve normal admission, saved results, cancellation, and control-loss cleanup. Stop requires no operator grant.
- The emergency gateway exposes only fixed Stop and status routes. It cannot dispatch normal commands. Preserve human emergency controls.
- On heartbeat expiry, revoke the operator grant, cancel further agent work, release its leases, and show the agent identity in a warning.
- The trial policy uses warnings and native device behavior. Do not add automatic furnace shutdown or change cooling/gas policy without a policy decision.
- Use native furnace temperature/ramp caps and fixed gas channels. Report disconnected controllers and unverified readings explicitly.
- Furnace command completion does not mean a thermal sequence finished. Cancellation or connection loss does not define a new heat-off or gas-off policy.

## UX design

- Follow [DESIGN.md](DESIGN.md) and the existing shared CSS. Support both light and dark themes.
- Keep frequently used controls beside their measurements and camera views. Separate operation from calibration and optional testing tools.
- Do not add small gray explanatory text. If information is important, make it loud. If not, hide it. Read "Quiet panels" in [DESIGN.md](DESIGN.md).
- Show units, unavailable data, and action results where they affect operation.
- Use the local preview for appearance work. Deploy appearance changes only when requested.
- Reuse the browser check script. Use 2 to 4 screenshots for visual checks of changed views.
- Prioritize English. Keep Chinese translations simple and use existing fonts or system fallbacks. Do not rebuild fonts solely for new translated characters.

## Documenting

- Instruction documents describe current operation, interfaces, requirements, and known limits. Keep task and experiment history out of them.
- Do not add test dates, test counts, measurements from individual runs, raw output, troubleshooting attempts, operator confirmations, or completion notes.
- Update reusable instructions in place. Preserve configuration values required for future operation. Existing task records do not justify adding more.
- Report outcomes in the conversation. Store required evidence in an existing log directory or `work/`. Create a separate report only when requested.
- Before saving, check every changed paragraph for current guidance and technical accuracy. Remove execution history and unsupported claims.
- Use clear headings, short paragraphs, and lists where useful. Apply `asd-ste100` for English and `jianming-zhongwen` for Chinese.
- After rewriting, apply `rewrite-fidelity`. Distinguish intended policy corrections from accidental changes to conditions, units, or requirement strength.
- Root `README.md` is English. Its Chinese pair is `README.ch.md`.
- Other human guides use Chinese `X.md` and English `X.en.md`. Update both in the same PR.
- Pairing covers the root README, `docs/*.md`, `docs/adr/*.md`, and `firmware/**/README.md`.
- Root `AGENTS.md`, `PRODUCT.md`, and `DESIGN.md` are English agent context. `GLOSSARY.md` contains bilingual terminology tables.
- Agent guides in `docs/agents/**`, `docs/agent-connect/**`, and `.agents/**` stay English. `tests/fixtures/**` is exempt.
- `scripts/check_doc_pairs.py` checks code, identifiers, numbers, link targets, and heading counts through pytest. Write numbers as digits in both languages.
- Missing pairs belong in `docs/agents/doc-pairs-pending.txt` only until the pair exists. Until then, edit the Chinese file.
- Keep product naming consistent: **AI Chemistry Console**, shortened to **Console** after the first mention.

### Mark's shared backend change log

- Keep English dated logs directly in `/home/olares/`. Read the newest `YYYY-MM-DD.en.md` before changing a shared service.
- Do not create a separate log reading guide, backend map, or Chinese log copy.
- Log backend, shared-service, protocol, persistence, firmware-integration, and deployment changes made for Mark. Identify the author as `Mark`.
- Exclude UI layout, styling, fonts, logos, and other appearance-only changes.
- Use `America/New_York` dates. Each file covers its filename date and the following day.
- On the next change at least 2 calendar days later, create that day's file. Do not create empty files on inactive days.
- Each entry includes time, branch, commit or `uncommitted`, purpose, affected files/services/interfaces, and deployment scope.
- Distinguish shared services, test 8082, main 8080, and PC-only code. Record compatibility, migrations, checks, limits, and recovery locations when relevant.
- Label backfilled entries with their original dates. Append corrections. Preserve earlier entries and other developers' records.
- Re-read the remote file before appending to preserve concurrent edits. Never include credentials or private keys.
- If Olares is unavailable, keep a pending entry in `work/shared-development-mark/`. Report it as unsynchronized and publish it when access returns.
- Logging does not authorize device commands or service restarts.

## Temporary screenshot cleanup

- This rule applies only when the task creates temporary screenshots. It does not require screenshots for every computer action.
- Track generated paths or record the cache baseline. After verification, delete only task-owned screenshots that are no longer needed.
- Preserve deliverables, project images, user files, conversation records, and other tasks' screenshots. Keep files with uncertain ownership.
- Preserve cache directories. Do not clear a shared cache or move temporary files to Trash as a substitute for removal.
- Verify cleanup. Report the removed count and size when material.


## Reading the codebase

Read only the files that the task needs. The tests are larger than the code, so a full read costs many tokens.

- Find the files for a task with a search first. Then read only the files that the task changes or calls.
- Use the table below to find the tests and the doc for an area. Use the validation rules above for the affected area.
- Read a large test file by search, not from the top. List its tests with `rg -n "^def test_" <file>`, then read only the tests that you need.
- Read the shared test helpers (`tests/conftest.py`, `tests/helpers.py`, `tests/sim_mg400.py`, `tests/panel_http.py`, `tests/stage_helpers.py`) only when a test that you read uses them.
- Do not read `uv.lock`, `firmware/`, `apps/layout-studio/` or `examples/` unless the task names them. Load a skill from `.agents/skills/` only when the task needs it.

| Area | Code | Tests | Doc |
| --- | --- | --- | --- |
| Arm motion, limits, protocol | `src/mg400/joint_control.py`, `joint_limits.py`, `controller_protocol.py`, `feedback.py`, `controller_alarms.py`, `config.py`, `config/robot.toml` | `test_joint_control.py`, `test_joint_limits.py`, `test_controller_protocol.py`, `test_feedback.py`, `test_controller_alarms.py` | [hardware.md](docs/hardware.md), [development.md](docs/development.md#真机控制参考) |
| Keyboard jog | `src/mg400/keyboard_jog.py`, `web_keyboard.py` | `test_keyboard_jog.py`, `test_keyboard_movejog.py`, `test_web_keyboard*.py` | [dashboard.md](docs/dashboard.md), [development.md](docs/development.md#运动命令与坐标缓存) |
| Web panel service | `apps/control_panel/`, `src/mg400/web_control.py`, `websocket.py`, `controller_ownership.py`, `robot_config.py` | `test_control_panel.py`, `test_web_control.py`, `test_websocket.py`, `test_robot_service_e2e.py`, `test_controller_ownership.py`, `test_robot_config.py` | [control-panel.md](docs/control-panel.md), [development.md](docs/development.md#机器人服务接口) |
| Vacuum suction and line pressure | `src/mg400/suction.py`, `pressure.py`, `joint_control.py` (`vacuum`), `web_control.py` | `test_suction.py`, `test_pressure.py` | [development.md](docs/development.md#真空吸盘) |
| Mode switch | `src/mg400/control_mode.py` | `test_control_mode.py` | [hardware.md](docs/hardware.md#从服务器切换-tcpip-模式) |
| Shared service contract and access | `src/labkit/lease.py`, `events.py`, `describe.py`, `client.py`, `flask.py`, `errors.py` | `test_labkit_*.py`, `contract_helpers.py`, `test_control_panel*.py`, `test_stage_app.py` | [contract ADR](docs/adr/0001-instrument-service-contract.en.md), [development.md](docs/development.md) |
| Stage panel | `src/stage_controller/` | `test_stage_*.py` | [stage-panel.md](docs/stage-panel.md) |
| Stage encoder firmware | `firmware/stage-controller-v3/` | `firmware/stage-controller-v3/tests/run.py`, `test_stage_*.py`, `test_console_preview.py` | [Firmware guide](firmware/stage-controller-v3/README.en.md) |
| Camera configuration and preview | `src/cameras/config.py`, `scripts/camera_preview.py` | `test_deploy_install.py`, `test_camera_preview.py`, `test_console_cameras.py` | [olares.md](docs/olares.md#摄像头) |
| Deployment | `deploy/`, `config/systemd/`, `config/proxy/`, `config/udev/`, `config/assets.toml` | `test_deploy_*.py`, `test_systemd_units.py`, `test_udev_rules.py`, `test_console.py` | [deploy.md](docs/deploy.md), [olares.md](docs/olares.md) |
| QR reader | `src/vision/qr.py`, `qr_micro.py` | `test_vision_qr*.py` | Module docstrings |
| Simulator | `src/mg400/sim/` | `test_mg400_sim.py`, `sim_mg400.py`, `test_web_keyboard_integration.py`, `test_robot_service_e2e.py` | [development.md](docs/development.md#离线机器人模拟器) |
| Vision localizer | `src/vision/localizer.py` | `test_vision_localizer.py` | Module docstrings |
| Console screenshots | `scripts/console_shots.py` | `test_console_shots.py` | Module docstring |
| Repository checks: CI test selection, doc pairs, file limits | `scripts/select_tests.py`, `scripts/check_doc_pairs.py` | `test_select_tests.py`, `test_doc_pairs.py`, `test_repo_files.py` | This section, [ADR 0007](docs/adr/0007-bilingual-documentation.en.md), [ADR 0004](docs/adr/0004-large-files-and-assets.en.md) |
| Detector evaluation | `scripts/vision_eval.py` | `test_vision_eval.py` | [vision.md](docs/vision.md#检测模型评估) |
| Vision service | `src/vision/service.py`, `frames.py`, `__main__.py` | `test_vision_service.py`, `contract_helpers.py` | [vision.md](docs/vision.md#路由与命令) |
| 3D Twin | `src/orchestrator/web/workspaces/twin.py`, `src/orchestrator/web/static/console/twin.*`, `config/assets.toml` | `test_console_twin.py`, `test_console_twin.mjs` | [dashboard.md](docs/dashboard.md#实时台面工作区) |
| Motion stage grid, search map and wrist view | `src/orchestrator/stage_image.py`, `wrist_view.py`, `web/workspaces/motion.py`, `static/console/stage-map.js`, `arm-view.js`, `ruler.js`, `motion.*` | `test_console_motion.py`, `test_wrist_view.py`, `test_console_motion.mjs`, `test_console_stage_map.mjs`, `test_console_arm_view.mjs`, `test_console_ruler.mjs` | [dashboard.md](docs/dashboard.md#运动工作区) |
| Position Finder (legacy) monitor and calibration | `src/vision/stage_twin/`, `src/orchestrator/web/twin.py`, `src/orchestrator/web/workspaces/position_finder.py`, `src/orchestrator/web/static/console/position-finder.*` | `test_stage_twin.py`, `test_console_position_finder.py`, `test_console_position_finder.mjs` | [dashboard.md](docs/dashboard.md#位置查找旧版工作区) |
| Sample Transfer and named positions | `src/orchestrator/transfer_profiles.py`, `transfer_motion.py`, `src/orchestrator/web/sample_transfer.py`, `sample_transfer_preview.py`, `workspaces/sample_transfer.py`, `static/console/sample-transfer.*` | `test_transfer_profiles.py`, `test_console_sample_transfer.py`, `test_console_sample_transfer.mjs`, `test_console_preview.py`, `test_stage_contract.py` | [dashboard.md](docs/dashboard.md) |
| Turret encoder calibration | `src/microscope/turret_calibration.py`, `src/microscope/service.py`, `src/orchestrator/web/turret.py`, `turret_preview.py`, `static/console/turret.*` | `test_microscope_turret.py`, `test_microscope_turret_service.py`, `test_console_turret.py`, `test_console_turret.mjs`, `test_console_preview.py` | [microscope.md](docs/microscope.md) |
| Camera-to-robot calibration | `src/vision/calibration.py`, `src/orchestrator/skills/calibrate.py`, `src/orchestrator/rehearsal.py` | `test_vision_calibration.py`, `test_orchestrator_rehearsal.py` | [vision.md](docs/vision.md#相机到机器人校准) |
| Sample Search acquisition, calibration, reference images and no-motion matching | `src/orchestrator/sample_search/`, `src/orchestrator/web/sample_search*.py`, `workspaces/sample_search.py`, `static/console/sample-search*`, `src/microscope/raw_snapshot.py` | `test_sample_search*.py`, `test_console_sample_search*.py`, `test_console_sample_search*.mjs`, `test_microscope_sample_search.py` | [Operating manual](docs/sample-search.en.md) |
| Calibration drift check | `src/vision/calibration.py`, `service.py`, `src/orchestrator/skills/vision.py` | `test_vision_drift.py` | [vision.md](docs/vision.md#校准漂移检查) |
| Wrist camera calibration | `src/vision/wrist_camera.py`, `scripts/wrist_camera_calibrate.py`, `config/cameras/wrist.json` | `test_vision_wrist_camera.py` | [vision.md](docs/vision.md#腕部相机校准) |
| Arm kinematic error | `src/mg400/kinematics.py`, `src/vision/arm_calibration.py`, `scripts/arm_calibrate.py`, `src/vision/wrist_camera.py` | `test_arm_kinematics.py`, `test_vision_arm_calibration.py`, `test_vision_wrist_camera.py` | [vision.md](docs/vision.md#机械臂运动学误差) |
| Wrist camera chip dataset, chip shuffle, pasted frames and training | `src/vision/wrist_dataset.py`, `scripts/wrist_chip_dataset.py`, `scripts/wrist_chip_shuffle.py`, `scripts/wrist_chip_paste.py`, `scripts/wrist_chip_train.py` | `test_vision_wrist_dataset.py`, `test_vision_wrist_shuffle.py`, `test_vision_wrist_paste.py` | [vision.md](docs/vision.md#腕部相机的带标注画面) |
| Tray geometry and slot cross-checks | `src/vision/tray.py`, `config/trays/`, `src/vision/service.py` (`observe_slots`), `src/orchestrator/skills/vision.py` | `test_vision_tray.py`, `test_recipe_tray_transfer.py` | [vision.md](docs/vision.md#托盘几何与交叉检查) |
| Thermal camera | `src/thermal_cam/` | `test_thermal_*.py` | [thermal.md](docs/thermal.md) |
| Toupcam capture and recording | `src/toupcam_camera/camera.py`, `capture.py` | `test_toupcam_camera.py` | Module docstrings. Keep vendor `toupcam.py` unchanged |
| Furnace and gas drivers | `src/furnace/controller.py`, `config.py` | `test_furnace_controller.py` | Module docstrings, [furnace lifecycle ADR](docs/adr/0005-furnace-lifecycle.en.md) |
| Furnace web service | `src/furnace/app.py`, `__main__.py` | `test_furnace_app.py` | [furnace.md](docs/furnace.md) |
| Microscope recordings and furnace metadata | `src/furnace/recordings.py`, `video.py`, `src/microscope/service.py`, `src/orchestrator/skills/recording.py` | `test_furnace_recordings.py`, `test_furnace_video.py`, `test_furnace_local_run_sync.py`, `test_microscope_panel.py`, `test_orchestrator_recording.py` | [microscope.md](docs/microscope.md), [furnace.md](docs/furnace.md) |
| Furnace run lifecycle and recovery | `src/furnace/service.py`, `state.py`, `sim.py` | `test_furnace_service.py`, `test_furnace_sim.py` | Module docstrings, [furnace lifecycle ADR](docs/adr/0005-furnace-lifecycle.en.md) |
| Agent CLI (`labctl` device groups) | `src/orchestrator/agent.py`, `agent_cli.py`, `web/console.py`, `deploy/labctl` | `test_agent_cli.py`, `test_agent_cli_e2e.py`, `test_console.py`, `test_deploy_labctl.py` | [agent-cli.md](docs/agent-cli.md) |
| Arm move collision check | `src/orchestrator/collision.py`, `agent_cli.py` (`robot move`), `config/assets.toml` (`twin-collision`) | `test_orchestrator_collision.py`, `test_agent_cli.py`, `fixtures/collision_world.json` | [agent-cli.md](docs/agent-cli.md#碰撞检查) |
| Recipe orchestration and rehearsal | `src/orchestrator/`, `recipes/`, `deploy/labctl` | `test_orchestrator_*.py`, `test_recipe_tray_transfer.py`, `test_deploy_labctl.py` | [orchestrator.md](docs/orchestrator.md) |
| Agent Connect access, commands, portal, sample state and read stream | `src/orchestrator/agent_connect/`, `scripts/agent_portal.py`, `src/orchestrator/web/workspaces/agent_connect.py`, `static/console/agent-connect.*` | `test_agent_connect*.py`, `test_console_agent_connect.mjs`, `test_console_agent_control.mjs`, `test_console_agent_commands.mjs`, `test_dashboard_passport.py`, `test_console.py` | [Agent Connect](docs/agent-connect.md) |
| Console and device cache | `src/orchestrator/web/`, `src/orchestrator/devices.py`, `src/orchestrator/app.py`, `scripts/console_font.py`, `scripts/console_preview.py` | `test_console*.py`, `test_console*.mjs`, `test_dashboard.py`, `test_dashboard_passport.py` | [dashboard.md](docs/dashboard.md) |
| Pressure sensor firmware (Adafruit MPRLS) | `firmware/pressure-sensor/` | Compile only | [Firmware guide](firmware/pressure-sensor/README.en.md) |
| Microscope motor firmware and simulator | `firmware/microscope-motion-v3/`, legacy `firmware/legacy-firmware/microscope-motion-v1/` and `microscope-motion-v2/`, `src/microscope/sim.py` | `test_microscope_motion_v3.py`, `test_microscope_protocol.py` | [Firmware guide](firmware/microscope-motion-v3/README.en.md) |
| Microscope algorithms, service and panel, motors, and camera input | `src/microscope/`, `src/cameras/` | `test_microscope_calibrate.py`, `test_microscope_calibration_policy.py`, `test_microscope_focus_completion.py`, `test_microscope_motors.py`, `test_microscope_io.py`, `test_microscope_service.py`, `test_microscope_panel.py` | [microscope.md](docs/microscope.md) |

Run the tests of one area, for example: `uv run pytest -q tests/test_joint_control.py tests/test_joint_limits.py` or `node --test tests/test_console.mjs`.

### CI selection

- Every CI run checks Ruff, all `tests/*.mjs`, and the stage firmware native tests (`firmware/stage-controller-v3/tests/run.py`).
- For pull requests, `scripts/select_tests.py` selects pytest files from the changed paths.
- For changes under `src/<package>/`, selection includes tests that import that package directly or through helpers, fixtures, or path-loaded files.
- Shared or unmapped paths select the full suite. Examples include `src/labkit/`, shared test helpers, `tests/fixtures/`, `pyproject.toml`, `uv.lock`, `.github/`, `apps/layout-studio/`, and `firmware/legacy-firmware/stage-controller-v1/`.
- A push to `main` runs the full suite. During development, choose focused or full validation using the impact rules above.
- When adding an area or moving code, update `AREAS` in `scripts/select_tests.py` and the area map above.
- Inspect branch selection with `git diff --name-only origin/main... | uv run python scripts/select_tests.py`.

## Agent skills

Local skills are in `.agents/skills/<skill-name>/SKILL.md`, relative to the repository root.

### Issue tracker

Issues and specs use GitHub Issues. Before issue operations, read [docs/agents/issue-tracker.md](docs/agents/issue-tracker.md).

### Triage labels

Before triage, read the label mapping in [docs/agents/triage-labels.md](docs/agents/triage-labels.md).

### Domain docs

Use one root glossary and one ADR directory. Before exploring the codebase, read [docs/agents/domain.md](docs/agents/domain.md).
