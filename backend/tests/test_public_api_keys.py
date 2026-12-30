"""외부에 발급한 API 키: 조건, 관리 API, 사용량, 내부 기능과의 경계, migration 0042.

확인과 저장 자체는 Common 시험이 본다. 여기서는 Concierge가 정한 것과, 이전 이미지가 발급한 키의 헤더 호환성을 본다.
"""

from __future__ import annotations

import asyncio
import importlib.util
import json
import logging
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
import pytest_asyncio
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from alembic.operations import Operations
from fastapi import HTTPException, Request
from fastapi.testclient import TestClient
from httpx import ASGITransport, AsyncClient
from kortravelcommon.external_keys import store
from kortravelcommon.external_keys.runtime import ApiKeyRejected, PublicApiKeys
from kortravelcommon.testing.api_callers import assert_external_key_stays_outside, internal_routes
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError, IntegrityError

from ktc.core.config import Settings, get_settings
from ktc.core.database import get_repeatable_read_session, get_session
from ktc.core.security import is_read_scope_path, require_api_key
from ktc.mcp_server.server import build_server
from ktc.models import PUBLIC_API_KEY_TABLES, Base, PublicApiKey
from ktc.services import audit_service, public_api_key_service
from main import app, create_app
from tests.external_keys import insert_old_key, issue_key

MIGRATION = Path(__file__).resolve().parents[1] / "alembic" / "versions" / "20261223_0042_external_api_keys.py"
PROXY_SECRET = "proxy-secret-with-enough-length"
STATIC_KEY = "fake-operator-key-0Qw8Zr2Lm5Tb7Xc4"
SITE = "https://map.example"
READ = "/api/v1/destinations"
ADMIN = "/api/v1/admin/public-api-keys"
OPEN_PATHS = {"/", "/health", "/readyz", "/version", "/docs", "/docs/oauth2-redirect", "/redoc", "/openapi.json"}
TABLES = {"public_api_keys", "public_api_keys_counters", "public_api_keys_usage"}


def _settings(**changes) -> Settings:
    return Settings(**{
        "APP_ENV": "production", "API_AUTH_ENABLED": True, "API_KEYS": "",
        "KTC_ADMIN_PROXY_SECRET": PROXY_SECRET, **changes,
    })


def _override(session_factory, settings: Settings) -> None:
    async def override_session():
        async with session_factory() as session:
            yield session

    app.dependency_overrides[get_session] = override_session
    app.dependency_overrides[get_repeatable_read_session] = override_session
    app.dependency_overrides[get_settings] = lambda: settings


@pytest_asyncio.fixture
async def client(session_factory):
    _override(session_factory, _settings())
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as found:
        yield found
    app.dependency_overrides.clear()


def _keys(session_factory):
    return public_api_key_service.session_public_api_keys(session_factory())


def _proxy(roles: str = "admin") -> dict[str, str]:
    return {"X-KTC-Actor": "admin", "X-KTC-Admin-Proxy-Secret": PROXY_SECRET, "X-KTC-Roles": roles}


async def _status(client, key: str, path: str = READ, *, via: str = "header", **headers: str) -> int:
    if via == "query":
        return (await client.get(path, params={"key": key}, headers=headers)).status_code
    return (await client.get(path, headers={"X-API-Key": key, **headers})).status_code


# ── 요청 ──


async def test_key_from_the_previous_image_accepts_either_header_but_not_query(client, session_factory):
    async with session_factory() as session:
        value, _ = await insert_old_key(session)
        await session.commit()
    await _keys(session_factory).refresh()
    assert await _status(client, value) == 200
    assert (await client.get(READ, headers={"X-KTC-Api-Key": value})).status_code == 200
    # 0042 이전 키는 허용 사이트가 없다. Origin을 보내도 브라우저 키로 바뀌지 않는다.
    assert await _status(client, value, via="query") == 403
    assert await _status(client, value, via="query", origin=SITE) == 403
    assert await _status(client, value, via="query", **{"X-API-Key": ""}) == 401
    assert await _status(client, value, **{"X-KTC-Api-Key": value}) == 401
    # 내부 기능은 여전히 403이다.
    assert await _status(client, value, "/api/v1/runs") == 403
    assert await _status(client, value, ADMIN) == 403


