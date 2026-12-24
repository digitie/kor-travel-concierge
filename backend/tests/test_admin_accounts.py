# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 kor-travel-concierge contributors
"""관리 화면 계정마다의 권한과 작업 기록의 이름(ADR-56)."""

from __future__ import annotations

import json
from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from ktc.core.admin_roles import require_admin_session
from ktc.core.config import Settings, get_settings
from ktc.core.database import get_repeatable_read_session, get_session
from ktc.core.request_actor import request_actor
from ktc.core.security import require_admin_role
from ktc.models import AuditLog, CrawlRun, ExtractedPlaceCandidate, MatchStatus, TravelPlace, YoutubeVideo
from ktc.services import audit_service, place_service
from main import app
from tests.test_review_bulk import _seed_candidates

SECRET = "proxy-secret-with-enough-length"
STATIC_KEY = "fake-operator-key-0Qw8Zr2Lm5Tb7Xc4"
V1 = "/api/v1"
BULK = f"{V1}/destinations/unmatched/bulk"

# 운영자가 쓸 수 있는 쓰기. 새 쓰기 API는 여기에 적거나 관리자만 쓰게 한다. 자료를 지우는 것은 적지 않는다.
OPERATOR_WRITES = {
    ("POST", "/harvest"),
    ("POST", "/jobs/poi-batch"),
    ("POST", "/destinations/reprocess"),
    ("POST", "/harvest/{job_id}/transcript"),
    ("POST", "/place-search/opinion"),
    ("POST", "/runs/{job_id}/stop"),
    ("POST", "/runs/{job_id}/restart"),
    ("POST", "/runs/{job_id}/acknowledge"),
    ("PATCH", "/source-targets/{target_id}"),
    ("POST", "/source-targets/{target_id}/run-now"),
    # 삭제만 관리자가 한다. 본문을 보고 가른다(아래 시험).
    ("POST", "/destinations/unmatched/bulk/preview"),
    ("POST", "/destinations/unmatched/bulk/execute"),
    ("POST", "/destinations/{place_id}/correct"),
    ("POST", "/destinations/{place_id}/deep-research"),
    ("POST", "/destinations/unmatched/{candidate_id}/resolve"),
    ("POST", "/destinations/unmatched/{candidate_id}/reopen"),
    ("POST", "/destinations/audit/{candidate_id}"),
    # 로그인 경계. 브라우저에서는 BFF가 막는다.
    ("POST", "/admin/auth-events"),
}


@pytest.fixture
async def client(session_factory):
    async def override_session():
        async with session_factory() as s:
            yield s

    settings = Settings(APP_ENV="production", API_AUTH_ENABLED=True, API_KEYS=STATIC_KEY,
                        KTC_ADMIN_PROXY_SECRET=SECRET)
    app.dependency_overrides[get_session] = override_session
    app.dependency_overrides[get_repeatable_read_session] = override_session
    app.dependency_overrides[get_settings] = lambda: settings
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        yield ac
    app.dependency_overrides.clear()
    request_actor.set(None)


def _as(actor: str, roles: str) -> dict[str, str]:
    return {"X-KTC-Actor": actor, "X-KTC-Admin-Proxy-Secret": SECRET, "X-KTC-Roles": roles}


def test_every_write_is_admin_only_or_listed_for_operators():
    from ktc.api.routes import router

    open_writes = set()
    for route in router.routes:
        calls = {dependency.call for dependency in route.dependant.dependencies}
        if calls & {require_admin_role, require_admin_session}:
            continue
        open_writes |= {
            (method, route.path.removeprefix(V1))
            for method in route.methods - {"GET", "HEAD", "DELETE"}
        }
    assert open_writes == OPERATOR_WRITES


