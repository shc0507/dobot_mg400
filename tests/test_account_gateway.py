"""Use fake HTTPS responses only. No key, gateway connection, or equipment is needed."""

import io
import json
import threading
import urllib.error
from email.message import Message
from urllib.response import addinfourl

import pytest

from orchestrator.account import gateway
from orchestrator.agent_connect import chat_request_runtime

KEY = "gw-fake-test-token"
MESSAGES = [{"role": "user", "content": "Reply with OK."}]


def active():
    return True


def event(text, *, stop=False):
    choice = {"index": 0, "delta": {"content": text}, "finish_reason": "stop" if stop else None}
    return "data: " + json.dumps({"choices": [choice]}, ensure_ascii=False) + "\r\n\r\n"


def stream(usage=None):
    body = "\ufeff: heartbeat\r\n\r\n" + event("连接") + event(" OK", stop=True)
    if usage is not None:
        body += 'data: {"choices": [],\r\ndata: "usage": ' + json.dumps(usage) + "}\r\n\r\n"
    return (body + "data: [DONE]\r\n\r\n").encode()


@pytest.fixture(autouse=True)
def http(monkeypatch):
    calls = []

    def install(body=b"", *, status=200, content_type="text/event-stream; charset=utf-8"):
        def https_open(self, request):
            calls.append(request)
            if isinstance(body, Exception):
                raise body
            headers = Message()
            headers["Content-Type"] = content_type
            if status in range(300, 400):
                headers["Location"] = "https://other.invalid/" + KEY
            reader = io.BytesIO(body) if isinstance(body, bytes) else body
            response = addinfourl(reader, headers, request.full_url, status)
            response.msg = "Private provider detail " + KEY
            return response

        monkeypatch.setattr(chat_request_runtime._HTTPSHandler, "https_open", https_open)
        return calls

    install()
    return install


def test_fixed_gateway_utf8_deltas_usage_and_billing(http):
    class ByteStream(io.BytesIO):
        def read1(self, size):
            return self.read(1)

    usage = {
        "prompt_tokens": 114,
        "completion_tokens": 31,
        "prompt_tokens_details": {"cached_tokens": 28, "cache_creation_tokens": 5},
        "cost_usd": 0.008,
    }
    response = ByteStream(stream(usage))
    calls = http(response)
    received = []
    result = gateway.complete(KEY, MESSAGES, is_active=active, on_delta=received.append)
    assert response.closed and len(calls) == 1
    request = calls[0]
    assert request.method == "POST" and request.timeout == gateway.TIMEOUT_S
    assert request.full_url == "https://physics.bytefuture.ai/v1/chat/completions"
    headers = {k.lower(): v for k, v in request.header_items()}
    assert headers["authorization"] == "Bearer " + KEY
    assert headers["content-type"] == "application/json"
    assert headers["accept"] == "text/event-stream"
    assert KEY.encode() not in request.data
    assert json.loads(request.data) == {
        "model": "anthropic/claude-opus-5-5",
        "messages": MESSAGES,
        "stream": True,
        "stream_options": {"include_usage": True},
    }
    assert received == ["连接", " OK"]
    assert result == {
        "text": "连接 OK",
        "input_tokens": 114,
        "output_tokens": 31,
        "cache_read_tokens": 28,
        "cache_write_tokens": 5,
        "cost_usd": 0.008,
    }


@pytest.mark.parametrize("model", gateway.MODELS)
def test_selected_model_in_stream_and_usage(http, monkeypatch, model):
    calls = http(stream({"prompt_tokens": 18, "completion_tokens": 4}))
    profiles = []
    report = gateway.usage_report

    def record(profile, *args):
        profiles.append(profile)
        return report(profile, *args)

    monkeypatch.setattr(gateway, "usage_report", record)
    result = gateway.complete(KEY, MESSAGES, model=model, is_active=active)
    gateway.simulated_complete(KEY, MESSAGES, model=model, is_active=active)
    assert len(calls) == 1
    assert calls[0].full_url == "https://physics.bytefuture.ai/v1/chat/completions"
    payload = json.loads(calls[0].data)
    assert payload["model"] == model and payload["stream"] is True
    assert result["input_tokens"] == 18 and result["output_tokens"] == 4
    expected = {"provider": model.split("/")[0], "route": "token_station", "model": model}
    assert profiles == [expected, expected]


