"""Shared steps of the bench entrypoints in this folder.

Author: Mark.

The entrypoints run as root from the deployed checkout, for example
``sudo -n /opt/mg400/scripts/bench/status.py``. They use only the standard library and
/usr/bin/python3, like ``deploy/labctl``. They operate devices only through ``labctl`` and
the existing services. They read the furnace state API for deploy checks, as the
``labctl restart furnace`` guard does.

Output: each command that a script runs is printed as ``> COMMAND``. The last stdout line
is 1 JSON object with ``ok``, ``outcome`` and ``result_dir``. Every call and its raw
output also go to ``calls.jsonl`` in the result folder.

Exit codes: 0 ok, 1 refused (a check failed and nothing changed, or a read failed),
2 usage, 3 stopped by a watchdog with the safe state verified, 4 safe state or
deployment not verified: a person must check the equipment.
"""

import argparse
import datetime
import json
import math
import os
import re
import shlex
import signal
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path
from zoneinfo import ZoneInfo

LABCTL = "/usr/local/bin/labctl"
CHECKOUT = Path("/opt/mg400")
WORK_ROOT = Path("/home/olares/console-work/mark")
MARK_LOG_DIR = Path("/home/olares")
FURNACE_STATE_URL = "http://127.0.0.1:8769/api/state"
CONSOLE_URL = "http://127.0.0.1:8772/lab/"
NEW_YORK = ZoneInfo("America/New_York")
SESSION = re.compile(r"^[a-z0-9][a-z0-9-]{0,39}$")

EXIT_OK, EXIT_REFUSED, EXIT_USAGE, EXIT_STOPPED, EXIT_UNSAFE = 0, 1, 2, 3, 4
OUTCOME_EXIT = {"ok": 0, "dry-run": 0, "refused": 1, "failed": 1, "stopped": 3, "unsafe": 4}

# Tests replace these.
REQUIRE_ROOT = True
clock = time.monotonic
sleep = time.sleep


class Refused(Exception):
    """A check failed before any change. Exit 1."""


class Stopped(Exception):
    """A watchdog stopped the run, and the safe state is verified. Exit 3."""


class Unsafe(Exception):
    """The safe state or the deployment is not verified. Exit 4."""


def ny_now():
    return datetime.datetime.now(NEW_YORK)


def ny_time(value=None):
    """ISO time in America/New_York, to the second."""
    return (value or ny_now()).isoformat(timespec="seconds")


def stamp(value=None):
    return (value or ny_now()).strftime("%Y%m%dT%H%M%S%z")


def number(low, high, unit=""):
    """An argparse type: a finite number from low to high."""

    def parse(text):
        try:
            value = float(text)
        except ValueError:
            raise argparse.ArgumentTypeError(f"{text!r} is not a number") from None
        if not math.isfinite(value) or not low <= value <= high:
            raise argparse.ArgumentTypeError(f"{text} is not in {low:g} to {high:g}{unit}")
        return value

    return parse


def session_name(text):
    if not SESSION.fullmatch(text):
        raise argparse.ArgumentTypeError("use 1 to 40 of a-z, 0-9 and -, starting with a letter")
    return text


def one_line(limit):
    """An argparse type: printable text on 1 line, at most limit characters."""

    def parse(text):
        text = text.strip()
        if not text or len(text) > limit or not text.isprintable():
            raise argparse.ArgumentTypeError(f"give 1 line of 1 to {limit} printable characters")
        return text

    return parse


def parser(name, description):
    result = argparse.ArgumentParser(prog=name, description=description)
    result.add_argument(
        "--dry-run",
        action="store_true",
        help="Run the read-only checks and print the changing calls without sending them",
    )
    return result


def add_session(result, name):
    result.add_argument(
        "--session",
        type=session_name,
        default=f"bench-{name.replace('_', '-')}",
        help="labctl session (default: %(default)s)",
    )


def _owner():
    """The sudo user, who owns the result files."""
    try:
        return int(os.environ["SUDO_UID"]), int(os.environ["SUDO_GID"])
    except (KeyError, ValueError):
        return None


def chown(path):
    owner = _owner()
    if owner and os.geteuid() == 0:
        os.chown(path, *owner)


