[中文](README.md)

# Microscope motion controller v3

Author: Mark

This Uno R3 firmware uses an AS5600 encoder for objective positioning. Focus retains the pulse controller from [v2](../legacy-firmware/microscope-motion-v2/README.en.md). Arduino controls objective motion from measured motor-shaft rotations. The Console stores the human-recorded objective positions.

## Wiring

| Signal | Objective | Focus |
| --- | --- | --- |
| DIR | D8 | D11 |
| STEP | D9 | D12 |
| ENABLE | D10 | D13 |
| SLEEP | D6 | D7 |

Shared microstep pins remain MS1=D4, MS2=D3, MS3=D2. Connect AS5600 directly to A4/SDA and A5/SCL, with a common logic ground. The encoder must remain powered while the motors are released. I2C uses address `0x36`, 400 kHz, and a 1 ms transaction timeout. No multiplexer is required. Firmware makes no encoder configuration or OTP writes.

Conversion assumes 200 full motor steps and 4096 encoder counts per revolution. Positive encoder motion must match DIR HIGH. Define `OBJECTIVE_ENCODER_INVERT` at build time only if commissioning establishes opposite encoder direction. The optional focus home switch remains unconfigured and cannot use A4 or A5.

Both motors start disabled and asleep. ENABLE is active low. SLEEP is low during sleep. RESET must remain high during operation. Preserve the carrier wiring requirements from v2.

## Manual reference

1. Release both motors and manually align the 5x objective.
2. Send `OBJ ZERO` to establish 0 motor rotations. This command sends no pulses.
3. Manually align 10x, 20x, and 50x. Record each measured position through the Console.

The encoder tracks manual movement while motors are released. Targets use signed accumulated rotations. They do not wrap or select a circular shortcut. Motor-shaft feedback does not directly measure optical alignment or downstream mechanical slip.

Arduino restart clears the live reference. Return manually to 5x and zero again before using saved positions. An EEPROM journal supplies a different `boot` value after each restart. Each zero or loss of an established reference changes `revision`. The `referenced` field distinguishes a valid 5x reference from arbitrary startup counts. Reconnect and recovery never establish zero automatically. If EEPROM cannot commit the boot identity, zero is unavailable.

## Feedback and completion

The encoder is sampled every 4 ms. Failed reads retry on later samples. Reads can fail without stopping motion while the last good sample remains within 250 ms. A longer gap loses reference and stops objective pulses. Timer1 enforces this deadline even while foreground processing is delayed. Magnet faults stop objective motion after detection.

Objective commands are capped at 1 motor revolution per second. At this rate, 250 ms represents 0.25 revolution, below the 0.5 revolution unwrap boundary. Manual movement must also remain below 0.5 revolution between good samples. A single-turn sensor cannot detect arbitrary whole turns between observations or recover turns made while unpowered. Exactly 0.5 revolution between samples is ambiguous and loses reference.

The controller corrects measured position during a command. Completion requires 150 ms within native tolerance. Tolerance is `ceil(2048 / (200 * MICRO) + 2)` counts. It is 13 counts at full stepping, 4 at eighth stepping, and 3 at sixteenth stepping. No active position hold continues after completion. Holding current remains until release or idle sleep.

A stall requires at least 3 s without measured progress. Attempted travel must also reach the larger of 8 pulses or 0.05 revolution. Reverse motion, encoder failure, stall, and command timeout stop the operation and invalidate reference. Stop cancels the operation while preserving healthy encoder tracking. Failed or stopped operations never resume automatically.

## Focus and power

Timer1 schedules both motors at 20000 Hz. STEP remains high for 50 microseconds. Keep I2C and serial operations outside the interrupt. Do not add another Timer1 owner.

Focus retains signed pulse movement, speed from 1 through 10000 pulses per second, and acceleration of 2000 pulses per second squared. Focus disables after 30 s idle. Both axes sleep after 120 s idle. Status polling does not postpone release. Disabling or sleeping focus invalidates its counted reference. Objective encoder tracking continues after release.

`ENABLE` wakes an axis without movement. `DISABLE` stops pulses and removes holding current. `STOP` stops pulses and preserves enable state. These actions never resume canceled commands. `MICRO` affects both drivers and accepts 1, 2, 4, 8, or 16 while both axes are idle. Changing microstep invalidates the focus pulse reference.

## Serial interface

Use 115200 baud. End each ASCII command with a newline. Read each acknowledgement. Wait for measured objective completion before another objective move.

```text
VERSION
STATUS
OBJ DISABLE
FOCUS DISABLE
OBJ ZERO
MICRO 8
OBJ ENABLE
OBJ SPEED 400
OBJ GOTO 1.25
STOP ALL
```

Version is `VERSION microscope-axes 3.0.0`. `OBJ GOTO` accepts signed motor rotations. It rounds to the nearest encoder count, with half counts away from zero. The example acknowledgement is `OK OBJ GOTO COUNTS 5120`. Completion is `DONE OBJ COUNTS <measured_count>`. Acceptance alone does not establish arrival.

Existing `OBJ`, `FOCUS`, and `FOCUS_REF` status rows retain pulse units. The additional row supplies encoder evidence:

```text
OBJ_REF: boot=1 revision=1 referenced=1 counts=0 rotations=0.000000 target_counts=0 raw=1000 encoder=ok age_ms=0 fault=none tolerance_counts=4
```

Use `counts` as exact position. `rotations` is a decimal display value. Encoder health is `ok`, `offline`, `magnet`, or `untrusted`. Active faults report `ERR OBJ ENCODER`, `ERR OBJ MAGNET`, `ERR OBJ STALL`, `ERR OBJ DIRECTION`, or `ERR OBJ TIMEOUT`. `ERR OBJ POSITION_RANGE` stops motion before cumulative pulse evidence overflows. No completion follows a fault or Stop.

`OBJ MOVE` accepts signed pulses and converts them to a relative encoder target at the current microstep setting. It requires valid reference and completes from encoder feedback. Its legacy `DONE OBJ POS` reply reports attempted pulse position. Focus commands and pulse completion remain unchanged.

`OBJ ZERO` requires both motors released and idle. It also resets objective pulse evidence to zero. Its acknowledgement is `OK OBJ ZERO`. Read status for the resulting reference revision.

## Build and offline checks

```sh
arduino-cli compile --fqbn arduino:avr:uno firmware/microscope-motion-v3
uv run pytest -q tests/test_microscope_motion_v3.py tests/test_microscope_motion_v2.py tests/test_microscope_motors.py
```

Native tests compile the actual sketch with simulated encoder, EEPROM, GPIO, serial, and timer input. They require `g++`, or an executable in `MICROSCOPE_NATIVE_CXX` with JSON arguments in `MICROSCOPE_NATIVE_CXX_ARGS`. Tests cover manual turns, reference changes, missed steps, feedback gaps, faults, Stop, and focus behavior. They never open a serial device or flash hardware. Build checks do not establish physical alignment, current limits, or loaded motion performance.

Firmware upload is separate. Before an authorized upload, stop the microscope service and close serial monitors. Select the intended Uno and port. Keep the previous firmware available for recovery.
