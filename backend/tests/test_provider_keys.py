"""설정 화면에서 저장하는 외부 API 키: 공용 계약, Concierge의 규칙, API, 지표, 명령, migration 0041."""

from __future__ import annotations

import asyncio
import importlib.util
import json
import os
from pathlib import Path
from types import ModuleType, SimpleNamespace

import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from alembic.operations import Operations
from kortravelcommon.provider_keys import (
    PROVIDER_KEYS_NOT_LOADED,
    AsyncProviderKeys,
    ProviderKeyUnavailable,
)
from kortravelcommon.secrets import SECRET_DECRYPT_FAILED, SECRET_KEY_MISSING, SecretCipher
from kortravelcommon.testing.provider_keys import (
    LEGACY_KEY,
    LEGACY_PLAIN,
    LEGACY_SEALED,
    PROVIDER_KEY_CASES,
    run_provider_key_case,
)
from pydantic import SecretStr
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import create_async_engine

from ktc.core.config import get_settings
from ktc.dagster import runtime as dagster_runtime
from ktc.models import AuditLog, provider_api_keys
from ktc.models.system_setting import PROVIDER_SECRET_KEYS
from ktc.services import audit_service, provider_key_service, settings_service
from ktc.services.provider_key_service import provider_keys

MIGRATION = (
    Path(__file__).resolve().parents[1] / "alembic" / "versions" / "20261223_0041_provider_api_keys.py"
)
OTHER_KEY = "IjDIbJMCRHYcbx6CjF5oTAFvkbJtsv0MDKgllxqnV2k="
PLAIN = "fake-kakao-rest-key-9f3a"
KAKAO = "kakao_rest_api_key"


def _use(monkeypatch, engine, **changes) -> AsyncProviderKeys:
    """설정을 바꾼 새 프로세스를 흉내 낸다: 같은 DB에 저장소를 새로 만든다."""
    patched = get_settings().model_copy(update={
        name: SecretStr(value) if name == "KTC_CREDENTIAL_ENCRYPTION_KEY" else value
        for name, value in changes.items()
    })
    monkeypatch.setattr(provider_key_service, "get_settings", lambda: patched)
    engine.sync_engine.__dict__.pop("ktc_provider_keys", None)
    return provider_keys(engine)


# ── 공용 계약 ──


@pytest.mark.parametrize("case", PROVIDER_KEY_CASES, ids=lambda case: case.__name__)
def test_provider_key_contract(case, engine):
    dsn = os.environ["KTC_TEST_PG_DSN"]

    def make(encryption_key, environment):
        return AsyncProviderKeys(
            create_async_engine(dsn, hide_parameters=True), provider_api_keys,
            provider_key_service.PROVIDER_KEYS, environment=environment.get,
            cipher=SecretCipher.from_value(encryption_key, required=False),
            key_env=provider_key_service.CREDENTIAL_KEY_ENV,
            audit=provider_key_service._record_changes,
        )

    async def audit_count():
        probe = create_async_engine(dsn)
        try:
            async with probe.connect() as conn:
                return await conn.scalar(select(func.count()).select_from(AuditLog))
        finally:
            await probe.dispose()

    run_provider_key_case(case, make, names=(KAKAO, "youtube_api_key"), audit_count=audit_count)


# ── Concierge의 규칙 ──


def test_key_names_match_the_moved_rows_and_settings():
    names = {key.name for key in provider_key_service.PROVIDER_KEYS}
    assert names == set(PROVIDER_SECRET_KEYS) == set(_load().SECRET_KEYS)
    assert all(hasattr(get_settings(), key.env_var) for key in provider_key_service.PROVIDER_KEYS)
    assert provider_key_service.CREDENTIAL_KEY_ENV == "KTC_CREDENTIAL_ENCRYPTION_KEY"