class Bench:
    """One run: the result folder, the log, and the calls."""

    def __init__(self, name, args, *, kind="investigations", root=None):
        self.name = name
        self.args = args
        self.dry_run = getattr(args, "dry_run", False)
        self.session = getattr(args, "session", None)
        self.result = {"script": name, "dry_run": self.dry_run, "started": ny_time()}
        base = (root or WORK_ROOT) / kind / "bench-runs" / name
        self.dir = base / stamp()
        suffix = 1
        while self.dir.exists():
            suffix += 1
            self.dir = base / f"{stamp()}-{suffix}"
        missing = [p for p in (self.dir, *self.dir.parents) if not p.exists()]
        self.dir.mkdir(parents=True)
        for path in missing:
            chown(path)
        self._log = self._open("run.log")
        self._calls = self._open("calls.jsonl")
        self.say(f"result folder {self.dir}")

    def _open(self, name):
        path = self.dir / name
        handle = open(path, "a", buffering=1, encoding="utf-8")
        chown(path)
        return handle

    def write_json(self, name, value):
        path = self.dir / name
        path.write_text(json.dumps(value, indent=1, default=str) + "\n", encoding="utf-8")
        chown(path)

    def say(self, text):
        print(text, flush=True)
        self._log.write(f"{ny_time()} {text}\n")

    def run(self, argv, *, stdin=None, timeout=120, changes=False):
        """Run 1 command and print it. A changing command is only printed in a dry run."""
        line = shlex.join(argv) + (" <<< " + stdin.strip() if stdin else "")
        self.say("> " + line)
        if changes and self.dry_run:
            self.say("  (dry run: not sent)")
            return None
        started = clock()
        try:
            done = subprocess.run(
                argv, capture_output=True, text=True, timeout=timeout, input=stdin, check=False
            )
            rc, out, err = done.returncode, done.stdout, done.stderr
        except subprocess.TimeoutExpired as error:
            rc, out, err = None, error.stdout or "", f"timeout after {timeout} s"
        except OSError as error:
            rc, out, err = None, "", str(error)
        self._calls.write(
            json.dumps(
                dict(
                    time=ny_time(),
                    argv=argv,
                    stdin=stdin,
                    rc=rc,
                    seconds=round(clock() - started, 3),
                    stdout=out if isinstance(out, str) else repr(out),
                    stderr=err if isinstance(err, str) else repr(err),
                )
            )
            + "\n"
        )
        return rc, out if isinstance(out, str) else "", err if isinstance(err, str) else ""

    def lab(self, device, *args, session=True, changes=False, stdin=None, timeout=120):
        """Run 1 labctl call. Return (exit code, JSON object). A dry run sends no changing call."""
        argv = [LABCTL, device]
        if session and self.session:
            argv += ["--session", self.session]
        argv += [str(arg) for arg in args]
        done = self.run(argv, stdin=stdin, timeout=timeout, changes=changes)
        if done is None:
            return 0, {"ok": True, "dry_run": True}
        rc, out, err = done
        data = parse_last_json(out)
        if data is None:
            data = {"ok": False, "error": {"code": "output", "message": (out + err)[-400:]}}
        if rc is None:
            data = dict(data, ok=False)
            data.setdefault("error", {"code": "timeout", "message": err})
        return (rc if rc is not None else 3), data

    def finish(self, outcome, message, **extra):
        self.result.update(extra)
        self.result.update(
            ok=outcome in ("ok", "dry-run"),
            outcome=outcome,
            message=message,
            ended=ny_time(),
            result_dir=str(self.dir),
        )
        self.write_json("result.json", self.result)
        self._log.write(f"{ny_time()} END {outcome}: {message}\n")
        print(json.dumps(self.result, default=str), flush=True)
        return OUTCOME_EXIT[outcome]


def parse_last_json(text):
    """The last line of text that is a JSON object, or None."""
    for line in reversed((text or "").strip().splitlines()):
        try:
            value = json.loads(line)
        except ValueError:
            continue
        if isinstance(value, dict):
            return value
    return None


def _interrupt(signum, frame):
    raise KeyboardInterrupt(f"signal {signum}")


