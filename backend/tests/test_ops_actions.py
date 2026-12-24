"""BFF·서버 정책·공용 동작 경계. 실제 원장·Dagster·발송기는 사용하지 않는다."""

import base64
import json
from datetime import UTC, datetime
from hashlib import sha256
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest
from fastapi.testclient import TestClient
from kortravelcommon.ops import events
from kortravelcommon.ops.action_handler import ActionDecision
from kortravelcommon.ops.action_store import ActionBegin
from kortravelcommon.ops.ticket import issue_ticket
from ktc.api import ops, ops_access, ops_actions, ops_dagster, ops_reads
from pydantic import ValidationError
from starlette.websockets import WebSocketDisconnect

from .test_ops_live import ORIGIN, _admin_headers, _app, _settings

PREFIX = "/api/v1/admin/ops"
RUN = "cb54652a-ebb3-4816-a45d-40efcc77339f"
KEY = "4f88cd48-19ca-4059-910a-b2d2a82b6c6c"
HEADERS = {**_admin_headers(), "Idempotency-Key": KEY}
ACK = {"action": "failure.ack", "target": {"kind": "failure_signature", "id": "sig"}}
FORCE = {"action": "run.force_terminate", "target": {"kind": "run", "id": RUN},
         "reason": "작업 중단 확인", "confirm_text": RUN[:8]}


def client_for(roles):
    app, _ = _app(_settings(KTC_OPS_USER_ROLES=roles, KT_OPS_LIVE_ALLOWED_ORIGINS=""))
    return TestClient(app, client=("127.0.0.1", 40000), headers=HEADERS)


@pytest.mark.parametrize("roles", [
    {}, {"admin": []},
    {"admin": ["destructive_admin", "failure_operator"]},
])
def test_deny_empty_policy_or_missing_viewer(roles):
    with client_for(roles) as client:
        client.headers.update({"X-KTC-Roles": "admin", "X-Ops-Scopes": "ops:read"})
        for path in ("/capabilities", "/dagster/catalog", "/failures", "/resources", "/actions/" + KEY):
            assert client.get(PREFIX + path).status_code == 403
        assert client.post(PREFIX + "/actions", json=FORCE).status_code == 403


def test_server_env_policy_is_opt_in(monkeypatch):
    monkeypatch.delenv("KTC_OPS_USER_ROLES", raising=False)
    settings = ops_access.Settings(_env_file=None)
    assert not ops_access.policy(settings, "admin").scopes
    monkeypatch.setenv("KTC_OPS_USER_ROLES", '{"ops-example":["viewer","failure_operator"]}')
    settings = ops_access.Settings(_env_file=None)
    caller = ops_access.policy(settings, "ops-example")
    assert caller.scopes == {"ops:read"} and caller.permits("failure.ack")
    assert not caller.permits("run.cancel")
    assert ops_access.policy(settings, "OPS-EXAMPLE").permits("run.cancel"), "이름이 다르면 적지 않은 계정이다"


def test_unknown_role_is_invalid():
    with pytest.raises(ValidationError):
        _settings(KTC_OPS_USER_ROLES={"admin": ["viewer", "admin"]})


def test_viewer_reads_only_aggregates_and_no_free_text(monkeypatch):
    now = datetime.now(UTC)
    row = {"signature": "sig", "state": "open", "job_keys": ["site:job"], "reason": "FAILURE", "step_key": None,
               "error_class": None, "sqlstate": None, "upstream": None, "first_seen_at": now, "last_seen_at": now,
               "count_24h": 1, "count_total": 1, "last_run_id": RUN, "mute_until": None, "sample_message": "private",
               "ack_memo": "private", "ack_at": now, "ack_by": "actor", "channel": None}
    monkeypatch.setattr(ops_reads, "rows", AsyncMock(return_value=[row]))
    with client_for({"admin": ["viewer"]}) as client:
        data = client.get(PREFIX + "/capabilities").json()["data"]
        assert data["actions"] == [] and data["capabilities"] == ["calls", "dagster", "collections", "failures"]
        for path in ("/logs", "/calls/inbound", "/calls/outbound/records", "/calls/foo",
                     "/timeline/foo", "/resources", f"/dagster/runs/{RUN}/events"):
            assert client.get(PREFIX + path).status_code == 403
        response = client.get(PREFIX + "/failures/sig")
        assert response.status_code == 200 and "private" not in response.text
        assert response.json()["data"]["allowed_actions"] == []
        assert response.json()["data"]["ack"] is None
        assert client.post(PREFIX + "/actions", json=ACK).status_code == 403
    with client_for({"admin": ["viewer", "failure_operator"]}) as client:
        info = client.get(PREFIX + "/failures/sig").json()["data"]
        assert [a["action"] for a in info["allowed_actions"]] == [
            "failure.ack", "failure.mute", "failure.unmute",
        ]
        assert info["allowed_actions"][-1]["disabled_reason"] == "NOT_MUTED"
        assert info["sample_message"] is None and info["ack"] is None
    with client_for({"admin": ["viewer", "log_reader"]}) as client:
        info = client.get(PREFIX + "/failures/sig").json()["data"]
        assert info["ack"]["by"] == "actor"