async def test_geo_key_falls_back_to_the_environment_vworld_key_only(engine, session, monkeypatch):
    geo = "kor_travel_geo_v2_api_key"
    keys = _use(monkeypatch, engine, KOR_TRAVEL_GEO_V2_API_KEY="", VWORLD_SERVICE_KEY="fake-env-vworld")
    assert await settings_service.get_secret(session, geo) == "fake-env-vworld"
    # 화면에서 바꾼 VWorld 키가 Geo 키가 되지는 않는다(옮기기 전과 같다).
    await keys.save({"vworld_service_key": "fake-saved-vworld"}, actor="admin")
    assert await settings_service.get_secret(session, geo) == "fake-env-vworld"
    _use(monkeypatch, engine, KOR_TRAVEL_GEO_V2_API_KEY="fake-env-geo", VWORLD_SERVICE_KEY="fake-env-vworld")
    assert await settings_service.get_secret(session, geo) == "fake-env-geo"


async def test_unknown_name_is_a_programming_error(session):
    with pytest.raises(ValueError, match="알 수 없는 외부 API 키"):
        await settings_service.get_secret(session, "gemini_engine_version")
    with pytest.raises(ValueError, match="지원하지 않는 설정 키"):
        await settings_service.set_setting(session, KAKAO, PLAIN)


async def test_each_engine_has_its_own_store(engine):
    other = create_async_engine(os.environ["KTC_TEST_PG_DSN"])
    assert provider_keys(engine) is provider_keys(engine)
    assert provider_keys(engine) is not provider_keys(other)
    await other.dispose()


async def test_unselected_llm_key_does_not_stop_the_selected_one(engine, session, monkeypatch):
    await provider_keys(engine).save({"deepseek_api_key": "fake-deepseek-saved"}, actor="admin")
    keys = _use(monkeypatch, engine, KTC_CREDENTIAL_ENCRYPTION_KEY=OTHER_KEY, DEEPSEEK_API_KEY="fake-env")
    await keys.save({"gemini_api_key": "fake-gemini-saved"}, actor="admin")
    await settings_service.set_setting(session, "gemini_engine_version", settings_service.GEMINI_ENGINE_VERSION_DEFAULT)
    runtime = await settings_service.get_llm_runtime(session)
    assert (runtime.gemini_api_key, runtime.deepseek_api_key) == ("fake-gemini-saved", "")
    await settings_service.set_setting(session, "gemini_engine_version", "deepseek-flash")
    with pytest.raises(ProviderKeyUnavailable) as caught:
        await settings_service.get_llm_runtime(session)
    assert caught.value.code == SECRET_DECRYPT_FAILED


def test_only_not_loaded_is_retried_by_the_job():
    assert dagster_runtime.is_transient_error(ProviderKeyUnavailable(KAKAO, PROVIDER_KEYS_NOT_LOADED))
    assert not dagster_runtime.is_transient_error(ProviderKeyUnavailable(KAKAO, SECRET_KEY_MISSING))


# ── API ──


@pytest.fixture
async def client(session_factory):
    from httpx import ASGITransport, AsyncClient

    from ktc.core.database import get_session
    from main import app

    async def override():
        async with session_factory() as s:
            yield s

    app.dependency_overrides[get_session] = override
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        yield ac
    app.dependency_overrides.clear()


URL = "/api/v1/settings/provider-keys"


async def test_save_clear_and_audit_through_the_api(settings_client, session):
    saved = await settings_client.patch(URL, json={"provider_keys": {KAKAO: PLAIN, "gemini_api_key": ""}})
    assert saved.status_code == 200 and PLAIN not in saved.text
    items = {item["key"]: item for item in saved.json()["provider_keys"]}
    assert items[KAKAO]["source"] == "db" and items[KAKAO]["updated_by"] == "admin"
    assert items[KAKAO]["status"] == {"configured": True, "hint": "9f3a", "error": None}
    assert (await settings_client.get(URL)).json() == saved.json()
    assert await settings_service.get_secret(session, KAKAO) == PLAIN

    cleared = await settings_client.patch(URL, json={"provider_keys": {KAKAO: None}})
    assert {i["key"]: i["source"] for i in cleared.json()["provider_keys"]}[KAKAO] != "db"
    logs = [log for log in await audit_service.list_recent(session) if log.target_type == "provider_api_keys"]
    assert [(log.actor_type, log.action) for log in logs] == [
        ("web", "settings.secret_clear"), ("web", "settings.secret_set"),
    ]
    assert all(json.loads(log.payload_json) == {"keys": [KAKAO], "actor": "admin"} for log in logs)


