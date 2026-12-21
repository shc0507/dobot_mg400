"""Run one text-only review with the signer's Claude Code subscription."""

import json
import os
import re
import shutil
import signal
import subprocess
from collections.abc import Callable
from contextlib import suppress
from pathlib import Path
from tempfile import TemporaryDirectory

from ..agent_connect.chat_model_usage import usage_report
from ..agent_connect.chat_request_runtime import ModelRequestCancelled, RequestControl
from . import gateway
from .gateway import GatewayError

MODEL = "claude-code/default"
MODELS = (MODEL, "claude-code/opus", "claude-code/sonnet", "claude-code/haiku")
KEY_PATTERN = re.compile(r"sk-ant-oat01-[A-Za-z0-9_-]{8,4083}")


def _prompt(messages, model):
    if model not in MODELS:
        raise GatewayError("claude_invalid_model")
    # The connection test and Chip Transfer review are single-turn operations.
    if not isinstance(messages, list) or len(messages) not in (1, 2):
        raise GatewayError("invalid_request")
    parts = []
    roles = ("system", "user") if len(messages) == 2 else ("user",)
    for item, role in zip(messages, roles, strict=True):
        if not isinstance(item, dict) or item.get("role") != role:
            raise GatewayError("invalid_request")
        text = item.get("content")
        if not isinstance(text, str) or not text.strip():
            raise GatewayError("invalid_request")
        parts.append(text)
    try:
        data = "\n\n".join(parts).encode()
    except UnicodeError:
        raise GatewayError("invalid_request") from None
    if len(data) > gateway.MAX_REQUEST_BYTES:
        raise GatewayError("invalid_request")
    return data


def _command(model):
    name = "claude.exe" if os.name == "nt" else "claude"
    executable = shutil.which(name) or str(Path.home() / ".local" / "bin" / name)
    # Bare mode ignores subscription tokens. Safe mode keeps authentication and
    # skips customizations. Disable built-in tools and MCP separately.
    args = [
        executable,
        "-p",
        "--output-format",
        "json",
        "--safe-mode",
        "--no-session-persistence",
        "--disable-slash-commands",
        "--tools",
        "",
        "--strict-mcp-config",
        "--disallowedTools",
        "mcp__*",
    ]
    if model != MODEL:
        args.extend(["--model", model.removeprefix("claude-code/")])
    return args


def _environment(directory, key):
    # Do not inherit an API key, proxy, CLI login, settings or provider override.
    env = {k: os.environ[k] for k in ("PATH", "SystemRoot", "WINDIR", "PATHEXT") if k in os.environ}
    for name in ("HOME", "USERPROFILE", "LOCALAPPDATA", "APPDATA", "TEMP", "TMP", "TMPDIR"):
        env[name] = directory
    return dict(
        env,
        CLAUDE_CONFIG_DIR=str(Path(directory) / ".claude"),
        CLAUDE_CODE_OAUTH_TOKEN=key,
        CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC="1",
    )


def _invoke(key, model, prompt, control):
    control.check()
    with TemporaryDirectory(prefix="console-claude-") as directory:
        with subprocess.Popen(
            _command(model),
            cwd=directory,
            env=_environment(directory, key),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            start_new_session=os.name == "posix",
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        ) as process:

            def exchange():
                # Print mode reads one prompt before writing its final JSON object.
                with process.stdin as writer, suppress(BrokenPipeError):
                    writer.write(prompt)
                result = process.stdout.read(gateway.MAX_RESPONSE_BYTES + 1)
                if len(result) > gateway.MAX_RESPONSE_BYTES:
                    raise GatewayError("claude_invalid_response")
                return process.wait(), result

            try:
                return control.run(exchange)
            finally:
                # A helper may still hold a pipe after the CLI exits. Until wait()
                # reaps the CLI, the private process group still belongs to this run.
                if process.returncode is None:
                    with suppress(ProcessLookupError):
                        if os.name == "posix":
                            os.killpg(process.pid, signal.SIGKILL)
                        else:
                            process.kill()


def _reply(returncode, raw, model):
    try:
        reply = json.loads(raw)
    except (ValueError, RecursionError):
        reply = None
    if not isinstance(reply, dict) or reply.get("type") != "result":
        raise GatewayError("claude_failed" if returncode else "claude_invalid_response")
    status = reply.get("api_error_status")
    if status in (401, 403):
        raise GatewayError("claude_auth")
    if status == 429:
        raise GatewayError("claude_limit")
    # A failed API request can still produce a result with subtype "success".
    if returncode or status is not None or reply.get("is_error") is True:
        raise GatewayError("claude_failed")
    text = reply.get("result")
    if (
        reply.get("subtype") != "success"
        or reply.get("is_error") is not False
        or not isinstance(text, str)
        or not text.strip()
        or "sk-ant-oat01-" in text
    ):
        raise GatewayError("claude_invalid_response")
    profile = {"provider": "anthropic", "route": "claude_code", "model": model}
    totals = usage_report(profile, reply, 0, "success")
    usage = reply.get("usage") if isinstance(reply.get("usage"), dict) else {}
    return {
        "text": text,
        "input_tokens": totals["input_tokens"],
        "output_tokens": totals["output_tokens"],
        "cache_read_tokens": gateway._tokens(usage.get("cache_read_input_tokens")),
        "cache_write_tokens": gateway._tokens(usage.get("cache_creation_input_tokens")),
        # The CLI's API-equivalent cost is not a subscription charge.
        "cost_usd": None,
    }


def complete(
    key: str, messages: list[dict], *, is_active: Callable[[], bool], model: str = MODEL
) -> dict:
    """Use the unmodified CLI once. Never route an error to a different provider."""
    if not isinstance(key, str) or not KEY_PATTERN.fullmatch(key):
        raise GatewayError("claude_auth")
    prompt = _prompt(messages, model)
    session = gateway._SessionEnded(is_active)
    control = RequestControl(session, gateway.TIMEOUT_S)
    try:
        code, data = _invoke(key, model, prompt, control)
    except ModelRequestCancelled:
        raise GatewayError("session_inactive") from None
    except TimeoutError:
        raise GatewayError("claude_timeout") from None
    except OSError:
        raise GatewayError("claude_unavailable") from None
    if session.is_set(force=True):
        raise GatewayError("session_inactive")
    return _reply(code, data, model)


def simulated_complete(
    key: str, messages: list[dict], *, is_active: Callable[[], bool], model: str = MODEL
) -> dict:
    """Use only the local Account simulation, even when the CLI is installed."""
    _prompt(messages, model)
    if not is_active():
        raise GatewayError("session_inactive")
    return {
        "text": "Simulated reply. Claude Code did not run.",
        "input_tokens": 24,
        "output_tokens": 12,
        "cache_read_tokens": 8,
        "cache_write_tokens": 0,
        "cost_usd": None,
    }
