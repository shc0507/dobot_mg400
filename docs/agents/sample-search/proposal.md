# Sample Search

**AI Chemistry Console — development proposal**

Status: proposed design for review. This document does not describe an implemented feature.

Find one marked feature within a chip already inside the chamber. Use supplied images from another microscope at **5×, 20×, and 50×**.
Search broadly at 5×, align at 20×, then refine at 50×. Higher magnifications search only a previously located area when direct alignment fails.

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
| References | Supplied 5×, 20×, and 50× images show the same target |
| 5× | Locate the approximate region within the accessible chip area |
| 20× | Try to recognize and center the feature immediately after switching lenses |
| 20× fallback | Search only the physical area covered by the accepted 5× view |
| 50× | Try to recognize and center the feature immediately after switching lenses |
| 50× fallback | Search only the physical area covered by the confirmed 20× view |
| Final state | Leave the target centered and focused under 50×, with evidence and measured stage coordinates |
| Insert | Record its position and keep it fixed throughout the search |
| Device access | Use existing stage and microscope services, leases, limits, and Stop paths |

The search does not load a chip, move Insert, operate the robot, or change furnace and gas outputs.
The initial development trial should use a stationary sample and stable imaging conditions. Searching during thermal change is a separate extension.

The Console owns this bounded, repeatable operation. An external agent can request it and interpret its result.
The feature does not depend on an LLM planning individual stage moves or on general autonomous recipe execution.

## 2. End-to-end workflow

![Search workflow and restricted fallback paths](assets/workflow.svg)

1. Select the reference set, microscope registration profile, and chip search boundary.
2. Check current stage references, fixed Insert position, selected turret profile, camera, and device availability.
3. Focus at 5× and start an overlapping scan.
4. When a plausible candidate appears, pause the broad scan and center it coarsely.
5. Save a fresh accepted 5× image and its complete physical field footprint.
6. Switch directly to 20×, compensate for the measured lens-center offset, focus, and try the 20× reference.
7. If matched, correct its XY offset and verify alignment. Do not start a scan merely because the feature is off-center.
8. If a usable 20× image contains no acceptable match, search within the saved 5× footprint.
9. Save the confirmed, centered 20× image and its physical footprint.
10. Switch directly to 50×. Apply the same align-first procedure, with fallback confined to the saved 20× footprint.
11. Save final evidence and leave the feature at the requested image position.

**Higher magnification does not trigger another whole-chip scan.**
The optional existing 5× → 10× → 20× → 50× autofocus sequence is not the search sequence.
This feature uses 5× → 20× → 50× and separate focus operations.

A rejected 5× candidate can return the workflow to the remaining 5× queue.
An unresolved 50× search reports the confirmed 20× location and stops for review by default.
It does not silently expand its search to the whole chip.

Once all levels verify the target, the search can finish early. Record unvisited tiles so early success does not imply complete chip coverage.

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

Create a saved **reference set** with the following information:

| Field | Purpose |
| --- | --- |
| Name and chip identity | Associate the search with the intended specimen |
| Original images | Preserve the supplied 5×, 20×, and 50× files unchanged |
| Target anchor | Mark the same physical point in each image |
| Target region and surrounding context | Separate the desired feature from useful nearby landmarks |
| Exclusion masks | Ignore scale bars, labels, borders, glare, and unrelated regions |
| Optional scale and imaging notes | Record known pixel size, illumination mode, mirroring, or sample changes |
| Revision and content hashes | Identify the exact inputs used by a search |

Validate file type by decoding the image. Apply file-size and decoded-pixel limits before extracting features.
Use generated artifact names and repository storage helpers. Do not treat upload names as filesystem paths.

Precompute grayscale, contrast-normalized, and feature-descriptor versions. Keep the originals for review.
The three source images can have different sizes, rotations, crops, exposure, and color balance.
Do not derive pixel scale from the labels 5×, 20×, and 50× alone.

Before live work, check that the images contain enough common structure to identify the same target.
If the reference fields do not nest cleanly, the user must mark the corresponding target region explicitly.

## 5. Image-to-stage calibration

### Separate the existing and proposed profiles

| Profile | Responsibility |
| --- | --- |
| Existing turret profile | Align each objective using its side-camera marker X and supply the rough 5× starting reference |
| New microscope registration profile | Map raw microscope-image displacement to encoder rotations and record offsets between objectives |
| Reference set | Describe the feature to find in another microscope's images |
| Search boundary | Define where this chip is accessible in its current placement |

