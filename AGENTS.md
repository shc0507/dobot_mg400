# AGENTS.md

Development instructions for **AI Chemistry Console**. Use this file for workflow and operating boundaries, not session history.

## Read first

| Document | Purpose |
| --- | --- |
| [README.md](README.md) | Project overview and documentation index |
| [PRODUCT.md](PRODUCT.md) | Users, capabilities, constraints, and product scope |
| [DESIGN.md](DESIGN.md) | UI layout, themes, controls, and feedback conventions |
| [GLOSSARY.md](GLOSSARY.md) | Shared English and Chinese terms |
| [Work with the lab on Olares](docs/working-on-olares.en.md) | How people and the agent on Olares use the lab, folders and account setup |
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

Use `work/mark/<task>/` on the PC. On Olares, use the folders below under `/olares/home/mark/console-work/mark/`.
Other contributors use `/olares/home/USER/`. Preserve their files, worktrees and defaults.

| Directory | Contents |
| --- | --- |
| `deployments/<feature>/<task>/` | Deployment staging and rollback files |
| `investigations/<feature>/<task>/` | Investigation files and evidence |
| `worktrees/<task>/` | New Mark-owned Git worktrees |
| `tools/` | Reusable helpers and virtual environments |
| `scratch/<task>/` | Temporary files owned by the task |
| `manifests/` | Move and cleanup records |

- Mark is responsible for generated work and archives under `mark/`. Add `Author: Mark` to the task README or manifest and, where practical, new scripts and reports.
- Preserve copied source and third-party attribution. Do not rewrite Git history or change OS ownership for attribution.
- Keep `/home/olares/dobot_mg400`, system and application directories, and shared `YYYY-MM-DD.en.md` logs in place. Preserve existing `work/` evidence.
- Large temporary files can use `/var/tmp/ai-chemistry-console/mark/<task>/`. Record the location in `/olares/home/mark/console-work/mark/scratch/<task>/`.
- Before moving or deleting anything, check ownership, active processes, services, Git worktrees, environments and links. Use `git worktree move` for registered worktrees. Verify the new paths. Retain a compatibility link only for a known dependency.

### Mark's working context

