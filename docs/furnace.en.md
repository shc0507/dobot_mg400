[中文](furnace.md)

# Furnace and gas control

The furnace service controls temperature, gas flow, and bounded sequences for operators and automation clients. The service has no web page.
Operators use the Furnace workspace of the AI Chemistry Console. The same workspace shows microscope previews and recording. See the [microscope guide](microscope.en.md). The microscope remains the camera's only owner.
See [Host deployment](deploy.en.md) and the [furnace lifecycle decision](adr/0005-furnace-lifecycle.en.md).

## Before hardware use

Do not start real heating before supervised hardware validation and operator approval.
Confirm the serial devices, gas identities, full-scale capacities, temperature caps, and process limits with the operator.
Software does not replace independent thermal protection, physical gas isolation, or an emergency shutoff.
Use the demo before a supervised hardware session. Do not run another program against the same furnace or gas controller.
Validate a new sequence at conservative temperatures. Keep the physical emergency stop accessible.

## Demo

Run this command from the repository:

```sh
uv run python -m furnace --demo --bind 127.0.0.1 --port 8769
```

`GET /api/describe` and `GET /api/state` report `demo: true`.
Demo mode uses simulated serial transports and an isolated temporary state directory.
It ignores production serial paths and gas settings. It does not model process safety or physical furnace accuracy.
Closing the process stops simulated outputs and removes its temporary state.

## Configuration

The host service reads `/etc/mg400/mg400.env`. The installer always installs the furnace service but does not start it. After you set the serial paths, run `labctl start furnace`.
It installs the `furnace` dependency group into `.venv` and grants the service only the `dialout` supplementary group.
The installer creates `/var/lib/mg400/furnace` with owner `1000:1000` and mode `0750`.

| Setting | Default | Rule |
| --- | --- | --- |
| `MG400_FURNACE_SERIAL` | Empty | Furnace device under `/dev/serial/by-id/`, required before startup |
| `MG400_MFC_SERIAL` | Empty | Separate gas-controller device under `/dev/serial/by-id/`, required for gas access |
| `MG400_FURNACE_SLAVE` | `1` | Integer address from `1` to `247` |
| `MG400_FURNACE_GAS_MAP` | `Gas 1` to `Gas 3` | JSON map from channel to gas label |
| `MG400_FURNACE_IDLE_GAS` | All off | JSON map from channel to percent for orphan expiry, cooling completion, or uncertain recovery |

The gas map uses channel keys `0`, `1`, and `2`, which address MFC units `7`, `8`, and `9`.
A gas name that the MFC reports (`RGN`) replaces the label after the first flow read of a connection.
Percent means percent of that controller's full-scale flow. Do not interpret it as a generic volumetric flow rate.
These values are fixed in code: the temperature cap `1000` °C, the ramp cap `100` °C/min, and the orphan grace `15` minutes.
By default, the service listens on `127.0.0.1:8769` with the base path `/`. `--bind`, `--port`, and `--base-path` override these defaults. The `labctl` shutdown check reads `127.0.0.1:8769`.
The microscope and the orchestrator use the fixed URL `http://127.0.0.1:8769/`. If you change the listen address, port, or base path, these 2 clients cannot reach the furnace service.
Idle gas defaults to all off. Any nonzero idle plan requires the operator's process decision.

In the settings file, enclose the gas map and idle gas JSON objects in single quotes.
The installer preserves the inner double quotes exactly. It rejects escapes, apostrophes, control characters, duplicate keys, and nonfinite numbers.
All other settings retain the usual quote and backslash restrictions.
These empty objects show syntax only:

```ini
MG400_FURNACE_GAS_MAP='{}'
MG400_FURNACE_IDLE_GAS='{}'
```

