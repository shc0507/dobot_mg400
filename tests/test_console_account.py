"""Exercise the actual preview routes on two local Console origins."""

import runpy
from contextlib import ExitStack
from pathlib import Path

import pytest

from orchestrator.account import gateway
from orchestrator.account.service import AccountError

PREVIEW = Path(__file__).resolve().parents[1] / "scripts" / "console_preview.py"
create_app = runpy.run_path(str(PREVIEW))["create_app"]

BASE = "/lab/api/console/ws/account"


@pytest.fixture
def consoles(tmp_path, monkeypatch):
    def unexpected(*args, **kwargs):
        pytest.fail("A simulated workspace invoked the live gateway.")

    monkeypatch.setattr(gateway, "complete", unexpected)
    with ExitStack() as stack:
        apps = []
        for live in [False, False, True]:
            app = create_app(tmp_path, live_account=live)
            stack.callback(app.extensions["preview_close"])
            apps.append(app.test_client())
        yield apps


def _post(client, path="action", port=8082, **payload):
    host = f"http://127.0.0.1:{port}"
    return client.post(f"{BASE}/{path}", base_url=host, headers={"Origin": host}, json=payload)


def _enable(client, **credential):
    user = _post(client, action="user_add", name="Mark").get_json()["users"][0]
    profile = _post(
        client, action="profile_add", actor_id=user["id"], name="Token Station", **credential
    ).get_json()["profiles"][0]
    result = _post(
        client,
        action="activate",
        profile_id=profile["id"],
        actor_id=user["id"],
        revision=profile["revision"],
    )
    assert result.status_code == 200
    return result.get_json()["session"]


def test_preview_sharing_and_csv_exports(consoles):
    first, second, live = consoles
    html = first.get("/lab/").text
    assert html.index('data-workspace="account"') < html.index('data-workspace="position-finder"')
    session = _enable(first, demo=True)
    assert second.get(BASE + "/status").get_json()["session"] == session
    assert live.get(BASE + "/state").get_json()["profiles"] == []
    assert live.get(BASE + "/status").get_json()["simulated"] is False
    assert _post(live, "test", session_id=session["id"]).status_code == 409
    assert _post(second, "test", 8080, session_id=session["id"]).get_json()["simulated"]
    usage = first.get(BASE + "/usage?range=7d").get_json()["requests"]
    assert usage[0]["origin"] == "8080"
    assert usage[0]["user_name"] == "Mark"
    assert first.get(BASE + "/usage?range=bogus").status_code == 400
    for kind in ["usage", "activity"]:
        response = second.get(f"{BASE}/{kind}.csv?range=all")
        assert response.mimetype == "text/csv"
        assert "Mark" in response.text and "Token Station" in response.text
        assert "no-store" in response.headers["Cache-Control"]
        assert "gw-" not in response.text


def test_predefined_function_uses_signed_session_without_a_browser_prompt_route(consoles):
    first, second, _ = consoles
    api = second.application.extensions["preview_service"].agent_api
    with pytest.raises(AccountError, match="Sign in"):
        api.active_session_id()
    session = _enable(first, demo=True)
    task_id = api.active_session_id()
    assert task_id == session["id"]
    params = dict(
        session_id=task_id,
        operation="example.review",
        origin="8080",
        messages=[{"role": "user", "content": "Review example data."}],
    )
    result = api.complete(**params)
    assert result["text"] and result["input_tokens"] > 0
    record = first.get(BASE + "/usage").get_json()["requests"][0]
    assert record["operation"] == "example.review"
    assert record["user_name"] == "Mark" and record["origin"] == "8080"
    assert _post(first, "complete", **params).status_code == 404
    actor = session["user_id"]
    _post(first, action="disable", session_id=task_id, actor_id=actor)
    _post(first, action="activate", profile_id=session["profile_id"], revision=1, actor_id=actor)
    assert api.active_session_id() != task_id
    with pytest.raises(AccountError, match="Sign in"):
        api.complete(**params)
    assert first.get(BASE + "/state").get_json()["current"]["requests"] == 0


def test_only_fixed_live_test_after_signature(consoles, monkeypatch):
    client = consoles[2]
    key = "gw-private-credential"
    calls = []

    def send(token, messages, *, model, is_active):
        calls.append(messages)
        assert token == key and is_active()
        assert model == "openai/gpt-6.1-sol"
        return dict(text="private reply", input_tokens=3, output_tokens=2, cost_usd=0.014)

    monkeypatch.setattr(gateway, "complete", send)
    state = client.get(BASE + "/state").get_json()
    assert len(state["models"]) == 16 and state["default_model"] == gateway.MODEL
    session = _enable(client, key=key, model="openai/gpt-6.1-sol")
    assert session["model"] == "openai/gpt-6.1-sol"
    assert _post(client, "test", session_id=session["id"], model=gateway.MODEL).status_code == 400
    assert _post(client, "test", session_id=session["id"], messages=[]).status_code == 400
    assert not calls
    result = _post(client, "test", session_id=session["id"])
    assert result.status_code == 200 and result.get_json()["simulated"] is False
    assert calls == [[{"role": "user", "content": "Reply with OK only."}]]
    assert client.get(BASE + "/state").get_json()["current"]["cost_usd"] == 0.014
    for response in [result] + [
        client.get(BASE + url) for url in ("/status", "/state", "/usage", "/activity")
    ]:
        assert key not in response.text and "private reply" not in response.text

    def failed(*args, **kwargs):
        raise RuntimeError(key)

    monkeypatch.setattr(gateway, "complete", failed)
    response = _post(client, "test", session_id=session["id"])
    assert response.status_code == 502 and key not in response.text
    assert (
        client.get(BASE + "/state").get_json()["profiles"][0]["test_status"]
        == "gateway_unavailable"
    )


def test_account_writes_require_valid_input_and_origin(consoles):
    client = consoles[0]
    request = dict(action="user_add", name="Mark")
    assert (
        client.post(
            BASE + "/action", json=request, headers={"Origin": "http://127.0.0.1:8080"}
        ).status_code
        == 403
    )
    assert (
        client.post(
            BASE + "/action", json=request, headers={"Authorization": "Bearer invalid"}
        ).status_code
        == 401
    )
    assert client.post(BASE + "/action", json=[]).status_code == 400
    assert client.post(BASE + "/action", data="text").status_code == 400
    assert _post(client, action="user_add", name="gw-private-value").status_code == 400
    assert not client.get(BASE + "/state").get_json()["users"]
