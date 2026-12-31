"""One labctl call -> one answer in the tools' common form (tools/answer.py).

    python3 -m tools.console furnace state
    python3 -m tools.console furnace sequence plan.json --start
    python3 -m tools.console --dry-run furnace gas 0 10            print the command, send nothing
    python3 -m tools.console --sim furnace state                   the simulated Console on port 18772

Run it from the agent's folder (agents/furnace/). The arguments are labctl's own (docs/agent-cli.en.md) and go to
the installed Console as they are: ``sudo -n labctl ... --session furnace-agent-USER``. With ``--url`` (or
``--sim``, which is ``--url http://127.0.0.1:18772/lab/``) they go to a simulated Console through the labctl of
this checkout, without sudo.

- The session has the user's name in it: calls with the same session share control of the devices. Set
  QUMUS_FURNACE_SESSION to use another name, for example for a second agent of the same user.
- QUMUS_FURNACE_LABCTL names another labctl command.
- One call sends one command, once. Nothing is retried.
- A sequence file, or the picture of a new search image profile, is read here and handed to labctl on its
  standard input: the installed labctl runs as the service user, which cannot read files in a home folder.
- The tool adds no limits of its own. Caps, leases, locks, the collision check and the stops are the Console's.

The verdict:

    confirmed    labctl answered ok and a reading in its answer shows the aim (named in ``evidence``)
    unconfirmed  ok or accepted, but nothing read back shows it (gas ``unverified``, suction); see ``check``
    refused      a cap, a lease, a lock or the collision check said no; nothing reached the instrument
    failed       a reading shows the aim was not reached
    error        the outcome is unknown (time-out, lost reply, no answer): read the state before anything else

Only /usr/bin/python3 and the standard library, like labctl itself.
"""

from __future__ import annotations

import getpass
import json
import os
import shlex
import subprocess
import sys
import time
import urllib.parse
from pathlib import Path

from .answer import answer

STATION = Path(__file__).resolve().parent.parent
CHECKOUT = STATION.parents[1]  # the Console's code, for the simulator


def session_name(environ) -> str:
    return environ.get("QUMUS_FURNACE_SESSION") or f"furnace-agent-{getpass.getuser()}"


SESSION = session_name(os.environ)
SIM_URL = "http://127.0.0.1:18772/lab/"
ME = "python3 -m tools.console"

DEVICES = ("robot", "stage", "furnace", "microscope", "vision", "thermal")
GROUPS = (*DEVICES, "camera", "all", "do", "chip", "search", "transfer")
#: ports of the installed Console and its services on this host: a --url that names one is not a simulator
INSTALLED_PORTS = frozenset({80, 443, 8080, 8081, 8082, *range(8760, 8800)})
UNKNOWN = frozenset({"unknown", "timeout", "unreachable", "interrupted"})

READ_VERBS = {"state", "describe", "wait"}
ALL_READS = {"state", "events", "history", "session"}
STOP_VERBS = {"stop", "gas-off"}
#: labctl options that take a value (so the value is not mistaken for the verb or a parameter)
VALUE_OPTIONS = {
    "--url",
    "--session",
    "--timeout",
    "--speed",
    "--ramp",
    "--out",
    "--mode",
    "--name",
    "--since",
    "--device",
    "--from",
    "--to",
    "--reference",
    "--lens",
    "--movement",
    "--image",
    "--panel",
    "--target",
    "--exclude",
}
#: how long labctl itself can wait in the groups that run more than one device command (s)
LONG_WAITS = {"do": 1800.0, "search": 12000.0, "transfer": 700.0}


class NotSent(Exception):
    """The call is not ours to make; nothing was sent."""


def _words(args: list[str]) -> list[str]:
    """The positional words of a labctl call: options and their values left out."""
    out, skip = [], False
    for a in args:
        if skip:
            skip = False
        elif a in VALUE_OPTIONS:
            skip = True
        elif not a.startswith("--"):
            out.append(a)
    return out


def _option(args: list[str], name: str) -> str | None:
    for i, a in enumerate(args):
        if a == name and i + 1 < len(args):
            return args[i + 1]
        if a.startswith(name + "="):
            return a.split("=", 1)[1]
    return None


