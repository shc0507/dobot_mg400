---
name: sample-search
description: Finding one known feature (a flake, a marked target) on the chip under the furnace bench's microscope and centring it at 5x, then 20x, then 50x, with one command. Use it for any request such as "search this feature", "find this flake" or "centre this again", with or without a picture, for bringing the chip under the microscope for a search, for taking a person through the Console's Sample Search page, and for reading a Sample Search report.
---

# Sample Search

Finding one known feature on the chip under this bench's microscope and bringing it to the centre of the view:
first at 5x, then at 20x, then at 50x. The Console does each search (its **Sample Search** workspace);
`search find` puts the searches in order, with the lens changes, the autofocus and the lens offsets between them.

The whole guide is `docs/sample-search.en.md` from the top of the repository. `search state` shows what is saved on
this bench: the profiles, the pictures and the last searches.

## "Search this feature": what to do

A request to search a feature is the go-ahead for the whole procedure up to 50x, with its lens changes, focus and
stage moves, and says that the lenses clear the sample: do not ask again for each step.
A question about the search, a software test or a rehearsal is not such a request.

1. **Read the bench**: `python3 -m tools.console all state` and `python3 -m tools.console search state`. Go on
   when nobody else holds the stage or the microscope, neither has a fault, and `setup` names a window profile
   and an offset profile that is `ready`.
2. **Have the picture as an image profile.** `references` in `search state` lists the saved ones. For a new
   picture see the next section.
3. **Search**, one call:

       python3 -m tools.console search find --reference "NAME" --to 50x

   `NAME` is the name or the id of the image profile. Let the call end by itself: it takes 5 to 10 minutes, and
   longer when 20x or 50x needs a full window search. `search state` from another shell shows how far it is.
4. **Report** for each lens: found or not, the score, how it was found (`match_current_view` or `full_window`),
   and the position at the end. The feature is then in the centre of the 50x view.

What the one call does:

- **5x**: lens, autofocus, a sweep of the whole 5x window, then the best match is centred. The sweep never ends
  early.
- **20x**: lens, focus, back to the 5x target with the saved lens offset, then a match in the current view.
  Only when that finds nothing: a full window search inside the footprint of the winning 5x view.
- **50x**: the same, from the 20x target.

At 20x and 50x the focus is a short scan around the height difference between the 2 lenses, measured before. The
autofocus runs when no difference is known or the scan has no clear peak.

It takes the stage and the microscope and releases them at the end. After an unknown result it keeps them.

## When it stops

It ends at the first step that fails, says which, and sends nothing after it. Do not start it again before you
know why.

- `not_found`: the full window search of that lens had no match, or none above the threshold. Look at the saved
  pictures of that lens for sharpness and at the crop of that lens, and tell the user what you see.
- "The stage is outside the 5x search window": the chip is not under the microscope. `transfer insert` brings
  the crucible in, `transfer microscope` moves the stage to the saved microscope position. They are moves of
  their own: ask, unless the request included them. They do not change the lens. With 20x or 50x in place, set
  5x first (`microscope objective 0`).
- "Select a ... in the Console first": a window, an XY calibration or a lens-offset profile is not chosen. A
  person chooses it in the Console's page. The offsets do not depend on the date of the turret calibration: an
  older offset profile is fine.
- "did not move before the stall fault": the motor power is probably off. A person switches it on, then
  `stage clear-fault`.
- `search` is not a known group, or "This Console does not report its search setup": this Console is older than
  the command. A person then runs the search in the Console's page (last section).

## A new picture

The picture is one file with a panel for each magnification, or one file for each lens.

1. Look at it. Read which panel is which lens. For 5x, 20x and 50x find the box `X,Y,WIDTH,HEIGHT` in pixels
   from the top left corner: only the microscope image, without frame and label. Cut the boxes out and look at
   the cut-outs before you save them.
2. No 50x panel: take the next higher one, for example 100x. The match allows for a change of scale.
3. Leave a mirrored picture as it is. The search compares both orientations and reports `mirrored`.
4. The target is the centre of each cut-out. When the feature is not in the centre, name its pixel in the
   cut-out with `--target LENS=X,Y`. A label or a scale bar inside the box is left out of the comparison with
   `--exclude LENS=X,Y,WIDTH,HEIGHT`.
5. Save it under a new name that says what it shows:

       python3 -m tools.console search reference add "NAME" --image FILE --panel 5x=X,Y,W,H --panel 20x=X,Y,W,H --panel 50x=X,Y,W,H

## Single steps

For a step the user asks for by itself. Only `search focus` changes the lens or focuses. Before the others do that
(`microscope objective 0|2|3` for 5x, 20x, 50x, then `microscope autofocus local`).

- `search focus --to LENS`: 5x, then each higher lens up to LENS, each focused. It says that the lenses clear the
  sample. No search and no stage move.
- `search sweep --reference NAME --lens LENS`: one full window search at the lens in place.
- `search match --reference NAME --lens 20x|50x`: match the current view and centre the match.
- `search offset --lens 20x|50x`: back to the target of the lower lens, with the lens offset.
- `search report --lens LENS --out FILE`: save that lens's report (JSON).
- `search stop`: stops the search, the stage and the microscope. It does not touch the furnace's heat or gas.

## Good to know

- X is the Top motor, Y the Bottom motor, Insert carries the sample. Positions are encoder rotations, not mm.
- `--movement` is the movement per capture in percent of the picture's shorter side, 15 to 50
  (45 by default).
- The score (0 to 100) says how good the match is, not how likely it is the right feature: consistent matches
  35 %, number of supporting points 20 %, geometric accuracy 25 %, spread of the features 20 %. The Console
  centres the best view also below the threshold (60 by default). `find` takes a match below it as not found.
- The highest score chooses the target. Among views of the same target within 3 points, the one that shows it
  closest to the centre of the picture gives the position, because the calibration error is smallest there.
- A finished sweep does not show that the whole chip was covered. A partial result does not show that the
  feature is absent.
- The Console keeps one search per lens and no history: a new search deletes the old
  report and pictures of that lens. Save them first when they are still needed.
- Limits of one search: 10000 grid points, 2 GiB of pictures, a 16 MiB report.
- Moves go Y first, then X, each with the stage's 1 second cooldown. Nobody may move X or Y during a run.

## A person at the Console's page

The page has the same searches, without the steps between them.

1. The chip is in the crucible and the crucible in the tube: the search does not check it and never moves
   Insert. The stage is under the microscope. A person has checked that the lens clears the stage's travel.
2. Chosen under **Calibration profiles**: the 5x search window, an XY profile for each lens, the search image
   profile and a lens-offset profile.
3. **5x**: select the 5x lens, focus, set the light. Set the movement per capture, look at the grid preview,
   start, wait for the sweep, then look at the end position and the top 5 views (**Center this target** chooses
   another one).
4. **20x**: change to 20x and focus. **Return to 5x target** brings the target back with the lens offset. Then
   **Match current view**, or **Full window search** when that finds nothing.
5. **50x**: as step 4, from the 20x result. Release the stage and the microscope.
