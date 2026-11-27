# AGENTS.md

This document provides permanent information/instructions for the convenience of the agents working on this project.

## The Workflow

- 操作 Chrome 时只控制需要的 page，不要再申请整个 Chrome 应用的权限。
- Olares is the lab host. It runs the lab services behind the Lab Console, which the proxy serves at `http://100.64.0.1:8080/` (it opens `/lab/`). [docs/deploy.md](docs/deploy.md) describes the services, the settings, and the `labctl` command. Agents can control Olares through its web interface. Check the Chrome browser for tabs that are already open. If no tab is open, ask the user to open the Olares web interface and log in. The URL is: [https://desktop.qumusphusis.olares.com/](https://desktop.qumusphusis.olares.com/)
- VPN is necessary to access services on Olares (`100.64.0.1`). Turn it on with the LarePass application.
- Agents operate the lab devices with `sudo labctl <device> ...` on Olares. Read [docs/agent-cli.en.md](docs/agent-cli.en.md) first.
- There is a Dobot MG400 robot arm in the physical lab. The user will tell if it is connected or not.
- The robot service does not check obstacles. `labctl robot move` checks each move against the bench twin and refuses a move that the twin shows in contact. Read [Collision check](docs/agent-cli.en.md#collision-check) before you plan an arm move. To plan a path, run `tools/pyc tools/collide.py` (`line`, `descend`, `pose`) in the twin project `/home/olares/dobot_mg400/work/setup-scan/twin`. Use `--no-collision-check` only for a taught move that the owner monitors.
- 排查真机报警或碰撞时，先读 [报警与历史日志](docs/hardware.md#报警与历史日志)。历史查询优先读取控制器 SMB 日志。
- Coordinator and workers: a coordinator session reads [docs/agents/coordinator.md](docs/agents/coordinator.md) and keeps the board in `work/board.md`. A dispatched worker reads [docs/agents/worker.md](docs/agents/worker.md).

## Temporary screenshot cleanup

- This rule applies only when a task in this project creates temporary screenshots; it does not require screenshots for every Computer Use action.
- Track the generated temporary file paths or record the screenshot cache baseline before capture. After the task is complete and its result verified, directly delete only screenshots confirmed to belong to this task and no longer needed. Preserve the cache directory structure; moving files to Trash does not reclaim space.
- Preserve requested deliverables, project images, user files, conversation records, and screenshots needed by other active tasks. Keep files whose ownership is uncertain; never indiscriminately clear a shared cache.
- Verify cleanup and report the removed file count and size when material.

## Documenting

- Use instruction documents only for current procedures, interfaces, configuration requirements, and known limitations. This includes `AGENTS.md`, `README.md`, and instruction pages such as `docs/control-panel.md`.
- Do not add records of individual tasks or experiments to instruction documents. Do not add test dates, execution histories, troubleshooting attempts, or raw output from individual runs. Do not add test counts, measurements, operator confirmations, or final session states from individual runs. Do not add completion notes or links to individual run reports.
- "Useful for future reference," traceability, and task completion do not justify exceptions. Existing logs in an instruction document do not authorize more logs.
- When a verified change affects future use, update the relevant instructions in place. Extract the reusable procedure, interface, configuration requirement, or limitation. Omit the experiment narrative and evidence. Keep configuration values that future users must use to operate the system.
- Report task outcomes in the conversation. If evidence must persist, use an existing log directory or `work/`. Do not create a separate Markdown report unless the user requests one.
- Before saving an instruction document, check every added or changed paragraph. Each paragraph must describe current operation or guide future use. Remove all prohibited task records from your changes before completion. If a task changes no instructions, leave instruction documents unchanged.
- Keep documentation concise. Use clear headings, bullet points, and numbered lists where they help the reader.
- Use Simplified Technical English skill for writing in English.
- Use jianming-zhongwen skill for writing in Chinese.
- The root README pair uses English `README.md` and Chinese `README.ch.md`.
- Other human docs use Chinese `X.md` and English `X.en.md` beside it. Change both files in each pair in the same PR.
- This rule covers the root README pair, `docs/*.md`, `docs/adr/*.md`, and `firmware/**/README.md`. Agent docs stay English only.
- `AGENTS.md`, `docs/agents/**`, `.agents/**`, `GLOSSARY.md` (one bilingual table), and `tests/fixtures/**` are exempt.
- `scripts/check_doc_pairs.py` checks code blocks, inline code, numbers, link targets, and heading counts through pytest. Write numbers as digits in both languages.
- The checker permits missing pairs listed in `docs/agents/doc-pairs-pending.txt`. The file exists only while a pair is missing. Until a pair exists, edit the Chinese file. Remove its entry when you add the pair.

### Mark's shared backend change log

- Keep Mark's dated backend change logs directly in `/home/olares/`. Read the newest `YYYY-MM-DD.en.md` log before changing a shared service. Maintain only the English dated logs, with no separate reading guide or current backend map.
- After each backend, shared-service, protocol, persistence, firmware-integration, or deployment change made for Mark, append an entry to the active dated log. Exclude UI layout, styling, fonts, logos, and other appearance-only changes. Identify the author as `Mark`.
- Use English only and name each log `YYYY-MM-DD.en.md`. Use `America/New_York` calendar dates. A file covers its filename date and the following day. On the next change at least 2 calendar days later, start a file named with that day's date. Do not create empty files on days without changes.
- Each entry gives the actual change time, branch and commit (or `uncommitted`), purpose, affected services/files/interfaces, and deployment scope. Distinguish shared services, the 8082 test Console, main 8080, and PC-only code. Record compatibility or data-migration effects, relevant checks, known limits, and recovery locations when applicable.
- Label backfilled changes with their original dates. Append corrections and deployment changes; preserve earlier entries and other developers' records. Re-read the remote file before appending so concurrent edits are preserved.
- Verify live service paths and interface fields before claiming a change is deployed. Keep execution history in dated logs, not in instruction documents. Do not copy credentials or private keys into these records.
- If Olares is unavailable, keep the pending entry under `work/shared-development-mark/` and report that it is not synchronized. Publish it when access returns. This logging rule does not authorize device commands or service restarts.
- Before deployment, reconcile Console identity checks with the current shared-service implementation. Check live service paths, process identities and accepted command fields on the target Console. Keep missing identities explicit and do not claim verified continuity without them. Preserve Console `boot_id`, client identity, `control_epoch` and existing device behavior. Record the actual deployment scope in the dated change logs.
- Scope Agent Connect operator control to the 8082 test Console during development. Mark coordinates testing so nobody operates equipment through 8080 while the agent controls 8082. Keep existing per-device leases. Do not require cross-Console authority before this test phase. The intended final deployment combines the main and test versions into 1 Console. Do not describe the temporary 8082 lock as lab-wide authority.
- The 8082 test Console supports live agent equipment commands, including furnace operation, after an explicit operator grant. Use the reviewed command catalog and existing Console handlers, device leases, limits, and run/recovery behavior. A connection or operator grant must not start equipment. Keep simulated results separate from live readings. The library defaults to disabled physical dispatch; the deployed Console enables it through server construction, never a request flag.
- Keep normal command admission, saved results, cancellation, and control-loss cleanup active. Stop uses its independent path and requires no operator grant. The Olares emergency gateway exposes only fixed Stop and status routes. It cannot execute normal commands. Keep existing human emergency controls available.
- Phase 9 uses warnings only for this trial. When the controlling agent misses its existing heartbeat deadline, revoke its grant, cancel further agent work, release its device leases, and show the sender in a Console warning. Preserve native device behavior, including furnace sequence/recovery and orphan handling. Do not add automatic furnace shutdown or change cooling/gas policy without an explicit policy decision.
- Trust direct Console access through the lab network. Do not require owner sign-in, passwords, owner codes, or an SSH tunnel for Console operation or agent management. Redeeming a valid short, single-use invitation grants connection access immediately. Connecting starts an observer session; an explicit operator grant is still required. Preserve device leases and emergency Stop, and keep one agent operator at a time.
- Furnace agent actions use the native temperature/ramp caps and fixed gas channels. Command completion does not imply that a thermal sequence has finished. Report disconnected gas controllers and unverified readings as such. Cancelling agent work or losing its connection must not invent a new heat-off or gas-off policy; explicit furnace Stop remains available.
- Mark chooses and sends the first physical commands from the local portal during supervised trials. Development validation uses simulated adapters and live read-only checks unless Mark separately requests a physical action with a concrete target.

## UX design

- Avoid unnecessary secondary labels and descriptions. Let the layout do the explaining.
- Use the local preview for appearance work. Deploy appearance changes to Olares only when the user requests it. Keep checks focused on the changed views and reuse the browser check script with 2 to 4 screenshots.
- Prioritize the English UI. Keep translations simple and use existing fonts or system fallbacks. Do not rebuild fonts solely for translated text unless the user asks.

## Reading the codebase

Read only the files that the task needs. The tests are larger than the code, so a full read costs many tokens.

- Find the files for a task with a search first. Then read only the files that the task changes or calls.
- Use the table below to find the tests and the doc for an area. After each implementation update, run `ruff check`, `ruff format --check` and the area tests. Reuse these results when committing. Do not run the full suite locally.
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
| Agent coordination signals | `scripts/agent_signal.py`, `.claude/settings.json` | `test_agent_signal.py` | [coordinator.md](docs/agents/coordinator.md) |
| Detector evaluation | `scripts/vision_eval.py` | `test_vision_eval.py` | [vision.md](docs/vision.md#检测模型评估) |
| Vision service | `src/vision/service.py`, `frames.py`, `__main__.py` | `test_vision_service.py`, `contract_helpers.py` | [vision.md](docs/vision.md#路由与命令) |
| 3D Twin | `src/orchestrator/web/workspaces/twin.py`, `src/orchestrator/web/static/console/twin.*`, `config/assets.toml` | `test_console_twin.py`, `test_console_twin.mjs` | [dashboard.md](docs/dashboard.md#实时台面工作区) |
| Position Finder (legacy) monitor and calibration | `src/vision/stage_twin/`, `src/orchestrator/web/twin.py`, `src/orchestrator/web/workspaces/position_finder.py`, `src/orchestrator/web/static/console/position-finder.*` | `test_stage_twin.py`, `test_console_position_finder.py`, `test_console_position_finder.mjs` | [dashboard.md](docs/dashboard.md#位置查找旧版工作区) |
| Sample Transfer and named positions | `src/orchestrator/transfer_profiles.py`, `transfer_motion.py`, `src/orchestrator/web/sample_transfer.py`, `sample_transfer_preview.py`, `workspaces/sample_transfer.py`, `static/console/sample-transfer.*` | `test_transfer_profiles.py`, `test_console_sample_transfer.py`, `test_console_sample_transfer.mjs`, `test_console_preview.py`, `test_stage_contract.py` | [dashboard.md](docs/dashboard.md) |
| Turret image-coordinate calibration | `src/microscope/turret_calibration.py`, `src/microscope/service.py`, `src/orchestrator/web/turret.py`, `turret_preview.py`, `static/console/turret.*` | `test_microscope_turret.py`, `test_microscope_turret_service.py`, `test_console_turret.py`, `test_console_turret.mjs`, `test_console_preview.py` | [microscope.md](docs/microscope.md) |
| Camera-to-robot calibration | `src/vision/calibration.py`, `src/orchestrator/skills/calibrate.py`, `src/orchestrator/rehearsal.py` | `test_vision_calibration.py`, `test_orchestrator_rehearsal.py` | [vision.md](docs/vision.md#相机到机器人校准) |
| Calibration drift check | `src/vision/calibration.py`, `service.py`, `src/orchestrator/skills/vision.py` | `test_vision_drift.py` | [vision.md](docs/vision.md#校准漂移检查) |
| Wrist camera calibration | `src/vision/wrist_camera.py`, `scripts/wrist_camera_calibrate.py`, `config/cameras/wrist.json` | `test_vision_wrist_camera.py` | [vision.md](docs/vision.md#腕部相机校准) |
| Wrist camera chip dataset | `src/vision/wrist_dataset.py`, `scripts/wrist_chip_dataset.py` | `test_vision_wrist_dataset.py` | [vision.md](docs/vision.md#腕部相机的带标注画面) |
| Tray geometry and slot cross-checks | `src/vision/tray.py`, `config/trays/`, `src/vision/service.py` (`observe_slots`), `src/orchestrator/skills/vision.py` | `test_vision_tray.py`, `test_recipe_tray_transfer.py` | [vision.md](docs/vision.md#托盘几何与交叉检查) |
| Thermal camera | `src/thermal_cam/` | `test_thermal_*.py` | [thermal.md](docs/thermal.md) |
| Toupcam capture and recording | `src/toupcam_camera/camera.py`, `capture.py` | `test_toupcam_camera.py` | Module docstrings; keep vendor `toupcam.py` unchanged |
| Furnace and gas drivers | `src/furnace/controller.py`, `config.py` | `test_furnace_controller.py` | Module docstrings, [furnace lifecycle ADR](docs/adr/0005-furnace-lifecycle.en.md) |
| Furnace web service | `src/furnace/app.py`, `__main__.py` | `test_furnace_app.py` | [furnace.md](docs/furnace.md) |
| Microscope recordings and furnace metadata | `src/furnace/recordings.py`, `video.py`, `src/microscope/service.py`, `src/orchestrator/skills/recording.py` | `test_furnace_recordings.py`, `test_furnace_video.py`, `test_furnace_local_run_sync.py`, `test_microscope_panel.py`, `test_orchestrator_recording.py` | [microscope.md](docs/microscope.md), [furnace.md](docs/furnace.md) |
| Furnace run lifecycle and recovery | `src/furnace/service.py`, `state.py`, `sim.py` | `test_furnace_service.py`, `test_furnace_sim.py` | Module docstrings, [furnace lifecycle ADR](docs/adr/0005-furnace-lifecycle.en.md) |
| Agent CLI (`labctl` device groups) | `src/orchestrator/agent.py`, `agent_cli.py`, `web/console.py`, `deploy/labctl` | `test_agent_cli.py`, `test_agent_cli_e2e.py`, `test_console.py`, `test_deploy_labctl.py` | [agent-cli.md](docs/agent-cli.md) |
| Arm move collision check | `src/orchestrator/collision.py`, `agent_cli.py` (`robot move`), `config/assets.toml` (`twin-collision`) | `test_orchestrator_collision.py`, `test_agent_cli.py`, `fixtures/collision_world.json` | [agent-cli.md](docs/agent-cli.md#碰撞检查) |
| Recipe orchestration and rehearsal | `src/orchestrator/`, `recipes/`, `deploy/labctl` | `test_orchestrator_*.py`, `test_recipe_tray_transfer.py`, `test_deploy_labctl.py` | [orchestrator.md](docs/orchestrator.md) |
| Agent Connect access, commands, portal, sample state and read stream | `src/orchestrator/agent_connect/`, `scripts/agent_portal.py`, `src/orchestrator/web/workspaces/agent_connect.py`, `static/console/agent-connect.*` | `test_agent_connect*.py`, `test_console_agent_connect.mjs`, `test_console_agent_control.mjs`, `test_console_agent_commands.mjs`, `test_dashboard_passport.py`, `test_console.py` | [Agent Connect](docs/agent-connect.md) |
| Lab Console and device cache | `src/orchestrator/web/`, `src/orchestrator/devices.py`, `src/orchestrator/app.py`, `scripts/console_font.py`, `scripts/console_preview.py` | `test_console*.py`, `test_console*.mjs`, `test_dashboard.py`, `test_dashboard_passport.py` | [dashboard.md](docs/dashboard.md) |
| Pressure sensor firmware (Adafruit MPRLS) | `firmware/pressure-sensor/` | Compile only | [Firmware guide](firmware/pressure-sensor/README.en.md) |
| Microscope motor firmware and simulator | `firmware/microscope-motion-v2/`, legacy `firmware/legacy-firmware/microscope-motion-v1/`, `src/microscope/sim.py` | `test_microscope_motion_v2.py`, `test_microscope_protocol.py` | [Firmware guide](firmware/microscope-motion-v2/README.en.md) |
| Microscope algorithms, service and panel, motors, and camera input | `src/microscope/`, `src/cameras/` | `test_microscope_calibrate.py`, `test_microscope_calibration_policy.py`, `test_microscope_focus_completion.py`, `test_microscope_motors.py`, `test_microscope_io.py`, `test_microscope_service.py`, `test_microscope_panel.py` | [microscope.md](docs/microscope.md) |

Run the tests of one area, for example: `uv run pytest -q tests/test_joint_control.py tests/test_joint_limits.py` or `node --test tests/test_console.mjs`.

CI runs ruff, all `tests/*.mjs` and the stage firmware native checks (`firmware/stage-controller-v3/tests/run.py`) on every run. On a pull request, CI runs only the pytest files that `scripts/select_tests.py` selects from the changed files. For a changed `src/<package>/` file, it also selects the test files that import the package: directly, through a test helper, through a `tests/conftest.py` fixture, or through a file that the test loads by path. The script runs the full suite when a change touches shared code or a path that it does not map: `src/labkit/`, shared test helpers, `tests/fixtures/`, `pyproject.toml`, `uv.lock`, `.github/`, `apps/layout-studio/`, or the `firmware/legacy-firmware/stage-controller-v1/` source. A push to `main` runs the full suite. When you add an area or move code, update `AREAS` in `scripts/select_tests.py` and the table above. To see the selection for a branch, run `git diff --name-only origin/main... | uv run python scripts/select_tests.py`.

## Test stage

- The lab is a test stage. The owner needs every device to run and to be tested freely.
- Keep changes minimal. Do not add settings, tokens, access checks, task cards, plan documents or review processes. Use fixed defaults in code.
- Keep only these protections:
  - Stop and STOP ALL work at any time, need no control and are never blocked.
  - One controller per device at a time, through the lease.
  - Furnace: the maximum temperature and ramp caps, heat off and gas off.
  - Robot: the speed cap, and no move while the controller reports an alarm.
  - Microscope: a human records each lens's X alignment and 1 separate focused 5x initial image, with both motors released. Only the 5x Y reference guides coarse positioning; fine focus uses microscope-image sharpness. Separate lens selection allows any objective at the current focus height, without prior autofocus or an enforced lens order. The user chooses the order and must provide physical clearance. The combined 5x/10x/20x/50x sequence advances only after verified autofocus. The human must establish physical clearance at focused heights; sharpness does not measure clearance. Keep bounded pulse travel and separate operator-editable search ranges for all 4 lenses. Show search range separately from cumulative movement budget. These relative bounds are not physical end stops. Agents can select profiles, operate, and change the per-lens search ranges and manual/rough travel limit through the reviewed settings actions. Agents cannot create, capture, edit, upload, or delete turret calibration. Calibration must not power the motors. Do not require user-set focus zero.
  - Stage: soft limits, when they are configured.
- Fix hardware problems in a local session on the lab machine: change, deploy to Olares, test on the devices, then push.
- Files in `docs/agents/` are for agents. Write them in English only.

## Agent skills

Local skills are in `.agents/skills/<skill-name>/SKILL.md`, relative to the repository root.

### Issue tracker

Issues and specs use GitHub Issues. Before issue operations, read [docs/agents/issue-tracker.md](docs/agents/issue-tracker.md).

### Triage labels

Before triage, read the label mapping in [docs/agents/triage-labels.md](docs/agents/triage-labels.md).

### Domain docs

Use one root glossary and one ADR directory. Before exploring the codebase, read [docs/agents/domain.md](docs/agents/domain.md).