def classify(args: list[str]) -> str:
    """read / control (take, release) / stop / act. Raises NotSent for what this tool does not wrap."""
    words = _words(args)
    if not words or words[0] not in GROUPS:
        raise NotSent(
            f"'{words[0] if words else ''}' is not one of labctl's device groups ({', '.join(GROUPS)}); "
            "this tool wraps those only (they answer with one JSON object)"
        )
    if _option(args, "--session") is not None:
        raise NotSent(f"the session is fixed ({SESSION}); leave --session out")
    group, verb = words[0], (words[1] if len(words) > 1 else "")
    if verb in STOP_VERBS:
        return "stop"
    if group == "all":
        return "read" if verb in ALL_READS else "control"  # all release
    if (
        group == "camera"
        or (group, verb) in (("microscope", "frame"), ("search", "report"))
        or verb in READ_VERBS
    ):
        return "read"
    if verb in ("take", "release"):
        return "control"
    return "act"


def simulator_url(args: list[str]) -> str | None:
    """The --url of the call, checked: it must name a simulated Console on this host."""
    url = _option(args, "--url")
    if url is None:
        return None
    u = urllib.parse.urlsplit(url)
    if u.hostname not in ("127.0.0.1", "localhost") or u.port is None or u.port in INSTALLED_PORTS:
        raise NotSent(
            f"--url is for a simulated Console on this host (for example {SIM_URL}); the installed "
            "Console is addressed without --url"
        )
    return url


def build(args: list[str], kind: str) -> tuple[list[str], bytes | None]:
    """The command line for one call, and what goes to its standard input (a sequence file's content)."""
    args, stdin = list(args), None
    words = _words(args)
    if words[:2] == ["furnace", "sequence"] and len(words) > 2 and words[2] != "-":
        path = Path(words[2])
        try:
            stdin = path.read_bytes()
            json.loads(stdin)
        except (OSError, ValueError) as exc:
            raise NotSent(f"the sequence file {path} cannot be used: {exc}") from exc
        args[args.index(words[2])] = "-"
    picture = _option(args, "--image") if words[:2] == ["search", "reference"] else None
    if (
        picture
        and picture != "-"
        and args.count("--image") == 1
        and picture.partition("=")[0] not in ("5x", "20x", "50x")
    ):
        try:
            stdin = Path(picture).read_bytes()
        except OSError as exc:
            raise NotSent(f"the picture {picture} cannot be read: {exc}") from exc
        args[args.index("--image") + 1] = "-"
    session = (
        [] if kind == "stop" else ["--session", SESSION]
    )  # a stop needs no control and no session
    if simulator_url(args) is None:
        prefix = shlex.split(os.environ.get("QUMUS_FURNACE_LABCTL") or "sudo -n labctl")
    else:
        local = CHECKOUT / ".venv" / "bin" / "labctl"
        prefix = (
            [str(local)] if local.is_file() else ["uv", "run", "--project", str(CHECKOUT), "labctl"]
        )
    return [*prefix, *args, *session], stdin


def wait_limit(args: list[str]) -> float:
    """How long this tool waits for labctl: longer than labctl's own time-out, so labctl ends by itself. A
    labctl that is cut off while it waits sends a stop to its device."""
    own = _option(args, "--timeout")
    try:
        own_s = float(own) if own is not None else LONG_WAITS.get(_words(args)[0], 300.0)
    except ValueError:
        own_s = 300.0
    return own_s + 90.0


def labctl(args: list[str], kind: str | None = None) -> tuple[int, dict | None, str, list[str]]:
    """Run one labctl call. Returns (exit code, its JSON answer or None, the end of its stderr, the command)."""
    kind = kind or classify(args)
    cmd, stdin = build(args, kind)
    try:
        p = subprocess.run(
            cmd, input=stdin, capture_output=True, timeout=wait_limit(args), check=False
        )
    except subprocess.TimeoutExpired:
        return 3, None, "this tool's own time-out passed before labctl answered", cmd
    except OSError as exc:
        return 127, None, f"{cmd[0]} could not be started: {exc}", cmd
    data = None
    for line in reversed(p.stdout.decode("utf-8", "replace").splitlines()):
        line = line.strip()
        if line.startswith("{"):
            try:
                data = json.loads(line)
                break
            except ValueError:
                continue
    return (
        p.returncode,
        data if isinstance(data, dict) else None,
        p.stderr.decode("utf-8", "replace")[-600:],
        cmd,
    )


