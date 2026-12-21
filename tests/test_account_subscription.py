"""Personal Claude Code profiles on the real Account routes, without network or devices."""

import json
import runpy
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from orchestrator.account import claude_code, gateway
from orchestrator.account.service import AccountError, AccountService
from orchestrator.chip_advice import advise, begin

HOST = "http://127.0.0.1:8082"
BASE = "/lab/api/console/ws/account/"
CHIP = "/lab/api/console/ws/sample-transfer/chip/state"
TOKEN = "sk-ant-oat01-fake-test-subscription-1234"
STOP = dict(code="NO_TRENCH_CHIP", recheck_allowed=True)
PREVIEW = Path(__file__).resolve().parents[1] / "scripts" / "console_preview.py"
create_app = runpy.run_path(str(PREVIEW))["create_app"]


def _post(client, path="action", **payload):
    return client.post(BASE + path, base_url=HOST, headers={"Origin": HOST}, json=payload)


def _read(client, path="state"):
    response = client.get(BASE + path, base_url=HOST)
    assert response.status_code == 200
    return response.get_json()


@pytest.fixture
def lab(request, tmp_path, monkeypatch):
    def unexpected(*args, **kwargs):
        pytest.fail("A personal profile must never fall back to Token Station.")

    monkeypatch.setattr(gateway, "complete", unexpected)
    send = Mock(return_value=dict(text="OK", input_tokens=4, output_tokens=2))
    monkeypatch.setattr(claude_code, "complete", send)
    live = getattr(request, "param", True)
    app = create_app(tmp_path, live_account=live)
    try:
        owner = app.test_client()
        actor = _post(owner, action="user_add", name="Mark").get_json()["users"][0]["id"]
        _post(owner, action="user_add", name="Bruce")
        added = _post(
            owner,
            action="profile_add",
            actor_id=actor,
            name="Personal",
            provider="claude_code",
            **({"key": TOKEN} if live else {"demo": True}),
        )
        assert added.status_code == 200
        profile = added.get_json()["profiles"][0]
        assert profile["personal_access"] and profile["owner_id"] == actor
        assert profile["model"] == claude_code.MODEL
        assert TOKEN not in added.text and "browser_digest" not in added.text
        assert "HttpOnly" in added.headers["Set-Cookie"]
        assert "SameSite=Strict" in added.headers["Set-Cookie"]
        yield SimpleNamespace(
            owner=owner,
            other=app.test_client(),
            profile=dict(actor_id=actor, profile_id=profile["id"], revision=profile["revision"]),
            send=send,
            service=app.extensions["preview_service"],
        )
    finally:
        app.extensions["preview_close"]()


def _activate(lab):
    response = _post(lab.owner, action="activate", **lab.profile)
    assert response.status_code == 200
    state = response.get_json()
    assert state["provider"] == "Claude Code"
    assert state["session"]["personal_access"] and state["session"]["provider"] == "claude_code"
    return state["session"]["id"]


def test_only_the_personal_browser_and_original_signer_can_use_the_profile(lab):
    other = _read(lab.other)
    assert not other["profiles"][0]["personal_access"]
    bruce = next(user["id"] for user in other["users"] if user["name"] == "Bruce")
    for client, actor in [(lab.other, lab.profile["actor_id"]), (lab.owner, bruce)]:
        params = {**lab.profile, "actor_id": actor}
        assert _post(client, action="activate", **params).status_code == 403
        assert _post(client, action="profile_edit", **params, key=TOKEN).status_code == 403
    sid = _activate(lab)
    public = _read(lab.other, "status")["session"]
    assert public["id"] == sid and not public["personal_access"]
    assert _post(lab.other, "test", session_id=sid).status_code == 403
    assert _post(lab.other, "test", session_id=sid, browser="fake").status_code == 400
    assert (
        _post(
            lab.other,
            action="extend",
            session_id=sid,
            actor_id=lab.profile["actor_id"],
            duration_minutes=120,
        ).status_code
        == 409
    )
    for client, active in [(lab.owner, True), (lab.other, False)]:
        reply = client.get(CHIP, base_url=HOST, headers={"X-MG400-Client": "console-page-test"})
        assert reply.status_code == 200
        assert reply.get_json()["account"]["active"] is active
        assert sid not in reply.text and TOKEN not in reply.text
    assert _read(lab.owner, "usage")["requests"] == []
    assert _post(lab.other, action="disable", actor_id=bruce, session_id=sid).status_code == 200
    assert _read(lab.owner)["session"] is None
    lab.send.assert_not_called()