async def test_new_key_follows_how_it_was_issued(client, session_factory):
    header_only = (await issue_key(session_factory)).value
    assert await _status(client, header_only) == 200
    assert await _status(client, header_only, via="query") == 403

    browser = (await issue_key(session_factory, sites=[SITE])).value
    assert await _status(client, browser, via="query", origin=SITE) == 200
    for name in ("X-API-Key", "X-KTC-Api-Key"):
        assert await _status(client, browser, via="query", origin=SITE, **{name: ""}) == 401
    assert await _status(client, browser, via="query", referer=f"{SITE}/map?x=1") == 200
    assert await _status(client, browser, via="query", origin="https://evil.example") == 403
    assert await _status(client, browser, via="query") == 403

    limited = (await issue_key(session_factory, per_minute=None, per_day=1)).value
    assert await _status(client, limited) == 200
    over = await client.get(READ, headers={"X-API-Key": limited})
    assert over.status_code == 429
    assert int(over.headers["retry-after"]) > 0


async def test_expired_and_revoked_keys_stop(client, session_factory):
    past = datetime.now(UTC) - timedelta(days=2)
    expired = await issue_key(session_factory, expires_at=past + timedelta(days=1), now=past)
    refused = await client.get(READ, headers={"X-API-Key": expired.value})
    assert (refused.status_code, refused.headers["www-authenticate"]) == (401, "X-API-Key")
    # 만료된 키는 아는 키가 아니므로 내부 경로에서도 401이다.
    assert await _status(client, expired.value, "/api/v1/runs") == 401

    issued = await issue_key(session_factory)
    assert await _status(client, issued.value) == 200
    assert (await client.delete(f"{ADMIN}/{issued.record.id}", headers=_proxy())).status_code == 200
    # 폐기한 프로세스는 바로 막는다.
    assert await _status(client, issued.value) == 401


async def test_static_keys_work_while_the_key_list_cannot_be_read(client, session_factory, monkeypatch):
    """DB를 읽지 못하면 외부 키만 503이다."""
    value = (await issue_key(session_factory)).value
    app.dependency_overrides[get_settings] = lambda: _settings(API_KEYS=STATIC_KEY)
    keys = _keys(session_factory)
    monkeypatch.setattr(keys, "_now", None)
    refused = await client.get(READ, headers={"X-API-Key": value})
    assert refused.status_code == 503
    assert int(refused.headers["retry-after"]) > 0
    assert await _status(client, STATIC_KEY, "/api/v1/runs") == 200
    assert (await client.get(READ)).status_code == 401


async def test_checking_a_key_does_not_ask_the_database(session_factory, monkeypatch):
    issued = await issue_key(session_factory)

    async def refuse(*_args, **_kwargs):
        raise AssertionError("DB에 물었다")

    def request(key: str) -> Request:
        return Request({
            "type": "http", "method": "GET", "path": READ, "query_string": b"", "server": ("test", 80),
            "route": SimpleNamespace(path=READ),
            "scheme": "http", "headers": [(b"x-api-key", key.encode())], "client": ("127.0.0.1", 1), "state": {},
        })

    async with session_factory() as session:
        for name in ("connection", "execute", "scalar"):
            monkeypatch.setattr(session, name, refuse)
        allowed = request(issued.value)
        await require_api_key(allowed, settings=_settings(), session=session)
        # 요청 기록에는 키 번호만 남는다.
        assert allowed.state.actor == f"external:{issued.record.id}"
        with pytest.raises(HTTPException) as caught:
            await require_api_key(request("wrong"), settings=_settings(), session=session)
        assert caught.value.status_code == 401

        # 공개 URL만으로는 허용하지 않는다. 실제 라우터가 매칭한 템플릿도 확인해야 한다.
        unmatched = request(issued.value)
        del unmatched.scope["route"]
        with pytest.raises(HTTPException) as denied:
            await require_api_key(unmatched, settings=_settings(), session=session)
        assert denied.value.status_code == 403
        assert not hasattr(unmatched.state, "actor")


