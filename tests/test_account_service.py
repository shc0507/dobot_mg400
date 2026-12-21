"""The shared account is independent of each Console process and of hardware control."""

import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from types import SimpleNamespace

import pytest

from orchestrator.account import gateway
from orchestrator.account.service import AccountError, AccountService
from orchestrator.account.store import StoreError


@pytest.fixture
def lab(tmp_path):
    now = [datetime(2026, 1, 2, 14).timestamp()]
    first, second = [
        AccountService(tmp_path, simulated=True, clock=lambda: now[0]) for _ in range(2)
    ]
    for name in ["Mark", "Bruce"]:
        first.action(dict(action="user_add", name=name), "8082")
    bruce, mark = second.state()["users"]
    profile = second.action(
        dict(action="profile_add", name="Lab", actor_id=mark["id"], key="gw-test-private-value"),
        "8082",
    )["profiles"][0]
    sign = dict(action="activate", actor_id=mark["id"], profile_id=profile["id"], revision=1)
    return SimpleNamespace(
        first=first,
        second=second,
        mark=mark["id"],
        bruce=bruce["id"],
        profile=profile,
        sign=sign,
        now=now,
    )


def _request(service, session):
    return service.complete(
        session_id=session["id"],
        origin="8080",
        operation="connection_test",
        messages=[dict(role="user", content="private prompt")],
    )


def test_one_signer_across_processes_and_persistent_restart(lab, tmp_path):
    barrier = threading.Barrier(2)

    def sign(service):
        barrier.wait()
        try:
            return service.action(lab.sign, "8082")["session"]
        except AccountError as error:
            assert error.status == 409
            return None

    with ThreadPoolExecutor(2) as executor:
        results = list(executor.map(sign, (lab.first, lab.second)))
    assert results.count(None) == 1
    session = lab.first.status()["session"]
    assert session["user_name"] == "Mark"
    assert session["expires_at"] == lab.now[0] + 3600
    again = AccountService(tmp_path, simulated=True, clock=lambda: lab.now[0])
    assert again.status()["session"] == session
    lab.now[0] += 3599
    assert again.state()["session"] == session
    lab.now[0] += 1
    with pytest.raises(AccountError, match="Sign in"):
        _request(lab.first, session)
    assert lab.second.status()["session"] is None
    events = lab.first.report("activity", "today")["events"]
    assert [e["event"] for e in events].count("expired") == 1
    assert events[0]["at"] == session["expires_at"]


def test_upgrade_preserves_existing_key_signer_and_usage(lab, tmp_path):
    session = lab.first.action(lab.sign, "8082")["session"]
    _request(lab.first, session)
    with lab.first.store.transaction() as db:
        original = db.execute("SELECT secret FROM profiles").fetchone()[0]
        db.execute("ALTER TABLE profiles DROP COLUMN model")
    upgraded = AccountService(tmp_path, simulated=True, clock=lambda: lab.now[0])
    state = upgraded.state()
    assert state["profiles"][0]["model"] == state["default_model"] == "anthropic/claude-opus-5-5"
    assert state["session"] == session
    assert state["current"]["requests"] == 1
    with upgraded.store.transaction(write=False) as db:
        assert db.execute("SELECT secret FROM profiles").fetchone()[0] == original


