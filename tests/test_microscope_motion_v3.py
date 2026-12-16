"""Run the real v3 firmware with virtual AS5600, GPIO, EEPROM, and Timer1."""

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

SKETCH = Path(__file__).resolve().parents[1] / "firmware/microscope-motion-v3"


@pytest.fixture(scope="module")
def firmware_v3(tmp_path_factory):
    compiler = os.environ.get("MICROSCOPE_NATIVE_CXX") or shutil.which("g++")
    assert compiler, "The offline firmware checks require a native C++ compiler"
    target = tmp_path_factory.mktemp("microscope-motion-v3") / "native.exe"
    subprocess.run(
        [
            compiler,
            *json.loads(os.environ.get("MICROSCOPE_NATIVE_CXX_ARGS", "[]")),
            "-std=c++11",
            "-Wall",
            "-Wextra",
            "-Werror",
            "-I",
            str(SKETCH / "tests"),
            str(SKETCH / "tests/native.cpp"),
            "-o",
            str(target),
        ],
        check=True,
        capture_output=True,
        text=True,
        timeout=180,
    )
    return target


def run(firmware_v3, commands):
    output = subprocess.run(
        [str(firmware_v3)],
        input="\n".join(commands) + "\n",
        check=True,
        text=True,
        capture_output=True,
        timeout=30,
    ).stdout
    return [line for line in output.splitlines() if line]


def reference(lines):
    line = next(line for line in reversed(lines) if line.startswith("OBJ_REF:"))
    return dict(field.split("=", 1) for field in line.split()[1:])


def test_boot_requires_explicit_released_zero_and_tracks_manual_turns(firmware_v3):
    lines = run(
        firmware_v3,
        ["VERSION", "OBJ ENABLE", "OBJ GOTO 1", "OBJ ZERO", "OBJ DISABLE", "OBJ ZERO"]
        + ["@manual 512"] * 20
        + ["STATUS", "@edges"],
    )
    assert "VERSION microscope-axes 3.0.0" in lines
    assert "ERR OBJ NOT_REFERENCED" in lines
    assert "ERR OBJ ZERO RELEASE_MOTORS" in lines
    assert "OK OBJ ZERO" in lines
    assert reference(lines)["counts"] == "10240"
    assert reference(lines)["referenced"] == "1"
    assert lines[-1] == "EDGES OBJ=0 FOCUS=0"


@pytest.mark.parametrize("target", [1.25, -1.25])
def test_nonwrap_targets_close_on_measured_encoder(firmware_v3, target):
    lines = run(
        firmware_v3,
        ["OBJ ZERO", "MICRO 8", "OBJ ENABLE", f"OBJ GOTO {target}", "@advance 10000000", "STATUS"],
    )
    expected = int(target * 4096)
    assert f"OK OBJ GOTO COUNTS {expected}" in lines
    assert any(line.startswith("DONE OBJ COUNTS ") for line in lines)
    state = reference(lines)
    assert abs(int(state["counts"]) - expected) <= int(state["tolerance_counts"])
    assert state["referenced"] == "1" and state["fault"] == "none"


def test_lost_steps_are_corrected_from_encoder_not_counted_completion(firmware_v3):
    lines = run(
        firmware_v3,
        [
            "OBJ ZERO",
            "MICRO 8",
            "@gain 0.6",
            "OBJ ENABLE",
            "OBJ GOTO 0.5",
            "@advance 10000000",
            "STATUS",
            "@edges",
        ],
    )
    assert any(line.startswith("DONE OBJ COUNTS ") for line in lines)
    assert abs(int(reference(lines)["counts"]) - 2048) <= 4
    assert int(lines[-1].split("OBJ=")[1].split()[0]) > 800


def test_glitch_retries_but_extended_outage_stops_and_requires_new_zero(firmware_v3):
    lines = run(
        firmware_v3,
        [
            "OBJ ZERO",
            "MICRO 8",
            "OBJ ENABLE",
            "OBJ GOTO 2",
            "@advance 100000",
            "@drop 1",
            "@advance 100000",
            "@drop 0",
            "@advance 100000",
            "STATUS",
            "@drop 1",
            "@advance 300000",
            "@edges",
            "@advance 500000",
            "@edges",
            "@drop 0",
            "@advance 10000",
            "STATUS",
            "OBJ GOTO 1",
            "OBJ DISABLE",
            "OBJ ZERO",
            "STATUS",
        ],
    )
    states = [reference([line]) for line in lines if line.startswith("OBJ_REF:")]
    assert states[1]["referenced"] == "1"
    assert "ERR OBJ ENCODER" in lines and "ERR OBJ NOT_REFERENCED" in lines
    edges = [line for line in lines if line.startswith("EDGES")]
    assert edges[0] == edges[1]
    assert states[2]["referenced"] == "0" and states[2]["revision"] == "2"
    assert states[-1]["referenced"] == "1" and states[-1]["revision"] == "3"