def test_startup_stops_on_a_static_key_that_is_too_weak():
    for weak in ("abc123", "change-me-change-me-change-me-change-me", "a" * 40):
        with pytest.raises(ValueError) as caught:
            public_api_key_service.require_usable_server_keys(_settings(API_KEYS=f"{STATIC_KEY},{weak}"))
        assert "api-key-2" in str(caught.value)
        assert weak not in str(caught.value)
    # 같은 값을 두 번 적은 것은 문제가 아니다. 로컬에서는 짧은 값도 쓸 수 있다.
    public_api_key_service.require_usable_server_keys(_settings(API_KEYS=f"{STATIC_KEY},{STATIC_KEY}"))
    public_api_key_service.require_usable_server_keys(Settings(APP_ENV="local", API_KEYS="short"))


# ── 내부 기능과의 경계 ──


def _public(method: str, path: str) -> bool:
    # 상태 확인과 API 문서는 키 없이 열려 있고, 나머지는 공개 읽기 목록이 정한다.
    return path in OPEN_PATHS or is_read_scope_path(
        method, path.replace("{place_id}", "1").replace("{video_id}", "abc")
    )


async def test_external_key_never_reaches_an_internal_route(session_factory):
    value = (await issue_key(session_factory)).value
    _override(session_factory, _settings(PROMETHEUS_METRICS_ENABLED=True))
    routes = internal_routes(app, _public)
    # 경로를 놓치지 않았는지 크기를 본다.
    assert len(routes) >= 80
    assert ("GET", "/metrics") in routes and ("POST", ADMIN) in routes
    try:
        await asyncio.to_thread(
            assert_external_key_stays_outside,
            TestClient(app, raise_server_exceptions=False), app, value, public=_public,
            carriers=["X-API-Key", "X-KTC-Api-Key", "X-KTC-Admin-Proxy-Secret", "X-KTC-Actor"], queries=["key"],
        )
    finally:
        app.dependency_overrides.clear()


async def test_an_external_key_equal_to_a_static_key_is_not_used(engine, session_factory):
    issued = await issue_key(session_factory)
    keys = PublicApiKeys(
        engine, PUBLIC_API_KEY_TABLES,
        server_keys=public_api_key_service.server_keys(_settings(API_KEYS=issued.value)),
    )
    await keys.refresh()
    with pytest.raises(ApiKeyRejected, match="invalid"):
        keys.authenticate(issued.value)


# ── 관리 API ──


async def _audits(session_factory) -> list[tuple[str, dict]]:
    async with session_factory() as session:
        logs = await audit_service.list_recent(session)
    return [(log.action, json.loads(log.payload_json)) for log in reversed(logs)]


async def test_issue_change_and_revoke_with_audit(client, session_factory):
    issued = await client.post(ADMIN, headers=_proxy(), json={
        "label": "소비자 앱", "per_minute": 60, "per_day": 10_000, "expires_at": None, "sites": [],
    })
    assert issued.status_code == 200
    assert issued.headers["cache-control"] == "no-store"
    value, item = issued.json()["api_key"], issued.json()["item"]
    assert item["scopes"] == ["public:read"]
    assert await _status(client, value) == 200

    changed = await client.patch(f"{ADMIN}/{item['id']}", headers=_proxy(), json={"per_day": 1})
    assert (changed.status_code, changed.json()["per_day"], changed.json()["per_minute"]) == (200, 1, 60)
    # 바꾼 한도가 이 프로세스에 바로 닿는다.
    assert await _status(client, value) == 429

    assert (await client.delete(f"{ADMIN}/{item['id']}", headers=_proxy())).status_code == 200
    again = await client.patch(f"{ADMIN}/{item['id']}", headers=_proxy(), json={"per_day": 5})
    assert again.status_code == 409
    listed = (await client.get(ADMIN, headers=_proxy("viewer"))).json()
    assert [(row["id"], row["status"]) for row in listed] == [(item["id"], "revoked")]

    audits = await _audits(session_factory)
    assert [action for action, _ in audits] == [
        "public_api_key.create", "public_api_key.update", "public_api_key.revoke",
    ]
    assert audits[1][1]["changed"] == {"per_day": {"before": 10_000, "after": 1}}
    everything = json.dumps([audits, listed], ensure_ascii=False)
    assert value not in everything
    assert store.hash_public_api_key(value) not in everything