@pytest.mark.parametrize("audit", [False, True])
def test_live_session_hello_subscription_poll_and_audit_rest_agree(monkeypatch, audit):
    roles = ["viewer", "failure_operator"] + (["log_reader"] if audit else [])
    settings = _settings(KTC_OPS_USER_ROLES={"admin": roles})
    engine = MagicMock()
    monkeypatch.setattr(ops, "_engine", lambda *args, **kwargs: engine)
    monkeypatch.setattr(ops, "read_live_position", AsyncMock(return_value=("0", RUN)))
    monkeypatch.setattr(events, "read_watermark", AsyncMock(return_value=(0, RUN)))
    app, runtime = _app(settings)
    monkeypatch.setattr(runtime.hub, "claim_nonce", AsyncMock(return_value=True))
    ticket = issue_ticket(
        ops.ticket_keys(settings)[0], aud=ops.AUDIENCE, origin=ORIGIN,
        sub=sha256(b"concierge-admin:admin").hexdigest()[:24],
        scopes=["ops:read", "ops:logs", "ops:metrics"],
    )
    subs = [{"sub_id": "run", "topic": "dagster.run", "since": "0"},
            {"sub_id": "logs", "topic": "log.tail", "since": "0"}]
    actions = [{"sub_id": "action", "topic": "action", "since": "0"}]

    def poll(client, wanted):
        encoded = base64.urlsafe_b64encode(json.dumps(wanted).encode()).decode().rstrip("=")
        return client.get(PREFIX + "/live/events", params={"subs": encoded})

    with TestClient(app, client=("127.0.0.1", 40000), headers=HEADERS) as client:
        caps = client.get(PREFIX + "/capabilities").json()["data"]
        assert "failure.ack" in caps["actions"]
        assert ("log.tail" in caps["topics"]) == audit and "action" not in caps["topics"]
        session = client.get(PREFIX + "/live/session")
        assert session.headers["cache-control"] == "no-store"
        assert session.json()["scopes"] == (["ops:logs", "ops:read"] if audit else ["ops:read"])
        # 적지 않은 계정은 계정의 권한에 맞는 범위를 받는다.
        for roles, scopes in (("viewer", ["ops:read"]), ("operator", ["ops:logs", "ops:metrics", "ops:read"])):
            other = client.get(PREFIX + "/live/session", headers={"X-KTC-Actor": "second", "X-KTC-Roles": roles})
            assert other.status_code == 200 and other.json()["scopes"] == scopes
        with client.websocket_connect(
            PREFIX + "/live", subprotocols=["kt-ops-live.v1", ticket], headers={"Origin": ORIGIN},
        ) as ws:
            hello = ws.receive_json()
            assert hello["topics_allowed"] == sorted(caps["topics"])
            if not audit:
                ws.send_json({"type": "subscribe", "id": "try", "subs": subs})
                assert ws.receive_json()["code"] == "SCOPE_DENIED"
            # 운영 동작에는 다른 계정의 이름이 있어 실시간으로 내보내지 않는다. 대신 읽는 주소도 같다.
            ws.send_json({"type": "subscribe", "id": "actions", "subs": actions})
            assert ws.receive_json()["code"] == "UNKNOWN_TOPIC"
        assert poll(client, actions).json()["code"] == "UNKNOWN_TOPIC"
        # 적지 않은 계정의 ticket은 서명된 범위만 연다.
        other = issue_ticket(ops.ticket_keys(settings)[0], aud=ops.AUDIENCE, origin=ORIGIN, sub="unlisted", scopes=["ops:read"])
        with client.websocket_connect(
            PREFIX + "/live", subprotocols=["kt-ops-live.v1", other], headers={"Origin": ORIGIN},
        ) as ws:
            topics = ws.receive_json()["topics_allowed"]
            assert "dagster.run" in topics and "action" not in topics
        if not audit:
            denied = poll(client, subs)
            assert denied.status_code == 403 and denied.json()["code"] == "SCOPE_DENIED"
            assert client.get(PREFIX + "/logs?source=audit").status_code == 403
            assert client.get(PREFIX + "/timeline/" + RUN).status_code == 403