# ------------------------------------------------------------------------------------------------- readings
def furnace_line(state: dict) -> str:
    """The furnace in one line. PV is the measured temperature, SV the active setpoint: two different numbers."""
    seq = state.get("sequence") or {}
    steps = seq.get("steps") or []
    parts = [
        f"PV {state.get('pv_c')} C",
        f"SV {state.get('sv') if state.get('sv') is not None else 'none'}",
        f"run_state {state.get('run_state')}",
        f"sequence {seq.get('phase')}",
    ]
    if seq.get("current_index") is not None and steps:
        parts.append(f"step {seq['current_index'] + 1} of {len(steps)}")
    if seq.get("hold_remaining_seconds") is not None:
        parts.append(f"hold left {round(seq['hold_remaining_seconds'])} s")
    if (seq.get("warning") or {}).get("code"):
        parts.append(f"warning {seq['warning']['code']}")
    link = (state.get("controller_link") or {}).get("state")
    parts.append(f"link {link}" if state.get("connected") else f"NOT connected (link {link})")
    if state.get("fault"):
        parts.append(f"FAULT {json.dumps(state['fault'], ensure_ascii=False)[:160]}")
    if state.get("locked"):
        parts.append("LOCKED")
    gas = [
        f"gas {c.get('channel_number')} {c.get('mfc_gas_name') or c.get('gas_name')}: target "
        f"{c.get('target_percent')} %, flow {c.get('actual_percent')} % ({c.get('readback') or 'not read'})"
        for c in (state.get("flow") or {}).get("gas_channels") or []
        if c.get("target_percent")
    ]
    if state.get("sample_time") and state.get("ts_unix"):
        parts.append(f"sample {max(0.0, state['ts_unix'] - state['sample_time']):.0f} s old")
    return ", ".join(parts + gas)


def device_line(name: str, state: dict) -> str:
    if not isinstance(state, dict) or "error" in state and len(state) == 1:
        return (
            f"{name}: no state ({(state or {}).get('error') if isinstance(state, dict) else state})"
        )
    if name == "furnace":
        return "furnace: " + furnace_line(state)
    parts = ["connected" if state.get("connected") else "NOT connected"]
    if name == "robot":
        parts += [
            f"enabled {state.get('enabled')}",
            f"pose {state.get('actual')}",
            f"vacuum {state.get('vacuum')}",
            f"alarms {state.get('alarms')}",
        ]
    elif name == "stage":
        parts += [
            f"{m.get('id')} {m.get('position_rotations')} rot ({m.get('calibration')})"
            for m in state.get("motors") or []
        ]
    elif name == "thermal":
        parts += [f"{state.get('state')}", f"frame {state.get('frame_age_s')} s old"]
    if state.get("busy"):
        parts.append("busy")
    if state.get("fault"):
        parts.append(f"FAULT {json.dumps(state['fault'], ensure_ascii=False)[:160]}")
    if state.get("locked"):
        parts.append("LOCKED")
    return f"{name}: " + ", ".join(str(p) for p in parts)


def search_line(step: dict) -> str:
    """One step of a feature search in one line."""
    lens = step.get("lens")
    if step.get("step") == "focus":
        return f"{lens}: lens set and focused in {step.get('seconds')} s"
    if step.get("step") == "offset":
        return f"{lens}: move to the lower lens's target with the lens offset {step.get('status')}"
    found = "found and centred" if step.get("found") else "NOT found"
    return (
        f"{lens} {step.get('method')}: {found}, score {step.get('score')} (threshold {step.get('threshold')}), "
        f"{step.get('views')} pictures, {step.get('seconds')} s, search {step.get('status')}"
    )


