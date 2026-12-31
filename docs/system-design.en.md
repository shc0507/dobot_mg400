[简体中文](system-design.md) · [Project home](../README.md)

# System design: better tools, better operators

The system separates laboratory tools from the operator that decides how to use them.
The Console develops reliable hardware access and reusable operations. The agent develops reasoning, planning, and interpretation under human direction.
Their communication contract lets both improve without combining their implementation or release cycle.

## Responsibilities

![The human dashboard and external agent connect to separate interfaces of the same Olares Console. Device services own hardware connections.](images/system-overview.svg)

Olares is the lab host. The Console includes its dashboard, orchestration, Agent Connect, and supporting device services.
Here, “hard-coded” means that reviewed code defines available operations and their behavior. Parameters, calibration profiles, and live limits remain configurable.
Vision services can use trained models to extract observations. Experimental reasoning remains the agent's responsibility.

| Console: provide tools | Agent: operate the tools | Human: define and supervise |
| --- | --- | --- |
| Own device connections and read sensors | Interpret the experimental request | Set goals and provide physical context |
| Execute supported commands and native checks | Select actions and supply parameters | Calibrate equipment and prepare the setup |
| Combine operations into reusable functions | Plan steps and interpret results | Grant, revoke, or take control |
| Publish state, results, faults, and records | Keep task context and report uncertainty | Review changes and assess results |
| Provide the dashboard and communication contract | Adapt its connector to that contract | Use the dashboard for debugging and intervention |

The agent is a separate process or application. It can run on another PC or on Olares.
It can combine deterministic code, a language model, and human choices. Its model provider and planning method do not belong to the Console interface.
The local agent portal and the furnace agent (`agents/furnace/`) in this repository are client implementations, even though their source shares the repository.

## From hardware to reusable operations

Device services own the physical links. Examples include robot TCP connections, serial motor controllers, and USB cameras.
Shared service interfaces provide state, command results, events, and control leases. A lease gives a client temporary control of a device.

The Console builds higher-level operations on those services. Examples include Sample Transfer moves, objective alignment, and an autofocus sequence.
These operations make repeated work available through a defined command. The Console owns their execution rules and native checks.
Adding a dashboard function does not automatically expose it to an agent. Agent access requires a supported catalog action and contract definition.

The dashboard gives humans camera views, controls, calibration pages, and diagnostics.
Agent Connect gives software structured observations and supported commands. Both use the existing device services and their operating limits.

## Communication channels

![Communication sequence: adapt to the contract, connect, grant control, read state, send a command, and track its result.](images/agent-communication.svg)

| Channel | Information | Purpose |
| --- | --- | --- |
| Human to Console | Dashboard requests, camera views, calibration, Stop | Operate and debug equipment |
| Agent to Console | HTTP requests with structured parameters and command identity | Discover capabilities, connect, request actions, and query results |
| Console to agent | Timestamped JSON state, events, and command status over HTTP and WebSocket | Supply the digital twin and execution evidence |
| Services to hardware | Device-specific TCP, serial, or USB traffic | Drive equipment and acquire measurements |
| Maintainer to Olares | Deployment tools and SSH | Update software and inspect the host |

SSH supports maintenance. The agent's normal message exchange uses the published HTTP and WebSocket interfaces through the lab network.
Raw video remains available to the dashboard. The default agent state stream carries extracted measurements and references instead of continuous video.

The digital twin is the machine-readable account of the lab: stage and robot positions, temperature, gas flow, vision results, samples, and active work.
It includes units, observation times, faults, and availability. Unknown or outdated values remain explicit.
It describes reported state. It does not prove that a physical outcome occurred or that a path has enough clearance.
The Console's visual Twin workspace is a separate view of the setup.

Before operation, a human prompts the external developer or coding agent to read [project knowledge](agent-connect/project-knowledge.md) and the [communication contract](agent-connect/communication-contract.md).
The developer adapts and tests the connector. During operation, the connector checks the current contract and reads live values.
An unsupported interface change requires human-directed adaptation. The agent does not rewrite its connector during an experiment.

A valid invitation grants connection access. The agent starts as an observer. Normal equipment commands require an explicit operator grant.
Only 1 agent operator holds that Console's grant at a time. Device leases remain active. Stop does not require an operator grant.
Command acceptance, command completion, and completion of the experiment are separate facts. A furnace command can finish while its thermal sequence continues.

## Develop both sides

![Independent development cycles for Console tools and the agent operator. Check their shared contract before a supervised experiment.](images/continuous-development.svg)

| Console development: better tools | Agent development: better operator |
| --- | --- |
| Fix drivers and sensor interpretation | Improve reasoning and experimental planning |
| Improve diagnostics and hardware behavior | Improve use of observations and uncertainty |
| Add tested combinations of device operations | Improve action selection and task context |
| Revise schemas, commands, and documentation | Adapt the connector and runtime instructions |
| Test services, simulations, and regressions | Test decisions with mock and recorded state |

Continuous integration (CI) checks changes before they join a shared branch. Continuous delivery (CD) prepares checked changes for release.
The design keeps these activities separate for the Console and agent, with contract compatibility as their shared check.
Console changes can improve a driver without changing the agent's planning. Agent changes can improve planning without replacing a driver.

Use this release sequence:

1. Define the changed responsibility and update the relevant documentation or contract.
2. Test each implementation with simulations, unit checks, and representative inputs.
3. Check the connector against the Console's current definitions, units, and meanings.
4. Deploy each side independently. Preserve live calibration, settings, and experiment records.
5. Run a supervised equipment trial before relying on changed physical behavior.

This repository has CI checks and deployment tools. It does not automatically deploy every successful CI run.
Separate fully automated delivery pipelines for the Console and agent are a design direction, not an existing guarantee.
Neither side's successful software test proves an experimental result. Reliable tools and a capable operator are both required.

## Current boundaries

- The main Console on 8080 and the development Console on 8082 share equipment. The development agent grant is not a lab-wide lock.
- The current agent portal selects a catalog action for an instruction and follows its command status. General multi-step planning and outcome verification remain future work.
- Native recipes exist, but Agent Connect recipe dispatch is unavailable. New abstractions need explicit agent exposure.
- Humans create and edit turret calibration. Agents can select a saved profile and change supported operating settings.
- A lost controlling-agent heartbeat revokes its grant and prevents further agent work. Devices retain their native recovery behavior, including the furnace policy.
- Encoder stage coordinates use rotations. The visual Twin's stage geometry remains uncalibrated until a mapping is defined.

For implementation and operating details, use [development](development.en.md), [Agent Connect](agent-connect.en.md), [the Console guide](dashboard.en.md), and [deployment](deploy.en.md).