def main(name, build_parser, body, *, kind="investigations", argv=None):
    """Parse, check root, run body(bench), and map its exceptions to outcomes."""
    args = build_parser().parse_args(argv)
    if REQUIRE_ROOT and os.geteuid() != 0:
        print(
            json.dumps(
                dict(
                    ok=False,
                    outcome="refused",
                    message=f"Run as root: sudo -n {CHECKOUT}/scripts/bench/{name}.py ...",
                )
            )
        )
        return EXIT_REFUSED
    for signum in (signal.SIGTERM, signal.SIGHUP):
        signal.signal(signum, _interrupt)
    bench = Bench(name, args, kind=kind)
    try:
        return body(bench)
    except Refused as error:
        return bench.finish("refused", str(error))
    except Stopped as error:
        return bench.finish("stopped", str(error))
    except Unsafe as error:
        return bench.finish("unsafe", str(error))


# Furnace and gas ---------------------------------------------------------------

GAS_NAMES = {1: "Gas 1 (O2)", 2: "Gas 2 (H2)", 3: "Gas 3 (Ar)"}
# Gas 2 (H2) and Gas 3 (Ar) have no cylinder. Edit this set, through a reviewed change,
# when a cylinder is connected.
GAS_CONNECTED = {1}
FLOW_ZERO_PERCENT = 2.0
GOOD_MFC_STATUS = ("N", "A", "Z")


def furnace_problems(state):
    """Reasons why the furnace is not idle and safe to restart or to command, or []."""
    if not isinstance(state, dict):
        return ["furnace state is unavailable"]
    problems = []
    if state.get("locked") is not False:
        problems.append(f"locked is {state.get('locked')}")
    if state.get("fault") is not None:
        problems.append(f"fault {state.get('fault')}")
    sequence = state.get("sequence") or {}
    if sequence.get("running") is not False:
        problems.append(f"sequence running is {sequence.get('running')}")
    if sequence.get("phase") in ("ramping", "holding", "cooling"):
        problems.append(f"sequence phase {sequence.get('phase')}")
    if state.get("control_mode") not in ("STOPPED", None):
        problems.append(f"control mode {state.get('control_mode')}")
    holder = (state.get("lease") or {}).get("holder")
    if holder:
        problems.append(f"lease held by {holder}")
    problems += gas_problems(state)
    return problems


def gas_problems(state):
    """Gas targets above 0 or open valves, or []. An unknown target or valve passes."""
    flow = (state or {}).get("flow") or {}
    problems = []
    for channel in flow.get("gas_channels") or []:
        target = channel.get("target_percent")
        if target not in (None, 0):
            problems.append(f"Gas {channel.get('channel_number')} target {target} %")
    for valve in flow.get("gas_valves") or []:
        if valve.get("open") is True:
            problems.append(f"Gas {valve.get('channel_number')} valve open")
    return problems


def gas_channel(state, index):
    flow = (state or {}).get("flow") or {}
    channel = next(
        (c for c in flow.get("gas_channels") or [] if c.get("channel_index") == index), {}
    )
    valve = next((v for v in flow.get("gas_valves") or [] if v.get("channel_index") == index), {})
    return channel, valve


def furnace_summary(state):
    state = state or {}
    sequence = state.get("sequence") or {}
    link = state.get("controller_link") or {}
    return (
        f"PV {state.get('pv_c', state.get('pv'))} C, SV {state.get('sv')}, "
        f"run {state.get('run_state')}, "
        f"mode {state.get('control_mode')}, phase {sequence.get('phase')}, "
        f"locked {state.get('locked')}, fault {state.get('fault')}, "
        f"link {link.get('state')} {link.get('device') or ''}, "
        f"lease {(state.get('lease') or {}).get('holder')}, instance {state.get('instance')}"
    )


def gas_summary(state):
    flow = (state or {}).get("flow") or {}
    lines = [
        f"gas port connected {flow.get('connected')}, "
        f"box {(flow.get('gas_box') or {}).get('state')}, "
        f"link counts {json.dumps(flow.get('link_counts'))}"
    ]
    for index in range(3):
        channel, valve = gas_channel(state, index)
        if not channel:
            continue
        lines.append(
            f"  Gas {index + 1}: target {channel.get('target_percent')} % "
            f"({channel.get('target_sccm')} sccm), flow {channel.get('actual_percent')} % "
            f"({channel.get('actual_sccm')} sccm), status {channel.get('controller_status')}, "
            f"readback {channel.get('readback')}, full scale {channel.get('full_scale_sccm')} sccm "
            f"({channel.get('full_scale_source')}), valve open {valve.get('open')} "
            f"echo {valve.get('verified')}"
        )
    return lines


