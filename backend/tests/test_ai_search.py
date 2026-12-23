# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Youn-sok Choi (digitie)
"""장소 심층 조사 경계. 실제 공급자와 통신하지 않는다."""

import asyncio
import json
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from kortravelcommon.ai_search import providers
from sqlalchemy import select

from ktc.core import database
from ktc.core.config import Settings, get_settings
from ktc.core.database import get_session
from ktc.etl import deep_research_service as research
from ktc.etl import gemini_rate_limiter as limiter
from ktc.etl import llm_client
from ktc.models import AuditLog, CrawlRun, LlmRateState, TravelPlace
from ktc.services import ai_search_service, crawl_run_service
from main import app
from ktc.jobs import handlers
from tests.crawl_harness import run_pending

PATH = "/api/v1/settings/ai-search"
OWNER = {"X-KTC-Actor": "operator-A", "X-KTC-Admin-Proxy-Secret": "test-proxy", "X-KTC-Roles": "admin"}
OTHER = {**OWNER, "X-KTC-Actor": "admin"}
STATIC_KEY = "fake-operator-key-0Qw8Zr2Lm5Tb7Xc4"
KEY = {"X-API-Key": STATIC_KEY}
GPT = "gpt-6-luna"
CLAUDE = "claude-haiku-5-5"


@pytest.fixture
async def client(session_factory, monkeypatch):
    settings = Settings(
        _env_file=None,
        APP_ENV="production",
        API_AUTH_ENABLED=True,
        KTC_ADMIN_USERNAME="operator-A",
        KTC_ADMIN_PROXY_SECRET="test-proxy",
        API_KEYS=STATIC_KEY,
        KTC_OPENAI_API_KEY="fixture-openai",
        KTC_ANTHROPIC_API_KEY="",
        GEMINI_RATE_RPM=1,
    )

    async def override_session():
        async with session_factory() as db:
            yield db

    monkeypatch.setitem(app.dependency_overrides, get_session, override_session)
    monkeypatch.setitem(app.dependency_overrides, get_settings, lambda: settings)
    monkeypatch.setattr(llm_client, "get_settings", lambda: settings)
    monkeypatch.setattr(limiter, "get_settings", lambda: settings)
    monkeypatch.setattr(limiter, "async_session_factory", session_factory)
    monkeypatch.setattr(database, "async_session_factory", session_factory)
    monkeypatch.setattr(providers, "fetch", AsyncMock(side_effect=AssertionError("외부 호출 금지")))
    monkeypatch.setattr(
        llm_client, "complete_json", AsyncMock(side_effect=AssertionError("대체 호출 금지"))
    )
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        yield ac


@pytest.fixture
async def place(session):
    item = TravelPlace(name="골목길", latitude=37.57, longitude=126.99)
    session.add(item)
    await session.commit()
    return item


async def test_settings_require_proxy_and_only_configured_owner_can_save(client, session):
    for headers in (KEY, {**KEY, "X-KTC-Actor": "operator-A"}):
        assert (await client.get(PATH, headers=headers)).status_code == 403
        assert (await client.put(PATH, headers=headers, json={"model": GPT})).status_code == 403
    response = await client.get(PATH, headers=OTHER)
    assert response.json()["can_edit"] is False
    assert response.json()["model"] == "default"
    assert {m["id"]: m["available"] for m in response.json()["models"]} == {
        "default": True,
        GPT: True,
        CLAUDE: False,
    }
    assert (await client.put(PATH, headers=OTHER, json={"model": GPT})).status_code == 403
    for data, code in (
        ({"model": CLAUDE}, 409),
        ({"model": "other"}, 422),
        ({"model": GPT, "api_key": "ignored"}, 422),
    ):
        assert (await client.put(PATH, headers=OWNER, json=data)).status_code == code
    saved = await client.put(PATH, headers=OWNER, json={"model": GPT})
    assert saved.json() == (await client.get(PATH, headers=OWNER)).json()
    assert saved.json()["can_edit"] and saved.json()["model"] == GPT
    assert "fixture-openai" not in saved.text
    # 런타임 설정은 관리자 proxy 전용이다. admin API 키로는 읽거나 바꿀 수 없다.
    assert (await client.get("/api/v1/settings", headers=KEY)).status_code == 403
    assert (
        await client.post("/api/v1/settings", headers=KEY, json={"ai_preprompt": "x"})
    ).status_code == 403
    assert (
        await client.post("/api/v1/settings", headers=OWNER, json={"ai_search_model": "default"})
    ).status_code == 400
    assert "ai_search_model" not in (await client.get("/api/v1/settings", headers=OWNER)).text
    audit = (
        await session.scalars(select(AuditLog).where(AuditLog.action == "ai_search.update"))
    ).one()
    assert json.loads(audit.payload_json) == {"actor": "operator-A", "model": GPT}
    assert await ai_search_service.selected(session) == GPT
    assert (await client.put(PATH, headers=OWNER, json={"model": "default"})).json()[
        "model"
    ] == "default"
    assert (await session.scalars(select(CrawlRun))).first() is None