def test_ticket_only_narrows_signed_scopes_and_poll_requires_viewer(monkeypatch):
    settings = _settings(KTC_OPS_USER_ROLES={"admin": ["viewer"]})
    app, runtime = _app(settings)
    sub = sha256(b"concierge-admin:admin").hexdigest()[:24]
    assert ops_access.ticket_scopes(settings, sub) == {"ops:read"}
    claim = AsyncMock(return_value=True)
    monkeypatch.setattr(runtime.hub, "claim_nonce", claim)
    # 적지 않은 계정의 범위는 BFF가 ticket에 서명한 것이 전부다. 콘솔을 끄면 그것도 받지 않는다.
    assert ops_access.ticket_scopes(settings, "unlisted") == {"ops:read", "ops:logs", "ops:metrics"}
    assert not ops_access.ticket_scopes(_settings(KTC_OPS_USER_ROLES={}), "unlisted")
    with TestClient(app, client=("127.0.0.1", 40000)) as client:
        for subject, scopes in [(sub, ["ops:logs"]), ("unlisted", ["ops:logs"])]:
            ticket = issue_ticket(ops.ticket_keys(settings)[0], aud=ops.AUDIENCE,
                                  sub=subject, scopes=scopes, origin=ORIGIN)
            with client.websocket_connect(
                PREFIX + "/live", subprotocols=["kt-ops-live.v1", ticket], headers={"Origin": ORIGIN},
            ) as ws, pytest.raises(WebSocketDisconnect) as exc:
                ws.receive_json()
            assert exc.value.code == 4403
        assert all("ops:read" not in c.args[0].scopes for c in claim.await_args_list)
        headers = {**HEADERS, "X-KTC-Actor": "second", "X-KTC-Roles": ""}
        assert client.get(PREFIX + "/live/events", headers=headers).status_code == 403


@pytest.fixture
def ledger(monkeypatch):
    store = AsyncMock()
    store.begin.return_value = ActionBegin("new", None, "token")

    async def complete(**kwargs):
        if kwargs["result"] == "rejected":
            return None
        body = store.begin.await_args.kwargs["body"]
        record = SimpleNamespace(
            state="done", action=body["action"], target_id=body["target"]["id"],
            target_kind=body["target"]["kind"], **kwargs,
        )
        store.get.return_value = record
        return record

    store.complete.side_effect = complete
    monkeypatch.setattr(ops_actions, "ActionStore", lambda *args, **kwargs: store)
    return store


def test_ack_permission_params_and_status(monkeypatch, ledger):
    execute = AsyncMock(return_value=ActionDecision("accepted"))
    monkeypatch.setattr(ops_actions, "execute_failure_action", execute)
    with client_for({"admin": ["viewer", "failure_operator"]}) as client:
        path = PREFIX + "/actions"
        assert client.post(path, json=FORCE).status_code == 403
        for hours in (0, 169, True, "24"):
            body = {**ACK, "action": "failure.mute", "reason": "잠시 경보 중지", "params": {"hours": hours}}
            assert client.post(path, json=body).json()["code"] == "BAD_PARAMS"
        for memo in ("x" * 501, None):
            assert client.post(path, json={**ACK, "params": {"memo": memo}}).status_code == 422
        alias = {**ACK, "target": {"kind": "failure", "id": "sig"}}
        assert client.post(path, json=alias).status_code == 422
        ledger.begin.assert_not_awaited()
        accepted = client.post(path, json={**ACK, "params": {"memo": "확인"}})
        assert accepted.status_code == 200
        assert accepted.json()["data"]["result"] == "accepted"
        assert execute.await_args.args[2].actor == "admin"
        assert client.get(path + "/" + KEY).json()["data"] == accepted.json()["data"]
        ledger.get.assert_awaited_once_with(
            "admin", KEY, allowed_actions=frozenset({"failure.ack", "failure.mute", "failure.unmute"})
        )