def _number(text: str) -> float | None:
    try:
        return float(text)
    except (TypeError, ValueError):
        return None


def _params(words: list[str]) -> dict:
    """NAME=VALUE words of a `call`, read as labctl reads them (JSON when it parses)."""
    out = {}
    for w in words:
        if "=" in w:
            k, v = w.split("=", 1)
            try:
                out[k] = json.loads(v)
            except ValueError:
                out[k] = v
    return out


def readback(args: list[str], data: dict, sent: dict | None) -> dict:
    """What the state in labctl's answer shows about an accepted command: verdict, evidence, check, note."""
    words = _words(args)
    group, verb = words[0], words[1]
    action = data.get("action") or verb
    state = data.get("state") or {}
    params = _params(words[3:]) if verb == "call" else {}
    see = f"{ME} {group} state"
    if group == "vision":  # a look: the result is the reading
        last = state.get("last_command") or data.get("last_command") or {}
        return {
            "verdict": "confirmed",
            "evidence": f"vision command {last.get('id')} ended {last.get('result')}; "
            "the result is in output.state.last_command.output",
        }
    if group == "search":
        if verb == "reference":
            return {
                "verdict": "confirmed",
                "evidence": f"image profile {data.get('name')!r} saved with "
                f"{', '.join(data.get('lenses') or {})}",
                "note": "look at the crops: the search uses them as they are",
            }
        steps = [search_line(s) for s in data.get("steps") or []]
        if data.get("found") or (verb in ("offset", "focus") and steps):
            return {"verdict": "confirmed", "evidence": steps}
    if group == "transfer" and data.get("position_rotations"):
        return {
            "verdict": "confirmed",
            "evidence": f"the move ended and the encoders read {data['position_rotations']}",
        }
    if group == "furnace":
        seq, flow = state.get("sequence") or {}, state.get("flow") or {}
        if action == "start_sequence":
            if seq.get("phase") in ("ramping", "holding", "cooling", "complete"):
                return {
                    "verdict": "confirmed",
                    "evidence": "furnace: " + furnace_line(state),
                    "note": "this confirms that the sequence started, not that it ran: follow sequence.phase "
                    "(python3 -m tools.wait --until complete)",
                }
            return {
                "verdict": "unconfirmed",
                "check": see,
                "reason": f"labctl answered ok but sequence.phase reads {seq.get('phase')}",
            }
        if action == "set_sequence":
            want = (sent or {}).get("steps")
            if want is not None and len(seq.get("steps") or []) == len(want):
                return {
                    "verdict": "confirmed",
                    "evidence": f"the stored sequence has {len(want)} step(s): "
                    f"{json.dumps(seq.get('steps'))[:300]}",
                    "note": "stored, not started",
                }
            return {
                "verdict": "unconfirmed",
                "check": see,
                "reason": "the stored sequence was not read back",
            }
        if action == "apply_setpoint":
            want = (
                _number(words[2])
                if verb == "setpoint" and len(words) > 2
                else params.get("temperature_c")
            )
            got = state.get("target_c")
            if want is not None and got is not None and abs(float(got) - float(want)) <= 0.5:
                return {
                    "verdict": "confirmed",
                    "evidence": f"target_c {got}, run_state {state.get('run_state')}, PV "
                    f"{state.get('pv_c')} C",
                    "note": "the setpoint was taken; the temperature is reached when PV says so",
                }
            return {"verdict": "unconfirmed", "check": see, "reason": f"target_c reads {got}"}
        if action in ("set_gas_flow", "set_gas_valve", "inspect_gas_flow"):
            index = (
                int(words[2])
                if verb in ("gas", "valve") and len(words) > 2
                else params.get("channel_index")
            )
            ch = next(
                (c for c in flow.get("gas_channels") or [] if c.get("channel_index") == index), {}
            )
            valve = next(
                (v for v in flow.get("gas_valves") or [] if v.get("channel_index") == index), {}
            )
            name = f"Gas {ch.get('channel_number', '?')} ({ch.get('mfc_gas_name') or ch.get('gas_name')})"
            inspect = f"{ME} furnace call inspect_gas_flow channel_index={index}"
            if action == "set_gas_valve":
                want = (
                    (words[3] == "open")
                    if verb == "valve" and len(words) > 3
                    else params.get("open")
                )
                if valve.get("verified") and valve.get("open") is want:
                    return {
                        "verdict": "confirmed",
                        "evidence": f"{name}: the relay echoed valve open={want}",
                        "note": "the relay switched; the flow is a separate reading",
                        "check": inspect,
                    }
                return {
                    "verdict": "unconfirmed",
                    "check": inspect,
                    "reason": f"{name}: no relay echo of the valve "
                    f"(open reads {valve.get('open')}, verified {valve.get('verified')})",
                }
            if ch.get("readback") != "measured" or ch.get("actual_percent") is None:
                return {
                    "verdict": "unconfirmed",
                    "check": inspect,
                    "reason": f"{name}: the flow controller gave no flow reading (readback "
                    f"{ch.get('readback')}); that does not mean the flow is zero",
                }
            got, target = float(ch["actual_percent"]), ch.get("target_percent")
            line = (
                f"{name}: measured {got} % of full scale ({ch.get('actual_sccm')} sccm), target {target} %, "
                f"MFC status {ch.get('controller_status')}"
            )
            if action == "inspect_gas_flow":
                return {"verdict": "confirmed", "evidence": line}
            want = (
                _number(words[3])
                if verb == "gas" and len(words) > 3
                else params.get("flow_percent")
            )
            if want is not None and abs(got - float(want)) <= max(2.0, 0.1 * float(want)):
                return {"verdict": "confirmed", "evidence": line}
            return {
                "verdict": "unconfirmed",
                "check": inspect,
                "reason": line + ": not at the setpoint yet (a flow takes seconds to settle)",
            }
        if action == "connect":
            ok = state.get("connected") is True
            return {
                "verdict": "confirmed" if ok else "unconfirmed",
                "evidence": "furnace: " + furnace_line(state),
            }
        if action in ("connect_flow", "probe_gas_box"):
            box = (flow.get("gas_box") or {}).get("state")
            if flow.get("connected") and box == "answering":
                return {
                    "verdict": "confirmed",
                    "evidence": f"gas port connected, relay board {box}",
                }
            return {
                "verdict": "unconfirmed",
                "check": see,
                "reason": f"gas port connected {flow.get('connected')}, relay board {box}",
            }
    if group == "robot":
        if action == "execute" and verb == "move" and "--relative" not in args:
            want, got = [_number(w) for w in words[2:6]], state.get("actual")
            if (
                isinstance(got, list)
                and len(got) == 4
                and None not in got
                and None not in want
                and all(abs(float(g) - w) <= 0.5 for g, w in zip(got, want, strict=True))
            ):
                return {
                    "verdict": "confirmed",
                    "evidence": f"the robot reports its flange at {got}",
                }
            return {
                "verdict": "unconfirmed",
                "check": see,
                "reason": f"the robot reports its flange at {got}",
            }
        if action in ("enable", "disable"):
            if state.get("enabled") is (action == "enable"):
                return {
                    "verdict": "confirmed",
                    "evidence": f"robot enabled reads {state.get('enabled')}",
                }
        if action == "vacuum":
            return {
                "verdict": "unconfirmed",
                "check": see + " (vacuum, pressure), or a picture",
                "reason": f"the valve was switched (vacuum {state.get('vacuum')}, line pressure "
                f"{state.get('pressure')}); whether a chip is held is not measured here",
            }
    if group == "microscope" and (verb == "objective" or action == "select_objective"):
        want = (
            _number(words[2])
            if verb == "objective" and len(words) > 2
            else params.get("objective_id")
        )
        want = int(want) if isinstance(want, (int, float)) else None
        turret = state.get("turret_encoder") or {}
        got, at, to = (
            state.get("objective_id"),
            turret.get("position_rotations"),
            turret.get("target_rotations"),
        )
        where = f"the turret reads lens {got} at {at} rot (target {to}), healthy {turret.get('healthy')}, moving {turret.get('moving')}"
        if (
            want is not None
            and got == want
            and turret.get("healthy") is not False
            and not turret.get("moving")
            and not state.get("fault")
        ):
            return {"verdict": "confirmed", "evidence": where}
        return {
            "verdict": "unconfirmed",
            "check": see,
            "reason": f"lens {want} was asked for; {where}",
        }
    if group == "stage" and action in ("move", "move_to_position"):
        motor = next(
            (
                m
                for m in state.get("motors") or []
                if m.get("id") == (words[2] if len(words) > 2 else None)
            ),
            {},
        )
        want = _number(words[3]) if verb == "goto" and len(words) > 3 else None
        got = motor.get("position_rotations")
        if (
            want is not None
            and got is not None
            and abs(float(got) - want)
            <= max(0.002, float(motor.get("position_tolerance_rotations") or 0))
        ):
            return {
                "verdict": "confirmed",
                "evidence": f"stage {motor.get('id')} encoder reads {got} rot (wanted {want})",
            }
        return {
            "verdict": "unconfirmed",
            "check": see,
            "reason": f"stage {motor.get('id')} reads {got} rot; a relative move has no target to compare",
        }
    return {
        "verdict": "unconfirmed",
        "check": see,
        "reason": "labctl answered ok; this tool knows no reading that shows the aim was reached",
    }