def test_model_change_during_request_applies_to_next_request(lab, monkeypatch, tmp_path):
    session = lab.first.action(lab.sign, "8082")["session"]
    new_model = "openai/gpt-6.1-sol"
    edit = lab.sign | dict(action="profile_edit", model=new_model, actor_id=lab.bruce)
    send = gateway.simulated_complete

    def switch(key, messages, *, model, is_active):
        assert key == "gw-test-private-value" and model == gateway.MODEL
        lab.second.action(edit, "8080")
        return send(key, messages, model=model, is_active=is_active)

    with monkeypatch.context() as patch:
        patch.setattr(gateway, "simulated_complete", switch)
        _request(lab.first, session)
    state = lab.first.state()
    assert state["session"] == session | dict(model=new_model)
    assert state["model"] == state["profiles"][0]["model"] == new_model
    assert state["profiles"][0]["test_status"] is None
    assert state["profiles"][0]["last_test_at"] is None
    assert state["profiles"][0]["masked_key"] == lab.profile["masked_key"]
    with pytest.raises(AccountError, match="changed"):
        lab.first.action(edit, "8082")
    again = AccountService(tmp_path, simulated=True, clock=lambda: lab.now[0])
    assert again.status()["session"] == state["session"]
    _request(again, session)
    assert lab.second.state()["profiles"][0]["test_status"] == "ok"
    usage = lab.first.report("usage", "all")
    assert [row["model"] for row in usage["requests"]] == [new_model, gateway.MODEL]
    assert {row["label"] for row in usage["by_model"]} == {new_model, gateway.MODEL}
    events = lab.first.report("activity", "all")["events"]
    change = next(e for e in events if e["event"] == "profile_edit")
    assert change["actor"] == "Bruce" and new_model in change["detail"]


@pytest.mark.parametrize("model", [None, [], "gpt-6.1-sol", "gw-private-value", "openai/unknown"])
def test_unlisted_model_refused_without_changes(lab, model):
    for data in [
        dict(action="profile_add", name="Other", actor_id=lab.mark, demo=True),
        lab.sign | dict(action="profile_edit"),
    ]:
        with pytest.raises(AccountError) as error:
            lab.first.action(data | dict(model=model), "8080")
        assert error.value.code == "invalid_model"
    assert lab.second.state()["profiles"] == [lab.profile]


def test_renewal_and_stale_tabs(lab):
    session = lab.first.action(lab.sign, "8082")["session"]
    renew = dict(action="extend", actor_id=lab.mark, session_id=session["id"], duration_minutes=90)
    with pytest.raises(AccountError, match="signer"):
        lab.first.action(renew | {"actor_id": lab.bruce}, "8080")
    lab.now[0] += 60
    assert lab.second.action(renew, "8080")["session"]["expires_at"] == lab.now[0] + 5400
    with pytest.raises(AccountError, match="longer"):
        lab.first.action(renew | {"duration_minutes": 60}, "8082")
    lab.first.action(renew | {"duration_minutes": None}, "8082")
    with pytest.raises(AccountError, match="longer"):
        lab.second.action(renew, "8080")
    lab.now[0] += 400 * 86400
    assert lab.second.state()["session"]["expires_at"] is None
    stop = dict(action="disable", session_id=session["id"], actor_id=lab.bruce)
    lab.second.action(stop, "8080")
    assert lab.first.state()["session"] is None
    event = lab.first.report("activity", "today")["events"][0]
    assert (event["actor"], event["event"], event["origin"]) == ("Bruce", "disable", "8080")
    current = lab.first.action(lab.sign, "8082")["session"]
    with pytest.raises(AccountError):
        lab.second.action(stop, "8080")
    assert lab.first.status()["session"] == current


@pytest.mark.parametrize("minutes", [False, 0, -1, 2.5, "60", 525601])
def test_no_implicit_or_invalid_signature(lab, minutes):
    with pytest.raises(AccountError):
        lab.first.action(lab.sign | {"duration_minutes": minutes}, "8082")
    with pytest.raises(AccountError):
        lab.first.action(lab.sign | {"actor_id": ""}, "8082")
    assert lab.first.status()["session"] is None


@pytest.mark.parametrize(
    "change", [{"key": "gw-replacement"}, {"enabled": False}, {"action": "profile_delete"}]
)
def test_key_changes_revoke_access_and_block_reuse(lab, change):
    session = lab.first.action(lab.sign, "8082")["session"]
    edit = lab.sign | {"action": "profile_edit", "actor_id": lab.bruce}
    lab.second.action(edit | change, "8080")
    assert lab.first.state()["session"] is None
    with pytest.raises(AccountError):
        lab.first.action(lab.sign, "8082")
    with pytest.raises(AccountError):
        _request(lab.first, session)
    assert lab.second.report("activity", "today")["events"][1]["actor"] == "Bruce"