async def test_only_admin_deletes_in_bulk(client, session):
    ids = await _seed_candidates(session, prefix="accounts-bulk", states=[MatchStatus.NEEDS_REVIEW] * 2)

    def scope(candidate_id: int) -> dict:
        return {"kind": "selection", "candidate_ids": [candidate_id]}

    body = {"action": "delete", "scope": scope(ids[0])}
    assert (await client.post(f"{BULK}/preview", headers=_as("lee", "operator"), json=body)).status_code == 403
    preview = await client.post(f"{BULK}/preview", headers=_as("lee", "admin"), json=body)
    assert preview.status_code == 200
    execute = {
        "operation_id": preview.json()["operation_id"],
        "confirmation_token": preview.json()["confirmation_token"],
        "request_id": str(uuid4()), "cursor": None,
    }
    # 미리보기 뒤에 운영자로 바뀐 계정은 실행하지 못한다.
    denied = await client.post(f"{BULK}/execute", headers=_as("lee", "operator"), json=execute)
    assert denied.status_code == 403
    done = await client.post(f"{BULK}/execute", headers=_as("lee", "admin"), json=execute)
    assert done.status_code == 200, done.text

    # 제외는 운영자도 한다.
    body = {"action": "ignore", "scope": scope(ids[1])}
    preview = await client.post(f"{BULK}/preview", headers=_as("kim", "operator"), json=body)
    assert preview.status_code == 200
    done = await client.post(f"{BULK}/execute", headers=_as("kim", "operator"), json={
        "operation_id": preview.json()["operation_id"],
        "confirmation_token": preview.json()["confirmation_token"],
        "request_id": str(uuid4()), "cursor": None,
    })
    assert done.status_code == 200, done.text


async def _confirm(client, candidate_id: int, **place) -> tuple[int, str]:
    """운영자가 후보를 확정한다. 장소 번호와 되돌리기 token을 준다."""
    detail = await client.get(f"{V1}/destinations/candidates/{candidate_id}/detail", headers=_as("kim", "operator"))
    response = await client.post(
        f"{V1}/destinations/unmatched/{candidate_id}/resolve", headers=_as("kim", "operator"),
        json={"client_operation_id": str(uuid4()), "expected_revision": detail.json()["list_item"]["state_revision"], **place},
    )
    assert response.status_code == 200, response.text
    return response.json()["place"]["place_id"], response.json()["undo"]["token"]


CREATE = {"action": "create_place", "corrected_name": "새 장소", "latitude": 35.0, "longitude": 129.0}


async def _states(session, ids: list[int]) -> list[tuple[str, int | None]]:
    session.expire_all()
    rows = [await session.get(ExtractedPlaceCandidate, candidate_id) for candidate_id in ids]
    return [(str(getattr(row.match_status, "value", row.match_status)), row.matched_place_id) for row in rows]


async def test_only_admin_reopens_when_the_place_is_deleted(client, session):
    (candidate_id,) = await _seed_candidates(session, prefix="accounts-reopen", states=[MatchStatus.NEEDS_REVIEW])
    place_id, token = await _confirm(client, candidate_id, **CREATE)
    before = await _states(session, [candidate_id])
    path = f"{V1}/destinations/unmatched/{candidate_id}/reopen"

    denied = await client.post(path, headers=_as("kim", "operator"), json={"undo_token": token})
    assert denied.status_code == 403
    assert "관리자만" in denied.json()["detail"]
    assert await _states(session, [candidate_id]) == before
    assert await session.get(TravelPlace, place_id) is not None

    done = await client.post(path, headers=_as("lee", "admin"), json={"undo_token": token})
    assert done.status_code == 200, done.text
    assert done.json()["deleted_place_id"] == place_id


async def test_operator_reopens_when_no_place_is_deleted(client, session):
    ids = await _seed_candidates(session, prefix="accounts-reopen-shared", states=[MatchStatus.NEEDS_REVIEW] * 3)
    place_id, _ = await _confirm(client, ids[0], **CREATE)
    # 다른 후보도 쓰는 장소는 연결만 풀린다.
    _, shared = await _confirm(client, ids[1], action="match_existing", place_id=place_id)
    done = await client.post(
        f"{V1}/destinations/unmatched/{ids[1]}/reopen", headers=_as("kim", "operator"), json={"undo_token": shared},
    )
    assert done.status_code == 200, done.text
    assert done.json()["deleted_place_id"] is None
    # 제외한 후보의 복구.
    ignored = await client.post(
        f"{V1}/destinations/unmatched/{ids[2]}/resolve", headers=_as("kim", "operator"),
        json={"client_operation_id": str(uuid4()), "expected_revision": 1, "action": "ignore"},
    )
    done = await client.post(
        f"{V1}/destinations/unmatched/{ids[2]}/reopen", headers=_as("kim", "operator"),
        json={"undo_token": ignored.json()["undo"]["token"]},
    )
    assert done.status_code == 200, done.text