async def test_general_settings_and_keys_are_saved_apart(settings_client):
    refused = await settings_client.post("/api/v1/settings", json={KAKAO: PLAIN, "ai_preprompt": "규칙"})
    assert refused.status_code == 400 and PLAIN not in refused.text
    general = await settings_client.post("/api/v1/settings", json={"ai_preprompt": "규칙"})
    assert general.json()["settings"]["ai_preprompt"] == "규칙"
    assert "api_keys" not in general.text


async def test_errors_have_a_code_and_no_value(settings_client, engine, monkeypatch):
    wrong = await settings_client.patch(URL, json={"provider_keys": {"unknown_fake_name": PLAIN}})
    assert (wrong.status_code, wrong.json()["code"]) == (422, "INVALID_PROVIDER_KEY")
    malformed = await settings_client.patch(URL, json={"provider_keys": PLAIN})
    assert malformed.status_code == 422
    _use(monkeypatch, engine, KTC_CREDENTIAL_ENCRYPTION_KEY="")
    missing = await settings_client.patch(URL, json={"provider_keys": {KAKAO: PLAIN}})
    assert (missing.status_code, missing.json()["code"]) == (503, SECRET_KEY_MISSING)
    assert (await settings_client.get(URL)).json()["writable"] is False
    assert all(PLAIN not in response.text for response in (wrong, malformed, missing))


async def test_database_outage_keeps_the_app_up_and_reports_503(settings_client, engine, monkeypatch):
    dead = create_async_engine("postgresql+asyncpg://nobody:fake-password@127.0.0.1:1/none")
    monkeypatch.setattr(provider_key_service, "session_provider_keys", lambda _session: provider_keys(dead))
    failed = await settings_client.get(URL)
    assert (failed.status_code, failed.json()["code"]) == (503, "PROVIDER_KEYS_UNAVAILABLE")
    assert failed.headers["retry-after"] and "fake-password" not in failed.text
    # 저장한 값이 있는지 모르므로 환경 설정으로 대신하지 않고 그 키만 막는다.
    with pytest.raises(ProviderKeyUnavailable) as caught:
        await provider_keys(dead).get(KAKAO)
    assert caught.value.code == PROVIDER_KEYS_NOT_LOADED
    assert (await settings_client.get("/health")).status_code == 200
    await dead.dispose()


async def test_metrics_report_unreadable_keys_without_names(client, engine, monkeypatch):
    from ktc.core import database
    from ktc.core.config import Settings
    from main import app

    settings = Settings(PROMETHEUS_METRICS_ENABLED=True, PROMETHEUS_METRICS_API_KEY="fake-metrics-key")
    app.dependency_overrides[get_settings] = lambda: settings
    monkeypatch.setattr(database, "engine", engine)
    await provider_keys(engine).save({KAKAO: PLAIN}, actor="admin")

    async def scrape() -> str:
        body = (await client.get("/metrics", headers={"X-API-Key": "fake-metrics-key"})).text
        assert KAKAO not in body and "9f3a" not in body and "ktc_crawl_run" in body
        return body

    assert f'ktc_secret_unreadable{{code="{SECRET_DECRYPT_FAILED}"}} 0' in await scrape()
    await _use(monkeypatch, engine, KTC_CREDENTIAL_ENCRYPTION_KEY=OTHER_KEY).refresh()
    assert f'ktc_secret_unreadable{{code="{SECRET_DECRYPT_FAILED}"}} 1' in await scrape()


async def test_api_process_keeps_reading_while_it_runs(engine, monkeypatch):
    import main
    from ktc.core import database

    monkeypatch.setattr(database, "engine", engine)
    async with main._watch_provider_keys():
        async with asyncio.timeout(5):
            while not provider_keys(engine).loaded:
                await asyncio.sleep(0.01)