def judge(
    args: list[str], kind: str, rc: int, data: dict | None, err: str, sent: dict | None = None
) -> dict:
    """labctl's answer in the tools' common form."""
    did = "labctl " + " ".join(args)
    words = _words(args)
    group = words[0]
    see = f"{ME} {'all' if group in ('all', 'do', 'chip', 'camera', 'transfer') else group} state"
    if data is None:
        return answer(
            "error",
            did,
            check=f"read the state first: {see}",
            exit_code=rc,
            reason=f"labctl gave no JSON answer (exit {rc}). {err.strip()}".strip(),
        )
    error = data.get("error") or {}
    code, outcome, message = (
        error.get("code"),
        data.get("outcome"),
        error.get("message") or data.get("message"),
    )
    extra = {"output": data, **({"hint": data["hint"]} if data.get("hint") else {})}
    if kind == "stop":
        results = {str(k): v for k, v in (data.get("results") or {}).items()}
        got = set(results.values())
        lines = [f"{k}: {v}" for k, v in results.items()]
        if not results or got & {"unreachable"}:
            return answer(
                "error",
                did,
                evidence=lines,
                check=f"read the state: {see}; if heat or motion goes on, use the physical stop",
                reason=message or "the stop did not reach every device",
                **extra,
            )
        if got <= {"confirmed", "not-configured"} and "confirmed" in got:
            note = "the service read back the stop"
            if data.get("kind") == "heat":
                note += ": heat and gas are off. The furnace cools by itself and PV stays high for a long time"
            return answer("confirmed", did, evidence=lines, note=note, **extra)
        if got == {"not-configured"}:
            return answer(
                "unconfirmed",
                did,
                evidence=lines,
                check=see,
                **extra,
                reason="none of these devices is configured on this Console: nothing was stopped",
            )
        return answer(
            "unconfirmed",
            did,
            evidence=lines,
            check=f"{see}; do not take the stop as done",
            **extra,
            reason=message or "a stop was sent but not read back",
        )
    if rc in (3, 130) or outcome in ("unknown", "interrupted") or code in UNKNOWN:
        return answer(
            "error",
            did,
            check=f"read the state first ({see}); do not send the command again without that check",
            reason=message or f"outcome {outcome}, exit {rc}",
            exit_code=rc,
            **extra,
        )
    if not data.get("ok"):
        verdict = "failed" if outcome in ("failed", "stopped") else "refused"
        return answer(
            verdict,
            did,
            reason=f"{code or outcome}: {message}",
            exit_code=rc,
            **extra,
            **({"check": see} if verdict == "failed" else {}),
        )
    if kind == "read":
        if words[:2] == ["all", "state"]:
            evidence = [device_line(n, s) for n, s in (data.get("devices") or {}).items()]
        elif len(words) > 1 and words[1] == "state" and group in DEVICES:
            evidence = [
                device_line(group, data.get("state") or {}),
                f"control: {data.get('holder') or 'free'}"
                + (" (this session)" if data.get("mine") else ""),
            ]
        elif words[:2] == ["search", "state"]:
            evidence = [search_line(run) for run in (data.get("runs") or {}).values()] or [
                "no saved search"
            ]
        elif data.get("path") or data.get("file"):
            evidence = [f"saved {data.get('path') or data.get('file')}"]
        else:
            evidence = [f"labctl answered at {time.strftime('%Y-%m-%d %H:%M:%S')}"]
        return answer("confirmed", did, evidence=evidence, **extra)
    if kind == "control":
        control = data.get("control") or {}
        if len(words) > 1 and words[1] == "take":
            if control.get("mine") and control.get("state") == "held":
                return answer(
                    "confirmed",
                    did,
                    evidence=f"{group} is held by {control.get('holder')}; idle time left "
                    f"{control.get('idle_left_s')} s",
                    **extra,
                )
            return answer("unconfirmed", did, check=see, reason=f"control reads {control}", **extra)
        released = data.get("result") == "released" or (
            bool(data.get("results")) and all(v == "released" for v in data["results"].values())
        )
        if released or (group == "all" and data.get("results") == {}):
            return answer(
                "confirmed",
                did,
                evidence=f"released: {data.get('results') or data.get('result')}",
                **extra,
            )
        return answer(
            "unconfirmed",
            did,
            check=see,
            reason=f"release reads {data.get('result') or data.get('results')}",
            **extra,
        )
    if outcome == "accepted":
        return answer(
            "unconfirmed",
            did,
            check=f"{ME} {group} wait {data.get('command_id') or ''}".strip(),
            **extra,
            reason="the Console accepted the command; its result was not waited for",
        )
    if group == "do":
        steps = [f"{s.get('skill')}: {s.get('status')}" for s in data.get("steps") or []]
        return answer(
            "unconfirmed",
            did,
            evidence=[f"run {data.get('run_id')} {data.get('status')}", *steps],
            check=see,
            reason="the run completed; what its steps reached is in their results, not checked here",
            **extra,
        )
    r = readback(args, data, sent)
    return answer(
        r.pop("verdict"),
        did,
        evidence=r.pop("evidence", None),
        check=r.pop("check", None),
        **r,
        **extra,
    )


