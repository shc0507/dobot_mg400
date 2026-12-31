"""No external API calls or device actions in chip transfer advice tests."""

import json
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from orchestrator.account import gateway
from orchestrator.account.client import AgentAPI
from orchestrator.account.service import AccountService
from orchestrator.chip_advice import advise, begin

STOP = {
    "outcome": "stopped",
    "direction": "in",
    "phase": "place",
    "code": "SERVO",
    "held": True,
    "chip_at": "cup",
    "resume_allowed": True,
}


@pytest.fixture
def lab(tmp_path, monkeypatch):
    send = Mock(
        return_value={
            "text": '{"choice":"resume","solution":"Resume alignment once."}',
            "input_tokens": 3,
            "output_tokens": 1,
        }
    )
    monkeypatch.setattr(gateway, "complete", send)
    now = [1_800_000_000.0]
    account = AccountService(tmp_path, clock=lambda: now[0])
    actor = account.action(dict(action="user_add", name="Mark"), "8082")["users"][0]["id"]
    profile = account.action(
        dict(action="profile_add", actor_id=actor, name="Test", key="gw-private-test"),
        "8082",
    )["profiles"][0]
    sign = dict(action="activate", actor_id=actor, profile_id=profile["id"], revision=1)
    account.action(sign, "8082")
    return SimpleNamespace(
        service=SimpleNamespace(agent_api=AgentAPI(lambda: account)),
        account=account,
        send=send,
        now=now,
        sign=sign,
    )


def test_signed_question_only_sends_whitelisted_observations(lab):
    pinned = begin(lab.service)
    assert pinned == dict(
        active=True,
        session_id=lab.service.agent_api.active_session_id(),
        signer="Mark",
        expires_at=lab.now[0] + 3600,
        simulated=False,
    )
    evidence = dict(STOP, phase="private note", image="raw", detail="secret", x=30)
    advice = advise(lab.service, pinned, "8082", evidence)
    assert advice["source"] == "agent" and advice["choice"] == "resume"
    lab.send.assert_called_once()
    question = lab.send.call_args.args[1]
    assert json.loads(question[1]["content"]) == {
        "choices": ["review", "resume"],
        "code": "SERVO",
        "phase": "unknown",
        "direction": "in",
        "held": True,
        "chip_at": "cup",
    }
    assert all(s not in str(question) for s in ("gw-", "Mark", pinned["session_id"]))
    entry = lab.account.report("usage", "all")["requests"][0]
    assert entry["operation"] == "chip_transfer.review"
    assert entry["user_name"] == "Mark" and entry["origin"] == "8082"


def test_review_uses_the_profile_model_with_the_original_signature(lab):
    pinned = begin(lab.service)
    model = "openai/gpt-6.1-sol"
    lab.account.action(lab.sign | dict(action="profile_edit", model=model), "8082")
    advice = advise(lab.service, pinned, "8082", STOP)
    assert advice["source"] == "agent"
    lab.send.assert_called_once()
    assert lab.send.call_args.kwargs["model"] == model
    entry = lab.account.report("usage", "all")["requests"][0]
    assert entry["model"] == model and entry["session_id"] == pinned["session_id"]


@pytest.mark.parametrize("text", ["resume", "recheck\nmove", "private", "", None])
def test_reject_unavailable_or_malformed_response(lab, text):
    lab.send.return_value = {"text": text}
    evidence = dict(code="NO_TRENCH_CHIP", recheck_allowed=True)
    advice = advise(lab.service, begin(lab.service), "8082", evidence)
    assert advice["choice"] == "review" and advice["source"] == "operator"
    assert "private" not in str(advice)


def test_expiry_during_request_and_new_signature_do_not_reauthorize(lab):
    def expire(*args, **kwargs):
        lab.now[0] += 3601
        return {"text": "resume"}

    lab.send.side_effect = expire
    pinned = begin(lab.service)
    assert advise(lab.service, pinned, "8082", STOP)["source"] == "operator"
    disabled = begin(lab.service)
    assert not disabled["active"] and disabled["signer"] is None
    lab.account.action(lab.sign, "8082")
    assert begin(lab.service)["session_id"] != pinned["session_id"]
    for session in (pinned, disabled):
        assert advise(lab.service, session, "8082", STOP)["source"] == "operator"
    lab.send.assert_called_once()


def test_no_request_on_completion_or_mandatory_operator_review(lab):
    for evidence in (
        dict(STOP, outcome="done"),
        dict(STOP, resume_allowed=1),
        dict(STOP, held=False),
        dict(STOP, held=None),
        dict(code="CHIP_UNKNOWN"),
    ):
        advice = advise(lab.service, begin(lab.service), "8082", evidence)
        assert advice["source"] == "operator"
    lab.send.assert_not_called()


def test_demo_equipment_never_spends_even_with_a_live_account(lab):
    lab.service.demo = True
    evidence = dict(code="NO_TRENCH_CHIP", recheck_allowed=True)
    advice = advise(lab.service, begin(lab.service), "8082", evidence)
    assert advice["source"] == "simulation" and advice["choice"] == "recheck"
    lab.send.assert_not_called()


def test_account_and_gateway_failures_are_optional(lab):
    assert not begin(SimpleNamespace())["active"]
    lab.send.side_effect = TimeoutError("private")
    advice = advise(lab.service, begin(lab.service), "8082", STOP)
    assert advice["source"] == "operator" and "private" not in str(advice)
    lab.send.assert_called_once()