def test_force_requires_confirmation_and_own_location(monkeypatch, ledger):
    location = _settings().KTC_DAGSTER_LOCATION
    node = {"__typename": "Run", "jobName": "concierge_batch", "runId": RUN, "tags": [],
            "status": "STARTED", "canTerminate": True,
            "repositoryOrigin": {"repositoryName": "__repository__", "repositoryLocationName": location}}
    mutations = []

    async def fake(_client, method, url, *, json, **kwargs):
        if json["operationName"] == "DagsterOperatorTerminate":
            mutations.append(json)
            data = {"terminateRun": {"__typename": "TerminateRunSuccess", "run": {"runId": RUN}}}
        else:
            data = {"runOrError": node}
        return httpx.Response(200, request=httpx.Request(method, url), json={"data": data})

    monkeypatch.setattr(ops_actions, "bounded_request", fake)
    monkeypatch.setattr(ops_dagster, "bounded_request", fake)
    with client_for({"admin": ["viewer", "destructive_admin"]}) as client:
        path = PREFIX + "/actions"
        assert client.post(path, json=ACK).status_code == 403
        assert client.post(path, json={**FORCE, "confirm_text": "wrong"}).status_code == 422
        ledger.begin.assert_not_awaited()
        detail = client.get(PREFIX + "/dagster/runs/" + RUN).json()["data"]
        allowed = {a["action"]: a for a in detail["allowed_actions"]}
        assert allowed["run.force_terminate"]["confirm_phrase"] == RUN[:8]
        assert allowed["run.cancel"]["tier"] == 2
        node["repositoryOrigin"]["repositoryLocationName"] = "other"
        assert client.post(path, json=FORCE).status_code == 404
        assert not mutations
        node["repositoryOrigin"]["repositoryLocationName"] = location
        response = client.post(path, json=FORCE)
        assert response.status_code == 200 and response.json()["data"]["effect"]["run_id"] == RUN
        assert len(mutations) == 1 and "MARK_AS_CANCELED_IMMEDIATELY" in mutations[0]["query"]


@pytest.mark.parametrize("scenario", ["found", "missing", "timeout", "revoked", "force"])
def test_recovery_observes_before_any_retry(monkeypatch, ledger, scenario):
    action = "run.force_terminate" if scenario == "force" else "run.reexecute"
    ledger.get.return_value = SimpleNamespace(
        actor="admin", action_id=KEY, action=action, target_kind="run", target_id=RUN,
        tier=3 if scenario == "force" else 1, dry_run=False, params={}, result="unknown",
    )
    ledger.reopen_for_recover.return_value = "second"
    replacement = "c145ac48-b395-4bee-886a-a81bba30ef96"
    origin = {"repositoryLocationName": _settings().KTC_DAGSTER_LOCATION, "repositoryName": "__repository__"}
    ledger.resolve_unknown.return_value = SimpleNamespace(
        state="done", result="unchanged", effect={"run_id": replacement}, reason_code=None,
        action_id=KEY, target_id=RUN, target_kind="run", action=action, http_status=200,
    )
    calls = []

    async def fake(_client, method, url, *, json, **kwargs):
        name = json["operationName"]
        calls.append(name)
        if name == "OpsObserveRun":
            data = {"runOrError": {"__typename": "Run", "runId": RUN, "repositoryOrigin": origin,
                                   "status": "STARTED" if scenario == "force" else "FAILURE"}}
        elif name == "OpsReplacement":
            if scenario == "timeout":
                raise TimeoutError()
            rows = [{"runId": replacement, "repositoryOrigin": origin}] if scenario == "found" else []
            data = {"runsOrError": {"__typename": "Runs", "results": rows}}
        else:
            raise AssertionError(name)
        return httpx.Response(200, request=httpx.Request(method, url), json={"data": data})

    monkeypatch.setattr(ops_actions, "bounded_request", fake)
    retry = AsyncMock(return_value=ActionDecision("accepted", effect={"run_id": replacement}))
    monkeypatch.setattr(ops_actions.DagsterActions, "execute", retry)
    roles = ["viewer", "failure_operator" if scenario == "revoked" else "destructive_admin"]
    with client_for({"admin": roles}) as client:
        path = PREFIX + "/actions/" + KEY
        if scenario == "found":
            result = client.get(path).json()["data"]
            assert result["result"] == "unchanged" and result["effect"]["run_id"] == replacement
            ledger.resolve_unknown.assert_awaited_once()
        else:
            ledger.complete.side_effect = None
            ledger.complete.return_value = ledger.resolve_unknown.return_value
            response = client.post(path + "/recover")
            if scenario == "missing":
                assert response.status_code == 200
                ledger.reopen_for_recover.assert_awaited_once()
                retry.assert_awaited_once()
                assert ledger.complete.await_args.kwargs["token"] == "second"
            elif scenario == "revoked":
                assert response.status_code == 404 and not calls
            else:
                assert response.status_code == 409
                assert response.json()["code"] == "RECOVERY_NEEDS_OPERATOR"
        if scenario != "missing":
            ledger.reopen_for_recover.assert_not_awaited()
            retry.assert_not_awaited()
