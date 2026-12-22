[中文](agent-cli.md)

# Agent CLI

Agents on Olares operate the lab devices with `labctl` device groups. Each call is 1 process and prints 1 JSON object on 1 line to stdout. Diagnostics go to stderr.

- Installed: `sudo labctl <group> ...`. The dispatcher runs the call as UID 1000 without a terminal.
- Checkout: `uv run labctl <group> ...` against the same loopback services.
- Demo: start `uv run python -m orchestrator serve --demo --port 18772 --base-path /lab/`, then add `--url http://127.0.0.1:18772/lab/` to each call.

Services retain Stop, 1 controller per device, furnace caps, robot speed and alarm checks, microscope relative focus bounds, and stage soft limits. The operator must provide physical clearance for objective selection. `robot move` also checks the bench twin. See [Collision check](#collision-check).

## Sessions and control

- `--session NAME` selects the agent session. Without `--session`, the CLI uses the environment variable `MG400_AGENT_SESSION`. Without that variable, the session is `USER.HOST`: the operating-system user and the short host name. The console page is `agent-NAME`.
- Under `sudo labctl`, `USER` is the user who ran `sudo` (`SUDO_USER`). `sudo` usually removes `MG400_AGENT_SESSION`, so give `--session` with `sudo`.
- The lease holder is `agent-NAME-USER@HOST-<12 hex>`. The Overview **Control** card, `labctl all session` and the services show this holder. Without the label (an older `labctl` or Console), the holder is `agent-NAME-<12 hex>`. `USER@HOST` is a label only. It does not change who can take or release a device.
- Use 1 session for each agent. Calls with the same session share control, also from different users. Give each agent a distinct name, for example `--session chip-transfer-mark`. Agents of 1 user on 1 computer share the default session.
- `labctl <device> take` takes control through the AI Chemistry Console. The console holds the lease between calls and renews it every 1 second.
- The console releases the session's devices after 10 minutes without a call from the session. A release of the robot disables the arm first. A release of the stage stops the stage first.
- `labctl <device> release` releases 1 device. `labctl all release` releases every device of the session.
- The owner takes control back with **Release all** on the Overview, or with `sudo labctl all release --session NAME`. Both skip devices lent to a run. Stop or abort the run first.

## Commands

| Command | Effect |
| --- | --- |
| `labctl all state` | State of every device, the control holders and the current run |
| `labctl all session` | This session's devices and the idle time left (`idle_left_s`) |
| `labctl all events [--since ID] [--device D]` | Stored events, newest first. `ID` is the `id` of an event. With `--since`, the reply holds the oldest 500 events after `ID`. To read all new events, repeat with the largest `id` until the reply is empty. `fields` holds the event details, for example `action`, `params`, `client` and `result` |
| `labctl all history [--device D] [--from T] [--to T]` | Stored device state rows, newest first. `T` is a Unix time |
| `labctl <device> state` | Full state of 1 device, its holder and `mine` |
| `labctl <device> describe` | Described commands and their JSON Schemas |
| `labctl <device> take`, `labctl <device> release` | Take or release control |
| `labctl <device> call ACTION [NAME=VALUE ...]` | Send 1 described command |
| `labctl <device> wait [COMMAND_ID] [--timeout S]` | Wait for a command sent with `--no-wait`. For the robot, wait until it is idle |
| `labctl camera still VIEW [--out PATH]` | Save 1 JPEG from the camera preview, for example `camera1` |
| `labctl microscope frame microscope [--png] [--out PATH]` | Save a microscope frame |

Devices: `robot`, `stage`, `furnace`, `microscope`, `vision`, `thermal`.

In `call`, `VALUE` is JSON when it parses, else a string. `NAME=@FILE` reads JSON from a file. `NAME=@-` reads JSON from stdin. The service checks the parameters.

Shortcuts:

| Shortcut | Sends |
| --- | --- |
| `robot enable`, `robot disable`, `robot home`, `robot clear-alarm` | `enable`, `disable`, `home`, `clear_alarm` |
| `robot move X Y Z R [--speed N] [--relative] [--no-collision-check]` | `execute` with flange `targets`. `--relative` adds the values to the current `actual` pose. The CLI does the [collision check](#collision-check) before it sends the command |
| `robot vacuum suck\|release\|off` | `vacuum` |
| `stage move MOTOR ROTATIONS [--speed N]` | Relative `move`. Positive ROTATIONS use `ccw`; negative values use `cw`. Default speed is 0.25 rotations/s |
| `stage goto MOTOR POSITION [--speed N]` | `move_to_position` at an absolute rotation coordinate. Default speed is 0.25 rotations/s |
| `stage calibrate MOTOR [--speed N]` | `calibrate`. Default speed is 0.25 rotations/s |
| `stage reset-position MOTOR`, `stage set-limit MOTOR` | `reset_position`, `set_limit` |
| `stage clear-upper-limit MOTOR`, `stage clear-lower-limit MOTOR`, `stage clear-fault MOTOR` | `clear_upper_limit`, `clear_lower_limit`, `clear_fault`. After tracking loss, clearing the fault sets this axis to zero and removes both limits without motion |
| `stage connect [PORT]` | Connect the stage port. Without PORT, list the ports |
| `furnace setpoint C --ramp C_PER_MIN` | `apply_setpoint` |
| `furnace sequence FILE [--start]` | `set_sequence`, or `start_sequence`, from a JSON file |
| `furnace gas CHANNEL PERCENT`, `furnace valve CHANNEL open\|close` | `set_gas_flow`, `set_gas_valve`. `CHANNEL` is 0, 1 or 2 for Gas 1 to 3 |
| `furnace acknowledge` | Acknowledge the furnace alarm |
| `microscope objective ID`, `microscope nudge STEPS`, `microscope focus STEPS` | `select_objective`, `objective_nudge`, `focus_move` |
| `microscope autofocus full\|local` | `autofocus` |
| `labctl microscope call autofocus_sequence` | Start at 5x; autofocus 5x, 10x, 20x and 50x in order; stop on failure |
| `microscope record start [--mode time_lapse\|live] [--name RUN_NAME]` | `start_recording` with a new `recording_id` |
| `microscope record stop ID` | `stop_recording` |
| `vision detect\|markers\|labels CAMERA` | `detect`, `read_markers`, `read_labels`. The result is in `state.last_command.output` |
| `vision locate markers\|chips CAMERA TOUCH_Z` | `read_markers` or `detect` for the wrist camera, with the current flange pose and `touch_z_mm`. Each marker or detection gets `robot_mm`. `TOUCH_Z` is the flange Z at which the tool tip touches the surface below them. For chips, add the chip thickness. A move to `robot_mm` with the tool rotation of the look puts the cup over the point. Keep the arm still |

Before microscope motion, a human must create and select a complete profile in the Console. See [microscope calibration](microscope.en.md#guided-turret-calibration).
With both motors released, the human sets 5x encoder zero and records shaft rotations at 10x, 20x and 50x. Autofocus starts at the current operator-prepared height without rough positioning.
After the human releases control, use `labctl microscope take` before CLI motion. The service reads fresh encoder feedback for objective operations.
Objective selection permits any lens in any order, without prior autofocus or a fresh sharpness check. It moves to the saved encoder rotation at the current focus height, without focus movement or automatic autofocus. The operator is responsible for physical clearance and selection order. Run `labctl microscope autofocus local` or `labctl microscope autofocus full` separately when needed.
The human sets each lens's search half-range in Operation. The defaults are 5000 quarter-step pulses for 5x, 10x and 20x, and 3000 for 50x. Both native autofocus modes use the selected lens's saved range. The Console and Agent Connect use local mode. The optional combined command starts with 5x and advances only after verified autofocus.
The legacy `microscope zero` and `microscope home` shortcuts remain in the CLI parser, but the current profile-based service does not support them.

Stage coordinates use measured shaft rotations. Absolute `goto` requires completed calibration, valid bounds and fresh encoder feedback. Use Sample Transfer for saved positions. The old stage `home`, `zero` and `pose` shortcuts, and named `goto`, are unsupported.

Each command waits for its result. The default `--timeout` is 300 seconds. `--no-wait` returns after the console accepts the command.

## Composite runs

| Command | Effect |
| --- | --- |
| `labctl do RECIPE [NAME=VALUE ...] [--timeout S]` | Run 1 catalog recipe with the devices that the session holds |
| `labctl chip locate SLOT` | Run `slot-state` for 1 slot. Print `state`, `center_xy_mm` and `angle_deg` |

Agent Connect does not expose recipe dispatch.

- Take every device of the recipe first. Otherwise the call fails, and `hint` names the `take` commands.
- The run borrows the session's devices. The console keeps the leases, so the arm stays enabled. The microscope checks the encoder reference before an objective move. It uses a fresh relative pulse reference for each motion operation and releases focus afterward. During the run, the session cannot command these devices. Stops still work.
- The CLI holds the orchestrator lease during the run. A run that holds after a failed step is aborted. When the run ends, the devices return to the session.
- A completed run sends no stop. Devices return to the session in the state that the last step left, including the arm's enabled state. A failed, held or aborted run stops each device that it used. A microscope stop disables the motors and clears the temporary focus reference. Check physical clearance before the next microscope motion. For objective selection or autofocus, check the complete profile and current turret zero. Autofocus uses fresh microscope images and relative pulse bounds.
- Run 1 `do` at a time in a session. During a run, `do` and `chip locate` of the same session fail with `busy`. The run continues.
- If the CLI stops during the run, the orchestrator lease expires. The run holds and motion stops. Abort it with `POST /lab/api/runs/<run_id>/abort`. See the HTTP routes in [Recipe orchestrator](orchestrator.en.md).
- The default `--timeout` is 1800 seconds. At the timeout, the CLI aborts the run.
- `microscope-record` needs time to finalize after the capture. Set `seconds` to at most 3000, and set `--timeout` to at least `seconds` plus 600.
- The output has `run_id`, `status` (`completed` or `aborted`), `steps` with `skill`, `status`, `result` and `error`, and `devices`.
- One-step catalog recipes: `slot-state`, `station-transfer`, `crucible-load`, `crucible-unload`, `microscope-record`, `check-calibration`. `chip-pick` and `tray-transfer` are also in the catalog.

Encoder stages cannot run the legacy `crucible-load` or `crucible-unload` recipes. These catalog entries require a new coordinate design before encoder use. Sample Transfer buttons move the stage only and do not replace the robot transfer workflow.

## Stops

Stops need no control and no session. They are sent once and never retried.

| Command | Effect |
| --- | --- |
| `labctl all stop` | STOP ALL MOTION: the console stop (it also holds a run) and a stop of the robot, the stage and the microscope |
| `labctl <device> stop` | Stop 1 device |
| `labctl furnace stop` | Heat and gas off |
| `labctl furnace gas-off [CHANNEL]` | Stop 1 gas channel, or all 3 |

With the default `--url`, each stop also goes straight to the service on loopback, so it works when the console is down. With another `--url`, stops go only through that console.

`sudo labctl` stops also run when `/etc/mg400/mg400.env` is missing or invalid.

The furnace cannot read back the flow of a flow controller that does not answer. A gas stop of such a channel is `confirmed` when the gas relay echoes the valve close and the zero setpoint is accepted. Its flow stays unverified (`readback` `unverified`). When the flow controller answers (`readback` `measured`), the measured flow must also be from `-2` % to `2` %. Without the relay echo, the result is `unconfirmed`. Check the channel with `labctl furnace state`.

A robot service with no syncing client cannot confirm a stop. It sends `ResetRobot()` and reports `unconfirmed`, but it does not lock. A later `labctl robot take` reads the robot state again.

## Collision check

The robot service checks the joint range, the speed and the alarms. It does not check obstacles. Thus `robot move` checks the move against the bench twin before it sends the command.

- The move is a straight line of the flange from the current `actual` pose to the target. The check samples it at intervals of 2 mm.
- The check uses the `twin-collision` asset at `/var/lib/mg400/twin/collision.json` (see [External assets](deploy.en.md#external-assets)). It puts the stage at the position that the Twin workspace reports. If the position of a stage axis is unknown, each part that the axis moves becomes a box that holds the part over the full travel of the axis. The travel is the switch-to-switch range of **Auto calibrate**. The check never uses the model position for an unknown axis. A move that starts inside such a box is refused.
- The CLI refuses the move with `error.code` `collision` when the twin shows contact or a clearance below 10 mm. No command is sent. The `collision` object gives `obstacle`, `group`, `arm_part`, `clearance_mm`, `along_mm` (the distance along the line), `pose` (the flange pose at that point), `start_clearance_mm` and `swept` (`true` when the obstacle is a stage part at an unknown position).
- The check also applies the MG400 joint guards of `src/mg400/joint_limits.py` to the joint solution of each point after the start. The guards are the manufacturer ranges, J3-J2 in [-60, 60] and J2 at -19 degrees or more while J3 is 0 or less (the parallel-linkage zone). At the target, the ranges have the 1.05 degree margin. In the linkage zone, the controller can raise alarm -2 "Collision detected" with no contact, and each enable can raise it again. The CLI refuses the move at the first point that breaks a guard. The `collision` object then gives `guard` (the broken guard), `along_mm`, `pose` and `joints` (J1 to J4 at that point). Plan the path at a larger reach or a different height. `--no-collision-check` does not skip the joint guards.
- An obstacle that is nearer than 10 mm at the start is a near obstacle. The move must not go closer to it. `start_clearance_mm` is then a number. A move away from it is permitted.
- A move that starts in contact with an obstacle is not checked against that obstacle. The twin does not give the depth of an overlap.
- The CLI also refuses the move when the check cannot run: the asset is missing, or a point of the line has no joint solution.
- `--no-collision-check` skips the obstacle check. The joint guards stay. If the asset is missing, the move is sent without the joint guards, and the robot service checks only the target joints. Use the flag only for a taught move that a person monitors. A move that ends in a touch, such as a pick, needs it.
- Only `robot move` does the check. `robot home`, `robot call execute`, recipes, the keyboard jog and the web panels do not. Stops never do it.

A refusal:

```json
{"ok": false, "device": "robot", "collision": {"obstacle": "pole tube 1", "group": "fixtures", "arm_part": "link4_3_0", "clearance_mm": 0.0, "along_mm": 48.8, "pose": [-117.8, -243.0, 163.7, -31.3], "start_clearance_mm": null}, "outcome": "refused", "error": {"code": "collision", "status": null, "message": "The bench twin shows contact of the arm (link4_3_0) with 'pole tube 1' (fixtures) 48.8 mm along the line, at flange (-117.8, -243, 163.7). No command was sent. For a taught, supervised move, add --no-collision-check."}}
```

The twin does not show all of the bench:

- Cables, hoses and loose items are not in the collision world.
- The arm has the suction tool and the wrist camera. The size of the wrist camera is an estimate. A different tool or a carried sample is not in the collision world.
- The tray table is in the collision world as an empty flat plate. Its legs, its plate thickness and its corner tiles are estimates.
- Each shape is a convex hull. A hull fills the hollows of its part, so the check can refuse a move that is free on the bench.
- The focus and the turret of the microscope stay at their model positions.
- An encoder stage axis has a known position only after **Auto calibrate** (see [Twin workspace](dashboard.en.md#twin-workspace)). Until then, the check refuses moves near the stage parts anywhere in their travel. To move there, calibrate the stage, or use `--no-collision-check` for a taught move that the owner monitors.

To plan a move, use the collision tool of the twin authoring folder, outside the repository: `tools/pyc tools/collide.py line X0 Y0 Z0 R0 X1 Y1 Z1 R1`, `descend X Y R --top Z` (the flange Z of the first contact) and `pose X Y Z R`.

## Chip transfer entrypoints

The scripts in `scripts/bench/` transfer 1 chip between the tray and the crucible trench, and check tray picks. Each script does its work with 1 command. Every device request goes through `labctl`. The settings are in `config/chip_transfer.toml`. The wrist camera model and the tool offset come from `config/cameras/wrist.json`.

| Command | Work |
| --- | --- |
| `arm_status.py` | Read-only status: alarm, enable state, lease, pose, joints, vacuum and line pressure, air tube, stage, furnace, chip record, and what blocks each command |
| `chip_transfer.py to-crucible [--chip X,Y]` | A tray chip to the trench |
| `chip_transfer.py to-tray` | The trench chip to a free tray place |
| `chip_transfer.py resume` | Continue a stopped run from a safe pose |
| `chip_transfer.py finish` | The work is over: disable the arm and release the robot |
| `pick_check.py [--count N]` | Picks and puts on the tray, with a look after each put |

Run a script from the checkout with `uv run python scripts/bench/<script>.py`, or run the installed copy with `sudo -n /opt/mg400/scripts/bench/<script>.py`.

Rules of each run:

- Before the first move of the work, the script sets the controller collision detection to level 5. The arm then stays enabled and the robot lease stays held between runs. `finish`, or the `--finish` option, disables the arm and releases the robot 1 time at the end of the work.
- Each move goes through `labctl robot move` with the twin check. Only vertical legs in 2 contact zones go without the check: over the trench at Z 40 or less, and over the tray at the hover height or less. The script refuses all other moves without the check, a speed over 20 and a Z under 11.5.
- The held chip is released at flange Z 22.7 on the tray and at flange Z 13.2 in the trench. The place target in the trench is 0.10 mm +Y of the centre line.
- The stage moves 1 axis at a time. While the arm is on the tray side of the route, bottom stays at 0.6 rot or more. With a chip in the trench, the stage moves at 0.4 rot/s, else at 0.6 rot/s.
- After each stage-out, the trench camera compares the crucible with the last reference. The wrist camera registers the trench again when the near corners moved more than 5 px.
- A trench chip that is not ours goes to a free tray place first. The chip record then lists it as foreign. When the script cannot tell whose chip it is, it stops with `CHIP_UNKNOWN`. The owner then gives `--trench-chip ours` or `--trench-chip foreign`.
- The start pose is compared by X, Y and Z. R (J4) is not compared while the cup is empty. The trench camera measures the yaw of a held chip, and a turn of R corrects it.
- The precheck refuses the start when: the controller has an alarm; the arm is not at the tray look pose or PARK; J4 is beyond 110 degrees; the arm is over the tray at x -90 or less (the air tube catches on the posts); the stage is neither in nor out; Insert is over 0.05 rot; the furnace reads over 50 C or gives no reading; the cup has vacuum; or the chip record shows a chip on the cup.

Output and records:

- Each device request is printed as `> labctl ...`. The last line is 1 JSON object with `ok`, `outcome` (`done`, `refused`, `stopped`), `chip_at`, `result`, `result_dir`, `stop` (`code`, `message`, `resume_allowed`, `held`, `safe_state_verified`) and `timing_s` (the time of each phase and the total).
- Exit codes: 0 done; 1 refused before any change; 2 usage error; 3 stopped, and the safe state was read back; 4 stopped, and the safe state is not verified (a person must look).
- Each run writes `log.json`, `calls.jsonl` (1 line for each request, with its duration), `result.json` and the camera frames to `result_dir`, under `/home/olares/console-work/mark/investigations/bench-runs/<script>/<time>/`. The chip record `state.json` and the result list `results.jsonl` are in `bench-runs/chip_transfer/`.
- `--dry-run` reads the live robot, stage and furnace state, simulates the sequence from that state, and prints the moves. It sends no command. `--sim` uses only the simulator.
- A file named `STOP` in the `result_dir` of `pick_check.py` ends the check before the next chip.

Limits:

- The trench camera measurement is `src/vision/trench_camera/` ([vision guide](vision.en.md#trench-camera)). `[paths] trench_camera` gives its settings file. When the value is empty or the base frame asset `trench-camera-base` is missing, `to-crucible`, `to-tray` and `resume` refuse with `TRENCH_CAMERA_NOT_INSTALLED`. A settings file that does not load gives `TRENCH_CAMERA_CONFIG`.
- The twin does not show the vacuum air tube or the gas tube. The path in `[trench.approach]` keeps the arm high over the gas tube.
- The simulator checks the order of the steps, the refusals and the joint guards. It does not check obstacles, camera readings or seals.

## Output and exit codes

A command result:

```json
{"ok": true, "device": "stage", "action": "move", "outcome": "ok", "command_id": "42", "message": "...", "last_command": {}, "state": {}}
```

A refusal:

```json
{"ok": false, "device": "robot", "action": "execute", "outcome": "refused", "error": {"code": "not_controlled", "status": 409, "message": "Take control of this device first."}, "hint": "labctl robot take"}
```

- `outcome`: `ok`, `accepted`, `failed`, `rejected`, `stopped`, `refused`, `unknown`, `interrupted`.
- `error.code`: `usage`, `invalid`, `not_controlled`, `held_by_other`, `locked`, `busy`, `collision`, `refused`, `failed`, `rejected`, `stopped`, `unknown`, `timeout`, `unreachable`, `interrupted`.
- `hint`: the next command to run, when one applies.
- A stop prints `results` with `confirmed`, `pending`, `unconfirmed`, `unreachable` or `not-configured` for each device.
- If the reply to a command is lost, the CLI reads the device state for up to 3 s. If the service recorded the command for this session, the CLI reports that result. A robot command stays `unknown`.

| Exit | Meaning | Next step |
| --- | --- | --- |
| 0 | `ok` or `accepted` | Continue |
| 1 | Refused, failed, rejected or stopped | Read `error` and `hint` |
| 2 | Usage error or invalid parameters | Correct the call |
| 3 | Outcome unknown: a timeout, a lost connection after the send, or an unconfirmed stop | Read the state first. Do not repeat a motion without a check |
| 130 | Interrupted. The CLI sent 1 stop for the device that it waited on | Read the state |

## Bench entrypoints

The scripts in `scripts/bench/` do 1 class of bench operation each, with fixed steps and checked arguments. Use them in place of one-off scripts. They do not replace the owner's approval. Heating, gas flow and deployment still need the owner's yes for each run.

- Run them as root from the deployed checkout: `sudo -n /opt/mg400/scripts/bench/<name>.py ...`. They use `/usr/bin/python3` and the standard library, like `labctl`.
- They operate devices only through `labctl` and the services. The services keep their caps, leases and Stop.
- The script prints each command that it runs as `> COMMAND`. The last line of stdout is 1 JSON object with `ok`, `outcome`, `message` and `result_dir`.
- `--dry-run` runs the read-only checks and prints the changing commands without sending them.
- `--session NAME` sets the `labctl` session. The default is `bench-<name>`, for example `bench-gas-run`.
- The result folder is `/home/olares/console-work/mark/investigations/bench-runs/<name>/<New York time>/`. Deploy runs use `deployments/` in place of `investigations/`. The folder holds `run.log`, `calls.jsonl` (each command with its raw output) and `result.json`.

| Script | Effect |
| --- | --- |
| `status.py` | Read-only. `labctl all state`, the service units and the Console commit. No lease |
| `gas_check.py` | Opens no gas. Take the furnace, `connect_flow` (relay board probe and `RFS` full scale), `set_gas_valve open=false` on Gas 1 to 3 (no change; checks the relay echo), `inspect_gas_flow` on Gas 1 to 3, link counts, release. Refuses when a gas target is above 0 or a valve is open |
| `gas_run.py --gas 1 --step 50sccm:60 [--step 10%:30 ...]` | Flow steps on 1 gas of a stopped furnace, with a watchdog. Then close and check zero flow |
| `heat_run.py --target C --ramp C_PER_MIN --hold MIN [--margin C] [--cool-min MIN]` | 1 native sequence step with a watchdog, 1 stop at the end, release, cooling reads |
| `furnace_deploy.py --title TEXT --purpose TEXT` | Fast-forward `/opt/mg400` to `origin/main` and restart `mg400-furnace` 1 time |
| `web_deploy.py --title TEXT --purpose TEXT` | Fast-forward `/opt/mg400` to `origin/main` and restart the main Console (`labctl restart orch`) 1 time |

| Exit | Meaning |
| --- | --- |
| 0 | Done, or a dry run passed its checks |
| 1 | Refused: a check failed before a change, or a read failed |
| 2 | Usage error, for example a value above a cap |
| 3 | A watchdog stopped the run. The safe state is verified |
| 4 | The safe state or the deployment is not verified. A person must check the equipment |

### Gas run

- The script accepts only Gas 1 (O2). Gas 2 (H2) and Gas 3 (Ar) have no cylinder. Change the set `GAS_CONNECTED` in `benchlib.py` only through a reviewed change.
- A step is `FLOW:SECONDS`. `FLOW` is in sccm (`50sccm`) or in percent of full scale (`10%`). A setpoint is from 2 % to 100 % of the channel's full scale. In sccm, it is at most the full scale that the channel reports. A step lasts 5 to 1800 s. A run has at most 10 steps and lasts at most 3600 s.
- Before the first command, the furnace must be stopped and unlocked, with no fault and no sequence. The lease must be free. The gas port must be connected, and the relay board must answer. All gas targets must be 0, and no valve can be open. After `take`, the channel must read a measured flow from -2 % to 2 %. If the gas port is not connected, run `gas_check.py` first.
- The watchdog reads the flow every 3 s. It closes the gas immediately on a failed call, a fault or lock, a furnace that is no longer stopped, a flow that is not measured, an MFC status other than `N`, `A` or `Z`, a flow more than 10 points above the setpoint, or a flow below 1/5 of the setpoint after it reached 1/2.
- Close: `set_gas_flow` 0, then `set_gas_valve open=false` with the relay echo. If a close command fails, the script sends 1 `labctl furnace gas-off CHANNEL`. Then the flow must read from -2 % to 2 % on 2 reads in sequence within 60 s. Then the script releases the lease.

### Heat run

- The target and the ramp must be within the native caps that `labctl furnace describe` gives. The hold is at most 1440 min.
- Before the first command, the furnace must be idle as for a gas run, the controller link must be connected, and PV must be below the target. The script sends no gas command.
- The watchdog reads the state every 2 s. It sends 1 `labctl furnace stop` on a fault or lock, a controller link that is not connected, 3 failed reads in sequence, PV above target + margin (default 10 C), a rise over 60 s faster than the larger of 2 x ramp and ramp + 5 C/min, a sequence that stops or fails, no hold after 1.5 x the ramp time + 15 min, or no completion 15 min after the hold time.
- After a native completion, the script also sends 1 `labctl furnace stop`. Then it releases the lease and reads PV every 10 s for `--cool-min` minutes (default 5).

### Deploy

- Checks: the unit runs from `/opt/mg400`. `/opt/mg400` has no changed files. `origin/main` fast-forwards `HEAD`. The range changes no file that needs `deploy/install.py`: `pyproject.toml`, `uv.lock`, `config/systemd/`, `config/udev/`, `config/proxy/`, `config/assets.toml`, `deploy/install.py` and `deploy/go2rtc/`. For such a range, use the full update in [Host deployment](deploy.en.md#installation-and-updates).
- `furnace_deploy.py` also requires an idle furnace as for a gas run: lease free, gas targets 0, no valve open. `web_deploy.py` requires no run, no held device, a robot that is not busy and not running, and a stage that is not busy.
- The device check runs again after `git switch`, immediately before the restart. If it fails, the script switches back.
- The restart is `labctl restart furnace` or `labctl restart orch`, never with `--force`. The furnace deploy never connects the gas port. The restart closes the gas port, and it stays closed. Neither script restarts the test Console 8082.
- Verification for the furnace, within 90 s: a new `instance`, unlocked, no fault, `controller_link` connected and an advancing `sample_time`. Verification for the Console, within 300 s: a new process, `/lab/` HTTP 200, the new Console commit, and unchanged `mg400-twin-test` and `mg400-furnace` processes.
- After verification, the script appends the entry to Mark's dated backend log in `/home/olares/`: America/New_York time, `Author: Mark`, commits, instances or processes, and recovery. `--title` and `--purpose` give the title and the purpose.

## Limitations

- No operator prompt for a held run: `do` aborts it.
- No keyboard jog and no stage hold. They need a refresh within 0.4 s (keyboard jog) and 1 s (stage hold).
- A motion that started before the CLI stopped continues as commanded.
- Image files go to `/tmp/labctl-<UID>/` unless `--out` is given. The installed CLI runs as UID 1000 and cannot write into `/home/olares`.