def test_command_rotates_and_records_the_operator(engine, monkeypatch, capsys):
    from ktc import cli
    from ktc.core import database

    dsn = os.environ["KTC_TEST_PG_DSN"]
    old = get_settings().KTC_CREDENTIAL_ENCRYPTION_KEY.get_secret_value()

    def run(argv, encryption_key):
        fresh = create_async_engine(dsn)
        monkeypatch.setattr(database, "engine", fresh)
        _use(monkeypatch, fresh, KTC_CREDENTIAL_ENCRYPTION_KEY=encryption_key)
        return cli.main(["provider-keys", *argv]), capsys.readouterr()

    async def save():
        fresh = create_async_engine(dsn)
        await provider_keys(fresh).save({KAKAO: PLAIN}, actor="admin")
        await fresh.dispose()

    asyncio.run(save())
    assert run(["rotate", "--check"], f"{OTHER_KEY},{old}")[0] == 1
    code, output = run(["rotate"], f"{OTHER_KEY},{old}")
    assert code == 0 and KAKAO in output.out and PLAIN not in output.out + output.err
    code, output = run(["status"], OTHER_KEY)
    assert code == 0 and f"{KAKAO}=available source=db" in output.out
    assert run(["status"], old)[0] == 1
    assert run(["clear", KAKAO], "")[0] == 0

    async def audit():
        fresh = create_async_engine(dsn)
        async with fresh.connect() as conn:
            rows = await conn.execute(select(AuditLog.actor_type, AuditLog.action).order_by(AuditLog.id))
            found = [tuple(row) for row in rows]
        await fresh.dispose()
        return found

    assert asyncio.run(audit()) == [
        ("web", "settings.secret_set"), ("cli", "settings.secret_rotate"), ("cli", "settings.secret_clear"),
    ]


# ── migration 0041 ──


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("provider_api_keys_0041", MIGRATION)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _run(connection, direction: str, args: dict[str, str] | None = None) -> None:
    module = _load()
    module.op = Operations(MigrationContext.configure(connection))
    module.context = SimpleNamespace(get_x_argument=lambda as_dictionary: dict(args or {}))
    getattr(module, direction)()


OLD_ROWS = "SELECT key, value, hint, updated_at FROM system_settings ORDER BY key"


async def _prepare(conn) -> None:
    """0040 모양의 표에 옛 이미지가 저장한 행을 넣는다."""
    await conn.exec_driver_sql("DROP TABLE provider_api_keys")
    await conn.execute(
        text("INSERT INTO system_settings (key, value, hint, updated_at) VALUES (:k, :v, :h, :at)"),
        [
            {"k": key, "v": value, "h": hint, "at": func_at}
            for key, value, hint, func_at in (
                (KAKAO, LEGACY_SEALED, LEGACY_PLAIN[-4:], _at(1)),
                ("youtube_api_key", SecretCipher([OTHER_KEY]).encrypt("fake-other-key-value"), None, _at(2)),
                ("vworld_service_key", "", None, _at(3)),
                ("ai_preprompt", "규칙", None, _at(4)),
            )
        ],
    )


def _at(day: int):
    from datetime import UTC, datetime

    return datetime(2026, 12, day, tzinfo=UTC)


async def _rows(conn, sql: str) -> list[tuple]:
    return [tuple(row) for row in await conn.execute(text(sql))]


