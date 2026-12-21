"""Token Station text requests for a shared Account session. No equipment commands."""

import http.client
import json
import re
import threading
import urllib.error
import urllib.request
from collections.abc import Callable
from time import monotonic

from ..agent_connect.chat_completions_stream import StreamTooLarge, read_stream
from ..agent_connect.chat_model_usage import usage_report
from ..agent_connect.chat_request_runtime import (
    ModelRequestCancelled,
    RequestControl,
    request_handlers,
)
from ..agent_connect.model_profiles import TOKEN_STATION_BASE_URL

MODEL = "anthropic/claude-opus-5-5"
MODELS = (
    "anthropic/claude-fable-5",
    "anthropic/claude-fable-5-1",
    "anthropic/claude-haiku-4-5",
    "anthropic/claude-opus-5",
    MODEL,
    "anthropic/claude-sonnet-5",
    "anthropic/claude-sonnet-5-5",
    "deepseek/deepseek-v4-flash",
    "deepseek/deepseek-v4-pro",
    "kimi/kimi-k3",
    "openai/gpt-5.6-sol",
    "openai/gpt-5.6-terra",
    "openai/gpt-6-astra",
    "openai/gpt-6-sol",
    "openai/gpt-6.1-sol",
    "atria/atria-dawn",
)
ENDPOINT = TOKEN_STATION_BASE_URL + "/chat/completions"
KEY_PATTERN = re.compile(r"gw-[!-~]{5,4093}")
TIMEOUT_S = 45
MAX_REQUEST_BYTES = 262144
MAX_RESPONSE_BYTES = 1024 * 1024

_MESSAGES = {
    "claude_unavailable": "Claude Code is unavailable. Check the CLI on the Console host.",
    "claude_failed": "Claude Code could not complete this request.",
    "claude_auth": "Check the subscription or replace the token from claude setup-token.",
    "claude_timeout": "Claude Code took too long to respond.",
    "claude_invalid_response": "Claude Code returned an incomplete or invalid reply.",
    "claude_limit": "Claude Code reached a usage limit. Check your subscription.",
    "claude_invalid_model": "Select a listed Claude Code model.",
    "session_inactive": "The shared session ended. Sign in again to use the agent.",
    "invalid_key": "Enter a Token Station key that starts with gw-.",
    "invalid_model": "Select a supported Token Station model.",
    "invalid_request": "Send a nonempty message within the request size limit.",
    "unauthorized": "Token Station rejected this key or denied access to the model.",
    "insufficient_credit": "Check the available balance in Token Station.",
    "rate_limited": "Token Station reached a rate limit. Try again later.",
    "gateway_timeout": "Token Station took too long to respond.",
    "gateway_unavailable": "Cannot connect to Token Station.",
    "upstream_error": "Token Station could not complete the request.",
    "response_too_large": "Token Station exceeded the response size limit.",
    "invalid_response": "Token Station returned an invalid or incomplete reply.",
}
_HTTP_CODES = {
    401: "unauthorized",
    402: "insufficient_credit",
    403: "unauthorized",
    408: "gateway_timeout",
    429: "rate_limited",
    504: "gateway_timeout",
}


class GatewayError(Exception):
    """Only fixed, operator-facing messages may cross the HTTP boundary."""

    def __init__(self, code: str):
        self.code = code
        super().__init__(_MESSAGES[code])


class _SessionEnded:
    """Adapt session revocation and expiry to the transport's cancellation interface."""

    def __init__(self, is_active: Callable[[], bool]):
        self.is_active = is_active
        self._lock = threading.Lock()
        self._next_check = 0.0
        self._ended = False

    def is_set(self, *, force=False):
        # Both the cancellation monitor and the stream reader poll this same session.
        with self._lock:
            if not self._ended and (force or monotonic() >= self._next_check):
                try:
                    self._ended = not self.is_active()
                except Exception:
                    self._ended = True
                self._next_check = monotonic() + 0.25
            return self._ended


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _body(messages: list[dict], model: str) -> bytes:
    if model not in MODELS:
        raise GatewayError("invalid_model")
    if (
        not isinstance(messages, list)
        or not messages
        or not all(
            isinstance(item, dict)
            and item.get("role") in ("system", "user", "assistant")
            and isinstance(item.get("content"), str)
            and item["content"].strip()
            for item in messages
        )
    ):
        raise GatewayError("invalid_request")
    payload = {
        "model": model,
        "messages": messages,
        "stream": True,
        "stream_options": {"include_usage": True},
    }
    try:
        data = json.dumps(payload, allow_nan=False, ensure_ascii=False).encode()
    except (TypeError, ValueError, RecursionError):
        raise GatewayError("invalid_request") from None
    if len(data) > MAX_REQUEST_BYTES:
        raise GatewayError("invalid_request")
    return data


