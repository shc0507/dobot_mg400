# AI Chemistry Console workspace integration

This guide describes the human dashboard's workspace interfaces. Use [DESIGN.md](../../../DESIGN.md) for visual conventions and [AGENTS.md](../../../AGENTS.md) for development rules.
External agents use the separate [communication contract](../../agent-connect/communication-contract.md).

## Scope and sources

| Concern | Implementation |
| --- | --- |
| Routes and workspace mounting | [console_routes.py](../../../src/orchestrator/web/console_routes.py) |
| Relay, leases, and retained events | [console.py](../../../src/orchestrator/web/console.py) |
| Browser requests, state, and Stop | [shell.js](../../../src/orchestrator/web/static/console/shell.js) |
| Socket transport | [control_socket.py](../../../src/orchestrator/web/control_socket.py) |
| Workspace discovery | [workspaces](../../../src/orchestrator/web/workspaces/) |
| Agent authority | [access.py](../../../src/orchestrator/agent_connect/access.py) |

Change shared shell code when the feature requires it. Preserve other workspaces and check affected callers.
Use existing Console handlers and service clients. Do not create another hardware connection or lease path inside a workspace.

## Entry and access

- The Console is at `<base>/`. On Olares, `<base>` is `/lab`. Assets use `<base>/console-static/` and passports use `<base>/chip/…`.
- Human dashboard access trusts the lab network. Agent Connect session credentials apply to its separate control routes.
- Ordinary Console POST requests need `Content-Type: application/json`, an object body, and `X-MG400-Client` with the page identity.
- The shell creates `console-page-<hex>` per page load. Keep normal writes on the shell request path.
- The shell reads Console authority and supplies `X-MG400-Control-Epoch` when available. Preserve authority admission and foreign-origin checks.
- `/api/agent/control/*` validates its own credentials and bodies. It is exempt from the common page-header rule.
- Agent clients must use catalog actions. An agent token does not authorize bypass through human dashboard routes.
- Stop bypasses normal authority and lease admission. Preserve its request validation and independent delivery paths.
- The control socket checks origin. The Console does not enable cross-origin access with CORS headers.

## Console HTTP interface

Paths below are relative to `<base>/api/console/`. Read the implementation for complete response fields and validation.

| Method and path | Body or query | Purpose |
| --- | --- | --- |
| `GET state` | Optional `X-MG400-Client` | Snapshot, `console`, `control`, `control_ended`, and `workspaces` |
| `GET state/<device>` | Optional `fresh=1` | Device `state` and `control`. Fresh mode requests a read started after this call |
| `GET describe/<device>` | None | Supported commands without lease-management actions |
| `GET events` | `device`, `from`, `to`, `limit`, `since` | Retained event rows and current errors |
| `GET history` | `device`, `from`, `to`, `limit` | Retained device states |
| `POST control/<device>/take` | `{}` | Acquire a lease without taking another holder's lease |
| `POST control/<device>/release` | `{}` | Release this page's control |
| `POST heartbeat` | `{}` | Renew page leases and return `control` and `control_ended` |
| `POST release-page` | `{}` | Release this page's Console leases |
| `POST release-all` | `{}` | Release Console-held leases. Other holders remain untouched |
| `POST command/<device>` | `action` and optional `params` | Submit a described native command |
| `POST stop/<device>` | `{}` | Device Stop without taking control |

### State and events

Devices are `robot`, `stage`, `thermal`, `vision`, `furnace`, and `microscope`. Cameras and runs also appear in dashboard state.
Service phases are `unconfigured`, `loading`, `ready`, `stale`, or `unavailable`. A ready card becomes stale when its cached reading is more than 3 seconds old.
Frame freshness does not prove sensor freshness. Preserve source timestamps, faults, and unknown values.

Events retain `id`, `service`, `instance`, `seq`, `ts_unix`, `level`, `message`, and `fields`. Legacy rows can have a null `instance`.
The default event limit is 500, with allowed values from 1 to 1000. `since` refers to stored event `id`, not device sequence.
Console rows are not the upstream service replay wrapper. See the [service contract](../../adr/0001-instrument-service-contract.en.md) for process identity, restart, and gap behavior.

### Command results

The relay accepts described actions. It does not expose lease actions or connection heartbeats as ordinary device commands.
`params` must be an object without an `action` key. The service validates its parameter schema.
A command requires this page's device control unless the description sets `any_client: true`.
An `any_client` action uses a fresh identity only when the page does not already hold control.

- Acceptance returns HTTP 202 with `command_id`, `instance`, and `client`. Missing identity fields remain null.
- Explicit refusal preserves the service's applicable 4xx status. Not every refusal is HTTP 409.
- Transport failures and unverified outcomes remain `unknown`. Do not automatically retry physical commands.
- Keep acceptance, reported completion, and physical outcome separate. Preserve returned command and process identities.

## Leases and Stop

