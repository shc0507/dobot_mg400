# Product

<!-- impeccable:product-schema 1 -->

## Platform and users

Web. **AI Chemistry Console** is the lab's shared operator interface.

The lab owner and lab members operate and test equipment, usually from a laptop beside the bench. Remote monitoring uses the lab VPN. Laptop use is the primary layout target.

## Purpose and boundaries

The system supports chip handling, positioning, heating, imaging, and records. Olares hosts the Console and device services.
Humans supervise equipment tests at the current stage. The broader goal combines chip transfer, crucible insertion, heating under gas, and microscope imaging into coordinated experiments.

| Component | Responsibility |
| --- | --- |
| Console | Provide hardware access, native checks, reusable operations, dashboard controls, Agent Connect, and records. Reviewed code defines operation behavior. |
| Agent operator | Interpret the human's request, select supported actions, supply parameters, and interpret results. It runs as a separate application on a PC or Olares. |
| Human | Define the experiment, prepare the physical setup, calibrate equipment, grant control, supervise physical work, and assess results. |

The Console's tools use defined execution rules. Calibration profiles, operating settings, and live limits remain configurable. Vision models can extract observations.
The separate agent can combine deterministic code, a language model, and human choices. Its model provider and planning method are not part of the Console interface.
The local Agent Portal is one client implementation, even though its source shares this repository.

The current portal executes 1 catalog action per instruction, including an existing composite action, and follows its command status.
General multi-step planning and generic physical outcome verification remain future work in the portal. Native recipes exist, but Agent Connect does not dispatch recipes.

## Operator surface

| Workspace | Current purpose |
| --- | --- |
| Overview | Device state, current run, events, and separate heat and gas Stop controls. |
| Motion | Dobot MG400 arm, vacuum suction, wrist view, keyboard jog, encoder stage controls and the manual microscope map. |
| Cameras | Bench camera, thermal camera, and Toupcam previews. |
| Furnace | Furnace and gas operation, microscope operation, recordings, and human calibration. |
| Sample Transfer | Move the stage to saved positions. The Chip Transfer panel is not used now. The agent on Olares transfers chips. |
| Sample Search | Find a marked chip feature at 5x and refine its position at 20x and 50x. Start each objective separately. |
| Twin | A read-only 3D bench view with calibrated stage geometry. Unknown axis positions stay unverified. |
| Agent Connect | Not used now. Invitations, connected agents, operator control, and test views. |
| Account | Not used now. Manage shared Token Station keys and personal Claude Code subscription profiles. Track the active session and usage by signer. The signature grants no equipment control. |
| Optional | Position Finder (legacy), disabled by default. Its image measurements do not drive Motion or Sample Transfer. |

The chip passport at `/chip` shows saved records for the exact chip identifier. Historical records do not establish a chip's current location.
Some instrument services provide separate panels. Demo mode uses simulated devices. Simulation results must remain distinct from physical readings.

English is the primary UI language. English and Chinese use the same layout and existing fonts or system fallbacks. The browser retains the selected language.
Use short labels and omit descriptions that the layout makes unnecessary. Keep Stop controls and device state visible.

## Access and control

- LarePass VPN provides access to Olares at `100.64.0.1`. The main Console opens at `http://100.64.0.1:8080/lab/`.
- Agent Connect development uses the test Console on `8082`. Its operator grant covers that Console, not the whole lab. Mark coordinates access to shared equipment.
- Console management trusts access through the lab network. It requires no owner sign-in, password, owner code, or SSH tunnel.
- A valid short, single-use invitation grants agent connection access. The connection starts as an observer session. Normal commands require an explicit operator grant.
- Only 1 agent operator holds a Console grant at a time. Per-device leases still permit only 1 controller for each device. The Console does not take another client's lease.
- Connection, reconnection, profile selection, and an operator grant start no equipment. Supported catalog actions define agent access to Console functions.
- Agent Connect uses HTTP and WebSocket interfaces. It is not used now. The agent on Olares uses the [`labctl` device interface](docs/agent-cli.en.md). See [Work with the lab on Olares](docs/working-on-olares.en.md).

## Operating rules

