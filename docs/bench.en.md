# Bench entrypoints

The scripts in `scripts/bench/` run bench operations with fixed steps and checked arguments. Use them in place of one-off scripts. Each script does 1 operation with 1 command, sends every device request through `labctl` and the services, and writes a result folder.

The scripts do not replace the owner's yes:

- Heating, gas flow and arm motion need the owner's yes for the experiment plan. The plan gives the temperatures, the gas, the duration and the devices.
- 1 yes covers all runs inside the plan. It also covers scripts that an agent writes for the plan. These scripts operate devices only through `labctl` and `scripts/bench/`.
- A run outside the plan needs a new yes.
- Each deployment needs the owner's yes.

## Scripts

| Script | Work | Owner's yes |
| --- | --- | --- |
| `status.py` | Read-only: `labctl all state`, the service units and the Console commit | Not needed |
| `arm_status.py` | Read-only: robot, stage, furnace, chip record, and what blocks each chip transfer command | Not needed |
| `gas_check.py` | Probes the gas port and checks that all valves stay closed. Opens no gas | Not needed. It takes the furnace lease |
| `gas_run.py` | Flow steps on Gas 1 with a watchdog, then close | For the plan |
| `heat_run.py` | 1 native heating step with a watchdog, then 1 furnace stop | For the plan |
| `furnace_deploy.py` | Fast-forward `/opt/mg400` and restart `mg400-furnace` | For each deployment |
| `web_deploy.py` | Fast-forward `/opt/mg400` and restart the main Console | For each deployment |
| `chip_transfer.py` | Carry 1 chip between the tray and the crucible trench | For the plan, except `status` |
| `pick_check.py` | Pick and put chips on the tray, with a look after each put | For the plan |

`--dry-run` and `--sim` need no owner's yes. `--dry-run` reads the live state and sends no command that changes a device. `--sim` uses only the simulator.

- A dry run of an arm script does not print its live state reads. It prints the simulated requests as `> labctl ...`.
- The simulator starts `to-tray` with no record of our chip, so it stops with `CHIP_UNKNOWN`. Add `--trench-chip ours` to simulate the whole `to-tray` sequence.

## Before the first run