def http_json(url, timeout=3):
    """GET 1 JSON object from a loopback service without proxies."""
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(
        urllib.request.Request(url, headers={"Accept": "application/json"}), timeout=timeout
    ) as reply:
        return json.loads(reply.read(262145))


def http_status(url, timeout=3):
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(url, timeout=timeout) as reply:
            return reply.status
    except urllib.error.HTTPError as error:
        return error.code
    except OSError:
        return None


def read_furnace_direct(bench):
    bench.say(f"> GET {FURNACE_STATE_URL}")
    try:
        return http_json(FURNACE_STATE_URL)
    except (OSError, ValueError) as error:
        bench.say(f"  furnace state read failed: {error}")
        return None


def furnace_stop(bench, reason):
    """Send 1 furnace stop (heat and gas off). Return True when every result is confirmed."""
    bench.say(f"STOP: {reason}")
    rc, data = bench.lab("furnace", "stop", session=False, timeout=90)
    results = data.get("results") or {}
    bench.result.setdefault("stops", []).append(dict(reason=reason, rc=rc, results=results))
    return rc == 0 and bool(results) and all(v == "confirmed" for v in results.values())


def release(bench, device):
    rc, data = bench.lab(device, "release", timeout=60)
    bench.result.setdefault("released", {})[device] = rc == 0 and data.get("ok") is True
    return rc == 0


# Deployment --------------------------------------------------------------------

# A change to these paths needs deploy/install.py and a full update (docs/deploy.en.md).
INSTALL_PATHS = (
    "pyproject.toml",
    "uv.lock",
    "config/systemd/",
    "config/udev/",
    "config/proxy/",
    "config/assets.toml",
    "deploy/install.py",
    "deploy/go2rtc/",
)
PR_MERGE = re.compile(r"^Merge pull request #(\d+) from [^/]+/(\S+)")


def git(bench, *args, changes=False, timeout=120):
    done = bench.run(["git", "-C", str(CHECKOUT), *args], changes=changes, timeout=timeout)
    if done is None:
        return 0, ""
    rc, out, err = done
    return rc, out.strip() if rc == 0 else (out + err).strip()


def git_value(bench, *args):
    rc, out = git(bench, *args)
    if rc != 0:
        raise Refused(f"git {' '.join(args)} failed: {out[-300:]}")
    return out


def plan_update(bench):
    """Fetch origin and check that HEAD fast-forwards to origin/main without an install step."""
    old = git_value(bench, "rev-parse", "HEAD")
    dirty = git_value(bench, "status", "--porcelain", "--untracked-files=no")
    if dirty:
        raise Refused(f"{CHECKOUT} has changed files: {dirty[:300]}")
    rc, out = git(bench, "fetch", "--quiet", "origin", timeout=180)
    if rc != 0:
        raise Refused(f"git fetch failed: {out[-300:]}")
    new = git_value(bench, "rev-parse", "origin/main^{commit}")
    changed, prs = [], []
    if new != old:
        rc, _ = git(bench, "merge-base", "--is-ancestor", old, new)
        if rc != 0:
            raise Refused(f"{old[:7]} is not an ancestor of origin/main {new[:7]}: no fast-forward")
        changed = git_value(bench, "diff", "--name-only", old, new).splitlines()
        blocked = [p for p in changed if any(p == x or p.startswith(x) for x in INSTALL_PATHS)]
        if blocked:
            raise Refused(
                "The range changes files that need deploy/install.py and a full update "
                f"(docs/deploy.en.md): {', '.join(blocked)}"
            )
        for subject in git_value(
            bench, "log", "--merges", "--format=%s", f"{old}..{new}"
        ).splitlines():
            match = PR_MERGE.match(subject)
            if match:
                prs.append(f"PR #{match.group(1)} `{match.group(2)}`")
    plan = dict(old=old, new=new, changed=changed, prs=prs)
    bench.result["update"] = dict(plan, changed=len(changed))
    bench.say(
        f"update {old[:7]} -> {new[:7]}, {len(changed)} files, {', '.join(prs) or 'no PR merges'}"
    )
    return plan


