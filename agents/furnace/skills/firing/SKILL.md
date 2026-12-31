---
name: firing
description: Firing a chip in the tube furnace - the chip's way from the tray into the tube and back, the temperature program with or without gas, following the firing, watching it under the microscope. Use it for any task that heats a chip, runs a furnace program or gas, or moves a chip between the tray, the crucible and the tube.
---

# Firing

A starting point, not a rule: change it when the evidence says so, and record why. Heating, gas and arm motion
need the owner's yes first (your page, "Before heat, gas or arm motion"). Paths that start with `docs/` are from
the top of the repository.

## The order

`to-crucible`, insert, heat, cool below 50 C, extract, `to-tray`, `finish`. With the microscope: the stage goes
under it and the recording starts after the insert; the recording stops before the extract.

Before it: the furnace is free when its sequence is `idle`, `complete` or `stopped`, there is no fault, it is not
locked, the controller link is connected, every gas target is 0 and nobody else holds the lease.

## The chip's way

- **Tray <-> trench** is the Console's own script: `tools.bench chip_transfer to-crucible | to-tray | resume |
  finish`. `tools.bench arm_status` lists in `ready` what blocks each command; an empty list means it can start.
  The script enables the arm and takes the leases itself (an idle arm reads "not connected"), and keeps the arm
  enabled and held between runs: end the work with `finish`.
- It refuses to start while the furnace reads over 50 C: after a firing the chip waits that long (from 150 C:
  about 4.5 minutes after the stop).
- **Trench -> tube** is the stage's `insert` motor: `stage take`, then `stage goto insert N --speed 0.4 --timeout
  150` with N = the insert's `upper_limit_rotations` in the stage state minus 0.03, so that it stops short of the
  switch (28.1658 with a limit of 28.1958; a new calibration changes the limit). Then read the stage: insert
  about N, `switch_mask` 0. Out again: `stage goto insert 0 --speed 0.4 --timeout 150`; at or under 0.05 the
  crucible counts as out.
- **Under the microscope**, with the crucible in: `stage goto bottom 2.3342`, then `stage goto top 2.4312`. A
  person must have said that the lens in place clears the stage on this travel. `to-tray` takes this position as
  stage in. Two stage moves in a row can be refused for the 1 second cooldown: send the second once more.
- What each stop code of the transfer means and what follows is in `docs/bench.en.md` (Held chip, Stops, Common
  refusals). Seen here: `YAW` (finished with `resume`), and `CHIP_UNKNOWN` (the script cannot tell whose
  chip is in the trench and wants `--trench-chip ours` or `foreign`).
- `--sim` runs a whole transfer in the script's own simulator. `--dry-run` reads the live bench and sends
  nothing; with a real trench reference saved it ends with `CAMERA_BUMPED`, because the simulated trench is
  compared with the real reference.

## The program

- A program is a sequence file: steps of `temperature_c`, `ramp_rate_c_per_min`, `hold_minutes`, optionally `gas`
  per step. A step that sets gas needs `end_gas` and `end_gas_until_c` for the whole file. The exact form, and
  the furnace's caps, are what `furnace describe` says.
- Two ways to start a firing. **A native sequence** (several steps, gas possible): `furnace sequence FILE
  --start`. It returns when the furnace service has accepted it; the service runs the program to its end by
  itself, also when no client is connected. **`heat_run`** (one step, no gas, with a watchdog outside the furnace
  service): it stops the furnace when it is interrupted, so start it detached from your shell (`nohup` or
  `systemd-run`) and read its result folder.
- `start_sequence` answering ok means the program started. What it does is in `sequence.phase`: `idle`,
  `ramping`, `holding`, `cooling`, `complete`, `stopped`, `manual`, `fault`. After `complete` the furnace is in
  STOP and cools by itself.
- Gas flow is a percentage of that controller's full scale (Gas 1 O2: 500 sccm, Gas 2 H2: 100 sccm, Gas 3 Ar:
  500 sccm); the smallest setpoint is 2 %, and 0 stops the gas.
  `readback: unverified` means the controller did not answer, not that the flow is zero. `furnace valve N open`
  sends full-scale flow.

## Following the firing

- `tools.wait --until holding|complete --timeout 3000` returns when the phase is reached, on a fault or lock,
  when the controller link is lost, or when the time is up. One call waits 50 minutes at most: call it again.
- The Console ends a session that sends nothing for 600 s, and the end of the arm's session disables the arm.
  Your tools share one session and every call counts, also a read and `tools.wait`: the arm stays enabled while
  you follow the firing. `tools.console all session` shows the idle time left.
- Control (a lease) is taken per device with `<device> take` and lapses after 10 minutes without a call from the
  session. Releasing the arm disables it; releasing the stage stops it. The Console's Overview shows who holds
  what.
- The thermal camera does not see the inside of the furnace (about 43 C at most during a 150 C firing): the
  furnace's own PV is the temperature.

## What to record

Every firing as an experiment, with its program, what the furnace really did, and the evidence: `tools.record`
writes it into `runs/` with the columns of the experiment table, with pointers (a Console run id, a result
folder, a recording id), never copies. It writes `confirmed` only for a firing that was read to reach its hold
and to end `complete`.
