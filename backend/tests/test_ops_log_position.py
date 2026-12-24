"""실시간 재개 위치는 권한을 확인한 시스템 로그 첫 목록에서만 제공한다."""

from contextlib import asynccontextmanager
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from ktc.api import ops_reads
from ktc.core.config import Settings, get_settings


@pytest.mark.parametrize("minutes", [None, 30, 15, 60, 1440])
def test_system_position_precedes_both_log_queries(monkeypatch, minutes):
    phases = []
    ledger_id = "a891d158-eb05-4498-9ce6-5e112b3a4a7b"

    class EmptyLogs:
        @asynccontextmanager
        async def connect(self):
            yield self

        async def execute(self, statement, params):
            assert params == {"audit_actor": None}

        @asynccontextmanager
        async def stream(self, statement, params):
            phases.append("rows")
            yield self

        def mappings(self):
            return self

        def __aiter__(self):
            return self

        async def __anext__(self):
            raise StopAsyncIteration

    async def position(conn, schema):
        assert schema == "ops_console"
        phases.append("position")
        return "0", ledger_id

    monkeypatch.setattr(ops_reads, "read_live_position", position)
    secret = "test-proxy-secret-0123456789"
    app = FastAPI()
    app.include_router(ops_reads.build_reads_router(EmptyLogs(), secret))
    app.dependency_overrides[get_settings] = lambda: Settings(
        KTC_ADMIN_PROXY_SECRET=secret, KTC_OPS_USER_ROLES={"admin": ["viewer", "log_reader"]},
    )
    params = {"q": "empty"}
    if minutes is not None:
        params["minutes"] = minutes
    with TestClient(app, client=("127.0.0.1", 9000)) as client:
        assert client.get("/logs", params=params).status_code == 403
        assert not phases
        client.headers.update({"X-KTC-Admin-Proxy-Secret": secret, "X-KTC-Actor": "admin"})
        response = client.get("/logs", params=params)
        assert response.status_code == 200, response.text
        assert response.headers["cache-control"] == "no-store"
        assert phases == ["position", "rows"]
        body = response.json()
        assert body["meta"]["live_cursor"] == "0"
        assert body["meta"]["ledger_id"] == ledger_id
        assert body["data"]["items"] == []
        for extra in [
            {"cursor": body["data"]["first_cursor"]},
            *({"source": source} for source in ("run", "request", "audit", "all")),
        ]:
            phases.clear()
            response = client.get("/logs", params={**params, **extra})
            assert response.status_code == 200, response.text
            assert phases == ["rows"]
            meta = response.json()["meta"]
            assert meta.get("live_cursor") is None and meta.get("ledger_id") is None

@pytest.mark.asyncio
async def test_history_preserves_empty_fields_without_searching_actor_or_detail():
    class History:
        @asynccontextmanager
        async def connect(self):
            yield self

        @asynccontextmanager
        async def stream(self, statement, params):
            async def records():
                yield SimpleNamespace(
                    at=datetime.now(UTC), log_id="a", level="INFO", source="audit",
                    message="Straße", request_id=None, run_id=None, logger=None,
                    actor="operator", detail={"reason": "unindexed", "token": "hidden"}, event="",
                )

            yield records()

    history = ops_reads.ConciergeHistory(rows_sql="SELECT * FROM entries", timeline_sql="")
    codec = ops_reads.CursorCodec({"test": bytes(32)}, "test")

    async def search(needle):
        query = ops_reads.LogHistoryQuery(source="audit", minutes=30, q=needle)
        result, _, truncated = await history.read_history(History(), "concierge", codec, query)
        assert not truncated
        return result.items

    for term in ("operator", "unindexed", "hidden"):
        assert not await search(term)
    (item,) = await search(" STRASSE ")
    assert item.actor == "operator" and item.event == ""
    assert item.detail["reason"] == "unindexed" and "hidden" not in item.detail["token"]