def test_blocked_foreground_cannot_continue_objective_without_feedback(firmware_v3):
    lines = run(
        firmware_v3,
        [
            "OBJ ZERO",
            "MICRO 8",
            "OBJ ENABLE",
            "OBJ GOTO 2",
            "@advance 100000",
            "@blocked 1000000",
            "@edges",
            "@advance 1000000",
            "@edges",
            "STATUS",
        ],
    )
    assert "ERR OBJ ENCODER" in lines
    edges = [line for line in lines if line.startswith("EDGES")]
    assert edges[0] == edges[1]
    assert reference(lines)["referenced"] == "0"


@pytest.mark.parametrize(
    "failure,error", [("@magnet 0", "MAGNET"), ("@stall 1", "STALL"), ("@gain -1", "DIRECTION")]
)
def test_native_faults_stop_without_done(firmware_v3, failure, error):
    lines = run(
        firmware_v3,
        [
            "OBJ ZERO",
            "MICRO 8",
            "OBJ ENABLE",
            failure,
            "OBJ GOTO 2",
            "@advance 5000000",
            "STATUS",
            "@edges",
            "@advance 1000000",
            "@edges",
        ],
    )
    assert f"ERR OBJ {error}" in lines or (error == "MAGNET" and "ERR OBJ ENCODER" in lines)
    assert not any(line.startswith("DONE OBJ") for line in lines)
    edges = [line for line in lines if line.startswith("EDGES")]
    assert edges[0] == edges[1]
    assert reference(lines)["referenced"] == "0"


def test_stop_preserves_reference_and_never_resumes(firmware_v3):
    lines = run(
        firmware_v3,
        [
            "OBJ ZERO",
            "MICRO 8",
            "OBJ ENABLE",
            "OBJ GOTO 2",
            "@advance 200000",
            "STOP ALL",
            "@edges",
            "@advance 2000000",
            "@edges",
            "STATUS",
        ],
    )
    edges = [line for line in lines if line.startswith("EDGES")]
    assert edges[0] == edges[1]
    assert not any(line.startswith("DONE OBJ") for line in lines)
    assert reference(lines)["referenced"] == "1"


def test_simulator_matches_firmware_turret_reference_refusals(firmware_v3):
    from microscope.sim import MicroscopeSimulator

    commands = ["OBJ ENABLE", "OBJ MOVE 4", "OBJ GOTO 1", "OBJ ZERO", "OBJ DISABLE", "OBJ ZERO"]
    commands += ["OBJ ENABLE", "OBJ MOVE 4"]
    replies = [
        line for line in run(firmware_v3, commands) if line.startswith(("OK OBJ", "ERR OBJ"))
    ]
    simulator = MicroscopeSimulator(firmware_version=3)
    simulated = [
        line
        for command in commands
        for line in simulator.command(command)
        if line.startswith(("OK OBJ", "ERR OBJ"))
    ]
    assert simulated == replies
    assert replies.count("ERR OBJ NOT_REFERENCED") == 2
    assert "ERR OBJ ZERO RELEASE_MOTORS" in replies and replies[-1] == "OK OBJ MOVE 4"


def test_reset_changes_boot_identity_and_does_not_reuse_zero(firmware_v3):
    lines = run(
        firmware_v3,
        ["OBJ ZERO", "@manual 1024", "STATUS", "@reboot", "STATUS", "OBJ ENABLE", "OBJ GOTO 1"],
    )
    states = [reference([line]) for line in lines if line.startswith("OBJ_REF:")]
    assert states[-1]["boot"] != states[0]["boot"]
    assert states[-1]["referenced"] == "0" and states[-1]["revision"] == "0"
    assert "ERR OBJ NOT_REFERENCED" in lines