def test_directory_archive_and_reports_preserve_identity_snapshots(lab):
    session = lab.first.action(lab.sign, "8082")["session"]
    archive = dict(action="user_archive", user_id=lab.mark)
    with pytest.raises(AccountError):
        lab.first.action(archive, "8082")
    _request(lab.second, session)
    assert lab.first.state()["profiles"][0]["test_status"] == "ok"
    lab.first.action(dict(action="disable", session_id=session["id"], actor_id=lab.mark), "8082")
    lab.first.action(archive, "8082")
    with pytest.raises(AccountError):
        lab.first.action(lab.sign, "8082")
    lab.first.action(archive | dict(action="user_restore"), "8082")
    lab.first.action(archive | dict(action="user_rename", name="M"), "8082")
    lab.second.action(lab.sign | dict(action="profile_edit", name="New"), "8080")
    usage = lab.first.report("usage", "today")["requests"]
    assert len(usage) == 1
    assert (usage[0]["user_name"], usage[0]["profile_name"], usage[0]["origin"]) == (
        "Mark",
        "Lab",
        "8080",
    )
    assert usage[0]["total_tokens"] == 36 and usage[0]["simulated"]
    assert usage[0]["cost_usd"] is None
    before = lab.first.status()["version"]
    lab.now[0] += 86400
    assert lab.first.status()["version"] != before
    assert lab.first.state()["today"]["requests"] == 0


def test_key_is_encrypted_never_in_reports_or_database(lab, tmp_path):
    session = lab.first.action(lab.sign, "8082")["session"]
    _request(lab.first, session)
    data = (tmp_path / "account.sqlite3").read_bytes()
    assert b"gw-test-private-value" not in data
    assert b"private prompt" not in data and b"Simulated reply" not in data
    for body in (
        lab.first.state(),
        lab.first.report("activity", "all"),
        lab.first.report("usage", "all"),
    ):
        assert "gw-test-private-value" not in str(body)
    with pytest.raises(StoreError):
        AccountService(tmp_path, simulated=False)
    (tmp_path / "account.key").rename(tmp_path / "saved.key")
    with pytest.raises(StoreError):
        AccountService(tmp_path, simulated=True)
    assert not (tmp_path / "account.key").exists()


def test_disable_during_request_discards_late_reply_without_holding_transaction(lab, monkeypatch):
    session = lab.first.action(lab.sign, "8082")["session"]

    def finish(key, messages, *, model, is_active):
        assert key == "gw-test-private-value" and is_active()
        lab.second.action(
            dict(action="disable", session_id=session["id"], actor_id=lab.bruce), "8080"
        )
        assert not is_active()
        return dict(text="discard", input_tokens=7, output_tokens=1)

    monkeypatch.setattr(gateway, "simulated_complete", finish)
    with pytest.raises(AccountError, match="ended"):
        _request(lab.first, session)
    request = lab.second.report("usage", "all")["requests"][0]
    assert request["status"] == "session_inactive"
    assert request["total_tokens"] == 8


def test_interrupted_transport_reconciles_once(lab, monkeypatch):
    session = lab.first.action(lab.sign, "8082")["session"]

    def crash(*args, **kwargs):
        raise SystemExit

    monkeypatch.setattr(gateway, "simulated_complete", crash)
    with pytest.raises(SystemExit):
        _request(lab.first, session)
    assert lab.second.state()["profiles"][0]["test_status"] == "running"
    lab.now[0] += gateway.TIMEOUT_S + 20
    assert lab.second.state()["profiles"][0]["test_status"] == "interrupted"
    assert lab.first.report("usage", "all")["requests"][0]["status"] == "interrupted"
    assert len(lab.first.report("usage", "all")["requests"]) == 1