The existing turret profile and 3D Twin geometry cannot substitute for microscope image registration.

### Calibration procedure

Use a visible stable feature or calibration pattern through the same chamber window and optical setup used for searching.
Track features on the moving chip, not scratches on the stationary window or chamber edges.
Mask stationary structures when fitting the motion mapping.

1. Establish valid stage references and a ready turret profile.
2. Focus the feature at 5×. Record the raw frame and measured X/Y rotations.
3. Make small known movements along X and Y separately. Keep the feature visible.
4. Repeat in both directions to measure sign, scale, camera rotation, cross-axis effects, and reversal error.
5. Fit a 2-by-2 mapping for that objective. Reject a poorly constrained or nearly singular fit.
6. Check the mapping using additional movements that were not used to fit it.
7. Repeat at 20× and 50× using appropriately smaller movements.
8. Center the same feature under each objective and record the required stage-coordinate differences.
9. Repeat lens switches to estimate the variation in those offsets.

Measure offsets near the expected sample focus heights. Treat height-dependent shifts as uncertainty until the actual mechanism demonstrates repeatable behavior.

This is a new guided XY registration procedure that intentionally moves stages. It is distinct from unpowered turret calibration.
Keep turret calibration behavior unchanged. A human creates or changes the registration profile during supervised calibration.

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

Initially, let the user teach two opposite corners while Insert is already inside the chamber.
Treat this as an accessible rectangular search area, not proof that the entire chip is visible through the window.
Later, a polygon can exclude occluded edges without changing the execution model.

Calculate tile centers from the calibrated field footprint. Use **25% overlap as a provisional starting value**, then validate it with the supplied feature sizes.
Nominal magnification ratios must not determine tile spacing.
If the camera is rotated relative to the stages, use the actual field polygons to detect coverage gaps.

Combine neighboring tiles for matching when the reference region spans a tile boundary.
A fully stitched large image is optional. An accurately placed thumbnail map is sufficient for the first version.

### Per-tile operation

```text
Check authority and references
  -> Move Bottom/Y if needed
  -> Wait for measured completion
  -> Move Top/X if needed
  -> Wait for measured completion and settling
  -> Establish usable local focus
  -> Capture a fresh raw frame
  -> Check image quality and coordinate consistency
  -> Save tile evidence
  -> Match the 5x reference
```

Use a row-by-row path. Start with alternating row directions, but test reversal error before accepting this path for precise work.
If measured backlash prevents reliable positioning, use a consistent final approach direction where the configured bounds allow it.
Encoder rotation does not by itself prove that the specimen moved without mechanical slack.

Keep a ranked queue of plausible candidates and deduplicate matches from overlapping tiles.
Pause the broad scan when a candidate passes the rough-location criteria. Preserve the next unvisited tile before advancing to 20×.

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
Capture fields may extend across the parent's edge. They do not authorize accepting targets outside the parent area or moving beyond configured stage bounds.

Record inaccessible portions as coverage gaps. Do not silently shrink the boundary and report an exhaustive search.
Do not create the fallback area from guessed magnification ratios or an arbitrary rotation radius.

A blurred, saturated, stale, or obscured frame is **unusable**, not evidence that the feature is absent.
Attempt bounded imaging recovery first. If it fails, pause with an imaging error instead of scanning more positions blindly.

If the 20× fallback rejects the candidate, return to the saved 5× candidate queue or remaining broad scan.
If the 50× fallback fails, preserve the verified 20× result and report why final alignment remains incomplete.

## 8. Matching and acceptance

Implement a replaceable matcher with a conventional computer-vision baseline.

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

### Existing behavior that needs an extension

| Current implementation | Required change for this workflow |
| --- | --- |
| Every 5× `autofocus` first invokes rough 5× positioning | Add an explicit bounded current-height autofocus path for repeated tile work. Preserve the existing action's default behavior |
| Visual operations release focus and invalidate its relative pulse reference | Treat each focus operation as relative. Do not save or replay absolute focus pulse positions |
| Public snapshots use the processed camera frame | Add a raw, unstabilized snapshot option with explicit image-space metadata. Preserve the current snapshot default |
| Toupcam already retains raw frames internally | Obtain them through the owning microscope service. Do not open another capture device |
| Objective switching aligns turret X but does not focus | Request and verify autofocus separately at 20× and 50× |

Rough 5× positioning belongs at initialization or explicit recovery. It must not repeatedly reset the local focus starting point during a scan.
For the first supervised version, verify local autofocus at each acquired tile.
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