async def test_job_model_and_restart_cannot_be_injected(client, session, place):
    url = f"/api/v1/destinations/{place.place_id}/deep-research"
    body = {"max_sources": 3, "search_model": CLAUDE}

    async def trigger(headers):
        response = await client.post(url, headers=headers, json=body)
        assert response.status_code == 200
        return await session.get(CrawlRun, int(response.json()["job_id"]))

    legacy = await trigger(OWNER)
    assert "search_model" not in json.loads(legacy.payload_json)
    await crawl_run_service.mark_done(session, legacy.id)
    await client.put(PATH, headers=OWNER, json={"model": GPT})
    static = await trigger(KEY)
    assert "search_model" not in json.loads(static.payload_json)
    await crawl_run_service.mark_done(session, static.id)
    assert (await client.post(url, headers=OWNER, json=body)).status_code == 422
    assert (await client.post(url, headers=OTHER, json=body)).status_code == 403
    run = await trigger({**OWNER, "Idempotency-Key": str(uuid4())})
    assert json.loads(run.payload_json) == {"search_model": GPT, "prompt": None, "max_sources": 3}
    await crawl_run_service.mark_failed(session, run.id, error="테스트")
    restart = f"/api/v1/runs/{run.id}/restart"
    for headers in (KEY, OTHER):
        assert (await client.post(restart, headers=headers)).status_code == 403
    assert (await client.post(restart, headers=OWNER)).status_code == 400


@pytest.mark.parametrize(
    ("model", "sources", "state_id"),
    [
        (GPT, (), "openai"),
        (CLAUDE, ("https://example.org/place",), "anthropic"),
    ],
)
@pytest.mark.parametrize("hours_case", ["absent", "missing_time", "complete"])
async def test_result_visible_in_existing_run_even_without_citations(
    client, session, session_factory, place, monkeypatch, model, sources, state_id, hours_case
):
    from pydantic import SecretStr

    settings = llm_client.get_settings()
    monkeypatch.setattr(settings, "KTC_ANTHROPIC_API_KEY", SecretStr("fixture-anthropic"))
    saved = await client.put(PATH, headers=OWNER, json={"model": model})
    assert saved.status_code == 200
    assert saved.json()["model"] == model
    assert {m["id"] for m in saved.json()["models"] if m["available"]} == {
        "default", GPT, CLAUDE,
    }
    job = await client.post(
        f"/api/v1/destinations/{place.place_id}/deep-research",
        headers={**OWNER, "Idempotency-Key": str(uuid4())},
        json={"max_sources": 1},
    )
    run = await session.get(CrawlRun, int(job.json()["job_id"]))

    hours = {
        "timezone": "Asia/Seoul",
        "partial": True,
        "periods": [
            {"open": {"day": 5, "time": "2000"}, "close": {"day": 6, "time": "0200"}}
        ],
        "special_days": [{"date": "2026-12-25", "is_closed": True}],
    }
    if hours_case == "missing_time":
        del hours["periods"][0]["close"]["time"]
    calls = []

    async def fetch(**kwargs):
        calls.append(kwargs["model"])
        assert kwargs["model"] == model
        assert kwargs["api_key"] == ("fixture-openai" if model == GPT else "fixture-anthropic")
        assert place.name in kwargs["prompt"]
        assert "opening_hours" in kwargs["prompt"]
        assert "special_days" in kwargs["prompt"]
        assert "detailed_research_content" in kwargs["prompt"]
        return json.dumps(
            {
                "detailed_research_content": "직접 표시할 설명",
                **({"opening_hours": hours} if hours_case != "absent" else {}),
                "source_notes": ["https://fake.example"],
            }
        ), sources

    monkeypatch.setattr(providers, "fetch", fetch)
    assert await run_pending(session_factory, heartbeat_interval_seconds=999) == run.id
    await session.refresh(place)
    assert calls == [model]
    with pytest.raises(ValueError, match="자동"):
        await handlers.deep_research_handler(session, run)
    assert calls == [model]
    response = await client.get(f"/api/v1/runs/{run.id}", headers=OWNER)
    outcome = response.json()["result"]
    assert outcome["applied"] is True
    if hours_case == "complete":
        assert outcome["opening_hours"] == hours
    else:
        assert "opening_hours" not in outcome
    assert (
        outcome["detailed_research_content"]
        == place.detailed_research_content
        == "직접 표시할 설명"
    )
    assert outcome["citation_urls"] == list(sources) and not outcome["source_notes"]
    assert "fixture-openai" not in response.text and "fake.example" not in response.text
    assert await session.get(LlmRateState, "gemini") is None
    assert (await session.get(LlmRateState, state_id)).minute_count == 1
    with pytest.raises(llm_client.LlmRequestError, match="한도"):
        await llm_client.search_place(model=model, prompt="다시", max_sources=1)