async def test_migration_moves_ciphertext_as_is_and_keeps_old_rows(engine, session, monkeypatch):
    async with engine.begin() as conn:
        await _prepare(conn)
        before = await _rows(conn, OLD_ROWS)
        await conn.run_sync(_run, "upgrade")
        # 옛 이미지가 읽는 행은 그대로다. 이미지만 되돌려도 저장한 키가 통한다.
        assert await _rows(conn, OLD_ROWS) == before
        moved = await _rows(conn, "SELECT key, ciphertext, hint, updated_at, updated_by FROM provider_api_keys ORDER BY key")
        assert moved == [(*row, None) for row in before if row[0] in (KAKAO, "youtube_api_key")]
        diff = await conn.run_sync(lambda c: compare_metadata(
            MigrationContext.configure(c, opts={
                "include_object": lambda _o, name, kind, _r, _c: kind != "table" or name == "provider_api_keys",
            }), provider_api_keys.metadata,
        ))
        assert diff == []
    # 새 코드가 같은 값을 읽는다. 풀 수 없는 키는 환경 설정으로 넘어가지 않는다.
    _use(monkeypatch, engine, KTC_CREDENTIAL_ENCRYPTION_KEY=LEGACY_KEY,
         KAKAO_REST_API_KEY="fake-env-value", YOUTUBE_API_KEY="fake-env-value")
    assert await settings_service.get_secret(session, KAKAO) == LEGACY_PLAIN
    with pytest.raises(ProviderKeyUnavailable):
        await settings_service.get_secret(session, "youtube_api_key")


async def test_downgrade_keeps_what_changed_after_the_move(engine):
    async with engine.begin() as conn:
        await _prepare(conn)
        before = await _rows(conn, OLD_ROWS)
        await conn.run_sync(_run, "upgrade")
        await conn.run_sync(_run, "downgrade")
        assert await _rows(conn, OLD_ROWS) == before
        await conn.run_sync(_run, "upgrade")
        # 옮긴 뒤 화면에서 하나를 바꾸고 하나를 지우고 하나를 새로 넣었다.
        new = SecretCipher([OTHER_KEY]).encrypt("fake-changed-value")
        await conn.execute(text("UPDATE provider_api_keys SET ciphertext = :v, hint = 'alue' WHERE key = :k"), {"v": new, "k": KAKAO})
        await conn.execute(text("DELETE FROM provider_api_keys WHERE key = 'youtube_api_key'"))
        await conn.execute(text("INSERT INTO provider_api_keys (key, ciphertext, updated_at) VALUES ('gemini_api_key', :v, now())"), {"v": new})
        await conn.run_sync(_run, "downgrade")
        after = {row[0]: row[1:3] for row in await _rows(conn, OLD_ROWS)}
        assert after == {
            KAKAO: (new, "alue"), "youtube_api_key": ("", None), "vworld_service_key": ("", None),
            "gemini_api_key": (new, None), "ai_preprompt": ("규칙", None),
        }
        assert await conn.scalar(text("SELECT to_regclass('provider_api_keys')")) is None


async def test_migration_stops_on_a_ciphertext_row_it_does_not_know(engine):
    async with engine.begin() as conn:
        await _prepare(conn)
        await conn.execute(
            text("INSERT INTO system_settings (key, value, updated_at) VALUES ('fake_new_api_key', :v, now())"),
            {"v": LEGACY_SEALED},
        )
        with pytest.raises(RuntimeError, match="fake_new_api_key") as caught:
            async with conn.begin_nested():
                await conn.run_sync(_run, "upgrade")
        assert LEGACY_SEALED not in str(caught.value)
        assert await conn.scalar(text("SELECT to_regclass('provider_api_keys')")) is None


async def test_migration_gives_the_runtime_role_what_the_app_needs(engine):
    roles = {"runtime_role": "ktc_rt_0041", "maintenance_role": "ktc_maint_0041"}
    async with engine.begin() as conn:
        for role in roles.values():
            await conn.exec_driver_sql(
                f"DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{role}') "
                f"THEN CREATE ROLE {role}; END IF; END $$"
            )
        await _prepare(conn)
        await conn.run_sync(_run, "upgrade", roles)
        assert await conn.scalar(text(
            "SELECT has_table_privilege('ktc_rt_0041', 'provider_api_keys', 'SELECT,INSERT,UPDATE,DELETE')"
        ))
        # 저장할 때 거는 표 잠금까지 그 역할로 된다.
        await conn.exec_driver_sql("SET LOCAL ROLE ktc_rt_0041")
        await conn.exec_driver_sql("LOCK TABLE provider_api_keys IN EXCLUSIVE MODE")
        await conn.exec_driver_sql("RESET ROLE")
        await conn.exec_driver_sql("DROP OWNED BY ktc_rt_0041")