def switch(bench, commit):
    rc, out = git(bench, "switch", "--quiet", "--detach", commit, changes=True)
    if rc != 0:
        raise Unsafe(
            f"git switch to {commit[:7]} failed: {out[-300:]}. Read the state of {CHECKOUT}."
        )


def unit_info(bench, unit):
    done = bench.run(
        [
            "systemctl",
            "show",
            unit,
            "-p",
            "Id",
            "-p",
            "ActiveState",
            "-p",
            "MainPID",
            "-p",
            "WorkingDirectory",
            "-p",
            "DropInPaths",
        ]
    )
    rc, out, _ = done
    info = dict(line.split("=", 1) for line in out.splitlines() if "=" in line)
    if rc != 0 or not info:
        raise Refused(f"systemctl show {unit} failed")
    return info


def check_unit(bench, unit):
    info = unit_info(bench, unit)
    if info.get("ActiveState") != "active":
        raise Refused(f"{unit} is {info.get('ActiveState')}, not active")
    if info.get("WorkingDirectory") != str(CHECKOUT):
        raise Refused(f"{unit} runs from {info.get('WorkingDirectory')}, not {CHECKOUT}")
    bench.say(f"{unit}: PID {info.get('MainPID')}, drop-ins {info.get('DropInPaths') or 'none'}")
    return info


def restart(bench, name):
    """labctl restart NAME, never with --force."""
    done = bench.run([LABCTL, "restart", name], changes=True, timeout=600)
    if done is None:
        return True
    rc, out, err = done
    if rc != 0:
        bench.say(f"  restart refused or failed (rc {rc}): {(out + err).strip()[-400:]}")
    return rc == 0


def mark_log_path(today, root=None):
    """The newest dated log when it covers today (its date or the next day), else today's file."""
    root = root or MARK_LOG_DIR
    dated = sorted(
        p for p in root.glob("*.en.md") if re.fullmatch(r"\d{4}-\d\d-\d\d\.en\.md", p.name)
    )
    if dated:
        newest = datetime.date.fromisoformat(dated[-1].name[:10])
        if 0 <= (today - newest).days <= 1:
            return dated[-1]
    return root / f"{today.isoformat()}.en.md"


def append_mark_log(bench, heading, bullets, root=None):
    """Append 1 entry to Mark's shared backend log. Return the path."""
    now = ny_now()
    path = mark_log_path(now.date(), root)
    entry = f"### {ny_time(now)} - {heading}\n\n" + "".join(f"- {b}\n" for b in bullets)
    if bench.dry_run:
        bench.say(f"(dry run) log entry for {path}:\n{entry}")
        return path
    if path.exists():
        text = path.read_text(encoding="utf-8")
        prefix = ("" if text.endswith("\n") else "\n") + "\n"
        with open(path, "a", encoding="utf-8") as handle:
            handle.write(prefix + entry)
    else:
        end = now.date() + datetime.timedelta(days=1)
        path.write_text(
            f"# Shared backend changes, {now.date().isoformat()} to {end.isoformat()}\n\n{entry}",
            encoding="utf-8",
        )
        chown(path)
    bench.say(f"log entry appended to {path}")
    bench.result["mark_log"] = str(path)
    return path


def deploy_bullets(plan, scope, purpose, deployment, after, recovery, bench):
    commit = plan["new"][:7]
    merges = f" ({', '.join(plan['prs'])})" if plan["prs"] else ""
    return [
        f"Author: Mark. Branch `main`, commit `{commit}`{merges}. {scope}",
        f"Purpose: {purpose}",
        deployment,
        *after,
        f"Recovery: {recovery}",
        f"Evidence: {bench.dir} (scripts/bench/{bench.name}.py).",
    ]


def wait_until(predicate, timeout, interval=2.0):
    """Call predicate until it returns a true value or timeout seconds pass. Return the value."""
    deadline = clock() + timeout
    while True:
        value = predicate()
        if value or clock() >= deadline:
            return value
        sleep(interval)