async def test_no_fallback_and_stale_result_discarded(
    client, session, session_factory, place, monkeypatch
):
    with pytest.raises(llm_client.LlmRequestError, match="설정"):
        await llm_client.search_place(model=CLAUDE, prompt="불가", max_sources=1)
    with pytest.raises(research.DeepResearchError, match="변경"):
        await research.research_place(session, place, search_model=GPT)
    await client.put(PATH, headers=OWNER, json={"model": GPT})

    async def fetch(**kwargs):
        async with session_factory() as other:
            row = await other.get(TravelPlace, place.place_id)
            row.description = "사람이 수정"
            await other.commit()
        return json.dumps(
            {
                "detailed_research_content": "이전 입력 결과",
                "opening_hours": {
                    "timezone": "Asia/Seoul",
                    "periods": [{"open": {"day": 0, "time": "0000"}}],
                },
            }
        ), ()

    monkeypatch.setattr(providers, "fetch", fetch)
    result = await research.research_place(session, place, search_model=GPT)
    assert result["status"] == "stale_input" and result["applied"] is False
    assert "opening_hours" not in result
    await session.refresh(place)
    assert place.description == "사람이 수정" and not place.detailed_research_content
    llm_client.complete_json.assert_not_awaited()


async def test_lost_response_concurrent_click_and_replay_after_completion(client, session, place):
    await client.put(PATH, headers=OWNER, json={"model": GPT})
    url = f"/api/v1/destinations/{place.place_id}/deep-research"
    first, second = str(uuid4()), str(uuid4())

    async def post(key, limit=8):
        return await client.post(
            url, headers={**OWNER, "Idempotency-Key": key}, json={"max_sources": limit}
        )

    replies = await asyncio.gather(post(first), post(first), post(second))
    assert all(reply.status_code == 200 for reply in replies)
    assert len({reply.json()["job_id"] for reply in replies}) == 1
    job_id = int(replies[0].json()["job_id"])
    queue = await client.get("/api/v1/runs/queue", headers=OWNER)
    assert queue.status_code == 200
    (item,) = queue.json()["items"]
    assert item["job_id"] == str(job_id) and item["job_type"] == "deep_research"
    assert item["target_type"] == "place" and item["target_id"] == str(place.place_id)
    assert item["result"] is None and item["state"] == "pending"
    run = await session.get(CrawlRun, job_id)
    run.state = "running"
    await session.commit()
    assert (await post(str(uuid4()))).json()["job_id"] == str(job_id)
    assert (await post(first, 3)).status_code == 409
    assert (await post(str(uuid4()), 3)).status_code == 409
    await crawl_run_service.mark_done(session, job_id)
    assert (await client.get("/api/v1/runs/queue", headers=OWNER)).json()["items"] == []
    for token in [first, second]:
        assert int((await post(token)).json()["job_id"]) == job_id
    assert (await session.scalars(select(CrawlRun.id))).all() == [job_id]


@pytest.mark.parametrize(("source", "model"), [("mcp", GPT), ("web", "unsupported")])
async def test_worker_rejects_foreign_or_injected_provider(session, place, source, model):
    run = await crawl_run_service.create_run(
        session,
        job_type="deep_research",
        source=source,
        target_type="place",
        target_id=str(place.place_id),
        payload={"search_model": model},
    )
    with pytest.raises(ValueError, match="허용되지"):
        await handlers.deep_research_handler(session, run)


async def test_invalid_and_repeated_request_ids_never_enqueue(client, session, place):
    await client.put(PATH, headers=OWNER, json={"model": GPT})
    url = f"/api/v1/destinations/{place.place_id}/deep-research"
    for headers in (
        [],
        ["invalid"],
        ["00000000-0000-0000-0000-000000000000"],
        [uuid4().hex],
        [str(uuid4()), str(uuid4())],
    ):
        request_headers = list(OWNER.items()) + [("Idempotency-Key", value) for value in headers]
        response = await client.post(url, headers=request_headers, json={})
        assert response.status_code == 422
    assert (await session.scalars(select(CrawlRun))).first() is None


async def test_lost_provider_response_no_second_charge_or_secret(
    client, session, session_factory, place, monkeypatch
):
    await client.put(PATH, headers=OWNER, json={"model": GPT})
    url = f"/api/v1/destinations/{place.place_id}/deep-research"
    headers = {**OWNER, "Idempotency-Key": str(uuid4())}
    job = (await client.post(url, headers=headers, json={})).json()
    fetch = AsyncMock(side_effect=TimeoutError("fixture-openai"))
    monkeypatch.setattr(providers, "fetch", fetch)
    assert await run_pending(session_factory, heartbeat_interval_seconds=999) == int(
        job["job_id"]
    )
    lost = await client.post(url, headers=headers, json={})
    assert lost.json()["job_id"] == job["job_id"] and lost.json()["state"] == "failed"
    run = await session.get(CrawlRun, int(job["job_id"]))
    assert "fixture-openai" not in run.last_error
    with pytest.raises(ValueError, match="자동"):
        await handlers.deep_research_handler(session, run)
    fetch.assert_awaited_once()
