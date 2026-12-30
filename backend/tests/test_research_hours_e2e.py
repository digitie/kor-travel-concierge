"""심층 조사 API → 작업 실행 → 상태 API와 저장 본문. 모델과 키 조회는 격리한다."""

import json
from unittest.mock import AsyncMock

from ktc.etl import deep_research_service
from ktc.models import TravelPlace
from tests import test_api
from tests.crawl_harness import run_pending

api_client = test_api.client


async def test_research_hours_survive_only_valid_runs(api_client, session_factory, monkeypatch):
    # 같은 장소의 재조사에서 앞 회차의 시간이 섞이거나 선택 필드 오류로 재호출되면 안 된다.
    overnight = {
        "timezone": "Asia/Seoul",
        "periods": [{"open": {"day": 5, "time": "2000"}, "close": {"day": 6, "time": "0200"}}],
    }
    holiday = {
        "timezone": "Asia/Seoul",
        "special_days": [{"date": "2026-12-25", "is_closed": True}],
    }
    cases = [
        ("금요일 야간 관람", overnight, overnight),
        ("관람 정보 정정", {**overnight, "open_now": True}, None),
        ("시간 미확인", {"periods": overnight["periods"]}, None),
        ("휴관일 확인", holiday, holiday),
    ]
    monkeypatch.setattr(
        deep_research_service.settings_service, "get_llm_runtime", AsyncMock(return_value=object())
    )
    calls = []

    def respond(prompt):
        text, hours, _ = cases[len(calls)]
        calls.append(prompt)
        return json.dumps({"detailed_research_content": text, "opening_hours": hours})

    monkeypatch.setattr(deep_research_service, "make_llm", lambda runtime: respond)
    async with session_factory() as session:
        place = TravelPlace(name="검증 전시관", description="야간 관람", latitude=35.1, longitude=129.0)
        session.add(place)
        await session.commit()
        place_id = place.place_id

    url = f"/api/v1/destinations/{place_id}/deep-research"
    rejected = await api_client.post(url, json={"max_sources": 0})
    assert rejected.status_code == 422
    assert await run_pending(session_factory) is None
    assert not calls

    history = {}
    for index, (text, _, expected) in enumerate(cases, start=1):
        created = await api_client.post(url, json={"prompt": f"관람 안내 {index}", "max_sources": 1})
        assert created.status_code == 200
        job_id = created.json()["job_id"]
        assert created.json()["state"] == "pending" and job_id not in history
        status_url = f"/api/v1/runs/{job_id}"
        pending = await api_client.get(status_url)
        assert pending.status_code == 200 and pending.json()["result"] is None
        assert await run_pending(session_factory, heartbeat_interval_seconds=999) == int(job_id)
        assert len(calls) == index and f"관람 안내 {index}" in calls[-1]
        completed = await api_client.get(status_url)
        assert completed.status_code == 200
        job = completed.json()
        assert job["state"] == "done" and job["retry_count"] == 0
        result = job["result"]
        assert result["applied"] and result["detailed_research_content"] == text
        if expected is None:
            assert "opening_hours" not in result
        else:
            assert result["opening_hours"] == expected
        history[job_id] = result
        async with session_factory() as verify:
            saved = await verify.get(TravelPlace, place_id)
            assert saved.detailed_research_content == text

    for job_id, original in history.items():
        response = await api_client.get(f"/api/v1/runs/{job_id}")
        assert response.status_code == 200 and response.json()["result"] == original
    assert len(calls) == len(cases)
