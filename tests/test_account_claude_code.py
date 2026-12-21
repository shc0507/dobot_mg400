"""Exercise the CLI bridge with a local Python stand-in and a fictitious token."""

import json
import os
import sys
from pathlib import Path
from time import monotonic

import pytest

from orchestrator.account import claude_code, gateway

KEY = "sk-ant-oat01-" + "example-token"
MESSAGES = [
    {"role": "system", "content": "Review the incident."},
    {"role": "user", "content": "Check: 样品"},
]


@pytest.fixture(autouse=True)
def cli(monkeypatch):
    """Never invoke an installed Claude binary, including on failed tests."""
    command = claude_code._command
    calls = []
    program = None

    def substitute(model):
        assert program is not None, "Unexpected CLI call"
        args = command(model)
        calls.append(args)
        return [sys.executable, "-I", "-c", program, *args[1:]]

    def install(source):
        nonlocal program
        program = source
        return calls

    monkeypatch.setattr(claude_code, "_command", substitute)
    return install


def run(**overrides):
    return claude_code.complete(
        **dict({"key": KEY, "messages": MESSAGES, "is_active": lambda: True}, **overrides)
    )


@pytest.mark.parametrize("model", claude_code.MODELS)
def test_cli_isolated_prompt_usage_and_cleanup(cli, monkeypatch, model):
    for name in (
        "ANTHROPIC_API_KEY",
        "ANTHROPIC_BASE_URL",
        "CLAUDE_CODE_USE_BEDROCK",
        "HTTPS_PROXY",
    ):
        monkeypatch.setenv(name, "unrelated")
    monkeypatch.setenv("CLAUDE_CODE_OAUTH_TOKEN", "unrelated")
    calls = cli("""
import json, os, sys
from pathlib import Path
env = os.environ
assert env["CLAUDE_CODE_OAUTH_TOKEN"].endswith("example-token")
assert "unrelated" not in env.values()
assert Path(env["HOME"]).resolve() == Path.cwd().resolve()
assert Path(env["CLAUDE_CONFIG_DIR"]).resolve().parent == Path.cwd().resolve()
assert sys.stdin.buffer.read().decode() == "Review the incident.\\n\\nCheck: 样品"
print(json.dumps(dict(type="result", subtype="success", is_error=False, result=os.getcwd(),
                      total_cost_usd=0.03, usage=dict(input_tokens=10, output_tokens=5,
                      cache_creation_input_tokens=12, cache_read_input_tokens=8))))
""")
    result = run(model=model)
    assert not Path(result.pop("text")).exists()
    assert result == {
        "input_tokens": 30,
        "output_tokens": 5,
        "cache_read_tokens": 8,
        "cache_write_tokens": 12,
        "cost_usd": None,
    }
    assert len(calls) == 1
    args = calls[0]
    for flag in (
        "-p",
        "--safe-mode",
        "--strict-mcp-config",
        "--no-session-persistence",
        "--disable-slash-commands",
    ):
        assert flag in args
    assert "--bare" not in args
    for flag, expected in (
        ("--disallowedTools", "mcp__*"),
        ("--tools", ""),
        ("--output-format", "json"),
    ):
        assert args[args.index(flag) + 1] == expected
    if model == claude_code.MODEL:
        assert "--model" not in args
    else:
        assert args[args.index("--model") + 1] == model.partition("/")[2]
    assert all(part not in str(args) for part in (KEY, *(item["content"] for item in MESSAGES)))
    assert os.environ["CLAUDE_CODE_OAUTH_TOKEN"] == "unrelated"


@pytest.mark.parametrize(
    "overrides,code",
    [
        ({"key": "gw-example"}, "claude_auth"),
        ({"key": "sk-ant-api03-example-token"}, "claude_auth"),
        ({"key": KEY + "\n"}, "claude_auth"),
        ({"key": KEY + "a" * 4096}, "claude_auth"),
        ({"model": "anthropic/claude-opus-5-5"}, "claude_invalid_model"),
        ({"model": "--settings"}, "claude_invalid_model"),
        ({"messages": []}, "invalid_request"),
        ({"messages": [MESSAGES[0]]}, "invalid_request"),
        ({"messages": [{"role": "user", "content": " "}]}, "invalid_request"),
        ({"messages": [{"role": "user", "content": "a" * 262145}]}, "invalid_request"),
        ({"is_active": lambda: False}, "session_inactive"),
    ],
)
def test_refuse_before_launch(overrides, code):
    with pytest.raises(gateway.GatewayError) as error:
        run(**overrides)
    assert error.value.code == code