def _tokens(value):
    return value if type(value) is int and 0 <= value <= 10**12 else None


def _result(text: str, usage: dict, model: str) -> dict:
    # OpenAI prompt_tokens includes cached input. Never add it twice or estimate charges.
    profile = {"provider": model.partition("/")[0], "route": "token_station", "model": model}
    totals = usage_report(profile, {"usage": usage}, 0, "success")
    details = usage.get("prompt_tokens_details")
    if not isinstance(details, dict):
        details = {}
    return {
        "text": text,
        "input_tokens": totals["input_tokens"],
        "output_tokens": totals["output_tokens"],
        "cache_read_tokens": _tokens(
            details.get("cached_tokens", usage.get("cache_read_input_tokens"))
        ),
        "cache_write_tokens": _tokens(
            details.get("cache_creation_tokens", usage.get("cache_creation_input_tokens"))
        ),
        "cost_usd": totals["cost_usd"],
    }


def complete(
    key: str,
    messages: list[dict],
    *,
    is_active: Callable[[], bool],
    model: str = MODEL,
    on_delta: Callable[[str], None] | None = None,
) -> dict:
    """Stream one text response. Only the fixed HTTPS destination receives credentials."""
    if not isinstance(key, str) or not KEY_PATTERN.fullmatch(key):
        raise GatewayError("invalid_key")
    request = urllib.request.Request(
        ENDPOINT,
        data=_body(messages, model),
        headers={
            "Authorization": "Bearer " + key,
            "Content-Type": "application/json",
            "Accept": "text/event-stream",
        },
        method="POST",
    )
    ended = _SessionEnded(is_active)
    control = RequestControl(ended, TIMEOUT_S)
    opener = urllib.request.build_opener(
        urllib.request.ProxyHandler({}), _NoRedirect(), *request_handlers(control)
    )

    def receive():
        with opener.open(request, timeout=TIMEOUT_S) as response:
            control.check()
            if response.status != 200:
                raise GatewayError("upstream_error")
            if response.headers.get_content_type() != "text/event-stream":
                raise GatewayError("invalid_response")
            return read_stream(
                response,
                loads=json.loads,
                max_bytes=MAX_RESPONSE_BYTES,
                timeout_s=TIMEOUT_S,
                cancelled=ended,
                on_delta=on_delta,
            )

    try:
        data = control.run(receive)
    except ModelRequestCancelled:
        raise GatewayError("session_inactive") from None
    except urllib.error.HTTPError as error:
        error.close()
        raise GatewayError(_HTTP_CODES.get(error.code, "upstream_error")) from None
    except urllib.error.URLError as error:
        if isinstance(error.reason, TimeoutError):
            raise GatewayError("gateway_timeout") from None
        raise GatewayError("gateway_unavailable") from None
    except TimeoutError:
        raise GatewayError("gateway_timeout") from None
    except (OSError, http.client.HTTPException):
        raise GatewayError("gateway_unavailable") from None
    except StreamTooLarge:
        raise GatewayError("response_too_large") from None
    except (ValueError, RecursionError):
        raise GatewayError("invalid_response") from None
    if ended.is_set(force=True):
        raise GatewayError("session_inactive")
    return _result(data["choices"][0]["message"]["content"], data.get("usage", {}), model)


def simulated_complete(
    key: str,
    messages: list[dict],
    *,
    is_active: Callable[[], bool],
    model: str = MODEL,
    on_delta: Callable[[str], None] | None = None,
) -> dict:
    """Exercise the same account flow locally with a fixed reply and sample token counts."""
    _body(messages, model)
    ended = _SessionEnded(is_active)
    parts = ("Simulated reply. ", "No request was sent to Token Station.")
    for part in parts:
        if ended.is_set(force=True):
            raise GatewayError("session_inactive")
        if on_delta:
            on_delta(part)
    if ended.is_set(force=True):
        raise GatewayError("session_inactive")
    return _result(
        "".join(parts),
        {
            "prompt_tokens": 24,
            "completion_tokens": 12,
            "prompt_tokens_details": {"cached_tokens": 8, "cache_creation_tokens": 0},
        },
        model,
    )