The service checks no token, `Host`, or `Origin`. The VPN is the access boundary. See [Olares networking](olares.en.md#network).

## Take control in the console

1. In the AI Chemistry Console, open the Furnace workspace.
2. On the furnace card, select **Take control**.
3. Read the connection and fault status before setting outputs.

The lease lasts `3` s. The console renews it while it is open.
When renewal fails, select **Take control** explicitly after resolving the cause.
When another client holds the lease, the service refuses **Take control**. A contract lease also blocks the manual-lease routes, including requests that reuse its client identifier.
The stop buttons do not require control. **Release** releases the lease without immediately stopping a bounded sequence.

The service attempts a read-only furnace attachment at startup and applies the recovery rules below.
When the furnace is not connected, the card shows **Connect furnace**. Correct the connection, then select it explicitly.
The service does not retry a failed startup connection automatically. It reconnects a lost controller link by itself, as described in [Controller link](#controller-link). Gas connection needs **Connect gas flow** or an explicit gas operation.

## Temperature and status

PV is measured temperature. SV is the active setpoint. A stopped furnace shows no active SV.
The API retains the stored setpoint separately for diagnostics.
The furnace card shows PV, SV, mode, the thermal crucible reading, and a temperature chart of the last `60` minutes. The chart records only while the console is open.
HOLD continues temperature regulation while it pauses the controller program. STOP disables heating and allows passive cooling.

Enter a target and ramp rate, select **Apply and run…**, then confirm in the page.
Targets must be at least `0` °C and within the configured temperature cap. Ramp rates must be positive and within the configured ramp cap.
The ramp duration (the difference between target and current PV, divided by the ramp rate) must be at most `3200` min. If it is longer, the service refuses the command before it writes to the controller. The furnace does not lock. A sequence checks each step in the same way: the first step from the current PV, and each later step from the previous target. Each check uses the ramp rate that the controller stores after rounding.
The driver writes the target to both `SP1` and `SP2` before RUN, with a step `1` time of `0.1` min. It uses current PV to calculate ramp duration.
The controller ramps toward the target at the ramp rate. It does not count step time while that rate limit is active. Step `2` begins about `6` s after the limited setpoint reaches the target.
When controller step `2` begins, the service requests and verifies HOLD.
Do not infer HOLD from a target match alone.
While it waits for step `2`, `controller_step_elapsed_min` shows the time that the controller has counted in step `1`. It stays `0` during the ramp.
`controller_program_settings` shows the controller `PAF` value and the `HdAL`/`LdAL` deviation band. With `ready_function` true, the controller starts the step `1` timer only after PV enters that band. HOLD then starts later than the ramp duration.

## Sequences and gas

1. Use **+ Add step** to add a row. Use the button at the end of a row to remove it.
2. Enter each target, ramp rate, and hold duration in minutes. A hold is at most `43200` min (30 days).
3. Enter optional gas percentages for each step. A blank gas field leaves that channel unchanged.
4. If any step sets gas, enter the end-gas percentages and the temperature below which end gas stops.
5. Select **Start sequence…**, then confirm in the page. It uses the displayed table without a separate save action.

The hold timer starts only after verified HOLD and PV within `1` °C of the target.
The service advances after the hold duration. Ramp and settling time make total duration longer than the sum of holds.
It does not repeatedly send temperature setters during a hold.
After the final hold, heating stops. The end-gas plan continues until PV falls below its threshold, or for at most `24` h. The service then applies idle gas, which defaults to all off.

A slow run causes a warning. The warning does not stop the run or lock the furnace:

- A step that does not reach its target within `2` times its ramp time sets `sequence.warning` with `code` `step_slow`. The minimum wait is `30` min. The ramp time is the difference between PV at the step start and the target, divided by the ramp rate. A service restart starts the timer again.
- An end-gas plan with PV above its threshold after `12` h sets `sequence.warning` with `code` `end_gas_slow`.
- Each warning also adds 1 warning event. The console shows the warning at the top of the furnace card. `labctl furnace state` shows it in `sequence.warning`.
- The warning clears when the step reaches its target, the end-gas plan ends, or the run stops.

A gas stop during a sequence holds until the sequence ends: later steps and the end-gas plan keep that channel off. Idle gas still applies at the end.
A sequence edit during a run without `end_gas` and `end_gas_until_c` keeps the current end-gas plan.
If the controller enters STOP during a sequence, for example from its front panel, the service locks the furnace until a fault acknowledgement.

The `set_sequence` command applies edits during a run. During end-gas cooling, the service refuses `set_sequence` and `start_sequence`.
The console disables **Save sequence** and **Start sequence…** while a sequence runs. It also disables **Start sequence…** during cooling.
The active step uses its numerical index. Inserting or removing an earlier row changes which row that index selects.
If a shorter table removes the active index, the service selects the new final step.
Editing fields alone does not change outputs. Save or start the sequence to send those edits.
The console shows the active step and the remaining hold time.
Changing the active target or ramp reapplies that step and resets its hold timer. Changing only its gas plan applies the new gas at once and keeps the hold timer.
Changing only its hold duration or later steps preserves the current output settings.
Accepted edits are persisted, including future gas plans.

The gas area names each gas as its MFC reports it: O2 (oxygen), H2 (hydrogen, flammable), or Ar (argon). Until the MFC answers, the row shows the configured label.
Each row shows the setpoint and the measured flow in separate columns. A measured flow shows the percent. Its tooltip gives the MFC reply status and the reply time. A flow controller that does not answer shows **No reply**. A channel that was not read yet shows —.
In `flow.gas_channels[]`, `readback` is `null` (not read yet), `measured` (the MFC answered), or `unverified` (the MFC did not answer, or no read since a stop). A measurement sets `actual_percent`, `controller_status`, and `measured_at` (Unix time). `mfc_gas_name` is the name from `RGN`. `target_percent` is the setpoint.
Each row shows the setpoint and the measured flow in sccm. The tooltip gives the percent of full scale. Enter the flow in sccm. **Send** converts it to percent of full scale for `set_gas_flow`, which takes `flow_percent`.
Each channel has `full_scale_sccm` and `full_scale_source`. `connect_flow` reads `RFS` from each MFC 1 time for each connection, with the same tries as the other reads. If the relay board did not answer, it does not read. After the first MFC that does not answer, the others are read at their first flow read. `full_scale_source` is `RFS` (read from the MFC) or `configured` (not read: 500, 100, and 500 sccm for units `7`, `8`, and `9`). `actual_sccm` and `target_sccm` are the percent × `full_scale_sccm` / `100`.
A setpoint above `0` % but below `2` % of full scale is refused with a message, as in the vendor software (CAP). This applies to `set_gas_flow`, sequence step gas, end gas, and the idle gas setting. `0` stops the gas. A gas plan saved before this rule is restored unchanged.
**Stop all gas** sends `POST /api/stop` `{"gas_channel": N}` for each channel. It stops all gas channels and does not require control.
**Close** on a gas row stops that channel and does not require control. It is sent 1 time. The result is confirmed, not confirmed, or unknown.
`set_gas_valve` with `open: true` sends full-scale flow (`100` %). `open: false` is the same as a stop of that channel.
A missing optional reply means unverified. It does not prove zero flow or a closed valve.
`flow.gas_box` shows whether the gas relay board replies. `state` is `unknown` (not checked), `answering`, or `silent`. `source` is `probe` or `valve`.
`connect_flow` and `probe_gas_box` send 1 Modbus FC01 read (coils 0 to 15) to the relay board. The read writes no coil, so it does not open a valve or change a flow. Each valve write also updates `gas_box` from its relay echo.
A working box sometimes loses 1 relay reply:
- When no byte comes back, the driver sends the same FC01 read or FC05 coil write 1 more time after `50` ms. FC05 sets an absolute coil state, so the second send cannot change more than the first. A partial or wrong reply is not sent again.
- When the echo of a valve write is lost 2 times, the service sends the FC01 read (2 tries). The box is `silent` only when that read gets no reply too. Otherwise `gas_box` stays `answering` with `source` `probe`, and the valve stays unverified.
- `flow.link_counts` counts the exchanges for each link (`mfc`, `relay`): `exchanges`, `tries` sent, and `lost` tries without a complete reply. The event **Gas line reply lost** records each relay exchange with a lost reply, and each MFC exchange in which a resend got the reply.
A silent box still receives and executes valve commands, but sends no reply. Only a power cycle of the gas box clears this state. The Console shows **Gas box silent: no relay echo. Power cycle the gas box.** A silent box does not lock the service and does not stop gas.
A transport or invalid-reply failure locks control. **Stop all gas** and `POST /api/stop` remain available.
A failed controller read in the 1 s poll locks control only when `3` polls in a row fail. While the furnace is locked, the poll still reads PV, SV, and run state.
After a gas channel gives no flow reply, the service does not read it again after each write. `inspect_gas_flow` reads it again.
Check physical flow and use independent isolation when required.

### MFC identity read

`read_mfc_identity` reads the full scale (`RFS`), serial number (`RSN`), and gas conversion factor (`RCF`) of each MFC. Add `channel_index` (`0` to `2`) to read 1 MFC only.
The command only reads. It does not need the control lease, heating, or a gas state. The gas box must be connected (`connect_flow`). The service runs it only on request, never in the poll.
Each read is sent 1 time and waits up to `1` s for a reply. All reads of 1 request stop after `6` s. A read that cannot start in that time shows `skipped`.
The command returns before the reads finish. The result shows in `last_command` and in the events. While 1 identity read runs, another request gets `409`. A locked service refuses the command.
The reads do not hold the operation lock or the lease lock, so a stop and a lease renewal do not wait for them. A gas write waits up to `1` s for the read on the bus.
The result is in `flow.gas_channels[].identity`: `full_scale_sccm`, `serial_number`, `gas_factor`, `read_at` (Unix time), and `reads`. Each item of `reads` has `reply` (`answered`, `silent`, `rejected`, `error`, or `skipped`), the raw reply `raw`, the status character `status`, and `data`.
`RFS` data is the full scale in sccm × `100` as up to 8 hexadecimal digits: `0000C350` is `500.00` sccm. `RCF` data is the gas factor × `1000` in hexadecimal: `03E0` is `0.992`. Data in another format gives `null`, and the Console shows the full scale as unknown.
An MFC does not answer a command that it does not support. A silent identity read does not change `flow.gas_box`. A new gas box connection clears `identity`.

### Raw MFC reads

`read_mfc_raw` sends a list of read commands to 1 MFC, to search the MFC command set for more read commands. Parameters: `channel_index` (`0` to `2`), `commands` (`1` to `700` items), `timeout` (`0.3` to `2` s, default `0.6`), and `attempts` (`1` or `2`, default `1`).
Each command must be `R` and 2 capital letters, without data. The service refuses these commands, which could mean reset, defaults, calibration, zero, or run: `RST`, `RES`, `RSE`, `RSS`, `REB`, `RBT`, `RDF`, `RDE`, `RCL`, `RCA`, `RZP`, `RZR`, `RZE`, and `RUN`. It never sends a write.
The command needs the control lease and a connected gas box. The service refuses it while a sequence runs or cools, while a gas target is above `0` %, or while a valve is open. The Console does not show it, and Agent Connect does not offer it.
An `RFR` control read goes before the first command, before every 20th command, and after the last command. The batch stops when a control read gets no answer, on a stop, when the lease is lost, on a new gas box connection, or when gas starts.
The command returns before the batch finishes. A batch of `700` commands at `0.6` s and 1 try lasts about 7 min. It runs outside the operation lock and the lease lock. Only 1 MFC read (raw or identity) runs at a time.
`flow.mfc_raw_read` shows the last batch: `state` (`running`, `done`, or `stopped`), `unit_id`, `requested`, `sent`, `stop_reason`, and `answered` (each reply that is not silent). The `MFC raw read` event has every reply and every control read. `last_command` is `failed` when the batch stopped early.

## Microscope recording

While you hold the microscope control lease, start recording on the microscope card of the same workspace. Or use **Record next furnace sequence** to arm recording of the next furnace sequence.
The microscope reads furnace state from `http://127.0.0.1:8769/`.
It does not acquire a furnace lease or change furnace outputs.
Arming requires fresh, healthy, idle furnace state and applies to one new sequence identity.
Missing furnace replies leave recording metadata blank and add an event. Capture continues until an explicit stop or another valid completion condition.

Recordings stay under `/var/lib/mg400/recordings/`. Finalized recordings include the timestamps CSV and a summary targeting 3 minutes. Shorter clips are not lengthened.
Cancelled or failed recordings retain local partial files without a promised summary.
See the [recording instructions](microscope.en.md#recording-and-furnace-sequences) for command receipts, cancellation, and chip-linked manifests.

## Client loss, recovery, and shutdown

| Condition | Behavior |
| --- | --- |
| A sequence loses its client | Continue its bounded steps and end-gas cooling plan |
| An open-ended setpoint loses its client | Start the configured orphan grace, then stop heat and apply idle gas |
| No client holds control | Stop is available. Other commands require control |
| Startup reads matching RUN or HOLD | Resume valid saved intent only when the target matches within `2` °C and live settings satisfy the caps |
| Startup reads unmatched RUN or HOLD | Attempt heat stop and idle gas, then lock until acknowledgement |
| Saved state has a fault or an interrupted command | Lock until acknowledgement, also when the controller shows STOP |
| Startup reads STOP and saved state is in end-gas cooling | Resume the end-gas plan without a gas command. The poll applies idle gas below the threshold or after the time limit |
| Startup reads STOP otherwise | Remain idle |
| SIGINT, SIGTERM, or SIGHUP | Attempt heat and gas stop independently, close transports, and exit |

Matching state requires the same furnace serial path, slave address, gas serial path, and gas map as when the state was saved. If you change these settings during heating, the next startup stops the outputs and locks.
The service writes `state.json` atomically at phase changes and every `60` s during a hold.
It preserves wall-clock hold and orphan times across restart.
State files and the persistent `.state.json.lock` use mode `0600`.
Do not remove a state or lock file to clear a fault.
An interrupted command or uncertain outcome requires inspection and acknowledgement.
When the furnace is locked, the card shows **Acknowledge fault…**. It requires furnace control and a confirmation in the page.
Select and confirm it only after you check the device and make sure that the controller shows STOP.
The `acknowledge` command takes no parameters and accepts only the current lease holder. It is a recovery command: you can send it also when the furnace is locked.
The service refuses acknowledgement with HTTP 409 until startup recovery completes. It also refuses with HTTP 409 unless the furnace is connected and reads STOP. While the controller link is lost, the refusal says `Controller link lost`.
A storage failure locks runtime control and still attempts independent output stops.
If all persistent writes and invalidation fail, the service cannot guarantee a durable fault record.

**Stop heat and gas** in the console, and `POST /api/stop` cancel remaining steps and attempt both output stops.
A confirmed response requires verified stopped heat and gas. Otherwise the response remains unconfirmed and `last_command.message` gives the reason.
While the service is locked, a stop always stays unconfirmed. The message then starts with `Output stop is unconfirmed because the service is locked after a fault`, gives the fault, and lists other problems after `Also:`. Acknowledge the fault after the controller shows STOP.
A gas channel is stopped when the gas relay echoes the valve close (`gas_valves[].verified`) and the zero setpoint is accepted (`target_percent` `0`, service not locked).
When the MFC answers the flow read after the stop (`readback` `measured`), the measured flow must be from `-2` % to `2` %. A closed MFC reads a small signed zero offset. A larger measured flow keeps the stop unconfirmed.
When the MFC does not answer, `readback` is `unverified` and `actual_percent` is `null`. This does not make a stop unconfirmed. `last_command.message` names these channels and gives each measured flow.
Without a gas controller, or without the relay echo, a stop remains unconfirmed. A missing echo does not show that the valve stayed open.
If a stop command fails on an open port, the service closes the port, opens it again, and sends the stop 1 more time. This covers a USB adapter reset. Automatic stops after a fault also do this.
If the stop still fails, the furnace stays locked and the service repeats the stop every 5 s until heat and gas stop, for example when a removed adapter returns. Acknowledgement ends the repeats.
A gas channel shows a target of 0 % only after the controller accepts the zero setpoint.
A stop that arrives while another stop runs waits for it and returns its result. It does not send the commands again.
If a stop arrives while a command waits for the lease or the operation lock, the service refuses the command with `409`. Send it again after the stop.
Stop is available regardless of lease ownership or expiry failure. The JSON, `X-MG400-Client`, and body-format checks still apply.

### Controller link

The service marks the controller link lost when one of these occurs:

- A controller read fails with a serial port error, for example `Input/output error`.
- The configured `/dev/serial/by-id/` path is absent, or it points to a different device node than the open port.
- Controller reads fail for `10` s.

While the link is lost, `connected` is `false`. `controller_link` shows `state` `lost`, the time `lost_at`, and the last `error`. PV, SV, and run state keep their last values. `sample_time` shows their time.
The furnace card shows **Controller link lost at HH:MM:SS** in place of **Connect furnace**.
A lost link does not change the fault rule. An unlocked service locks only after `3` failed polls, and then stops heat and gas as above.
While the service is locked and no stop repeat is pending, it opens the configured path again every `2` s when the path exists. This reopen only reads the controller. It sends no heat or gas command, and the lock stays.
After a successful reopen, `controller_link` shows `state` `connected`, the `device` node, and `restored_at`. The `connect` command reopens the path at once.
Acknowledge the fault only after the link is back and the controller reads STOP.

Before host maintenance, coordinate shutdown with all clients.
`labctl stop furnace` and `labctl restart furnace` refuse an active sequence or cooling gas plan.
They also refuse unavailable, malformed, disconnected, or locked live status. `all` and mixed target lists receive the same check before any service changes.
Use `--force` only after coordinating the interruption. It permits shutdown and requests heat and gas stop. Verify the stop result.
The status check is advisory: another client can start a sequence after the check and before systemd acts.
See [routine deployment commands](deploy.en.md#routine-commands).

## API and troubleshooting

The service provides only the [instrument contract](adr/0001-instrument-service-contract.en.md).
All routes use the same lifecycle, caps, and gas policy.
Mutations require JSON and `X-MG400-Client`.
All paths follow the configured base prefix.

| Route | Use |
| --- | --- |
| `GET /api/describe` | Command schemas and caps |
| `GET /api/state` | Furnace, sequence, and gas state |
| `GET /api/events` | Service events after sequence number `since` |
| `POST /api/heartbeat`, `POST /api/renew`, `POST /api/release` | Acquire, renew, or release the contract lease |
| `POST /api/command` | Submit `connect`, `connect_flow`, `apply_setpoint`, `set_sequence`, `start_sequence`, `set_gas_flow`, `set_gas_valve`, `inspect_gas_flow`, `probe_gas_box`, `read_mfc_identity`, `read_mfc_raw`, or `acknowledge` |
| `POST /api/stop` | Stop heat and gas, and cancel the sequence. With `gas_channel`, stop only that gas channel |

`POST /api/stop` accepts an optional `wait_s` from `0` to `15`. The furnace service repeats the stop until the stop is confirmed, the service locks, or `wait_s` ends. It returns `stop` and `state`.
With `gas_channel` (`0`, `1`, or `2`), `POST /api/stop` stops only that gas channel. Heat and the other gas channels do not change. `stop` is `confirmed` only when the relay echoes the valve close and the zero setpoint is accepted. A measured flow of that channel must be from `-2` % to `2` %. A flow that is not readable stays unverified and does not make the stop unconfirmed.

If connection fails, check the configured stable device paths and access permissions.
The furnace uses `9600` baud, `8` data bits, no parity, and `1` stop bit. Match its configured slave address. The driver supports the AI-808 and AI-518P controllers.
The gas line uses `9600` baud, `8` data bits, no parity, and `1` stop bit. The MFC addresses are `7`, `8`, and `9`. A Modbus relay at address `4` on the same line controls the gas solenoids.
On the bench gas box, unit `7` reports O2, unit `8` reports H2, and unit `9` reports Ar.
The service reads 2 MFC values. `RGN` returns the gas name, 1 time for each connection. `RFR` returns the flow. `RFS` returns the full scale, 1 time for each connection. `read_mfc_identity` sends `RFS`, `RSN`, and `RCF` only on request. The MFCs do not answer `RFK`, `RSR`, or `RGT`.
A reply is a status character, the data, and CR. Status `N` (normal), `Z` (zero calibration), and `A` (alarm) carry valid data. `E` and `X` are errors.
`RFR` data is signed 16-bit hexadecimal of percent × `100`: `FF92` is `-1.10` %.
The first MFC reply after relay (Modbus) traffic is often lost, and the resend gets the reply. The vendor software (CAP) has the same behavior and resends. Each try waits up to `150` ms for a reply:
- A read (`RGN`, `RFR`, `RFS`) is sent at most `8` times (`1.2` s).
- A setpoint (`SFR`) is sent until the MFC answers `OK`, at most `6` times (`0.9` s). The zero setpoint of a stop is sent at most `2` times, so the relay close that follows is not delayed. A channel whose MFC did not answer its last flow read gets 1 try.
- A complete reply ends the tries. A command is never sent again after an `NG` or another complete reply. A resend after a lost reply is safe: every command sent this way sets an absolute value or is a read.
- `gas_channels[].setpoint_verified` is `true` when the MFC answered `OK` to the last setpoint. A missing `OK` leaves the setpoint unconfirmed, not failed.
- Valve-mode commands (`SVC`, `SVO`, `SVN`) are sent 1 time without waiting for a reply, as before. Identity and raw reads keep their own timeouts.
The MFCs do not answer `RFX`, `RAS`, or `RER`.
If control is refused, check the lease holder, caps, and fault before retrying explicitly.
If a stop is unconfirmed, inspect the device and use physical protection. Do not treat a successful HTTP response as physical confirmation.
After a configuration error, the service exits with status `2` and systemd does not restart it.
Use `labctl logs furnace` to read errors and service events.