def call(args: list[str], dry_run: bool = False) -> dict:
    """One labctl call, answered in the tools' common form."""
    did = "labctl " + " ".join(args)
    try:
        kind = classify(args)
        cmd, stdin = build(args, kind)
    except NotSent as exc:
        return answer("refused", did, reason=f"{exc}. Nothing was sent.")
    sent = None
    if stdin is not None and args[0] == "furnace":
        sent = json.loads(stdin)
    where = (
        "the simulated Console"
        if _option(args, "--url")
        else "the installed Console (real instruments)"
    )
    if dry_run:
        return answer(
            "refused",
            "dry run of: " + did,
            dry_run=True,
            kind=kind,
            to=where,
            command=" ".join(shlex.quote(c) for c in cmd),
            **({"sequence": sent} if sent else {}),
            reason="dry run: nothing was sent",
        )
    rc, data, err, _ = labctl(args, kind)
    out = judge(args, kind, rc, data, err, sent)
    out["kind"], out["to"] = kind, where
    if sent is not None:
        out["sequence"] = sent
    return out


def main(argv: list[str]) -> int:
    args, dry_run, sim = list(argv), False, os.environ.get("QUMUS2_FURNACE_SIM") == "1"
    while args and args[0] in ("--dry-run", "--sim"):
        if args.pop(0) == "--dry-run":
            dry_run = True
        else:
            sim = True
    if sim and not _option(args, "--url"):  # QUMUS2_FURNACE_SIM=1, or --sim was given
        args += ["--url", SIM_URL]
    if not args or args[0] in ("-h", "--help"):
        print(__doc__)
        return 2
    out = call(args, dry_run)
    print(json.dumps(out, ensure_ascii=False, indent=1))
    return 0 if out.get("dry_run") or out["verdict"] in ("confirmed", "unconfirmed") else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