def test_unsupported_model_never_sent_or_replaced_with_default(http):
    calls = http(stream())
    for complete in (gateway.complete, gateway.simulated_complete):
        for model in (None, {}, "", "gpt-6.1-sol", "other/" + KEY):
            with pytest.raises(gateway.GatewayError) as error:
                complete(KEY, MESSAGES, model=model, is_active=active)
            assert error.value.code == "invalid_model" and KEY not in str(error.value)
    assert not calls


@pytest.mark.parametrize(
    "usage",
    [
        None,
        {
            "prompt_tokens": True,
            "completion_tokens": -1,
            "cache_read_input_tokens": 0.25,
            "cache_creation_input_tokens": 10**16,
            "cost": 1.75,
            "cost_usd": "unknown",
        },
    ],
)
def test_unavailable_or_invalid_usage_and_ambiguous_cost_are_unknown(http, usage):
    http(stream(usage))
    result = gateway.complete(KEY, MESSAGES, is_active=active)
    assert result.pop("text") == "连接 OK"
    assert all(value is None for value in result.values())


@pytest.mark.parametrize(
    ("status", "code"),
    [
        (302, "upstream_error"),
        (307, "upstream_error"),
        (401, "unauthorized"),
        (402, "insufficient_credit"),
        (403, "unauthorized"),
        (429, "rate_limited"),
        (500, "upstream_error"),
        (504, "gateway_timeout"),
    ],
)
def test_no_redirect_retry_or_private_error_body(http, status, code):
    calls = http(KEY.encode(), status=status)
    with pytest.raises(gateway.GatewayError) as error:
        gateway.complete(KEY, MESSAGES, is_active=active)
    assert len(calls) == 1 and error.value.code == code
    assert KEY not in str(error.value) and KEY not in repr(error.value)


@pytest.mark.parametrize(
    ("body", "code"),
    [
        (TimeoutError(KEY), "gateway_timeout"),
        (urllib.error.URLError(TimeoutError(KEY)), "gateway_timeout"),
        (OSError(KEY), "gateway_unavailable"),
        (b"\xff\r\n\r\n", "invalid_response"),
        (event(KEY, stop=True).encode(), "invalid_response"),
        (b'data: {"error":"gw-fake-test-token"}\n\n', "invalid_response"),
    ],
)
def test_incomplete_stream_and_connection_errors(http, body, code):
    http(body)
    with pytest.raises(gateway.GatewayError) as error:
        gateway.complete(KEY, MESSAGES, is_active=active)
    assert error.value.code == code and KEY not in str(error.value)


def test_request_and_response_bounds(http, monkeypatch):
    calls = http(stream())
    monkeypatch.setattr(gateway, "MAX_RESPONSE_BYTES", 32)
    with pytest.raises(gateway.GatewayError) as error:
        gateway.complete(KEY, MESSAGES, is_active=active)
    assert error.value.code == "response_too_large"
    monkeypatch.setattr(gateway, "MAX_REQUEST_BYTES", 32)
    for messages in ([], [{}], MESSAGES):
        with pytest.raises(gateway.GatewayError) as error:
            gateway.complete(KEY, messages, is_active=active)
        assert error.value.code == "invalid_request"
    assert len(calls) == 1


def test_invalid_key_and_inactive_session_never_send(http):
    calls = http(stream())
    for key in ("", "gw-", "gw-x\nextra: private", "secret", "gw-•••"):
        with pytest.raises(gateway.GatewayError) as error:
            gateway.complete(key, MESSAGES, is_active=active)
        assert error.value.code == "invalid_key"
    for complete in (gateway.complete, gateway.simulated_complete):
        with pytest.raises(gateway.GatewayError) as error:
            complete(KEY, MESSAGES, is_active=lambda: False)
        assert error.value.code == "session_inactive"
    assert not calls


def test_revocation_before_done_rejects_result(http):
    calls = http(stream())
    revoked = threading.Event()
    with pytest.raises(gateway.GatewayError) as error:
        gateway.complete(
            KEY, MESSAGES, is_active=lambda: not revoked.is_set(), on_delta=lambda _: revoked.set()
        )
    assert error.value.code == "session_inactive" and len(calls) == 1


def test_simulation_never_calls_token_station(http):
    calls = http()
    deltas = []
    result = gateway.simulated_complete(KEY, MESSAGES, is_active=active, on_delta=deltas.append)
    assert not calls and result["text"].startswith("Simulated")
    assert "".join(deltas) == result["text"]
    assert result["input_tokens"] and result["output_tokens"] and result["cost_usd"] is None
    assert KEY not in json.dumps(result)