async def test_bulk_reopen_is_refused_as_a_whole_when_a_place_is_deleted(client, session):
    async def preview(name: str, roles: str, candidate_ids: list[int]):
        return await client.post(f"{BULK}/preview", headers=_as(name, roles), json={
            "action": "reopen", "scope": {"kind": "selection", "candidate_ids": candidate_ids},
        })

    async def execute(name: str, roles: str, body: dict):
        return await client.post(f"{BULK}/execute", headers=_as(name, roles), json={
            "operation_id": body["operation_id"], "confirmation_token": body["confirmation_token"],
            "request_id": str(uuid4()), "cursor": None,
        })

    first, second, ignored = ids = await _seed_candidates(
        session, prefix="accounts-bulk-reopen",
        states=[MatchStatus.NEEDS_REVIEW, MatchStatus.NEEDS_REVIEW, MatchStatus.IGNORED],
    )
    place_id, _ = await _confirm(client, first, **CREATE)
    _, second_token = await _confirm(client, second, action="match_existing", place_id=place_id)

    # 하나씩은 장소가 남지만 둘을 함께 되돌리면 지워진다.
    assert (await preview("kim", "operator", ids)).status_code == 403
    allowed = await preview("kim", "operator", [ignored, first])
    assert allowed.status_code == 200, allowed.text

    # 미리보기 뒤에 다른 후보의 연결이 풀리면 실행에서 전체를 거절한다.
    path = f"{V1}/destinations/unmatched/{second}/reopen"
    assert (await client.post(path, headers=_as("lee", "admin"), json={"undo_token": second_token})).status_code == 200
    before = await _states(session, ids)
    denied = await execute("kim", "operator", allowed.json())
    assert denied.status_code == 403
    assert "관리자만" in denied.json()["detail"]
    assert await _states(session, ids) == before
    assert await session.get(TravelPlace, place_id) is not None

    by_admin = await preview("lee", "admin", [ignored, first])
    done = await execute("lee", "admin", by_admin.json())
    assert (done.status_code, done.json()["succeeded"]) == (200, 2)
    session.expire_all()
    assert await session.get(TravelPlace, place_id) is None


async def test_bulk_reopen_checks_every_chunk_before_the_first(client, session, monkeypatch):
    monkeypatch.setattr(place_service, "REVIEW_BULK_CHUNK_SIZE", 1)
    first, second = ids = await _seed_candidates(session, prefix="accounts-chunks", states=[MatchStatus.NEEDS_REVIEW] * 2)
    place_id, _ = await _confirm(client, first, **CREATE)
    await _confirm(client, second, action="match_existing", place_id=place_id)
    # 관리자였을 때 만든 미리보기를 운영자가 된 뒤에 실행한다.
    preview = await client.post(f"{BULK}/preview", headers=_as("lee", "admin"), json={
        "action": "reopen", "scope": {"kind": "selection", "candidate_ids": ids},
    })
    before = await _states(session, ids)
    denied = await client.post(f"{BULK}/execute", headers=_as("lee", "operator"), json={
        "operation_id": preview.json()["operation_id"], "confirmation_token": preview.json()["confirmation_token"],
        "request_id": str(uuid4()), "cursor": None,
    })
    assert denied.status_code == 403
    assert await _states(session, ids) == before


async def test_only_admin_excludes_video_and_reads_audit_logs(client, session):
    session.add(YoutubeVideo(video_id="accounts-exclude", title="제외 대상", url="https://example.test/v", channel_id="accounts"))
    await session.commit()
    path = f"{V1}/destinations/videos/accounts-exclude/exclude"
    logs = f"{V1}/audit-logs"
    assert (await client.post(path, headers=_as("kim", "operator"))).status_code == 403
    assert (await client.get(logs, headers=_as("kim", "operator"))).status_code == 403
    assert (await client.post(path, headers=_as("lee", "admin"))).status_code == 200
    first = (await client.get(logs, headers=_as("lee", "admin"))).json()[0]
    assert (first["action"], first["payload"]["actor"]) == ("video.exclude", "lee")
    # 서버 키는 지금처럼 쓴다.
    assert (await client.get(logs, headers={"X-API-Key": STATIC_KEY})).status_code == 200


