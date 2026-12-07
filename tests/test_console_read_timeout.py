"""Read retry budgets cannot change lease transports or replay commands."""

from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from labkit.errors import ServiceError
from orchestrator.clients import ServiceAdapter
from orchestrator.web.console import Console


def test_bounded_read_splits_budget_without_changing_normal_transport(monkeypatch):
    adapter = ServiceAdapter("http://127.0.0.1:1", "sensor-reader")
    calls = []

    def request(client, path, data=None):
        calls.append((path, data, client.timeout))
        return {"contract": 1} if path == "api/describe" else {"connected": True}

    monkeypatch.setattr(adapter._client_type, "_request", request)
    assert adapter.request("api/state", timeout=0.4) == {"connected": True}
    assert calls == [("api/describe", None, 0.2), ("api/state", None, 0.2)]
    assert adapter._http.timeout == 2 and not adapter._http._version_checked
    calls.clear()
    adapter.request("api/state")
    assert calls == [("api/describe", None, 2), ("api/state", None, 2)]


@pytest.mark.parametrize("timeout", [0, -1, True, float("nan"), float("inf"), "1"])
def test_invalid_read_budget_sends_nothing(monkeypatch, timeout):
    adapter = ServiceAdapter("http://127.0.0.1:1", "sensor-reader")
    request = Mock()
    monkeypatch.setattr(adapter._client_type, "_request", request)
    with pytest.raises(ValueError):
        adapter.request("api/state", timeout=timeout)
    request.assert_not_called()


def test_bounded_read_cannot_be_used_to_send_or_retry_a_command(monkeypatch):
    adapter = ServiceAdapter("http://127.0.0.1:1", "sensor-reader")
    request = Mock(side_effect=ServiceError(0, "Read timed out"))
    monkeypatch.setattr(adapter._client_type, "_request", request)
    with pytest.raises(ValueError):
        adapter.request("api/command", {"action": "move"}, timeout=1)
    request.assert_not_called()
    with pytest.raises(ServiceError):
        adapter.request("api/state", timeout=1)
    assert request.call_count == 1


@pytest.mark.parametrize("timeout", [None, 0.3])
def test_console_passes_read_budget_and_always_closes_transport(timeout):
    adapter = Mock()
    adapter.request.return_value = {"connected": True}
    console = SimpleNamespace(_client=Mock(return_value=("reader", adapter)), _close=Mock())
    assert Console.read(console, "stage", "api/state", timeout=timeout) == {"connected": True}
    expected = {} if timeout is None else {"timeout": timeout}
    adapter.request.assert_called_once_with("api/state", **expected)
    console._close.assert_called_once_with(adapter)
    adapter.request.side_effect = OSError("Read failed")
    with pytest.raises(ServiceError):
        Console.read(console, "stage", "api/state", timeout=timeout)
    assert console._close.call_count == 2