Suggested locations below are implementation proposals, not existing modules or endpoints.

| Component | Proposed implementation | Responsibility |
| --- | --- | --- |
| Search executor | `src/orchestrator/sample_search/manager.py` | State transitions, candidate queue, service calls, cancellation, and checkpointing |
| Coverage planner | `src/orchestrator/sample_search/planner.py` | Calibrated field polygons, tile coverage, and restricted fallback paths |
| Matching library | `src/vision/sample_search/` | Preprocessing, correspondence, transforms, quality, and match evidence |
| Vision integration | Existing `src/vision/service.py` | Run bounded image-matching jobs and publish result events |
| Image acquisition | Existing `src/microscope/service.py` and camera owner | Raw capture metadata, current-height autofocus, objective and frame verification |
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

**Shared-service impact:** microscope capture/autofocus and vision matching interfaces will change if this design proceeds.
Stage firmware and protocol changes are not expected. Reuse their existing reference-aware motion.
Deploy shared-service additions only when requested and idle. Log backend and deployment changes in Mark's dated host log.

## 11. Saved data and machine contract

### Storage

| Record | Contents |
| --- | --- |
| Reference set | Originals, target anchors/regions, masks, revisions, and derived descriptors |
| Registration profile | Per-lens mappings, center offsets, field geometry, repeatability, and configuration bindings |
| Search manifest | Target/profile revisions, chip placement, scan boundary, fixed Insert coordinate, state, budgets, and identities |
| Tile record | Raw image artifact, measured coordinates, lens, capture evidence, quality, match result, and footprint |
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
| `sample_search.start` | Reference-set ID/revision, registration-profile ID/revision, and taught search-area ID. Starts the bounded 5×/20×/50× operation |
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
Images remain available as artifacts for a human or agent to request when necessary.

Use distinct final results: `aligned`, `ambiguous`, `not_found`, `incomplete`, `cancelled`, and `failed`.
Only report `not_found` when the relevant permitted area received usable coverage.
Report the last confirmed objective if a higher-magnification stage remains incomplete.

## 12. Human interface

Add **Sample Search** near the microscope controls. Keep routine operation separate from calibration.

| Subsection | Main elements |
| --- | --- |
| Search | Reference set, three reference thumbnails, taught area, selected registration, estimated duration, Start, Pause, Resume, and Stop |
| Live progress | Coverage map, active objective, completed/remaining tiles, focus state, and current operation |
| Alignment | Reference and live views, target crosshair, correspondence overlay, residual error, and fallback boundary |
| Results | Candidate chain, final 50× image, measured coordinates, coverage gaps, evidence, and Revisit |
| Registration | Human-guided XY mapping, lens-offset measurements, profile validation, selection, and management |

Show the accepted 5× and 20× parent images while refining their children.
Make the current fallback boundary visible so the user can confirm that high-magnification scanning stays local.
Use simple status text such as “Aligning at 20×” or “Searching within the saved 5× view.”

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
| 0 — Reference feasibility | Target marking and offline matcher for all 3 supplied magnifications | Use real image pairs, wrong targets, repeated features, brightness changes, rotations, and masked labels. Measure false matches and alignment residuals |
| 1 — Acquisition and registration | Raw frame evidence, current-height autofocus, per-lens XY mapping, and objective offsets | Test simulated frames, reversed axes, rotated cameras, stale frame IDs, reference changes, and poor calibration fits. Verify existing snapshot/autofocus defaults remain compatible |
| 2 — 5× scan executor | Taught boundary, calibrated coverage, candidate queue, checkpointing, and local progress UI | Use a synthetic chip with known target positions. Exercise tile edges, coverage gaps, pause, Stop, lease loss, restarts, disk failures, and unknown motion results |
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

Only the 5× phase can cover the whole taught chip area.
Higher objectives search zero extra tiles when direct alignment succeeds.
Their fallback tile counts depend on measured field sizes, overlap, and the saved parent footprint.

Cache reference descriptors, keep the matching queue bounded, and save full-resolution frames once.
Start with reliability rather than an assumed speed target. Optimize autofocus frequency and tile ordering after measuring their costs.

Before physical implementation, obtain:

- Representative 5×, 20×, and 50× images, with the same target marked in each.
- Approximate chip size and the area visible through the chamber window.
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

The proposal and diagrams define planned Sample Search behavior. Application implementation and deployment are separate tasks.