- `/opt/mg400` must be at a commit that has the script. Fast-forward it with `furnace_deploy.py` or `web_deploy.py`, or with the full update in [Host deployment](deploy.en.md#installation-and-updates). Each of these is a deployment.
- The furnace and gas scripts and the deploy scripts use `/usr/bin/python3` and the standard library, like `labctl`. `arm_status.py`, `chip_transfer.py` and `pick_check.py` use `/opt/mg400/.venv/bin/python`. The installer creates this environment.
- `chip_transfer.py to-crucible`, `to-tray` and `resume` need the trench camera (`src/vision/trench_camera/`, see [Trench camera](vision.en.md#trench-camera)):
  - The asset `trench-camera-base` installed at `/var/lib/mg400/cameras/trench-base.jpg`. See [External assets](deploy.en.md#external-assets).
  - `[paths] trench_camera` in `config/chip_transfer.toml` set to the settings file. The default is `config/trench_camera.toml`.
  - Live frames from `camera4`. A run that reads them needs the owner's yes. `--dry-run` and `--sim` do not open `camera4`.
- `pick_check.py` and the tray steps of `chip_transfer.py` need the vision service with the wrist camera weights.

## How to run

Run the installed copy as root:

```sh
sudo -n /opt/mg400/scripts/bench/<name>.py [ARGUMENTS]
```

- A permission rule for an agent session names this exact path. The copy in `/opt/mg400` belongs to root and changes only through a deployment. Do not allow a copy in a checkout or in a work folder.
- The furnace and gas scripts and the deploy scripts refuse to start without root.
- Do a dry run first, and read the commands that it prints. If the run is inside the approved plan, run the same command without `--dry-run`. If it is not, get the owner's yes first.
- `--session NAME` sets the `labctl` session that holds the leases. The default is `bench-<name>`, for example `bench-gas-run` or `bench-chip_transfer`.
- For development, run a copy in a checkout with `--dry-run` or `--sim` only. For example: `uv run python scripts/bench/chip_transfer.py to-crucible --sim`.

## Output

- The script prints each command that it runs. The furnace and gas scripts and the deploy scripts print `> COMMAND`. The arm scripts print `> labctl ...`.
- The last line of stdout is 1 JSON object. Read it to get the result.
- A usage error prints the argument help to stderr and gives no JSON line.

The last line of the furnace and gas scripts and the deploy scripts:

```json
{"script": "gas_run", "dry_run": false, "ok": true, "outcome": "ok", "message": "steps done; closed: ...", "result_dir": "..."}
```

- `outcome`: `ok`, `dry-run`, `refused`, `failed`, `stopped` or `unsafe`.
- `message`: the reason of a refusal or a stop, or the end state.

The last line of the arm scripts:

```json
{"ok": false, "outcome": "refused", "cmd": "to-crucible", "chip_at": "tray", "result": null, "result_dir": "...", "stop": {"code": "PRECHECK_FURNACE_HOT", "message": "...", "resume_allowed": false, "held": false, "safe_state_verified": true}, "timing_s": {"total": 1.2}}
```

- `outcome`: `done`, `refused`, `stopped`, or `status` for the read-only commands.
- `chip_at`: where the chip record puts our chip: `tray`, `cup` or `trench`. Without a chip record, the value is `unknown`.
- `stop.resume_allowed`: `resume` can continue the run from the pose where the arm stopped.
- `timing_s`: the time of each phase and the total, in seconds.

### Exit codes

All scripts use the same exit codes.

| Exit | Meaning | Next step |
| --- | --- | --- |
| 0 | Done, a dry run passed its checks, or a status read | Continue |
| 1 | Refused: a check failed before a change, or a read failed. `gas_check.py` also gives 1 when a close has no relay echo | Read `message` or `stop`. See [Common refusals](#common-refusals) |
| 2 | Usage error, for example a value above a cap | Correct the command |
| 3 | Stopped during the work. The script read back the safe state | Read `message` or `stop`. Do not run again until you know the cause |
| 4 | Stopped, and the safe state or the deployment is not verified | A person must look at the equipment. Tell the owner |

### Result folders

| Script | Folder | Files |
| --- | --- | --- |
| Furnace and gas scripts, `status.py` | `/home/olares/console-work/mark/investigations/bench-runs/<name>/<time>/` | `run.log`, `calls.jsonl` (each command and its raw output), `result.json`. Also `all_state.json` (`status.py`), `state_after.json` (`gas_check.py`) and `reads.json` (`gas_run.py`) |
| Deploy scripts | `/home/olares/console-work/mark/deployments/bench-runs/<name>/<time>/` | `run.log`, `calls.jsonl`, `result.json` |
| `chip_transfer.py`, `pick_check.py` | `/home/olares/console-work/mark/investigations/bench-runs/chip_transfer/<time>_<command>/`, `/home/olares/console-work/mark/investigations/bench-runs/pick_check/<time>/` | `log.json`, `calls.jsonl` (each request and its duration), `result.json` and the camera frames |

- `<time>` is New York time. A dry run or a simulator run of `chip_transfer.py` or `pick_check.py` adds `_dry` to the folder name.
- The chip record `state.json` and the result list `results.jsonl` are in `bench-runs/chip_transfer/`. `[paths]` in `config/chip_transfer.toml` sets these places.
- `arm_status.py` and `chip_transfer.py status` write no folder.

## Status

```sh
sudo -n /opt/mg400/scripts/bench/status.py
sudo -n /opt/mg400/scripts/bench/arm_status.py
```

- `status.py` prints the state of each device, the active state and the process of each service unit, and the commit of the main Console. It takes no lease.
- `arm_status.py` prints the robot state: alarm, enable state, lease, pose, joints, vacuum and line pressure. It also prints the air tube check, the stage positions, the furnace temperature and the chip record. `ready` lists what blocks `to-crucible`, `to-tray` and `pick-check`. An empty list means that the command can start.
- `arm_status.py` gives exit 4 when the robot state cannot be read.
- `chip_transfer.py status` gives the same report as `arm_status.py`.

## Furnace and gas

### Gas check

```sh
sudo -n /opt/mg400/scripts/bench/gas_check.py
```

- Use it when the gas port is not connected, or to check the gas box before a gas run.
- Steps:
  1. `take` the furnace.
  2. `connect_flow`: relay board probe and `RFS` full scale.
  3. `set_gas_valve open=false` on Gas 1 to 3. This changes nothing. The script checks the relay echo.
  4. `inspect_gas_flow` on Gas 1 to 3, and the link counts.
  5. `release`.
- It refuses when:
  - A gas target is above 0, or a valve is open.
  - Another client holds the furnace lease.
  - The furnace has a fault.

### Gas run

```sh
sudo -n /opt/mg400/scripts/bench/gas_run.py --gas 1 --step 50sccm:60 --step 100sccm:120 --dry-run
sudo -n /opt/mg400/scripts/bench/gas_run.py --gas 1 --step 10%:30
```

- The script accepts only Gas 1 (O2). Gas 2 (H2) and Gas 3 (Ar) have no cylinder. Change the set `GAS_CONNECTED` in `benchlib.py` only through a reviewed change.
- A step is `FLOW:SECONDS`. `FLOW` is in sccm (`50sccm`) or in percent of full scale (`10%`). A setpoint is from 2 % to 100 % of the channel's full scale. In sccm, it is at most the full scale that the channel reports. A step lasts 5 to 1800 s. A run has at most 10 steps and lasts at most 3600 s.
- Before the first command, the furnace must be stopped and unlocked, with no fault and no sequence. The lease must be free. The gas port must be connected, and the relay board must answer. All gas targets must be 0, and no valve can be open. After `take`, the channel must read a measured flow from -2 % to 2 %.
- The watchdog reads the flow every 3 s. It closes the gas immediately on:
  - A failed call, a fault or a lock.
  - A furnace that is no longer stopped.
  - A flow that is not measured, or an MFC status other than `N`, `A` or `Z`.
  - A flow more than 10 points above the setpoint.
  - A flow below 1/5 of the setpoint after it reached 1/2.
- Close: `set_gas_flow` 0, then `set_gas_valve open=false` with the relay echo. If a close command fails, the script sends 1 `labctl furnace gas-off CHANNEL`. Then the flow must read from -2 % to 2 % on 2 reads in sequence within 60 s. Then the script releases the lease.
- Ctrl+C or a stop signal starts the close. The run then ends with exit 3, or with exit 4 when the close is not verified.

### Heat run

```sh
sudo -n /opt/mg400/scripts/bench/heat_run.py --target 200 --ramp 10 --hold 30 --dry-run
sudo -n /opt/mg400/scripts/bench/heat_run.py --target 200 --ramp 10 --hold 30 --margin 10 --cool-min 5
```

| Argument | Unit | Range | Default |
| --- | --- | --- | --- |
| `--target` | C | 0 to 1000, and within the native cap | Required |
| `--ramp` | C/min | 0.1 to 100, and within the native cap | Required |
| `--hold` | min | 0 to 1440 | Required |
| `--margin` | C | 2 to 50 | 10 |
| `--cool-min` | min | 0 to 60 | 5 |

- `labctl furnace describe` gives the native caps of the target and the ramp.
- Before the first command, the furnace must be idle as for a gas run. The controller link must be connected, and PV must be below the target. The script sends no gas command.
- The script starts 1 native sequence step: ramp to the target, then hold.
- The watchdog reads the state every 2 s. It sends 1 `labctl furnace stop` on:
  - A fault or a lock, or a controller link that is not connected.
  - 3 failed reads in sequence.
  - PV above target + margin.
  - A rise over 60 s faster than the larger of 2 x ramp and ramp + 5 C/min.
  - A sequence that stops or fails.
  - No hold after 1.5 x the ramp time + 15 min.
  - No completion 15 min after the hold time.
- After a native completion, the script also sends 1 `labctl furnace stop`. Then it releases the lease and reads PV every 10 s for `--cool-min` minutes.
- The furnace cools without control after the stop. The script does not wait until the furnace is cold.

## Chip transfer

`chip_transfer.py` carries 1 chip between the tray and the crucible trench. `pick_check.py` picks and puts chips on the tray. The settings are in `config/chip_transfer.toml`. The wrist camera model and the tool offset come from `config/cameras/wrist.json`.

| Command | Work |
| --- | --- |
| `chip_transfer.py to-crucible [--chip X,Y]` | A tray chip to the trench. Without `--chip`, the script selects a chip that the trench takes |
| `chip_transfer.py to-tray` | The trench chip to a free tray place |
| `chip_transfer.py resume [--back-to-tray]` | Continue a stopped run from a safe pose. With `--back-to-tray`, a held chip at the trench hover goes back to the tray |
| `chip_transfer.py finish` | The work is over: disable the arm and release the robot |
| `chip_transfer.py status` | Read-only, as `arm_status.py` |
| `pick_check.py [--count N]` | N picks and puts on the tray, 1 to 50. The default is 10 |

Typical work:

```sh
sudo -n /opt/mg400/scripts/bench/arm_status.py
sudo -n /opt/mg400/scripts/bench/chip_transfer.py to-crucible --dry-run
sudo -n /opt/mg400/scripts/bench/chip_transfer.py to-crucible
sudo -n /opt/mg400/scripts/bench/chip_transfer.py to-tray
sudo -n /opt/mg400/scripts/bench/chip_transfer.py finish
```

Other options of `chip_transfer.py`:

| Option | Effect |
| --- | --- |
| `--finish` | Disable the arm and release the robot at the end of this run |
| `--trench-chip ours` or `foreign` | The owner says whose chip lies in the trench, after `CHIP_UNKNOWN` |
| `--foreign-owner NAME` | Name recorded with a chip that is not ours |
| `--force` | `to-tray`: run although the chip record puts our chip on the tray |
| `--no-foreign-removal` | `to-crucible`: stop when another chip lies in the trench |
| `--y-bias MM`, `--release-z Z` | Place target and release flange Z in the trench, in place of the settings. They apply to the place of `to-crucible` and of `resume`. The release Z must be from 11.5 (`z_min`) to 17.5 (`servo_z`). Else the script refuses with `ARGS` |
| `--always-register` | Wrist registration at every stage-out |
| `--no-auto-camcal` | Stop with `CAMERA_TURNED` in place of a turn correction |
| `--no-thin-drag` | No drag of a thin chip near a trench wall |
| `--config FILE` | Settings file in place of `config/chip_transfer.toml` |

`pick_check.py` accepts `--count`, `--finish`, `--session`, `--config`, `--dry-run` and `--sim`.

### Rules of each run

- Before the first move of the work, the script sets the controller collision detection to level 5. The arm then stays enabled and the robot lease stays held between runs. `finish`, or the `--finish` option, disables the arm and releases the robot 1 time at the end of the work. Run `finish` when the owner says that the work is over.
- Each move goes through `labctl robot move` with the twin check. Only vertical legs in 2 contact zones go without the check. The zones are: over the trench at Z 40 or less, and over the tray at the hover height or less.
- The script refuses all other moves without the check. It also refuses a speed over 20 and a Z under 11.5.
- The script releases the held chip at flange Z 22.7 on the tray and at flange Z 13.2 in the trench. The place target in the trench is 0.10 mm +Y of the centre line.
- After a release in the trench and the vent, the vertical lift stops at the hover height, Z 16.5, for 1 trench camera frame. When the release Z is higher, the frame is taken at the release Z. The lift then continues at the same speed to Z 40, where the script takes the usual landing frame. At the release height the cup hides the chip from the trench camera. The place result gives these fields:
  - `held_offset_y`: the Y offset of the held chip at the hover, from the last place servo reading.
  - `offset_after_vent` and `offset_after_lift`: the (X, Y) offsets from the trench centre in mm. +Y points toward the +Y rim.
  - `release_shift_y`: `offset_after_vent` minus `held_offset_y`, in Y only.
  - `lift_shift`: `offset_after_lift` minus `offset_after_vent`, as X, Y and yaw.
  - `after_vent_z`: the flange Z of the frame after the vent.
  - `after_vent_status` and `after_lift_status`: `ok`, or why the frame gives no offset.
  - A fit is a chip only when its width and length are inside `chip_width` and `chip_length` of `[trench]`, and no gap to a rim, the step or the near end is negative. When the cup hides the chip, the fit can find the cup or the air tube: it is then `not valid`.
  - When the frame after the vent fails, finds no chip or is not valid, the script notes it and continues. `offset_after_vent`, `release_shift_y` and `lift_shift` are then `null`.
- The stage moves 1 axis at a time. While the arm is on the tray side of the route, bottom stays at 0.6 rot or more. With a chip in the trench, the stage moves at 0.4 rot/s, else at 0.6 rot/s.
- After each stage-out, the trench camera compares the crucible with the last reference. The wrist camera registers the trench again when the near corners moved more than 5 px.
- A trench chip that is not ours goes to a free tray place first. The chip record then lists it as foreign. When the script cannot tell whose chip it is, it stops with `CHIP_UNKNOWN`.
  - The script compares the trench chip with the trench camera size from our last place, and with the place position (`[foreign]` tolerances).
  - Without a trench camera size, it uses the wrist camera size from the tray, with both length tolerances wider by `wrist_length_extra_mm` (1.5 mm). The trench camera measures a chip 1.3 to 2 mm shorter than the wrist camera.
- The script compares the start pose by X, Y and Z. It does not compare R (J4) while the cup is empty. The trench camera measures the yaw of a held chip, and a turn of R corrects it.
- A file named `STOP` in the result folder of `pick_check.py` ends the check before the next chip.
- Before a tray pick, the script checks the whole pick path with the MG400 joint guards of `labctl robot move`. The check has 4 parts: the approach, the touch leg down, the lift to the hover, and the first leg after the lift.
  - The approach is the direct line to the hover over the chip. If that line breaks a guard, the script tries 2 legs: down at the look pose to the hover height, then across. Then it tries across at the look height, then down.
  - The script skips a chip whose path breaks a guard and takes the next chip. With no chip left, it stops with `NO_PATH`.
  - A chip about 200 mm from the robot base axis often has no direct path. The guard J2 >= -19 degrees while J3 <= 0 marks the zone where the controller can raise alarm -2 with no contact.

### Held chip

The script judges a held chip by the line pressure over a hold window: `hold_reads` (5) reads, about 1 s. It does this after each lift, on each route leg, at PARK and above the trench. The limits are in `[vacuum]` of `config/chip_transfer.toml`.

| Class | Condition | Action |
| --- | --- | --- |
| Sealed | Steady, median under `hold_hpa` (-350 hPa) | Carry at the normal speeds |
| Weak | Steady, median from `hold_hpa` up to the floor | Carry: all arm moves at `weak_speed` (5) or less, and no stage move while the arm moves |
| Lost | 1 read or more over `hold_floor_hpa` (-220 hPa). Free air reads -157 to -190 hPa | Stop with `HOLD_LOST`. The suction stays on |
| Noisy | Scatter around the line fit over `hold_noise_hpa` (15 hPa) | Put the chip at the nearest safe place, as below |
| Falling | The window rises toward 0 faster than `hold_slope_hpa_s` (30 hPa/s). Or the median rose more than `hold_step_hpa` (20 hPa) since the last window and also in the interval before. Or it rose more than 20 hPa to within `hold_margin_hpa` (30 hPa) of the floor. One step to a new steady level away from the floor is not falling | Put the chip at the nearest safe place, as below |

Steady means: not lost, not noisy and not falling. Until the first window of a hold, the script carries the chip as weak.

The nearest safe place of a noisy or falling hold:

- After the lift on the tray: the chip goes back where it was picked. The arm goes to the tray look pose. The run stops with `HOLD_FAILING`.
- After the lift in the trench, or at PARK after a trench pick: the chip goes back into the trench where the cup took it. The arm goes to PARK and the stage stays out. The run stops with `HOLD_FAILING`.
- At all other check points, the goal is the nearest safe place. The carry continues to the goal at `weak_speed`.

The summary gives `hold`: the level, the first and the last judged window, and a `failing` entry when a window was noisy or falling. A weak hold is not a stop.

### Start checks

`to-crucible` and `to-tray` refuse the start with exit 1 when:

- The controller has an alarm (`PRECHECK_ALARM`).
- The arm is not at the tray look pose or PARK (`PRECHECK_START`).
- J4 is beyond 110 degrees, or the arm is over the tray at x -90 or less (`PRECHECK_TUBE`). The air tube catches on the posts.
- The stage is not connected, or it is neither in nor out (`PRECHECK_STAGE`, `PRECHECK_STAGE_POS`).
- Insert is over 0.05 rot (`PRECHECK_INSERT`).
- The furnace gives no reading, or it reads over 50 C (`PRECHECK_FURNACE`, `PRECHECK_FURNACE_HOT`).
- The chip record shows a chip on the cup (`PRECHECK_HELD`).
- The cup has vacuum (`PRECHECK_VACUUM`).

Other start checks:

- `to-crucible` refuses when the stage is out and the arm is at the tray look pose or at PARK (`PRECHECK_STAGE_POS`, `PRECHECK_START`).
- `to-crucible` refuses when the chip record shows a chip in the trench (`PRECHECK_TRENCH_FULL`).
- `to-tray` refuses when the chip record puts our chip on the tray (`PRECHECK_NO_TRENCH_CHIP`).
- `pick_check.py` starts only at the tray look pose. It does the alarm, air tube, held chip and vacuum checks.
- `resume` refuses when the last run did not stop (`RESUME_NOTHING`).

### Stops

- A stop sends no further move. The script reads the state. The script turns off the suction and releases the stage and vision leases that it took only when the cup reads free air on 2 reads and the chip record puts no chip on the cup. Otherwise the suction stays on, and the summary gives `held` `true`. The robot lease stays held.
- `stop.code` gives the reason. `stop.resume_allowed` is `true` when the arm waits at a pose that `resume` can continue from.
- `resume` reads the pose, the line pressure, the chip record and the stage. A chip is on the cup when the record puts a chip there, or when all reads of 1 hold window (about 1 s) are under `hold_floor_hpa` (-220 hPa). With a chip on the cup, that window also sets the hold level, as in [Held chip](#held-chip).
  - Our chip continues the stopped command.
  - A chip that is not ours, or a chip without a record, goes to a free tray place, whatever the stopped command was. A chip without a record goes into the chip record as `unknown`.
  - The record puts a chip on the cup, but the cup reads free air: `CHIP_LOST`. The cup reads neither free air nor a chip: `CUP_UNCLEAR`. The script sends no command in both cases.
- Before `resume` reaches into the trench, it does the alarm, Insert and furnace start checks. Before a place, it refuses with `TRENCH_FULL` when the chip record shows a chip in the trench. It stops with `TRENCH_FULL` when the trench camera sees a chip in the trench before the place.
- When no resume path fits, `resume` stops with `RESUME_NOT_SAFE`.

## Deploy

```sh
sudo -n /opt/mg400/scripts/bench/furnace_deploy.py --title "Furnace link recovery" --purpose "Reconnect the controller after a USB loss" --dry-run
sudo -n /opt/mg400/scripts/bench/web_deploy.py --title "Console layout fix" --purpose "Motion workspace layout"
```

- `--title` is 1 line of 80 characters or less. `--purpose` is 1 line of 400 characters or less. They give the title and the purpose of the log entry.
- Checks: the unit runs from `/opt/mg400`. `/opt/mg400` has no changed files. `origin/main` fast-forwards `HEAD`. The range changes no file that needs `deploy/install.py`: `pyproject.toml`, `uv.lock`, `config/systemd/`, `config/udev/`, `config/proxy/`, `config/assets.toml`, `deploy/install.py` and `deploy/go2rtc/`. For such a range, use the full update in [Host deployment](deploy.en.md#installation-and-updates).
- `furnace_deploy.py` also requires an idle furnace as for a gas run: lease free, gas targets 0, no valve open. `web_deploy.py` requires no run, no held device, a robot that is not busy and not running, and a stage that is not busy.
- The device check runs again after `git switch`, immediately before the restart. If it fails, the script switches back.
- The restart is `labctl restart furnace` or `labctl restart orch`, never with `--force`. The furnace deploy never connects the gas port. The restart closes the gas port, and it stays closed. Neither script restarts the test Console 8082.
- Verification for the furnace, within 90 s: a new `instance`, unlocked, no fault, `controller_link` connected and an advancing `sample_time`. Verification for the Console, within 300 s: a new process, `/lab/` HTTP 200, the new Console commit, and unchanged `mg400-twin-test` and `mg400-furnace` processes.
- After verification, the script appends the entry to Mark's dated backend log in `/home/olares/`: America/New_York time, `Author: Mark`, commits, instances or processes, and recovery.
- The fast-forward also updates the scripts in `/opt/mg400/scripts/bench/`. When `/opt/mg400` is already at `origin/main`, the script only restarts the service.

## Common refusals

| Refusal | Cause | What to do |
| --- | --- | --- |
| `Run as root` | The script runs without root | Run `sudo -n /opt/mg400/scripts/bench/<name>.py` |
| Lease held by another client, `ROBOT_LEASE`, `STAGE_LEASE`, `VISION_LEASE` | Another session holds the device | Wait until that session releases it. Do not take another holder's lease |
| `has no cylinder` | `gas_run.py` with Gas 2 or Gas 3 | Use Gas 1 |
| Gas port not connected | `gas_run.py` before a gas port probe | Run `gas_check.py`, then `gas_run.py` again |
| `the full scale is unknown, give the flow in %` | The channel reports no full scale | Give the flow in percent |
| `above 100 %` or `below the minimum 2 %` | The sccm value is outside the channel's full scale | Correct the step |
| PV not below the target | `heat_run.py` on a warm furnace | Wait until the furnace cools, or give a higher target |
| Furnace not idle | A fault, a lock, a running sequence, a gas target above 0 or an open valve | Read `status.py`. Wait until the furnace is idle, or ask the owner |
| Files that need `deploy/install.py` | The deploy range changes installed files | Use the full update in [Host deployment](deploy.en.md#installation-and-updates), with the owner's yes |
| Changed files in `/opt/mg400` | Somebody edited a file in the deployed checkout | Do not edit `/opt/mg400`. Tell the owner |
| `PRECHECK_START`, `PRECHECK_TUBE` | Arm pose or J4 outside the start conditions | Move the arm to the tray look pose or PARK with a checked move. That is arm motion and needs the owner's yes |
| `PRECHECK_ALARM` | Controller alarm | Read [alarm history](hardware.en.md#alarms-and-historical-logs). Clear the alarm with the owner |
| `PRECHECK_STAGE_POS`, `PRECHECK_INSERT` | Stage not in or out, or Insert not out of the furnace | Move the stage to the in or out position of `[stage]`, with the owner's yes |
| `PRECHECK_FURNACE_HOT` | The furnace reads over 50 C | Wait until it cools |
| `PRECHECK_VACUUM` | The cup has vacuum | Turn the suction off and wait until the cup vents |
| `PRECHECK_HELD`, `HELD` | The chip record shows a chip on the cup | Run `resume` |
| `PRECHECK_TRENCH_FULL` | The chip record shows a chip in the trench | Run `to-tray` first |
| `PRECHECK_NO_TRENCH_CHIP` | The chip record puts our chip on the tray | Nothing to carry back. When the owner says that the record is wrong, add `--force` |
| `CHIP_UNKNOWN` | The script cannot tell whose chip is in the trench | Ask the owner, then run again with `--trench-chip ours` or `--trench-chip foreign` |
| `TRENCH_CAMERA_NOT_INSTALLED`, `TRENCH_CAMERA_CONFIG` | The base frame asset is missing or not readable, `[paths] trench_camera` is empty, or the settings file does not load | Install `trench-camera-base` and set `[paths] trench_camera`. Run the installed copy as root |
| `CAMERA_TURNED`, `CAMERA_MOVED`, `CAMERA_VIEW`, `CAMERA_BUMPED` | The trench camera view changed | See [Trench camera](vision.en.md#trench-camera) |
| `RESUME_NOTHING` | The last run did not stop | No resume is necessary |
| `NO_PATH` | No tray chip has a pick path that keeps the joint guards. The arm is at the tray look pose | Move chips farther from the robot base, then run again |
| `PATH_CHECK` | The joint-guard check cannot run, for example without the `twin-collision` asset | Install the asset. Run the installed copy as root |
| `RESUME_NOT_SAFE` | No resume path from this pose | A person must look at the arm. Tell the owner |
| `CHIP_LOST`, `CUP_UNCLEAR` | The line pressure does not show clearly whether a chip is on the cup, or it does not agree with the chip record | A person must look at the cup. Tell the owner |
| `HOLD_LOST` | A held chip read over the hold floor (-220 hPa). The chip can be off the cup | A person must look at the cup and the route. Tell the owner |
| `HOLD_FAILING` | A noisy or falling hold. The chip was put back on the tray or in the trench | Run the command again. When it fails again, tell the owner |

## Limits

- The scripts do not ask the owner. A dry run and a passed check do not replace the owner's yes.
- The twin does not show the vacuum air tube or the gas tube. The path in `[trench.approach]` keeps the arm high over the gas tube.
- The simulator checks the order of the steps, the refusals and the joint guards. It does not check obstacles, camera readings or seals.
- The installed trench base frame is readable by the service account and root only. A run of a checkout copy as another user refuses with `TRENCH_CAMERA_NOT_INSTALLED`.
