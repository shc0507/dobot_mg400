# Sample Search

**AI Chemistry Console — development proposal**

Status: Phase 0 is accepted and complete for reference images and image-only test matching. Additional image tests are deferred.
Phase 1 implements measured capture settlement, independent objective compatibility, pinned calibration revisions, and read-only coordinate previews.
Scanning and physical alignment remain proposed from Phase 2 onward.
Use the [operating manual](../../sample-search.en.md) for their current controls and limits.
Phase 0 matching accepts saved or uploaded images without moving equipment, selecting an objective, or running autofocus.
Window recognition, automatic scanning, and agent commands remain outside the implemented scope.
Cross-microscope validation remains necessary before relying on automatic physical alignment.

Find one marked feature within a chip already inside the chamber. Use supplied images from another microscope at **5×, 20×, and 50×**.
Search the furnace window opening at 5×, align at 20×, then refine at 50×.
Map the opening and match the target as each view arrives. Higher magnifications search only a previously located area when direct alignment fails.

## Contents

1. [Confirmed scope](#1-confirmed-scope)
2. [End-to-end workflow](#2-end-to-end-workflow)
3. [What alignment means](#3-what-alignment-means)
4. [Reference image preparation](#4-reference-image-preparation)
5. [Image-to-stage calibration](#5-image-to-stage-calibration)
6. [The 5× search](#6-the-5-search)
7. [The 20× and 50× refinement](#7-the-20-and-50-refinement)
8. [Matching and acceptance](#8-matching-and-acceptance)
9. [Motion, focus, and fresh images](#9-motion-focus-and-fresh-images)
10. [Software integration](#10-software-integration)
11. [Saved data and machine contract](#11-saved-data-and-machine-contract)
12. [Human interface](#12-human-interface)
13. [Pause, Stop, and recovery](#13-pause-stop-and-recovery)
14. [Development phases and tests](#14-development-phases-and-tests)
15. [Performance and remaining decisions](#15-performance-and-remaining-decisions)

## 1. Confirmed scope

| Item | Requirement |
| --- | --- |
| Sample | One chip, with Insert already pushed into the chamber |
| Target | One specific feature region within that chip |
| Window geometry | The opening exceeds one 5× field. The rim and chip features move together during XY movement |
| Search extent | Cover the window opening, regardless of whether the chip is larger or smaller than it |
| References | Supplied 5×, 20×, and 50× images show the same target |
| 5× | Discover the window boundary across overlapping views and match the reference during acquisition |
| 20× | Try to recognize and center the feature immediately after switching lenses |
| 20× fallback | Search only the physical area covered by the accepted 5× view |
| 50× | Try to recognize and center the feature immediately after switching lenses |
| 50× fallback | Search only the physical area covered by the confirmed 20× view |
| Final state | Leave the target centered and focused under 50×, with evidence and measured stage coordinates |
| Insert | Record its position and keep it fixed throughout the search |
| Acquisition | Automatic scan with brief capture stops for stable images and measured position association |
| Device access | Use existing stage and microscope services, leases, limits, and Stop paths |

The search does not load a chip, move Insert, operate the robot, or change furnace and gas outputs.
The chip outline must not determine where the 5× scan ends. Empty holder visible through the opening remains inside the search area.
Features hidden beyond the window cannot be found by this operation. A negative result applies only to the observed opening.
The initial development trial should use a stationary sample and stable imaging conditions. Searching during thermal change is a separate extension.

The Console owns this bounded, repeatable operation. An external agent can request it and interpret its result.
The feature does not depend on an LLM planning individual stage moves or on general autonomous recipe execution.

## 2. End-to-end workflow

![Search workflow and restricted fallback paths](assets/workflow.svg)

1. Select the reference set and microscope registration profile. Start from a view inside the window opening.
2. Check current stage references, fixed Insert position, selected turret profile, camera, and device availability.
3. Focus at 5× and start overlapping acquisition. Update window coverage and check the target in each view.
4. When a plausible candidate appears, pause the broad scan and center it coarsely.
5. Save a fresh accepted 5× image and its complete physical field footprint.
6. Switch directly to 20×, compensate for the measured lens-center offset, focus, and try the 20× reference.
7. If matched, correct its XY offset and verify alignment. Do not start a scan merely because the feature is off-center.
8. If a usable 20× image contains no acceptable match, search within the saved 5× footprint.
9. Save the confirmed, centered 20× image and its physical footprint.
10. Switch directly to 50×. Apply the same align-first procedure, with fallback confined to the saved 20× footprint.
11. Save final evidence and leave the feature at the requested image position.

**Higher magnification does not trigger another whole-window scan.**
The optional existing 5× → 10× → 20× → 50× autofocus sequence is not the search sequence.
This feature uses 5× → 20× → 50× and separate focus operations.

A rejected 5× candidate can return the workflow to the remaining 5× queue.
An unresolved 50× search reports the confirmed 20× location and stops for review by default.
It does not silently expand its search to the whole window.

Once all levels verify the target, the search can finish early. Record unvisited tiles and unresolved boundaries so success does not imply complete window coverage.

## 3. What alignment means

The user marks the same physical target in all 3 reference images. The target does not need to be at each reference image's center.

For the first version, alignment means:

- Recognize the marked region in the live image.
- Put its marked anchor at the live image center.
- Verify the remaining pixel error and image focus after motion ends.
- Retain the reference-to-live transform and an overlay as evidence.

XY motion can translate the target. It cannot physically rotate the chip or change the camera's optical scale.
Software can rotate, rescale, or warp the reference overlay for comparison. It must not claim that the physical views are identical.
We can later allow another desired anchor position, such as the corresponding location in the supplied reference.

Success requires an agreed centering tolerance for each objective. Report error in raw-image pixels and estimated encoder rotations.
Do not claim micrometre accuracy until physical scale and stage repeatability are measured.

## 4. Reference image preparation

Phase 0 permits partial reference sets and independent edits for 5×, 20×, and 50×.
Its editor records a target anchor, a rectangular match region, and rectangular exclusions for each supplied image.
Matching uses a saved reference revision and retains the exact normalized input images with its result.
The proposed scan workflow extends these records with imaging notes and derived descriptors.

| Field | Purpose |
| --- | --- |
| Name and chip identity | Associate the search with the intended specimen |
| Reference images | Apply EXIF orientation to the supplied 5×, 20×, and 50× images and retain the normalized matching pixels. |
| Target anchor | Mark the same physical point in each image |
| Target region and surrounding context | Separate the desired feature from useful nearby landmarks |
| Exclusion masks | Ignore scale bars, labels, borders, glare, and unrelated regions |
| Optional scale and imaging notes | Record known pixel size, illumination mode, mirroring, or sample changes |
| Revision and content hashes | Identify the exact inputs used by a search |

Validate file type by decoding the image. Apply file-size and decoded-pixel limits before extracting features.
Use generated artifact names and repository storage helpers. Do not treat upload names as filesystem paths.

For scanning, precompute grayscale, contrast-normalized, and feature-descriptor versions. Keep the normalized reference images for review.
The three source images can have different sizes, rotations, crops, exposure, and color balance.
Do not derive pixel scale from the labels 5×, 20×, and 50× alone.

Before live work, check that the images contain enough common structure to identify the same target.
If the reference fields do not nest cleanly, the user must mark the corresponding target region explicitly.

## 5. Image-to-stage calibration

### Separate the existing and proposed profiles

| Profile | Responsibility |
| --- | --- |
| Existing turret profile | Align each objective using its side-camera marker X and supply the rough 5× starting reference |
| XY calibration profile | Map raw microscope-image displacement to encoder rotations for each objective |
| Lens-offset calibration profile | Record repeated centering offsets between objectives independently of XY calibration |
| Reference set | Describe the feature to find in another microscope's images |
| Window coverage map | Record observed opening, rim, outside, uncertain areas, and pending scan positions in the current stage reference |

The existing turret profile and 3D Twin geometry cannot substitute for microscope image registration.

### Calibration procedure

Use a visible stable feature or calibration pattern through the same chamber window and optical setup used for searching.
Track features on the chip plane when fitting the target-motion mapping.
The window rim moves with the chip but lies at a different height. Its image displacement can differ because of perspective or parallax.
Do not fit the chip-plane mapping from rim features. Use rim observations to classify visibility, with explicit boundary uncertainty.

1. Establish valid stage references and a ready turret profile. Keep Insert fixed.
2. Focus the feature at 5×. Record the raw frame and measured X/Y rotations.
3. Mark the feature in the captured raw image. The Console records its measured encoder position.
4. Move the stage manually and mark the same feature in 3 additional captures. Spread the positions in both X and Y.
5. Click **Calibrate** to fit all recorded observations together with centered affine least squares.
6. A ready mapping requires at least 4 suitable points. It must be defined, invertible, and pass geometry checks.
7. Repeat at 20× and 50× using appropriately smaller movements.
8. In the separate Lens Offsets page, center the same feature under each objective and record the required stage-coordinate differences.
9. Repeat the 5x, 20x, and 50x center records for at least 2 trials to estimate offset variation. Save the offset profile separately.

The full 2-by-2 mapping includes sign, scale, camera rotation, and cross-axis effects.
Recording points does not calculate the mapping. Reprojection error measures consistency of the fitted points, not independent validation.
Maximum reprojection error above 2 px produces a warning. High error alone does not prevent saving or selecting a geometrically valid mapping.
Insufficient points or invalid geometry leave a saveable, unready draft. Preserve historical paired profiles without refitting or automatic migration.

Measure offsets near the expected sample focus heights. Treat height-dependent shifts as uncertainty until the actual mechanism demonstrates repeatable behavior.

This is a guided human calibration procedure. The user moves the stage. Recording a point performs no automatic movement.
Keep unpowered turret calibration unchanged. A human creates, edits, and selects saved XY and lens-offset calibration profiles.

For objective `L`, define:

```text
s = [X rotations, Y rotations]
p = [feature pixel X, feature pixel Y] in the raw image
c = desired image point, initially the raw image center
J_L = measured feature displacement in pixels per stage rotation

predicted feature displacement = J_L * stage displacement
requested stage correction    = inverse(J_L) * (c - p)
```

The measured mapping supplies the sign. Do not infer the sign from screen arrows or motor wiring.
After each bounded correction, measure the target again. Do not complete alignment from the predicted motion alone.

Define each lens offset as the difference between stage positions that center the same feature under that lens and under 5×.
Store all scan footprints in this common 5×-based coordinate frame.
Apply the destination lens offset when converting a common feature coordinate into an actual stage target.

```text
o_L = lens L's centering offset relative to 5x, in stage rotations
o_5x = [0, 0]
q = s + inverse(J_L) * (c - p) - o_L
destination stage target = q + o_destination

For a feature already centered under the old lens:
new stage position = old stage position + o_new - o_old
```

Here, `q` is the stage position that would center the feature under 5×.
Map each saved field's corner pixels into this common coordinate frame to define its physical search footprint.

Record camera identity, dimensions, crop, binning, orientation, objective, optical setup, and selected turret-profile revision.
Record the stage reference used for validation. A new stage reference requires explicit validation before reusing absolute search coordinates.
Relative scale may remain useful, but it does not restore a previous chip placement.

If distortion exceeds the measured alignment tolerance, add per-objective correction using a suitable calibration pattern.
A planar image transform is not a general correction for radial lens distortion. See [OpenCV camera calibration](https://docs.opencv.org/4.x/dc/dbb/tutorial_py_calibration.html).

## 6. The 5× search

### Boundary and coverage

Start from a user-positioned view inside the opening. Insert remains fixed at its current inserted position.
The first version discovers the opening during the search. It does not require the user to teach the chip's corners or map the entire rim first.

Create an overlapping grid in measured stage coordinates. Maintain a queue of nearby positions whose window coverage remains unknown.
These positions form the exploration frontier: the boundary between inspected and uninspected space.

1. Acquire the current tile and classify its visible opening, rim/outside, and uncertain portions.
2. Independently classify visible specimen content as chip, empty holder, or unknown material where possible.
3. Match the supplied 5× reference in the usable part of that same observation.
4. Add neighboring tiles wherever the opening or an uncertain boundary can extend beyond known coverage.
5. Prefer nearby positions along the current row, then continue into adjacent rows in both Y directions.
6. Confirm suspected rim boundaries from overlapping views. Preserve uncertain edges for further bounded exploration.
7. Fill unvisited interior regions and coverage gaps before claiming an exhaustive negative result.

Do not infer the window rim from a chip edge, blank image, dark patch, or failed target match.
Both chip and empty holder can be inside the opening. Their shared movement also cannot distinguish them from the rim.
Use rim appearance, geometry, and agreement between overlapping observations together.

The native XY bounds and a finite acquisition/time budget limit exploration. They are not substitutes for the optical window boundary.
If an unresolved frontier reaches a limit or budget, report incomplete coverage rather than classifying it as outside.
Do not assume that the opening is rectangular or circular unless observations support that model.

Calculate tile centers from the calibrated field footprint. Use **25% overlap as a provisional starting value**, then validate it with the supplied feature sizes.
Nominal magnification ratios must not determine tile spacing.
If the camera is rotated relative to the stages, use the actual field polygons to detect coverage gaps.

Store boundary evidence by image, measured stage position, and confidence before constructing any precise outline.
The rim and sample occupy different planes. A fitted rim polygon alone cannot prove sample-plane coverage.
Inspect uncertain boundary bands with additional overlapping views within native limits. Record unresolved parallax or obstruction as a coverage gap.

Mask the rim during feature matching and chip-focused autofocus. Retain usable portions of partial-window frames.
An empty holder observation may extend the window map even when it cannot support sample autofocus.
Separate geometric coverage from usable target-search coverage. If image quality cannot support a reliable negative result, keep that region unresolved.
Continue bounded exploration when boundary evidence remains usable, even if the current tile cannot verify sample focus.
If neither boundary interpretation nor target observation is usable after bounded recovery, pause and report the imaging problem.

Combine neighboring tiles for matching when the reference region spans a tile boundary.
A fully stitched large image is optional. An accurately placed thumbnail map is sufficient for the first version.
Do not wait for a full-window mosaic or completed boundary map before matching the target.

### Per-tile operation

```text
Check authority and references
  -> Move Bottom/Y if needed
  -> Wait for measured completion
  -> Move Top/X if needed
  -> Wait for measured completion and settling
  -> Capture a fresh survey frame and estimate the opening mask
  -> Attempt bounded local focus and record its result
  -> Capture a fresh raw frame
  -> Check image quality and coordinate consistency
  -> Classify visible opening, rim/outside, and uncertainty
  -> Save tile evidence
  -> Match the 5x reference in usable image regions
  -> Update explored coverage and pending positions
```

Use the survey frame to exclude the rim from the focus region before autofocus starts.
Add a validated image-region option to the microscope focus operation if the existing scoring interface cannot apply that mask.
If the opening mask is uncertain, do not focus on a guessed rim region. Preserve the observation as uncertain and follow bounded imaging recovery.

Use nearby frontier positions to extend rows and minimize travel. Test reversal error before accepting alternating row directions for precise work.
If measured backlash prevents reliable positioning, use a consistent final approach direction where the configured bounds allow it.
Encoder rotation does not by itself prove that the specimen moved without mechanical slack.

Keep a ranked queue of plausible candidates and deduplicate matches from overlapping tiles.
Pause the broad scan when a candidate passes the rough-location criteria.
Save visited tiles, unresolved frontiers, pending matches, and candidate history before advancing to 20×.
If the candidate fails at 20×, restore 5×, recheck focus and registration, and resume the saved queue without restarting window discovery.

### Meaning of continuous scanning

The workflow runs automatically and checks the target throughout acquisition.
The confirmed first acquisition mode uses short move-settle-capture stops for sharp images and reliable coordinate association.
It does not mean capturing while the motors remain in motion.

True capture during motion requires measured blur limits, reliable exposure timing, and position interpolation for each image.
Current receipt timestamps alone do not provide that synchronization. Treat this as a separate performance extension if requested.

## 7. The 20× and 50× refinement

![Nested physical search footprints](assets/footprints.svg)

### Direct alignment first

For each change to a higher objective:

1. Save the accepted parent frame, target position, uncertainty, and physical footprint.
2. Select the objective through the existing microscope handler.
3. Apply the calibrated center offset with sequential XY motion.
4. Autofocus near the current height using that lens's bounded search settings.
5. Capture a fresh raw image and match the corresponding supplied reference.
6. If the target is visible, calculate its center error and make a bounded correction.
7. Capture again and check both identity and alignment.

Use a finite refinement budget. A provisional starting limit is **3 corrections per candidate**, subject to measured repeatability.
Small apparent errors below the reliable motion resolution must not cause endless alternating movements.

### Fallback only after an unsuccessful usable observation

| Current objective | Parent area that limits fallback | Search order |
| --- | --- | --- |
| 20× | Complete footprint of the accepted, coarsely centered 5× frame | Predicted target neighborhood first, then remaining parent area |
| 50× | Complete footprint of the confirmed, centered 20× frame | Predicted target neighborhood first, then remaining parent area |

Use an expanding local grid, then fill any uncovered portions of the parent footprint.
Map candidate centers into the common coordinate frame and reject matches outside the parent area.
Apply the observed window-visibility mask within each parent field. A parent footprint does not make an obstructed region searchable.
Capture fields may extend across the parent's edge. They do not authorize accepting targets outside the parent area or moving beyond configured stage bounds.

Record inaccessible portions as coverage gaps. Do not silently shrink the boundary and report an exhaustive search.
Do not create the fallback area from guessed magnification ratios or an arbitrary rotation radius.

A blurred, saturated, stale, or obscured frame is **unusable**, not evidence that the feature is absent.
Attempt bounded imaging recovery first. If it fails during 20× or 50× refinement, pause with an imaging error instead of scanning more positions blindly.

If the 20× fallback rejects the candidate, return to the saved 5× candidate queue or remaining broad scan.
If the 50× fallback fails, preserve the verified 20× result and report why final alignment remains incomplete.

## 8. Matching and acceptance

Phase 0 implements a bounded SIFT matcher with ratio filtering and RANSAC similarity fits.
Its results are `matched`, `ambiguous`, or `no_match`, with raw-pixel overlays and geometric evidence.
These results do not verify physical identity or prove target absence.
Additional cross-microscope image tests are deferred. They remain necessary before relying on automatic physical alignment.
The proposed scanning matcher extends this baseline:

1. Apply the saved masks and image normalization.
2. Detect SIFT features in the reference and live image.
3. Filter descriptor matches and fit a geometric transform with RANSAC.
4. Prefer a similarity or affine model when it explains the data.
5. Use a homography only when perspective differences require it and spatial support is sufficient.
6. Transform the marked anchor and region into the live raw-image coordinates.
7. Return evidence, uncertainty, and alternative matches.

Convert detected points back from any temporary crop, resize, or mirror before calculating stage corrections.
The first version uses the original raw-image coordinate space for both matching results and registration.
If later distortion correction changes that space, create a matching registration revision. Do not mix raw and corrected pixel coordinates.

OpenCV documents the SIFT and RANSAC correspondence approach in its [feature matching guide](https://docs.opencv.org/4.x/d1/de0/tutorial_py_feature_homography.html).
The proposed acceptance rules below are specific to this feature and require evaluation on our images.

| Check | Reason |
| --- | --- |
| Number and proportion of consistent matches | Reject isolated accidental correspondences |
| Spread of matched points across the region | Reject a transform supported only by one small repeated patch |
| Geometric residual and plausible transform | Reject distorted or unstable alignment |
| Separation from the next candidate | Detect repeated patterns that cannot identify one unique location |
| Image quality and focus evidence | Avoid interpreting poor acquisition as a valid negative result |
| Parent-footprint consistency | Keep 20× and 50× results tied to the earlier target |
| Fresh verification after centering | Check the actual final view rather than an earlier prediction |

Treat mirroring as an explicit image hypothesis when the source optics require it.
Use texture and shape as the baseline. Color can support a match but should not dominate across different microscopes.
Do not choose numerical match thresholds from an example tutorial. Fit them using real positive and negative image pairs.

Repeated identical patterns can remain ambiguous even at 50×. Request another landmark or human selection rather than labeling the best score as certainty.
If the baseline fails on real cross-microscope images, evaluate a learned matcher behind the same interface as a later option.

Final verification means the images support a correspondence and the target meets the centering tolerance.
It does not prove chemical identity, physical clearance, or uniqueness across unvisited chip regions.

## 9. Motion, focus, and fresh images

Phase 1 capture waits for at least 3 distinct fresh telemetry and limit reports across a stable 0.5 s window, within 10 s.
Capture starts no movement, lens change, or autofocus. It preserves measured encoder positions, frame identities, settlement evidence, and selected calibration IDs and revisions.
Focus remains unverified unless the preceding verified autofocus evidence still matches the physical state and command history.
Coordinate preview converts a selected raw-image feature into a centering adjustment, target position, and image footprint without a device command.
An optional compatible offset profile provides the common 5× position and a destination-objective target.
Changed selected profiles require a new capture. Each objective retains independent capture evidence for compatibility checks.

### Existing capabilities used by the proposed scan

| Current implementation | Use in the proposed workflow |
| --- | --- |
| The default 5× `autofocus` invokes rough positioning, while Sample Search provides current-height autofocus | Use the bounded current-height path for repeated tile work. Preserve the default autofocus behavior |
| Visual operations release focus and invalidate its relative pulse reference | Treat each focus operation as relative. Do not save or replay absolute focus pulse positions |
| Sample Search provides raw, unstabilized capture with image-space metadata | Use that capture path. Preserve the existing processed snapshot default |
| Toupcam already retains raw frames internally | Obtain them through the owning microscope service. Do not open another capture device |
| Objective switching aligns turret X but does not focus | Request and verify autofocus separately at 20× and 50× |

Rough 5× positioning belongs at initialization or explicit recovery. It must not repeatedly reset the local focus starting point during a scan.
For the first supervised version, attempt bounded local autofocus at each acquired tile.
Separate a failed focus attempt from a motor fault. A motor fault stops the affected operation through the existing service behavior.
At 5×, usable boundary observations can continue the map even when focus cannot verify a target-search observation.
At 20× and 50×, require usable focus before matching or local fallback scanning.
After measuring reliability and timing, reduce focus frequency where a fresh quality check supports it.
Do not assume that saved focus success applies after moving to another part of the chip.

Use raw frames for registration and matching. Stabilization can hide real specimen displacement or introduce artificial borders.
The human preview can remain stabilized because the raw acquisition path is separate.

### Evidence required for one acquisition

- Verified stage arrival and stable encoder readings.
- A camera sequence fence established after stage settling and optical changes.
- A newer raw frame after the required exposure and pipeline settling interval.
- Stage and objective state checked before and after acquisition.
- Camera process/session identity plus frame ID, not frame ID alone.
- Recorded image dimensions, exposure/gain where available, and image-space settings.
- Focus evidence from the current acquisition, including post-release quality.

Current capture timestamps describe frame receipt, not sensor exposure time.
Use sequence fencing and verified pipeline behavior rather than treating that timestamp alone as proof of post-motion exposure.

Fix or record exposure consistently within each objective pass. Use per-objective settings because higher magnification can require different illumination or exposure.
The microscope service must own any temporary setting changes and their restoration.
If configuration changes during a search, invalidate the affected registration and observation.

The operator establishes physical clearance for movement and lens changes through the chamber window.
This proposal does not restore focus-zero enforcement or a mandatory lens order in the existing manual controls.
No new firmware or motor power behavior is expected for this feature.

## 10. Software integration

![Console search executor, vision processing, and existing hardware services](assets/architecture.svg)

Phase 0 uses `src/orchestrator/sample_search/reference_sets.py`, `matching.py`, `match_jobs.py`, and `match_worker.py`.
The Console runs image-only jobs in a bounded CPU subprocess with a 60 s timeout and retains the latest 64 job artifacts.
It pins the reference revision and copies both input images for each job. It calls no vision or equipment service for uploaded-image matching.
The locations below describe the proposed scan integration. They do not define current endpoints.

| Component | Proposed implementation | Responsibility |
| --- | --- | --- |
| Search executor | `src/orchestrator/sample_search/manager.py` | State transitions, candidate queue, service calls, cancellation, and checkpointing |
| Coverage planner | `src/orchestrator/sample_search/planner.py` | Overlapping grid, exploration frontier, window coverage, and restricted fallback paths |
| Window classifier | Proposed module within `src/vision/sample_search/` | Opening/rim/uncertain masks, separate material labels, and evidence consistency across views |
| Matching library | `src/vision/sample_search/` | Preprocessing, correspondence, transforms, quality, and match evidence |
| Vision integration | Existing `src/vision/service.py` | Run bounded image-matching jobs and publish result events |
| Image acquisition | Existing `src/microscope/service.py` and camera owner | Raw capture metadata, current-height autofocus with an image region, objective and frame verification |
| Stage integration | Existing stage handlers and `transfer_motion.py` checks | Guarded sequential moves in encoder rotations |
| Persistence | Existing run/artifact infrastructure with a search manifest | Inputs, immutable reference revisions, checkpoints, and outputs |
| Human interface | New Console workspace/subsection and local preview fixture | Setup, progress map, overlays, results, and recovery controls |
| Agent access | Existing Agent Connect catalog, state, and command infrastructure | Reviewed composite actions and structured progress/results |

Keep pixel-processing functions independent of live hardware so they can run against saved images in tests.
Use a bounded worker queue for matching. It must not block device heartbeats, the Console event loop, or Stop handling.
The first version does not require another always-running service or an LLM call for each tile.

The search executor reserves stage and microscope use through the existing Console and device lease mechanisms.
It must not steal either lease or permit another local operation to interleave lens changes with its stage moves.
During the 8082 trial, retain the existing arrangement that Mark prevents concurrent 8080 or CLI equipment operation.
Do not describe an 8082 reservation as a lab-wide lock.

**Shared-service impact:** raw capture and current-height autofocus already use the microscope service. Phase 0 matching requires no new device interface.
Future scanning or vision-service integration can require additional shared interfaces.
Stage firmware and protocol changes are not expected. Reuse their existing reference-aware motion.
Deploy shared-service additions only when requested and idle. Log backend and deployment changes in Mark's dated host log.

## 11. Saved data and machine contract

### Storage

| Record | Contents |
| --- | --- |
| Reference set | Originals, target anchors/regions, masks, revisions, and derived descriptors |
| Registration profile | Per-lens mappings, center offsets, field geometry, repeatability, and configuration bindings |
| Search manifest | Target/profile revisions, chip placement, window map, unresolved frontiers, fixed Insert coordinate, state, budgets, and identities |
| Tile record | Raw image artifact, measured coordinates, lens, capture evidence, visibility/material masks, quality, match result, and footprint |
| Candidate chain | Accepted 5× parent, confirmed 20× parent, final 50× result, and reasons for rejection |
| Final result | Status, final coordinates, pixel errors, evidence links, coverage gaps, and incomplete levels |

Store raw images on disk under the existing run root. Keep only bounded image caches and thumbnails in memory.
Use atomic checkpoint writes and existing artifact references. Add database fields only where existing run metadata cannot express the required queries.
Check free space before starting. A storage failure stops further acquisition and preserves the last complete checkpoint.

A saved coordinate requires a current stage reference and unchanged chip placement before revisit.
After chip removal or replacement, use the reference images for a new search instead of trusting the previous absolute coordinates.

### Proposed Agent Connect actions

| Action | Inputs and effect |
| --- | --- |
| `sample_search.start` | Reference-set ID/revision and registration-profile ID/revision. Starts from the current validated view inside the opening, within native XY bounds and scan budgets |
| `sample_search.pause` | Search ID. Requests a checkpoint after the current bounded primitive |
| `sample_search.resume` | Search ID. Revalidates current state before further work |
| `sample_search.cancel` | Search ID. Cancels subsequent work and invokes required owned-device Stop paths |
| `sample_search.revisit` | Search and candidate IDs. Rechecks the coordinate reference before a new reviewed move |

These names and parameters are tentative. Use the existing request envelope, operator grant, action revisions, preconditions, and durable command IDs.
Read status and results through the existing state/event mechanisms. Preserve the separate independent Stop route.
Agents can use saved human-created registration profiles. Calibration editing remains outside agent operation in the initial scope.

Publish compact structured progress rather than full camera video:

```json
{
  "search_id": "<search-id>",
  "state": "aligning_20x",
  "current_objective": "20x",
  "reference_set_revision": "<revision>",
  "registration_revision": "<revision>",
  "parent_tile_id": "<accepted-5x-tile>",
  "fallback_region_source": "accepted_5x_footprint",
  "current_position_rotations": {"x": null, "y": null, "insert": null},
  "alignment_error_px": {"x": null, "y": null},
  "focus_status": "unverified",
  "match_status": "pending",
  "coverage_complete": false,
  "artifact_ids": []
}
```

This is an illustrative payload, not the complete schema. Null values mean unavailable, not zero.
The implemented schema also needs source identities, timestamps, quality, reason codes, candidate evidence, coverage counts, and calibration bindings.
Report boundary-discovery state and unresolved frontier counts. A complete window area may be unknown until its boundary is established.
Images remain available as artifacts for a human or agent to request when necessary.

Use distinct final results: `aligned`, `ambiguous`, `not_found`, `incomplete`, `cancelled`, and `failed`.
Only report `not_found` when the opening boundary is supported and the relevant permitted area received usable target-search coverage.
Report `incomplete` for unresolved boundaries, inaccessible areas, or unverified image quality.
Report the last confirmed objective if a higher-magnification stage remains incomplete.

## 12. Human interface

Add **Sample Search** near the microscope controls. Keep routine operation separate from calibration.

| Subsection | Main elements |
| --- | --- |
| Search | Reference set, three reference thumbnails, starting view inside the opening, selected registration, scan budgets, Start, Pause, Resume, and Stop |
| Live progress | Window map with opening/rim/uncertain labels, explored tiles, pending frontier, active objective, focus state, and current operation |
| Alignment | Reference and live views, target crosshair, correspondence overlay, residual error, and fallback boundary |
| Results | Candidate chain, final 50× image, measured coordinates, coverage gaps, evidence, and Revisit |
| Registration | Human-guided XY mapping, lens-offset measurements, profile validation, selection, and management |

Show the accepted 5× and 20× parent images while refining their children.
Make the current fallback boundary visible so the user can confirm that high-magnification scanning stays local.
Use simple status text such as “Aligning at 20×” or “Searching within the saved 5× view.”
While the opening's extent is unknown, show visited tiles and pending work instead of an invented completion percentage or fixed end time.

## 13. Pause, Stop, and recovery

| Event | Required behavior |
| --- | --- |
| Pause | Finish the current bounded primitive, save a checkpoint, and issue no next primitive. Immediate stopping uses Stop |
| Stop or cancellation | Cancel queued work. Send independent stage/microscope stops as required, and report each outcome separately |
| Lease or operator loss | Prevent further work. Preserve existing ownership-aware cleanup and native device behavior |
| Stage reference or process change | Invalidate absolute search positions and parent footprints. Require reference/placement reconciliation |
| Microscope/camera restart or configuration change | Invalidate pending observations and revalidate objective, camera, focus, and registration |
| Unknown command outcome | Retain the original command ID and reconcile it. Do not automatically repeat motion |
| Resume | Reacquire required authority, inspect current position and lens, and capture fresh evidence before continuing |
| Console restart | Restore the saved search as interrupted. Do not automatically reacquire control or resume movement |

Pin reference-set, registration, and turret-profile revisions for each search.
Bind movements and observations to the actual service identities and stage reference revision.
If a dependency changes, report the mismatch instead of combining observations from different configurations.

An unchanged encoder reference cannot detect that someone moved the chip by hand.
After an interruption that could change placement, require a fresh anchor observation or a new search boundary.
Keep the Insert coordinate fixed and invalidate the search if it changes beyond the measured tolerance.

Search cancellation does not change furnace heat, gas, cooling, or recovery policy.

## 14. Development phases and tests

| Phase | Deliverable | Local test and acceptance evidence |
| --- | --- | --- |
| 0 — Reference feasibility | Accepted and complete: saved references, target marking, bounded image-only matching, overlays, and JSON results. | Additional real cross-microscope target pairs, negative images, and repeated-pattern tests are deferred. Window/rim classification belongs to Phase 2. |
| 1 — Acquisition and registration | Implemented: measured capture settlement, raw frame evidence, separate current-height autofocus, per-lens XY mappings and compatibility, objective offsets, pinned profile revisions, and read-only coordinate previews. | Test distinct telemetry samples, deceleration, cancellation, stale or reused frames, reversed axes, rotated cameras, changed identities/revisions, and invalid mappings. Preserve snapshot/autofocus defaults. |
| 2 — 5× scan executor | Window discovery, overlapping coverage, candidate queue, checkpointing, and local progress UI | Test windows larger than one field, chips larger/smaller than the window, false rim detections, and interrupted exploration. Exercise limits, budgets, coverage gaps, Stop, lease loss, restarts, disk failures, and unknown motion results |
| 3 — 20× refinement | Direct alignment plus fallback inside the accepted 5× footprint | Inject offset-only matches, no-match frames, bad focus, and distractors outside the parent area. Assert that direct matches never launch a scan |
| 4 — 50× refinement | Direct final alignment plus fallback inside the confirmed 20× footprint | Repeat the bounded tests at 50×. Test near-resolution corrections, false 20× candidates, incomplete 50× results, and final verification after release |
| 5 — Agent integration | Catalog actions, compact state, artifacts, documentation, and portal visualization | Use the existing local portal with simulated adapters. Check grants, preconditions, cancellation, reconnects, and agreement between UI and machine results |
| 6 — Supervised physical acceptance | Measured operation on the actual inserted chip | Mark starts with a small area. Measure registration error, lens-switch repeatability, usable coverage, centering accuracy, focus reliability, and duration before widening the search |

No physical movement is part of preparing this proposal.
During implementation, follow repository validation policy: focused checks for UI/docs and full validation for structural or shared-interface changes.
If firmware becomes necessary, require its native checks and target-board build before a supervised upload.

Physical acceptance must include at least one successful direct alignment and one bounded fallback at each higher magnification.
Also test an absent target and repeated-pattern ambiguity. A demonstration that finds one easy target is not sufficient evidence of reliable rejection.

## 15. Performance and remaining decisions

Estimate duration from measured tile work, not nominal frame rate:

```text
5x search time ≈ visited tiles × (move + settle + focus + capture + match)
total time    ≈ 5x search + objective switches + local refinement/fallback work
```

Only the 5× phase can cover the whole window opening.
Map the opening and match the target from the same acquired tiles to avoid a separate full mapping pass.
Higher objectives search zero extra tiles when direct alignment succeeds.
Their fallback tile counts depend on measured field sizes, overlap, and the saved parent footprint.

Cache reference descriptors, keep the matching queue bounded, and save full-resolution frames once.
Start with reliability rather than an assumed speed target. Optimize autofocus frequency and tile ordering after measuring their costs.

Before physical implementation, obtain:

- Representative 5×, 20×, and 50× images, with the same target marked in each.
- Representative rim and empty-holder images, plus approximate window size and shape to check the discovery results.
- Whether the reference microscope used similar illumination and whether its images are mirrored.
- The required final centering tolerance and whether the image center is the desired target position.
- A supervised measurement of stage reversal error and repeatability at 50×.

These details tune the proposed design. They do not change the agreed direct-first, restricted-fallback workflow.

## Existing implementation references

- [Stage references and encoder coordinates](../../../docs/stage-panel.en.md)
- [Microscope objectives, autofocus, and snapshots](../../../docs/microscope.en.md)
- [Console and external agent responsibilities](../../../docs/system-design.en.md)
- [Agent communication contract](../../../docs/agent-connect/communication-contract.md)
- [Microscope service](../../../src/microscope/service.py)
- [Visual focus lifecycle](../../../src/microscope/visual_focus.py)
- [Toupcam raw and processed frame access](../../../src/toupcam_camera/camera.py)
- [Existing stage motion checks](../../../src/orchestrator/transfer_motion.py)

The proposal and diagrams define planned scanning and alignment behavior beyond the implemented preparation tools.
Further implementation and deployment remain separate tasks.