| Area | Current rule |
| --- | --- |
| Stop | Stop uses an independent path and requires no operator grant or device lease. Report each target's result separately. |
| STOP ALL MOTION | Direct targets are the robot, stage, and microscope. Heat and gas have separate Stop controls. The dashboard also holds an active run and cancels recovery. Native run-hold behavior can stop outputs acquired by that run. |
| Robot | Preserve the speed cap. Refuse movement while the robot reports an alarm. The robot service does not check obstacles. `labctl robot move` uses the separate collision check. |
| Stage | The active stage measures shaft rotations: X is Top, Y is Bottom, and Insert carries the crucible. Preserve configured soft limits. Absolute motion requires calibration, valid bounds, and fresh healthy encoder feedback. |
| Chip Transfer | The operator selects the chip, starts the transfer and supervises recovery. The routine corrects known start positions. A signed agent can request a stationary inspection or 1 eligible alignment resume through the Console. Changed selections, unexpected chips and unknown outcomes require review. The Error Log retains corrections, proposed remedies, results and patch notes. |
| Furnace | Preserve temperature and ramp caps, fixed gas channels, and explicit heat and gas Stop. Command completion can precede thermal sequence completion. |
| Agent control loss | Revoke the grant, cancel further agent work, release its device leases, and show a warning. Preserve native device recovery. Do not add automatic furnace shutdown or change cooling or gas policy. |

Microscope objective selection permits any lens in any order at the current focus height, without prior autofocus. Selection moves to the saved encoder position without starting autofocus.
The operator must establish physical clearance. Image sharpness does not measure clearance. The current Console requires no user-set focus zero.
Separate autofocus remains available. The optional 5x, 10x, 20x, 50x sequence advances only after verified autofocus.

A human aligns 5x, sets encoder zero, and records the shaft rotations at 10x, 20x, and 50x with both motors released. The turret uses AS5600 encoder feedback to select an objective. After an Arduino restart, the human restores the 5x zero. Autofocus measures image sharpness from the current operator-prepared height. It requires no initial-height calibration.

Agents can select saved profiles and change supported per-lens search ranges and manual travel limits. Agents cannot create, capture, edit, upload, or delete turret calibration.
Search range and cumulative movement budget are separate values. These relative pulse bounds are not physical end stops.

The physical emergency stop must stay within reach during hardware operation. A web button is not a safety interlock.

## State and evidence

The machine-readable digital twin reports device state, samples, and active work with units, timestamps, faults, and availability. It is separate from the visual Twin workspace.
Reported state does not prove a physical outcome or path clearance. Sample claims distinguish observed, reported, inferred, and unknown evidence.

Show pending, unconfirmed, stale, and unknown results explicitly. Console service cards become stale 3 seconds after their last read.
Do not automatically repeat a physical command after an unknown result. Query its original request identity where the interface supports it.

Command acceptance, command completion, and experiment completion are separate facts. Missing gas readings remain unknown.
Show only actual records and artifacts. Do not invent experiment results or chip history.

## Development model

Console development improves drivers, diagnostics, native operations, and interfaces. Agent development improves action selection, reasoning, and use of evidence.
Each side develops and releases independently. Contract compatibility connects the two development cycles.

The repository has CI checks and deployment tools. Successful CI does not trigger automatic deployment. Separate automated delivery pipelines remain a design direction.

Before operation, the human directs the external developer to read project knowledge and the communication contract. The developer adapts and tests the connector.
The operating agent reads current capabilities and live state. It does not rewrite its connector during an experiment.
Use simulations and read-only checks for development validation. During supervised portal trials, Mark chooses and sends the first physical commands.

## Related context

- [System design](docs/system-design.en.md): responsibilities, communication, and independent development.
- [Project knowledge](docs/agent-connect/project-knowledge.md) and [communication contract](docs/agent-connect/communication-contract.md): external agent integration and operating rules.
- [Console guide](docs/dashboard.en.md), [microscope guide](docs/microscope.en.md), and [Agent Connect](docs/agent-connect.en.md): current interfaces.
- [DESIGN.md](DESIGN.md) and [console contract](docs/agents/console-design/CONTRACT.md): UI structure and implementation.
- [GLOSSARY.md](GLOSSARY.md): project terms, including chip rather than wafer.