- Start with the workspace README and relevant task summary. Group new tasks in the workspace index by feature. Read detailed evidence only as needed.
- At handoff or when notes grow beyond one screen, replace repeated notes with the objective, decisions, verified revision and scope, open issues and next step. Link to evidence and recovery files. Preserve original logs.
- After validation, remove verified task-owned caches and disposable test output. If disk use grows, check the largest folders first. Do not delete files based only on size or age.
- Keep source, calibration, data, rollback files, reusable tools, historical records and anything of uncertain ownership. Record cleanup paths and size changes in the task manifest. See [development](docs/development.en.md#workspace-maintenance).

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
- Read [Bench entrypoints](docs/bench.en.md) before running a script in `scripts/bench/`.
- Heating, gas flow and arm motion need the owner's yes for the experiment plan, not for each run. The plan gives the temperatures, the gas, the duration and the devices. Inside the plan, you can write and run your own scripts. These scripts operate devices only through `labctl` and `scripts/bench/`. Before you go outside the plan, get a new yes.
- Each deployment needs the owner's yes.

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

- Turret positioning uses the Uno R3 AS5600 encoder on A4/SDA and A5/SCL. With both motors released, a human aligns 5x and sets encoder zero, then records motor-shaft rotations at 10x, 20x, and 50x. Profiles use schema 7. Objective selection sends an absolute, non-wrapping encoder target through the microscope service. No side camera or marker images are used for positioning or autofocus. After Arduino restart or lost reference, the human aligns 5x and sets zero again; saved lens offsets do not change. Track Arduino boot identity and zero-reference revision independently of the saved profile. Delete only retired side-camera turret profiles and their embedded calibration images during the explicit migration. Preserve Sample Search XY and Lens Offsets data and their recorded bindings.
- Calibration must not power either motor. Agents cannot create, capture, edit, upload, or delete turret calibration.
- Agents can select saved profiles, operate, and edit supported per-lens search ranges and the manual travel limit.
- Autofocus starts at the current operator-prepared height and uses microscope-image sharpness. Do not run rough 5x positioning or require an initial-height calibration. Remove its action and calibration capture. Preserve native pulse bounds, per-lens search ranges, and final focus verification.
- Direct lens selection permits any objective at the current focus height. It requires neither prior autofocus nor a fixed lens order.
- The human establishes physical clearance. Image sharpness does not measure clearance. Do not require user-set focus zero.
- The optional 5x/10x/20x/50x sequence advances only after verified autofocus at each lens.
- Preserve bounded pulse travel and separate search ranges for all 4 lenses. Show search range separately from cumulative movement budget.
- Relative pulse limits are not physical end stops or absolute height measurements.

### Sample Search

Read [Sample Search](docs/sample-search.en.md) before changing Sample Search code or its calibration and positioning behavior.

- Humans manage XY calibration, Lens Offsets, and the 5x Search Window. Do not move the stage automatically while collecting XY points, recording lens positions, or recording window corners.
- Keep Insert fixed while collecting calibration points and during an active search. Sample Search assumes that the human operator places Insert fully in the furnace. It does not check this starting position.
- Trust a successful native stage result for X/Y arrival. Retry the same absolute axis target only after a confirmed terminal position miss, an explicit cooldown refusal, or `clear_fault` recovery of a clearable fault. Allow at most 10 retries after the initial attempt (11 attempts total).
- Stop, unrecoverable faults, unknown outcomes, and changes to control, identity, profile, limits, or Insert block further work immediately. Do not resend an unknown command.
- Automatic 5x, 20x, and 50x searches trust human preparation of the objective, focus, and illumination. They send no autofocus or lens-selection commands. They do not apply lens offsets automatically.
- `labctl search find` is the exception for a complete search at the operator's request. The CLI sends the lens change, focus, and lens-offset move between the searches. It focuses with a short scan around the measured height difference between 2 lenses. The native autofocus is the fallback, and every focus move stays inside its saved range. `labctl search focus` runs only the lens changes and the focus. The `--to` option of both commands states that the lenses clear the sample. Never run them to test software on the real equipment without the operator's request.
- In automatic search, the matching confidence threshold is reporting information only. It cannot block scanning, best-view return, or a centering move. Only `labctl search find` uses it, to select the next step.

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

- Update the affected guides as you change behavior, interfaces, configuration, or workflows. Include the documentation with the implementation and check that both agree.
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
| Bench entrypoints: status, gas check, gas run, heat run, furnace and Console deploy | `scripts/bench/` | `test_bench_scripts.py` | [bench.md](docs/bench.md) |
| Repository checks: CI test selection, doc pairs, file limits | `scripts/select_tests.py`, `scripts/check_doc_pairs.py` | `test_select_tests.py`, `test_doc_pairs.py`, `test_repo_files.py` | This section, [ADR 0007](docs/adr/0007-bilingual-documentation.en.md), [ADR 0004](docs/adr/0004-large-files-and-assets.en.md) |
| Detector evaluation | `scripts/vision_eval.py` | `test_vision_eval.py` | [vision.md](docs/vision.md#检测模型评估) |
| Vision service | `src/vision/service.py`, `frames.py`, `__main__.py` | `test_vision_service.py`, `contract_helpers.py` | [vision.md](docs/vision.md#路由与命令) |
| 3D Twin | `src/orchestrator/web/workspaces/twin.py`, `src/orchestrator/web/static/console/twin.*`, `config/assets.toml` | `test_console_twin.py`, `test_console_twin.mjs` | [dashboard.md](docs/dashboard.md#实时台面工作区) |
| Motion stage grid, search map and wrist view | `src/orchestrator/stage_image.py`, `wrist_view.py`, `web/workspaces/motion.py`, `static/console/stage-map.js`, `arm-view.js`, `ruler.js`, `motion.*` | `test_console_motion.py`, `test_wrist_view.py`, `test_console_motion.mjs`, `test_console_stage_map.mjs`, `test_console_arm_view.mjs`, `test_console_ruler.mjs` | [dashboard.md](docs/dashboard.md#运动工作区) |
| Position Finder (legacy) monitor and calibration | `src/vision/stage_twin/`, `src/orchestrator/web/twin.py`, `src/orchestrator/web/workspaces/position_finder.py`, `src/orchestrator/web/static/console/position-finder.*` | `test_stage_twin.py`, `test_console_position_finder.py`, `test_console_position_finder.mjs` | [dashboard.md](docs/dashboard.md#位置查找旧版工作区) |
| Sample Transfer and named positions | `src/orchestrator/transfer_profiles.py`, `transfer_motion.py`, `src/orchestrator/web/sample_transfer.py`, `sample_transfer_preview.py`, `workspaces/sample_transfer.py`, `static/console/sample-transfer.*` | `test_transfer_profiles.py`, `test_console_sample_transfer.py`, `test_console_sample_transfer.mjs`, `test_console_preview.py`, `test_stage_contract.py` | [dashboard.md](docs/dashboard.md) |
| Turret encoder calibration | `src/microscope/turret_calibration.py`, `src/microscope/service.py`, `src/orchestrator/web/turret.py`, `turret_preview.py`, `static/console/turret.*` | `test_microscope_turret.py`, `test_microscope_turret_service.py`, `test_console_turret.py`, `test_console_turret.mjs`, `test_console_preview.py` | [microscope.md](docs/microscope.md) |
| Camera-to-robot calibration | `src/vision/calibration.py`, `src/orchestrator/skills/calibrate.py`, `src/orchestrator/rehearsal.py` | `test_vision_calibration.py`, `test_orchestrator_rehearsal.py` | [vision.md](docs/vision.md#相机到机器人校准) |
| Sample Search acquisition, calibration, reference images and no-motion matching | `src/orchestrator/sample_search/`, `src/orchestrator/web/sample_search*.py`, `workspaces/sample_search.py`, `static/console/sample-search*`, `src/microscope/raw_snapshot.py` | `test_sample_search*.py`, `test_console_sample_search*.py`, `test_console_sample_search*.mjs`, `test_microscope_sample_search.py`, `test_agent_search.py` | [Operating manual](docs/sample-search.en.md) |
| Trench camera (camera4) measurement for the chip transfer | `src/vision/trench_camera/`, `config/trench_camera.toml`, `config/cameras/trench.json` | `test_vision_trench_camera.py`, `test_chip_transfer.py`, `fixtures/trench_camera/` | [vision.md](docs/vision.md#坩埚槽相机) |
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
| Agent CLI (`labctl` device groups, complete search and transfer moves) | `src/orchestrator/agent.py`, `agent_cli.py`, `agent_search.py`, `agent_transfer.py`, `web/console.py`, `deploy/labctl` | `test_agent_cli.py`, `test_agent_cli_e2e.py`, `test_agent_search.py`, `test_agent_transfer.py`, `test_console.py`, `test_deploy_labctl.py` | [agent-cli.md](docs/agent-cli.md) |
| Furnace agent: instructions, skills and tools over `labctl` and the bench scripts | `agents/furnace/` | `test_furnace_agent_*.py` | [agent-cli.md](docs/agent-cli.md#炉子智能体) |
| Chip transfer, tray pick check and arm status entrypoints | `src/orchestrator/chip_transfer/`, `src/vision/chip_fit.py`, `scripts/bench/chip_transfer.py`, `pick_check.py`, `arm_status.py`, `config/chip_transfer.toml` | `test_chip_transfer.py`, `test_vision_chip_fit.py` | [bench.md](docs/bench.md#芯片转移) |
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