async def test_only_admins_change_keys_and_admin_scope_cannot_be_issued(client):
    body = {"label": "키", "per_minute": 1, "per_day": 1}
    for roles in ("viewer", "operator"):
        assert (await client.post(ADMIN, headers=_proxy(roles), json=body)).status_code == 403
        assert (await client.patch(f"{ADMIN}/1", headers=_proxy(roles), json={"per_day": 1})).status_code == 403
        assert (await client.delete(f"{ADMIN}/1", headers=_proxy(roles))).status_code == 403
    for wrong in ({"scope": "admin"}, {"scopes": ["admin"]}, {"scopes": ["ops:read"]}, {"label": "가" * 81},
                  {"sites": ["https://a.example/path"]}, {"label": "줄\n바꿈"}):
        assert (await client.post(ADMIN, headers=_proxy(), json=body | wrong)).status_code == 422
    # 한도는 "제한 없음"도 직접 적어야 한다.
    assert (await client.post(ADMIN, headers=_proxy(), json={"label": "키"})).status_code == 422
    for missing in ("999", "abc", "0"):
        assert (await client.patch(f"{ADMIN}/{missing}", headers=_proxy(), json={"per_day": 1})).status_code == 404
        assert (await client.delete(f"{ADMIN}/{missing}", headers=_proxy())).status_code == 404


async def test_nothing_is_saved_when_the_audit_write_fails(client, session_factory, monkeypatch):
    kept = await issue_key(session_factory)

    async def fail(*_args, **_kwargs):
        raise RuntimeError("audit unavailable")

    monkeypatch.setattr("ktc.api.routes.audit_service.record", fail)
    for call in (
        client.post(ADMIN, headers=_proxy(), json={"label": "감사 실패", "per_minute": 1, "per_day": 1}),
        client.patch(f"{ADMIN}/{kept.record.id}", headers=_proxy(), json={"per_day": 1}),
        client.delete(f"{ADMIN}/{kept.record.id}", headers=_proxy()),
    ):
        with pytest.raises(RuntimeError, match="audit unavailable"):
            await call
    async with session_factory() as session:
        rows = (await session.execute(select(PublicApiKey))).scalars().all()
    assert [(row.label, row.state, row.per_day) for row in rows] == [("시험 키", "active", None)]
    assert await _status(client, kept.value) == 200


async def test_usage_is_counted_by_route_and_purged_after_90_days(client, engine, session_factory):
    issued = await issue_key(session_factory)
    await _status(client, issued.value)
    await _status(client, issued.value, "/api/v1/categories")
    await _status(client, issued.value, "/api/v1/destinations/987654/detail")
    assert await _keys(session_factory).flush()
    rows = (await client.get(f"{ADMIN}/{issued.record.id}/usage", headers=_proxy("viewer"))).json()
    # 경로 틀만 남고 장소 번호는 남지 않는다.
    assert {(row["operation"], row["requests"]) for row in rows} == {
        ("/api/v1/destinations", 1), ("/api/v1/categories", 1), ("/api/v1/destinations/{place_id}/detail", 1),
    }
    item = (await client.get(ADMIN, headers=_proxy())).json()[0]
    assert item["today_requests"] == 3 and item["last_used_at"]

    first = public_api_key_service.usage_since(public_api_key_service.USAGE_KEEP_DAYS)
    async with engine.begin() as conn:
        for day in (first, first - timedelta(days=1)):
            await conn.execute(PUBLIC_API_KEY_TABLES.usage.insert().values(
                key_id=1, day=day, operation="/old", requests=1, limited=0
            ))
    assert await public_api_key_service.purge_usage(engine) == 1


async def test_lifespan_reads_keys_and_writes_the_remaining_usage(engine, session_factory):
    issued = await issue_key(session_factory)
    async with public_api_key_service.run_public_api_keys(engine):
        public_api_key_service.public_api_keys(engine).authenticate(issued.value, operation="/fake")
    async with session_factory() as session:
        rows = await store.public_api_key_usage(
            session, PUBLIC_API_KEY_TABLES, since=public_api_key_service.usage_since(1)
        )
    assert [(row.operation, row.requests) for row in rows] == [("/fake", 1)]