The browser sends heartbeats every 500 ms while it holds control. Ordinary browser sessions expire after a 3-second heartbeat gap.
An owned microscope recording has a 120-second gap allowance. The Console stops recording, retains control during finalization, then releases it.
Use `control_ended` to show why control ended. Preserve release on `pagehide` and keyboard cancellation on focus or visibility changes.
If renewal fails, control ends as `lost`. Do not automatically release or reacquire the lost lease.
Legacy `labctl` sessions have different renewal and idle rules. They are also distinct from Agent Connect sessions. See the [CLI guide](../../agent-cli.en.md).

Use shell Stop helpers. A deliberate Stop can use HTTP and the available socket with the same request identity.
Do not wait for normal command handling, acquire control, or add a confirmation before Stop.
The socket dispatches the corresponding POST routes and rechecks their rules. It does not bypass normal write permissions.
Display each target's result. **STOP ALL MOTION** directly targets robot, stage, and microscope, and also holds active runs and cancels recovery.
Heat and gas have separate controls. Run-hold side effects still follow native device policy.

## Browser workspace API

The shell loads before workspace scripts. Register on load. `mount` runs once on first visit. `show` and `hide` follow tab changes.

```js
window.LabConsole.register({
  id: "motion",
  i18n: { en: { "jog.title": "Jog" }, zh: { "jog.title": "点动" } },
  mount(root, api) { /* Build the view. */ },
  show() {},
  hide() {},
});
```

| Member | Use |
| --- | --- |
| `api.base` | Console base path |
| `api.relay(device, action, params)` | Submit through the shared relay |
| `api.stop(device)`, `api.stopAll()` | Device Stop or global motion Stop |
| `api.safetyStop(action)` | Shared `motion`, `heat`, or `gas` Stop and result feedback |
| `api.take(device)`, `api.release(device)`, `api.releaseAll()` | Existing control management |
| `api.owns(device)`, `api.controls()` | Current page ownership and control records |
| `api.describe(device)` | Service command descriptions |
| `api.state()`, `api.fresh()`, `api.onState(fn)` | Cached state, freshness, and a listener with an unsubscribe function |
| `api.t(key, vars)`, `api.lang()`, `api.onLanguage(fn)` | Translation and language changes |
| `api.notify(text, level)` | Notice with `info`, `warn`, or `error` level |
| `api.request(path, data, options)` | Route under `<base>/api/console/ws/<id>/`. Supplying data makes a POST |
| `api.consoleRequest(path, data, options)` | Route beginning with `/api/`, using shared request options |
| `api.el(tag, props, ...children)` | Safe elements. Use `text` and event properties, not `innerHTML` with data |
| `api.deviceName(id)` | Localized device label |

Stop unneeded polling and previews when hidden. Use `--lc-*` tokens and scope workspace CSS under `#ws-<id>`.
Keep shared component styles in their component files.

## Server workspace structure

Modules under `src/orchestrator/web/workspaces/` export `WORKSPACE` with an ID, order, translated title, and optional route registration.
Discovery requires unique IDs and `overview`. It sorts by `(order, id)`. Script and style flags control asset inclusion.
Routes mount under `<base>/api/console/ws/<id>`. Use `service.console` and existing handlers for device access and page identity validation.

| Displayed workspace | Stable ID |
| --- | --- |
| Overview | `overview` |
| Motion | `motion` |
| Cameras | `cameras` |
| Furnace | `process` |
| Sample Search | `sample-search` |
| Sample Transfer | `sample-transfer` |
| Twin | `twin` |
| Agent Connect | `agent-connect` |
| Optional | `position-finder` |

Keep IDs stable when changing titles. Put workspace assets in `static/console/` and tests in the corresponding Console test files.

## Shared camera tiles

Create tiles in `mount` or later, after `cameras.js` has loaded:

```js
const node = window.LabCameras
  ? window.LabCameras.tile("camera2", { api, large: true, onSelect(view) {}, onExpand(view) {} })
  : placeholderTile(); // Supply an unavailable-view placeholder.
root.append(node);
```

Pass the workspace `api` and a supported view ID. The USB views are `camera1` (Stage), `camera2` (Insert rail), `camera4` (Crucible) and `camera5` (Wrist).
Use `thermal` for the thermal camera and `microscope` for the Toupcam. Keep these IDs stable when a camera is absent.
Use `onSelect` for selection and `onExpand` only when replacing default Expand behavior. Size the tile through its container.
Shared `lcam-*` styles work outside Cameras. Tiles manage visibility, reconnection, status, and snapshots. Remove the node when no longer needed.
Do not create a second capture owner or hard-code capture rates in another workspace.
Use the camera relay for thermal data. Thermal writes retain existing leases and described commands.
See [cameras.js](../../../src/orchestrator/web/static/console/cameras.js), [camera routes](../../../src/orchestrator/web/workspaces/cameras.py), and the [camera guide](../../dashboard.en.md#cameras-workspace) for current options and fields.

## Preview and validation

Use the [local preview](../../dashboard.en.md#run-offline) for appearance work. Its physical devices remain unavailable.
The orchestrator `--demo` mode is a separate simulated-service workflow. Do not describe it as live equipment.
Reuse fixtures and fake devices. Tests must not open physical equipment.
Minor changes need affected-area tests and relevant visual checks. Major structural changes require [full validation](../../development.en.md#development-checks).
Check affected shell callers when changing requests, control, Stop, language, or lifecycle behavior.