def test_missing_cli(monkeypatch, tmp_path):
    monkeypatch.setattr(claude_code, "_command", lambda model: [str(tmp_path / "missing")])
    with pytest.raises(gateway.GatewayError) as error:
        run()
    assert error.value.code == "claude_unavailable"
    assert str(tmp_path) not in str(error.value)


@pytest.mark.parametrize(
    "data,code",
    [
        (b"invalid", "claude_invalid_response"),
        ({"result": "OK"}, "claude_invalid_response"),
        ({"type": "result", "subtype": "success", "is_error": True}, "claude_failed"),
        (
            {"type": "result", "is_error": False, "subtype": "success", "result": KEY},
            "claude_invalid_response",
        ),
        ({"type": "result", "api_error_status": 401, "result": KEY}, "claude_auth"),
        ({"type": "result", "api_error_status": 429, "result": KEY}, "claude_limit"),
    ],
)
def test_invalid_result_never_exposes_error_text(data, code):
    with pytest.raises(gateway.GatewayError) as error:
        claude_code._reply(
            0, data if isinstance(data, bytes) else json.dumps(data), claude_code.MODEL
        )
    assert error.value.code == code
    assert KEY not in str(error.value)


def test_error_diagnostics_are_private_and_never_retried(cli):
    calls = cli("""
import sys,os
secret=os.environ['CLAUDE_CODE_OAUTH_TOKEN']
print(secret, file=sys.stderr)
print(secret)
sys.exit(1)
""")
    with pytest.raises(gateway.GatewayError) as error:
        run()
    assert error.value.code == "claude_failed"
    assert KEY not in str(error.value)
    assert len(calls) == 1


def test_limit_truncates_output_and_ends_cli(cli, monkeypatch):
    monkeypatch.setattr(gateway, "MAX_RESPONSE_BYTES", 50)
    cli("import time;print('x'*100,flush=True);time.sleep(5)")
    with pytest.raises(gateway.GatewayError) as error:
        run()
    assert error.value.code == "claude_invalid_response"


@pytest.mark.parametrize("expired", [True, False])
def test_timeout_and_sign_out_end_cli(cli, monkeypatch, expired):
    monkeypatch.setattr(gateway, "TIMEOUT_S", 3 if expired else 0.1)
    cli("import time; time.sleep(8)")
    checks = iter((True, False))
    started = monotonic()
    with pytest.raises(gateway.GatewayError) as error:
        run(is_active=lambda: next(checks) if expired else True)
    assert error.value.code == ("session_inactive" if expired else "claude_timeout")
    assert monotonic() - started < 5


@pytest.mark.skipif(os.name != "posix", reason="POSIX process groups")
def test_timeout_closes_a_helper_pipe_after_parent_exits(cli, monkeypatch):
    monkeypatch.setattr(gateway, "TIMEOUT_S", 0.5)
    cli("""
import os, time
if os.fork() == 0:
    time.sleep(8)
os._exit(0)
""")
    started = monotonic()
    with pytest.raises(gateway.GatewayError) as error:
        run()
    assert error.value.code == "claude_timeout"
    assert monotonic() - started < 5


def test_discard_reply_if_session_ended(cli):
    cli("""print('{"type":"result","subtype":"success","is_error":false,"result":"OK"}')""")
    checks = iter((True, False))
    with pytest.raises(gateway.GatewayError) as error:
        run(is_active=lambda: next(checks))
    assert error.value.code == "session_inactive"


def test_demo_does_not_launch_cli():
    result = claude_code.simulated_complete(KEY, MESSAGES, is_active=lambda: True)
    assert result["cost_usd"] is None
    assert "Simulated" in result["text"]
