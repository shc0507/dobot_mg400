---
name: sample-search
description: The Console's Sample Search on the furnace bench - finding one known, marked target on the chip under the microscope and centring it at 5x, then 20x, then 50x. Use it when a task is about finding, re-finding or centring a target on the chip under the microscope, about taking a person through that search, or about reading a Sample Search report.
---

# Sample Search

Finding one known target on the chip under this bench's microscope and bringing it to the centre of the view:
first at 5x, then at 20x, then at 50x. It is the Console's own workflow (the **Sample Search** workspace of its
page). The whole guide is `backend/docs/sample-search.en.md` in your workspace; this page is enough to plan
with, to take a person through it, and to read its results.

What is saved on this bench (calibration profiles, target pictures) and what was tried so far changes with
time, so it is not on this page: it is in the project database (`db_query` on `note`, kind `bench_record`,
station `furnace`), and the Console's own files are under `/var/lib/mg400/calibration/sample-search/` and
`/var/lib/mg400/runs/sample-search/`.

## What it does

- **It needs** one search-image profile: pictures of the same target at 5x, 20x and 50x, each with the target
  marked (an unmarked picture counts its centre).
- **5x**: the stage sweeps a saved rectangle (the 5x search window) in alternating rows at a fixed spacing. At
  each point one raw frame is taken and compared with the 5x picture. After the whole sweep the marked point of
  the best-scoring view is moved to the centre of the view.
- **20x**: inside the footprint of the winning 5x view (or of another of its top 5, chosen with **Center this
  target**). Two methods: **Full window search**, as at 5x, or **Match current view**: one frame where the stage
  stands, one centring move, one frame to review it.
- **50x**: the same, inside the footprint of the winning 20x view.
- **It gives**, for each objective, a report (JSON): every view with its requested target, the measured X, Y and
  Insert, its picture, its score and match result; the top 5 views; the measured position at the end.

## Order of work

1. **Before.** The chip is in the crucible and the crucible in the tube: the search takes this as given, does
   not check it and never moves Insert. The stage is under the microscope. A person has checked that the lens
   clears the stage's travel.
2. **Profiles chosen** in the Console: the 5x search window, an XY profile for each objective (pixels to stage
   rotations), the search-image profile, and a lens-offset profile if the return move of step 4 is used.
3. **5x.** A person selects the 5x lens, focuses and sets the light. Stage and microscope are taken. Set the
   movement per capture (15 to 50 % of the picture's shorter side, 33 % by default), look at the grid preview,
   start, wait for the sweep, then look at the end position and the top 5 views. Save the report and pictures.
4. **20x.** A person changes to the 20x lens and focuses. **Return to 5x target** brings the target back under
   the new lens (it adds the lens offset; it is the only step that needs that profile). The 20x picture may be
   added to the profile now. Choose the method and start.
5. **50x.** As step 4, from the 20x result.
6. **After.** Release the stage and the microscope.

## Good to know

- X is the Top motor, Y the Bottom motor, Insert carries the sample. Positions are encoder rotations, not mm.
- The search trusts the preparation: it sends no autofocus and no lens change. The focus height is kept, not
  checked: look at the sharpness when the surface is not flat.
- The score (0 to 100) says how good the match is, not how likely it is the right target: consistent matches
  35 %, number of supporting points 20 %, geometric accuracy 25 %, spread of the features 20 %. The threshold
  (60 by default) is for the report only. It never stops the sweep and never holds back the centring move: the
  best view is centred also below it. Only when no view has a valid score is there no move.
- A finished sweep does not show that the whole chip was covered. A partial result does not show that the
  target is absent.
- **Match current view** with no usable match ends there: no move, no scan of its own, and the next objective
  stays closed. Start a full window search separately.
- One search runs at a time. The Console keeps one search per objective and no history: starting another at the
  same objective, or **Clear search**, deletes its report and pictures. Save them first.
- Limits of one search: 10000 grid points, 2 GiB of pictures, a 16 MiB report.
- Moves go Y first, then X, each with the stage's 1 second cooldown. Nobody may move X or Y during a run.
- **Stop search** asks the stage and the microscope to stop; read each result by itself. It does not touch the
  furnace's heat or gas.

## What you can do, and what not

- **No command of yours starts a search.** `labctl` has none, and the Console's guide puts agent search
  commands outside its scope. A person starts it in the Console's page.
- **What your tools do reach**: `stage goto` (the insert, the microscope position), `microscope objective`,
  `autofocus`, `focus`, `frame`, `record`. So you can bring the chip under the microscope, take frames and look
  at them, record, and read a report a person saved.
- **Searching by hand** with those (a grid of `stage goto` and `microscope frame`, looking at each frame
  yourself) has not been tried here. If you do it: stay inside the saved window and the stage's limits, move one
  axis at a time, and have a person check the lens clearance first.