def test_fixed_test_and_chip_review_pin_browser_without_revealing_credentials(lab, tmp_path):
    sid = _activate(lab)
    reply = _post(lab.owner, "test", session_id=sid)
    assert reply.status_code == 200 and reply.get_json()["message"] == "Claude Code connected."
    assert lab.send.call_args.args == (TOKEN, [{"role": "user", "content": "Reply with OK only."}])
    assert lab.send.call_args.kwargs["model"] == claude_code.MODEL
    with lab.owner:
        _read(lab.owner)
        pinned = begin(lab.service)
    with lab.other:
        _read(lab.other)
        assert not begin(lab.service)["active"]
    # A real recovery worker runs outside the Flask request context.
    worker = SimpleNamespace(agent_api=lab.service.agent_api)
    fields = dict(session_id=sid, messages=[{"role": "user", "content": "Test"}], origin="8082")
    with pytest.raises(AccountError, match="browser"):
        worker.agent_api.complete(**fields, operation="chip_transfer.review")
    with pytest.raises(AccountError, match="Chip Transfer"):
        worker.agent_api.complete(**fields, browser=pinned["browser"], operation="other")
    lab.send.return_value = dict(
        text='{"choice":"recheck","solution":"Inspect the crucible once."}',
        input_tokens=20,
        output_tokens=6,
    )
    result = advise(worker, pinned, "8082", STOP)
    assert result["source"] == "agent" and result["choice"] == "recheck"
    assert lab.send.call_count == 2 and lab.send.call_args.args[0] == TOKEN
    assert TOKEN not in str(lab.send.call_args.args[1])
    assert pinned["browser"] not in str(lab.send.call_args.args[1])
    rows = _read(lab.owner, "usage")["requests"]
    assert {r["operation"] for r in rows} == {"chip_transfer.review", "connection_test"}
    assert all(r["model"] == claude_code.MODEL and r["cost_usd"] is None for r in rows)
    for path in ("state", "status", "usage", "activity", "usage.csv", "activity.csv"):
        text = lab.other.get(BASE + path, base_url=HOST).text
        assert TOKEN not in text and pinned["browser"] not in text
        assert "Inspect the crucible once." not in text
    assert TOKEN.encode() not in (tmp_path / "account-live" / "account.sqlite3").read_bytes()
    assert (
        _post(lab.owner, action="profile_edit", **lab.profile, key=TOKEN + "new").status_code == 200
    )
    assert advise(worker, pinned, "8082", STOP)["source"] == "operator"
    assert lab.send.call_count == 2


def test_private_provider_failures_and_invalid_profile_inputs_never_fall_back(lab):
    for values in (
        dict(provider="token_station", key=TOKEN),
        dict(provider="claude_code", key="gw-should-not-work"),
        dict(provider="claude_code", key=TOKEN, model=gateway.MODEL),
        dict(provider="token_station", key="gw-test-demo", model=claude_code.MODEL),
        dict(provider="other", key=TOKEN),
    ):
        response = _post(
            lab.owner, action="profile_add", actor_id=lab.profile["actor_id"], name="New", **values
        )
        assert response.status_code == 400 and TOKEN not in response.text
    assert _post(lab.owner, action="user_add", name=TOKEN).status_code == 400
    assert _post(lab.owner, action="profile_edit", **lab.profile, name=TOKEN).status_code == 400
    assert (
        _post(lab.owner, action="profile_edit", **lab.profile, provider="token_station").status_code
        == 400
    )
    sid = _activate(lab)
    lab.send.side_effect = RuntimeError(TOKEN)
    reply = _post(lab.owner, "test", session_id=sid)
    assert reply.status_code == 502 and reply.get_json()["code"] == "claude_failed"
    assert TOKEN not in reply.text and "Token Station" not in reply.text
    assert TOKEN not in json.dumps(_read(lab.owner, "activity"))
    lab.send.assert_called_once()


@pytest.mark.parametrize("lab", [True, False], indirect=True)
def test_equipment_preview_never_uses_subscription_even_with_live_account(lab):
    sid = _activate(lab)
    with lab.owner:
        _read(lab.owner)
        pinned = begin(lab.service)
    assert advise(lab.service, pinned, "8082", STOP)["source"] == "simulation"
    if pinned["simulated"]:
        assert _post(lab.owner, "test", session_id=sid).get_json()["simulated"]
        assert _read(lab.owner, "usage")["requests"][0]["simulated"]
    lab.send.assert_not_called()


def test_pre_provider_store_keeps_station_model_key_and_shared_signer(tmp_path):
    old = AccountService(tmp_path, simulated=True)
    actor = old.action(dict(action="user_add", name="Mark"), "8082")["users"][0]["id"]
    profile = old.action(
        dict(
            action="profile_add", name="Lab", actor_id=actor, demo=True, model="openai/gpt-6.1-sol"
        ),
        "8082",
    )["profiles"][0]
    session = old.action(
        dict(
            action="activate",
            actor_id=actor,
            profile_id=profile["id"],
            revision=profile["revision"],
        ),
        "8082",
    )["session"]
    with old.store.transaction() as db:
        secret = db.execute("SELECT secret FROM profiles").fetchone()[0]
        db.execute("ALTER TABLE profiles DROP COLUMN provider")
        db.execute("ALTER TABLE profiles DROP COLUMN owner_id")
        db.execute("ALTER TABLE profiles DROP COLUMN browser_digest")
    current = AccountService(tmp_path, simulated=True)
    state = current.state()
    assert state["session"] == session
    assert state["profiles"][0] == profile
    assert profile["provider"] == "token_station" and session["model"] == "openai/gpt-6.1-sol"
    with current.store.transaction(write=False) as db:
        assert db.execute("SELECT secret FROM profiles").fetchone()[0] == secret