@pytest.mark.parametrize("build", (create_app, build_server), ids=("api", "mcp"))
@pytest.mark.parametrize("name", ("uvicorn.access", "httpx"))
def test_logs_hide_keys_and_search_words_in_addresses(build, name):
    lines: list[str] = []

    class Keep(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            lines.append(record.getMessage())

    logger, handler = logging.getLogger(name), Keep()
    for item in list(logger.filters):
        logger.removeFilter(item)
    build()
    logger.addHandler(handler)
    previous, logger.disabled = logger.level, False
    logger.setLevel(logging.INFO)
    address = f"{READ}?key=FakeKeyValue0123456789&q=%EC%A0%9C%EC%A3%BC%20cafe&keyword=searchword&limit=1"
    try:
        logger.info('%s - "%s %s HTTP/%s" %d', "127.0.0.1:1", "GET", address, "1.1", 200)
    finally:
        logger.removeHandler(handler)
        logger.setLevel(previous)
    assert len(lines) == 1
    assert not [word for word in ("FakeKeyValue", "%EC%A0%9C", "cafe", "searchword") if word in lines[0]]
    assert "limit=1" in lines[0]


# ── migration 0042 ──


def _load():
    spec = importlib.util.spec_from_file_location("external_api_keys_0042", MIGRATION)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _run(connection, direction: str, args: dict[str, str] | None = None) -> None:
    module = _load()
    module.op = Operations(MigrationContext.configure(connection))
    module.context = SimpleNamespace(get_x_argument=lambda as_dictionary: dict(args or {}))
    getattr(module, direction)()


def test_migration_sql_is_what_common_generates():
    module = _load()
    assert module.GUARD == store.public_api_key_admin_guard_sql(PUBLIC_API_KEY_TABLES)
    assert list(module.UPGRADE) == store.public_api_key_upgrade_sql(PUBLIC_API_KEY_TABLES)
    assert list(module.DOWNGRADE) == store.public_api_key_downgrade_sql(PUBLIC_API_KEY_TABLES)


COLUMNS = "id, label, key_hash, key_hint, scope, state, created_at, created_by, revoked_at, revoked_by"


async def _rows(conn) -> list[tuple]:
    return [tuple(row) for row in await conn.execute(text(f"SELECT {COLUMNS} FROM public_api_keys ORDER BY id"))]


def _checks(connection) -> dict[str, str]:
    return {name: definition for name, definition in connection.exec_driver_sql(
        "SELECT conname, pg_get_constraintdef(oid) FROM pg_constraint "
        "WHERE conrelid = 'public_api_keys'::regclass AND contype = 'c'"
    )}


async def test_migration_keeps_issued_keys_and_the_previous_image_can_use_the_table(client, engine, session_factory):
    async with engine.begin() as conn:
        declared = await conn.run_sync(_checks)
        await conn.run_sync(_run, "downgrade")
        value, key_id = await insert_old_key(conn, label=None)
        long_label, _ = await insert_old_key(conn, label="가" * 120)
        revoked, revoked_id = await insert_old_key(conn, scope="admin")
        await conn.execute(text(
            "UPDATE public_api_keys SET state = 'revoked', revoked_at = now(), revoked_by = 'admin' WHERE id = :id"
        ), {"id": revoked_id})
        before = await _rows(conn)
        await conn.run_sync(_run, "upgrade")
        assert await _rows(conn) == before
        assert await conn.run_sync(_checks) == declared
        diff = await conn.run_sync(lambda c: compare_metadata(MigrationContext.configure(c, opts={
            "include_object": lambda _o, name, kind, _r, _c: kind != "table" or name in TABLES,
        }), Base.metadata))
        assert [item for item in diff if "public_api_keys" in str(item)] == []
        # 이미지만 되돌리면 옛 코드가 새 표를 그대로 쓴다. 옛 코드가 발급하고 읽는 SQL이다.
        old_image, _ = await insert_old_key(conn)
        scopes = {row.key_hash: row.scope for row in await conn.execute(text(
            "SELECT key_hash, scope FROM public_api_keys WHERE state = 'active'"
        ))}
        assert {scopes[store.hash_public_api_key(key)] for key in (value, long_label, old_image)} == {"read"}

    await _keys(session_factory).refresh()
    for key in (value, long_label, old_image):
        assert await _status(client, key) == 200
        assert await _status(client, key, via="query") == 403
        assert await _status(client, key, "/api/v1/runs") == 403
    assert await _status(client, revoked) == 401
    # 예전 키도 화면에서 한도와 만료일을 바꿀 수 있다. 이름이 없거나 길어도 된다.
    assert (await client.patch(f"{ADMIN}/{key_id}", headers=_proxy(), json={"per_day": 5})).status_code == 200
    assert (await client.get(ADMIN, headers=_proxy())).status_code == 200


async def test_migration_stops_on_an_active_key_with_admin_scope(engine):
    async with engine.begin() as conn:
        await conn.run_sync(_run, "downgrade")
        _, key_id = await insert_old_key(conn, scope="admin")
        before = await _rows(conn)
        with pytest.raises(DBAPIError, match="공개 읽기가 아닌") as caught:
            async with conn.begin_nested():
                await conn.run_sync(_run, "upgrade")
        assert before[0][2] not in str(caught.value)
        assert await _rows(conn) == before
        assert await conn.scalar(text("SELECT to_regclass('public_api_keys_usage')")) is None
        # 폐기하면 통과한다.
        await conn.execute(text("UPDATE public_api_keys SET state = 'revoked' WHERE id = :id"), {"id": key_id})
        await conn.run_sync(_run, "upgrade")


async def test_downgrade_stops_while_a_limited_key_is_active(engine, session_factory):
    plain = await issue_key(session_factory)
    limited = await issue_key(session_factory, per_day=1)
    async with engine.begin() as conn:
        with pytest.raises(DBAPIError, match="제한이 있는 키"):
            async with conn.begin_nested():
                await conn.run_sync(_run, "downgrade")
        await store.revoke_public_api_key(conn, PUBLIC_API_KEY_TABLES, limited.record.id, revoked_by="admin")
        await conn.run_sync(_run, "downgrade")
        assert [(row[2], row[4], row[5]) for row in await _rows(conn)] == [
            (store.hash_public_api_key(plain.value), "read", "active"),
            (store.hash_public_api_key(limited.value), "read", "revoked"),
        ]
        await conn.run_sync(_run, "upgrade")


async def test_migration_gives_the_runtime_role_what_the_app_needs(engine):
    roles = {"runtime_role": "ktc_rt_0042", "maintenance_role": "ktc_maint_0042"}
    async with engine.begin() as conn:
        for role in roles.values():
            await conn.exec_driver_sql(
                f"DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{role}') "
                f"THEN CREATE ROLE {role}; END IF; END $$"
            )
        await conn.run_sync(_run, "downgrade")
        with pytest.raises(ValueError, match="maintenance_role"):
            await conn.run_sync(_run, "upgrade", {"runtime_role": "ktc_rt_0042"})
        await conn.run_sync(_run, "upgrade", roles)
        for table in ("public_api_keys_counters", "public_api_keys_usage"):
            for privilege in ("SELECT", "INSERT", "UPDATE", "DELETE"):
                assert await conn.scalar(
                    text("SELECT has_table_privilege('ktc_rt_0042', :table, :privilege)"),
                    {"table": table, "privilege": privilege},
                )
        await conn.exec_driver_sql("DROP OWNED BY ktc_rt_0042")


async def test_database_rejects_scopes_outside_the_public_ones(session):
    for bad in ({"scope": "write"}, {"scopes": ["ops:read"]}, {"scopes": []}, {"per_day": 0}):
        session.add(PublicApiKey(
            label="DB 제약", key_hash=store.hash_public_api_key(repr(bad)), key_hint="abcdef", created_by="test", **bad
        ))
        with pytest.raises(IntegrityError):
            await session.commit()
        await session.rollback()
