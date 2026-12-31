[简体中文](README.ch.md)

# AI Chemistry Console

A lab control system hosted on Olares. It connects a Dobot MG400 robot, motorized stages, cameras, microscope, furnace, and gas controllers.
An AI agent on Olares operates the equipment for you. The web dashboard shows the lab and gives manual control.

**Develop better tools in the Console. Develop a better operator in the agent.**

The Console contains explicitly programmed drivers, checks, and operations. An agent is a separate entity that combines code, language models, and human direction.
Both evolve through a defined communication contract. Better tools and better operators support better experiments.

Read the [system design](docs/system-design.en.md) for responsibilities, communication channels, and the independent development cycles.

## How we work now

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/how-we-work-dark.svg">
  <img src="docs/images/how-we-work.svg" width="960" alt="You ask the AI agent on Olares in a terminal, or open the Console in a browser. The agent sends labctl commands to the Console. The Console sends them to the device services, which operate the equipment.">
</picture>

- **Ask the agent** to run experiments, search features and transfer chips. It runs on Olares in your own account and uses `labctl`.
- **Open the web page** to watch the lab, to operate a device by hand, and to stop.

**[Work with the lab on Olares](docs/working-on-olares.en.md)** explains the system, the folders and the way of 1 command. To begin, [set up your account](docs/working-on-olares.en.md#set-up-your-account), then [start the agent](docs/working-on-olares.en.md#start-the-agent). Your own agent can do the setup with the [setup prompt](docs/working-on-olares.en.md#setup-prompt).

**Account**, its API keys, **Chip Transfer** and **Agent Connect** are still in the web page. [We do not use them now](docs/working-on-olares.en.md#features-that-we-do-not-use-now).

## Start here

| I want to… | Start with |
| --- | --- |
| Set up my account on Olares and work with the agent | [Work with the lab on Olares](docs/working-on-olares.en.md) |
| Understand the architecture and design goals | [System design](docs/system-design.en.md) |
| Operate the lab from a browser | [Console guide](docs/dashboard.en.md) |
| Connect my own agent (not used now) | [External agent integration](docs/agent-connect/README.md) and the [adaptation prompt below](#connect-an-external-agent) |
| Use the existing local agent portal (not used now) | [Agent Connect guide](docs/agent-connect.en.md) |
| Develop or test changes without equipment | [Development reference](docs/development.en.md) and [recipe rehearsal](docs/orchestrator.en.md) |
| Install, update, or troubleshoot Olares | [Deployment](docs/deploy.en.md) and [host maintenance](docs/olares.en.md) |

For remote lab access, enable the LarePass VPN. The main Console is at `http://100.64.0.1:8080/`.
The development Console is at `http://100.64.0.1:8082/`. Both use the same physical equipment, so coordinate control between them.
Before hardware operation, read the prerequisites and Stop instructions in the relevant guide.

## Equipment and workflows

| Area | Detailed guide |
| --- | --- |
| Robot, suction, pressure, alarms, and recovery | [Robot service](docs/control-panel.en.md) · [Hardware](docs/hardware.en.md) |
| 3-axis stage motion, encoder rotations, and limits | [Stage controller](docs/stage-panel.en.md) |
| Sample Transfer, named positions, cameras, and the Twin view | [Console workspaces](docs/dashboard.en.md) |
| Objective selection, focus, calibration, and recordings | [Microscope](docs/microscope.en.md) |
| Fixed-window search, objective alignment and image calibration | [Sample Search operating manual](docs/sample-search.en.md) |
| Temperature, gas flow, sequences, and recovery | [Furnace](docs/furnace.en.md) |
| Thermal measurements and regions | [Thermal camera](docs/thermal.en.md) |
| Chip detection, tray geometry, and camera calibration | [Vision](docs/vision.en.md) |
| Recipes, runs, chip records, and simulated execution | [Orchestrator](docs/orchestrator.en.md) |
| Terminal operation and diagnostics | [Agent CLI](docs/agent-cli.en.md) |
| Bench scripts for gas, heating, chip transfer and deployment | [Bench entrypoints](docs/bench.en.md) |

## Connect an external agent

We do not use this interface now. [The agent on Olares](docs/working-on-olares.en.md) uses `labctl`.

A human starts adaptation before the agent operates equipment. Read [project knowledge](docs/agent-connect/project-knowledge.md), then the [communication contract](docs/agent-connect/communication-contract.md).
The first explains the lab. The second defines messages, units, control, results, and compatibility.

<details>
<summary>Copy this prompt into your coding agent</summary>

Give the coding agent access to this repository and the external agent's repository.

```text
Adapt my external agent to this AI Chemistry Console in the external agent's own repository.
Read docs/agent-connect/project-knowledge.md first, then docs/agent-connect/communication-contract.md in the Console repository.
Use the first file for operating context and the second for the required communication behavior.
Include the relevant project rules in my agent's runtime instructions.
Read linked source files only when an implementation detail is unclear. Ask me for missing experimental goals or physical context.
Implement state reads, compatibility checks, pairing, operator control, commands, result tracking and independent Stop as documented.
Keep the Console authoritative. Do not change its code to fit my agent.
Complete adaptation and simulated checks before operation. This task does not authorize equipment commands or live Stop tests.
At runtime, check definitions and read current values. If the interface is unsupported, report it for human-directed adaptation instead of rewriting code during operation.
Report the changed files, supported interfaces, checks and remaining gaps. Never put credentials in source files or model prompts.
```

</details>

## Develop the system

Keep device behavior and reusable operations in the Console. Keep experimental reasoning and planning in the agent.
Review interface changes together, then test and release each side separately. See [development](docs/development.en.md), [deployment](docs/deploy.en.md), and the [design guide](docs/system-design.en.md#develop-both-sides).

For developer and coding-agent context, read [product scope](PRODUCT.md), [UI conventions](DESIGN.md), [shared terms](GLOSSARY.md), and [working instructions](AGENTS.md).

| Location | Purpose |
| --- | --- |
| [src/](src/) | Device services, shared service interfaces, orchestration, and the Console |
| [scripts/](scripts/) | Local agent portal, previews, calibration utilities, and checks |
| [firmware/](firmware/) | Microcontroller programs and wiring guides |
| [config/](config/) · [deploy/](deploy/) | Service configuration and Olares installation tools |
| [recipes/](recipes/) · [tests/](tests/) | Defined workflows, simulators, and automated checks |
| [docs/](docs/) · [Architecture decisions](docs/adr/) · [Glossary](GLOSSARY.md) | Operating guides, interface decisions, and shared terms |

## License

This repository is licensed under the [GNU Affero General Public License v3.0](LICENSE) (AGPL-3.0), the same license as the vision model and `ultralytics`. Vendored third-party files keep their own terms: `src/thermal_cam/_vendor/` is Apache-2.0, and `src/toupcam_camera/toupcam.py` comes from the ToupTek SDK.