async def test_operator_body_cannot_widen_a_job(client, session):
    """작업을 만드는 API는 본문에서 정한 항목만 작업에 넘긴다. 모르는 항목은 버린다."""
    session.add_all([
        YoutubeVideo(video_id="body-video", title="재전사", url="https://example.test/v", channel_id="accounts",
                     duration_seconds=60),
        place := TravelPlace(name="해운대", latitude=35.1587, longitude=129.1604),
    ])
    await session.commit()
    extra = {"actor": "admin", "run_config": {"ops": {}}, "tags": {"x": "y"}, "job_type": "deep_research"}
    paid = {"search_model": "gpt-6-luna", "model": "gpt-6-luna"}

    async def run_payload(path: str, body: dict) -> dict:
        response = await client.post(V1 + path, headers=_as("kim", "operator"), json={**body, **extra, **paid})
        assert response.status_code == 200, response.text
        result = response.json()
        run_id = result["job_ids"][0] if "job_ids" in result else result["job_id"]
        payload = await session.scalar(select(CrawlRun.payload_json).where(CrawlRun.id == int(run_id)))
        return json.loads(payload)

    whisper = {"video_ids": ["body-video"], "force_whisper": True}
    for path, body in (
        ("/harvest", {"query": "부산"}),
        ("/destinations/reprocess", {**whisper, "whisper_model": "small"}),
        (f"/destinations/{place.place_id}/deep-research", {}),
    ):
        assert not (await run_payload(path, body)).keys() & {*extra, *paid}, path

    # 전사 모델은 크기만 받는다. 저장소 이름이나 서버 경로는 받지 않는다.
    for model in ("someone/other-model", "/tmp/model", "large-v3", ""):
        response = await client.post(
            f"{V1}/destinations/reprocess", headers=_as("kim", "operator"), json={**whisper, "whisper_model": model}
        )
        assert response.status_code == 422, model


async def test_reviewer_is_the_signed_in_account(client, session):
    (candidate_id,) = await _seed_candidates(session, prefix="accounts-reviewer", states=[MatchStatus.NEEDS_REVIEW])
    response = await client.post(
        f"{V1}/destinations/unmatched/{candidate_id}/resolve", headers=_as("kim", "operator"),
        json={"client_operation_id": str(uuid4()), "expected_revision": 1, "action": "ignore",
              "reviewed_by": "lee", "actor": "lee"},
    )
    assert response.status_code == 200, response.text
    log = await session.scalar(select(AuditLog.payload_json).where(AuditLog.action == "candidate.resolve"))
    assert json.loads(log)["actor"] == "kim"
    assert "lee" not in log


async def test_audit_logs_name_each_account(client, session):
    async def harvest(headers: dict[str, str], keyword: str) -> dict:
        response = await client.post(f"{V1}/harvest", headers=headers, json={"query": keyword})
        assert response.status_code == 200, response.text
        log = await session.scalar(
            select(AuditLog).where(AuditLog.action == "harvest.create").order_by(AuditLog.id.desc())
        )
        return json.loads(log.payload_json)

    assert (await harvest(_as("kim", "operator"), "서울"))["actor"] == "kim"
    assert (await harvest(_as("lee", "admin"), "부산"))["actor"] == "lee"
    # 관리 화면이 아닌 요청에는 앞 요청의 이름이 남지 않는다.
    assert "actor" not in await harvest({"X-API-Key": STATIC_KEY}, "대구")


async def test_audit_log_keeps_the_callers_actor(session):
    token = request_actor.set("kim")
    try:
        common = {"actor_type": "web", "action": "unit", "target_type": "unit"}
        kept = await audit_service.record(session, **common, payload={"actor": "other", "n": 1})
        added = await audit_service.record(session, **common)
    finally:
        request_actor.reset(token)
    assert json.loads(kept.payload_json) == {"actor": "other", "n": 1}
    assert json.loads(added.payload_json) == {"actor": "kim"}


@pytest.mark.parametrize("path", [f"{V1}/runs", f"{V1}/destinations", f"{V1}/admin/me"])
async def test_failed_proxy_authentication_is_not_replaced_by_another(client, path):
    key = {"X-API-Key": STATIC_KEY}
    for headers in (
        {"X-KTC-Admin-Proxy-Secret": "wrong"},
        {"X-KTC-Actor": "kim"},
        {"X-KTC-Roles": "admin"},
        {**_as("kim", "admin"), "X-KTC-Admin-Proxy-Secret": "wrong"},
        {**_as("", "admin")},
    ):
        assert (await client.get(path, headers={**key, **headers})).status_code == 403


async def test_server_calls_without_proxy_headers_still_work(client):
    """다른 서버는 관리자 proxy 헤더 없이 `X-API-Key`만 보낸다. MCP와 Dagster는 이 API를 거치지 않는다."""
    for path in ("/runs", "/destinations", "/features/snapshot"):
        response = await client.get(V1 + path, headers={"X-API-Key": STATIC_KEY})
        assert response.status_code == 200, response.text