def test_focus_timer_power_and_pulse_reference_remain_independent(firmware_v3):
    lines = run(
        firmware_v3,
        [
            "@drop 1",
            "FOCUS ENABLE",
            "FOCUS ZERO",
            "FOCUS LIMIT -100 100",
            "FOCUS MOVE -50",
            "@blocked 1000000",
            "@edges",
            "@advance 31000000",
            "STATUS",
        ],
    )
    assert "DONE FOCUS POS -50" in lines
    assert "EDGES OBJ=0 FOCUS=50" in lines
    assert any(line.startswith("FOCUS: enabled=0 moving=0") for line in lines)
    assert "FOCUS_REF: zeroed=0 limited=0 min=0 max=0 homing=0" in lines


def test_half_turn_is_ambiguous_and_requires_explicit_zero(firmware_v3):
    lines = run(firmware_v3, ["OBJ ZERO", "@manual 2048", "STATUS", "@manual 100", "STATUS"])
    state = reference(lines)
    assert state["referenced"] == "0" and state["encoder"] == "untrusted"
    assert state["revision"] == "2" and state["counts"] == "0"


def test_target_validation_and_signed_half_count_rounding(firmware_v3):
    lines = run(
        firmware_v3,
        [
            "OBJ ZERO",
            "OBJ ENABLE",
            "OBJ GOTO 1e20",
            "OBJ GOTO -1e20",
            "OBJ GOTO nan",
            "OBJ GOTO inf",
            "OBJ GOTO 1junk",
            "OBJ GOTO 0.0001220703125",
            "@advance 200000",
            "OBJ GOTO -0.0001220703125",
            "@advance 200000",
            "STATUS",
            "@edges",
        ],
    )
    assert lines.count("ERR OBJ TARGET_RANGE") == 2
    assert lines.count("ERR OBJ TARGET") == 3
    assert "OK OBJ GOTO COUNTS 1" in lines and "OK OBJ GOTO COUNTS -1" in lines
    assert reference(lines)["referenced"] == "1"
    assert lines[-1] == "EDGES OBJ=0 FOCUS=0"


def test_objective_speed_cap_preserves_feedback_grace_bound(firmware_v3):
    lines = run(
        firmware_v3,
        [
            "OBJ ZERO",
            "OBJ ENABLE",
            "OBJ SPEED 10000",
            "OBJ GOTO 4",
            "@advance 2000000",
            "STOP OBJ",
            "@intervals OBJ",
            "STATUS",
        ],
    )
    intervals = next(line for line in lines if line.startswith("INTERVALS")).split()[1:]
    assert min(map(int, intervals)) >= 5000  # 200 full steps/s is 1 motor rotation/s.
    assert reference(lines)["referenced"] == "1"


@pytest.mark.parametrize("counts", [-1000000000, -16777217, 16777217, 999999999, 1000000000])
def test_decimal_targets_preserve_exact_counts_beyond_float_precision(firmware_v3, counts):
    lines = run(
        firmware_v3,
        ["OBJ ZERO", "OBJ ENABLE", f"OBJ GOTO {counts / 4096:.12g}", "STOP OBJ"],
    )
    assert f"OK OBJ GOTO COUNTS {counts}" in lines


def test_objective_remains_moving_with_zero_remaining_during_measured_settle(firmware_v3):
    lines = run(
        firmware_v3,
        [
            "OBJ ZERO",
            "OBJ ENABLE",
            "OBJ GOTO 0",
            "@advance 100000",
            "STATUS",
            "@advance 100000",
            "STATUS",
            "@edges",
        ],
    )
    assert (
        "OBJ: enabled=1 moving=1 speed=400 remaining=0 pos=0 sleeping=0 acceleration=2000" in lines
    )
    assert "DONE OBJ COUNTS 0" in lines
    assert lines.index("DONE OBJ COUNTS 0") > lines.index(
        "OBJ: enabled=1 moving=1 speed=400 remaining=0 pos=0 sleeping=0 acceleration=2000"
    )
    assert lines[-1] == "EDGES OBJ=0 FOCUS=0"


def test_objective_pulse_evidence_does_not_overflow(firmware_v3):
    lines = run(
        firmware_v3,
        [
            "OBJ ZERO",
            "OBJ ENABLE",
            "@objective_pulses 2147483647",
            "OBJ GOTO 1",
            "@advance 100000",
            "STATUS",
            "@edges",
            "OBJ DISABLE",
            "OBJ ZERO",
            "STATUS",
        ],
    )
    assert "ERR OBJ POSITION_RANGE" in lines
    assert "EDGES OBJ=0 FOCUS=0" in lines
    assert reference(lines)["referenced"] == "1" and reference(lines)["fault"] == "none"
