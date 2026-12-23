"""provider 키 저장 시 암호화(Common `kortravelcommon.secrets`, AC-16)와 migration 0040."""

from __future__ import annotations

import importlib.util
import json
import logging
from pathlib import Path
from types import ModuleType, SimpleNamespace

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from kortravelcommon.secrets import (
    SECRET_DECRYPT_FAILED,
    SECRET_KEY_MISSING,
    SecretCipher,
    SecretDecryptError,
    SecretKeyMissing,
    credential_key_env_name,
)
from pydantic import SecretStr
from sqlalchemy import text

from ktc.core import config as config_module
from ktc.core.config import get_settings
from ktc.models import SystemSetting
from ktc.models.system_setting import PROVIDER_SECRET_KEYS
from ktc.services import audit_service, settings_service

MIGRATION = (
    Path(__file__).resolve().parents[1]
    / "alembic" / "versions" / "20261218_0040_provider_key_ciphertext.py"
)
OTHER_KEY = "IjDIbJMCRHYcbx6CjF5oTAFvkbJtsv0MDKgllxqnV2k="
PLAIN = "plain-kakao-rest-key-9f3a"


def _with_key(monkeypatch, key: str, target=settings_service) -> None:
    patched = get_settings().model_copy(update={"KTC_CREDENTIAL_ENCRYPTION_KEY": SecretStr(key)})
    monkeypatch.setattr(target, "get_settings", lambda: patched)


async def _raw(session, key: str) -> SystemSetting | None:
    session.expire_all()
    return await session.get(SystemSetting, key)


def test_key_lists_and_env_name_agree():
    migration = _load()
    assert tuple(settings_service.SECRET_ENV_ATTRS) == PROVIDER_SECRET_KEYS == migration.SECRET_KEYS
    assert settings_service.CREDENTIAL_KEY_ENV == migration.KEY_ENV == credential_key_env_name("KTC_")
    assert migration.KEY_ENV == "KTC_CREDENTIAL_ENCRYPTION_KEY"
    assert migration.down_revision == "20261218_0039"


async def test_secret_is_stored_encrypted_with_separate_hint(session):
    await settings_service.set_setting(session, "kakao_rest_api_key", PLAIN)
    row = await _raw(session, "kakao_rest_api_key")
    assert row is not None and row.value.startswith("gAAAAA") and PLAIN not in row.value
    assert row.hint == "9f3a"
    assert await settings_service.get_secret(session, "kakao_rest_api_key") == PLAIN
    status = (await settings_service.get_all(session))["api_keys"]["kakao_rest_api_key"]
    assert status == {"set": True, "configured": True, "hint": "9f3a"}


async def test_plaintext_secret_rows_are_rejected_by_check(session):
    session.add(SystemSetting(key="kakao_rest_api_key", value=PLAIN))
    with pytest.raises(Exception, match="system_settings_secret_ciphertext"):
        await session.commit()


async def test_missing_key_refuses_secret_write_but_not_plain_settings(session, monkeypatch):
    _with_key(monkeypatch, "")
    with pytest.raises(SecretKeyMissing):
        await settings_service.set_many(
            session, {"gemini_engine_version": "gemini-2.0-flash", "kakao_rest_api_key": PLAIN}
        )
    await session.rollback()
    # 아무것도 쓰지 않았다(엔진도 함께 거절).
    assert await _raw(session, "gemini_engine_version") is None
    assert await _raw(session, "kakao_rest_api_key") is None
    # 평문 설정만 쓰는 저장은 그대로 된다.
    assert await settings_service.set_many(session, {"gemini_engine_version": "gemini-2.0-flash"}) == [
        "gemini_engine_version"
    ]
    merged = await settings_service.get_all(session)
    assert merged["secret_storage"] == {
        "writable": False,
        "error": SECRET_KEY_MISSING,
        "key_env": "KTC_CREDENTIAL_ENCRYPTION_KEY",
    }


async def test_unreadable_secret_has_error_status_and_never_falls_back_to_env(session, monkeypatch):
    await settings_service.set_setting(session, "kakao_rest_api_key", PLAIN)
    # key 없음: 상태는 읽을 수 없음(힌트는 저장 시 남긴 것), 호출 경로는 env로 넘어가지 않고 실패.
    _with_key(monkeypatch, "")
    status = (await settings_service.get_all(session))["api_keys"]["kakao_rest_api_key"]
    assert status == {"set": True, "configured": True, "hint": "9f3a", "error": SECRET_KEY_MISSING}
    with pytest.raises(SecretKeyMissing):
        await settings_service.get_secret(session, "kakao_rest_api_key")
    # 다른 key: 복호화 실패.
    _with_key(monkeypatch, OTHER_KEY)
    status = (await settings_service.get_all(session))["api_keys"]["kakao_rest_api_key"]
    assert status["error"] == SECRET_DECRYPT_FAILED and status["configured"] is True
    with pytest.raises(SecretDecryptError):
        await settings_service.get_secret(session, "kakao_rest_api_key")
    # 교체 중(새 key 앞, 옛 key 뒤)에는 읽힌다.
    _with_key(monkeypatch, f"{OTHER_KEY},{config_module.get_settings().KTC_CREDENTIAL_ENCRYPTION_KEY.get_secret_value()}")
    assert await settings_service.get_secret(session, "kakao_rest_api_key") == PLAIN


async def test_deepseek_key_never_falls_back_to_env_when_stored_value_unreadable(session, monkeypatch):
    await settings_service.set_setting(session, "deepseek_api_key", "sk-deepseek-stored-1234")
    _with_key(monkeypatch, OTHER_KEY)
    with pytest.raises(SecretDecryptError):
        await settings_service.get_deepseek_api_key(session)


async def test_get_setting_refuses_secret_keys(session):
    with pytest.raises(ValueError, match="get_secret"):
        await settings_service.get_setting(session, "kakao_rest_api_key")


# --- API ---


@pytest.fixture
async def client(session_factory):
    from httpx import ASGITransport, AsyncClient

    from ktc.core.database import get_repeatable_read_session, get_session
    from main import app

    async def override():
        async with session_factory() as s:
            yield s

    app.dependency_overrides[get_session] = override
    app.dependency_overrides[get_repeatable_read_session] = override
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        yield ac
    app.dependency_overrides.clear()


async def test_api_secret_write_without_key_is_503(settings_client, monkeypatch, session):
    _with_key(monkeypatch, "")
    resp = await settings_client.post("/api/v1/settings", json={"kakao_rest_api_key": PLAIN})
    assert resp.status_code == 503
    assert resp.json()["code"] == SECRET_KEY_MISSING
    assert PLAIN not in resp.text
    assert await _raw(session, "kakao_rest_api_key") is None
    # 평문 설정 저장과 조회는 계속 된다.
    ok = await settings_client.post("/api/v1/settings", json={"gemini_engine_version": "gemini-2.0-flash"})
    assert ok.status_code == 200
    assert ok.json()["settings"]["secret_storage"]["writable"] is False


async def test_api_secret_roundtrip_with_key(settings_client, session):
    resp = await settings_client.post("/api/v1/settings", json={"kakao_rest_api_key": PLAIN})
    assert resp.status_code == 200
    assert PLAIN not in resp.text
    assert resp.json()["settings"]["api_keys"]["kakao_rest_api_key"]["hint"] == "9f3a"
    assert resp.json()["settings"]["secret_storage"]["writable"] is True
    row = await _raw(session, "kakao_rest_api_key")
    assert row is not None and row.value.startswith("gAAAAA")


# --- migration 0040 ---


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("provider_key_ciphertext_0040", MIGRATION)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _run(sync_connection, module: ModuleType, direction: str, args: dict[str, str] | None = None) -> None:
    original = module.op, module.context
    module.op = Operations(MigrationContext.configure(sync_connection))
    module.context = SimpleNamespace(get_x_argument=lambda as_dictionary: dict(args or {}))
    try:
        getattr(module, direction)()
    finally:
        module.op, module.context = original


async def _pre_0040(conn, rows: dict[str, str]) -> None:
    """0039 모양(평문 value, hint·CHECK 없음)으로 되돌리고 행을 넣는다."""
    await conn.exec_driver_sql("ALTER TABLE system_settings DROP CONSTRAINT IF EXISTS system_settings_secret_ciphertext")
    await conn.exec_driver_sql("ALTER TABLE system_settings DROP COLUMN IF EXISTS hint")
    for key, value in rows.items():
        await conn.execute(
            text("INSERT INTO system_settings (key, value, updated_at) VALUES (:k, :v, now())"),
            {"k": key, "v": value},
        )


async def _values(conn) -> dict[str, tuple[str, str | None]]:
    return {
        row[0]: (row[1], row[2])
        for row in await conn.execute(text("SELECT key, value, hint FROM system_settings ORDER BY key"))
    }


async def test_migration_encrypts_plaintext_rows_idempotently(engine, monkeypatch, caplog):
    migration = _load()
    rows = {
        "kakao_rest_api_key": PLAIN,
        "youtube_api_key": "short",
        "vworld_service_key": "",
        "gemini_engine_version": "gemini-2.0-flash",
    }
    cipher = SecretCipher.from_value(get_settings().KTC_CREDENTIAL_ENCRYPTION_KEY.get_secret_value(), required=True)
    already = cipher.encrypt("already-encrypted-key-77aa")
    rows["deepseek_api_key"] = already
    caplog.set_level(logging.INFO)
    async with engine.begin() as conn:
        await _pre_0040(conn, rows)
        await conn.run_sync(lambda c: _run(c, migration, "upgrade"))
        after = await _values(conn)
        assert after["kakao_rest_api_key"][0].startswith("gAAAAA")
        assert cipher.decrypt(after["kakao_rest_api_key"][0]) == PLAIN
        assert after["kakao_rest_api_key"][1] == "9f3a"
        assert cipher.decrypt(after["youtube_api_key"][0]) == "short"
        assert after["youtube_api_key"][1] is None
        assert after["vworld_service_key"] == ("", None)
        assert after["gemini_engine_version"] == ("gemini-2.0-flash", None)
        assert after["deepseek_api_key"][0] == already  # 이미 암호문이면 그대로
        # 다시 실행해도 같다.
        await conn.run_sync(lambda c: _run(c, migration, "upgrade"))
        assert await _values(conn) == after
        # CHECK가 평문을 막는다.
        with pytest.raises(Exception, match="system_settings_secret_ciphertext"):
            async with conn.begin_nested():
                await conn.execute(text("UPDATE system_settings SET value = 'plain' WHERE key = 'kakao_rest_api_key'"))
        # downgrade는 직전 이미지가 읽는 평문으로 되돌린다.
        await conn.run_sync(lambda c: _run(c, migration, "downgrade"))
        down = {k: v for k, v in (await conn.execute(text("SELECT key, value FROM system_settings")))}
        assert down["kakao_rest_api_key"] == PLAIN
        assert down["deepseek_api_key"] == "already-encrypted-key-77aa"
    assert PLAIN not in caplog.text and "already-encrypted" not in caplog.text


async def test_migration_without_key_fails_only_when_plaintext_exists(engine, monkeypatch):
    migration = _load()
    _with_key(monkeypatch, "", target=config_module)
    async with engine.begin() as conn:
        await _pre_0040(conn, {"gemini_engine_version": "gemini-2.0-flash"})
        # 평문 provider 키가 없으면 key 없이도 끝난다.
        await conn.run_sync(lambda c: _run(c, migration, "upgrade"))
    async with engine.begin() as conn:
        await conn.exec_driver_sql("DELETE FROM system_settings")
        await _pre_0040(conn, {"kakao_rest_api_key": PLAIN})
        with pytest.raises(migration.ProviderKeyMigrationError) as caught:
            async with conn.begin_nested():
                await conn.run_sync(lambda c: _run(c, migration, "upgrade"))
        message = str(caught.value)
        assert "KTC_CREDENTIAL_ENCRYPTION_KEY" in message and "kakao_rest_api_key" in message
        assert PLAIN not in message
        # 아무것도 바뀌지 않았다.
        assert (
            await conn.execute(text("SELECT value FROM system_settings WHERE key = 'kakao_rest_api_key'"))
        ).scalar_one() == PLAIN


async def test_migration_refuses_ciphertext_from_unknown_key(engine, monkeypatch):
    migration = _load()
    foreign = SecretCipher.from_value(OTHER_KEY, required=True).encrypt("foreign-key-value-1234")
    async with engine.begin() as conn:
        await _pre_0040(conn, {"kakao_rest_api_key": foreign})
        with pytest.raises(migration.ProviderKeyMigrationError, match="풀리지 않습니다") as caught:
            async with conn.begin_nested():
                await conn.run_sync(lambda c: _run(c, migration, "upgrade"))
        assert foreign not in str(caught.value)


async def test_migration_grants_runtime_role_when_roles_are_split(engine):
    migration = _load()
    async with engine.begin() as conn:
        for role in ("ktc_rt_0040", "ktc_maint_0040"):
            await conn.exec_driver_sql(
                f"DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{role}') "
                f"THEN CREATE ROLE {role} LOGIN; END IF; END $$"
            )
        await _pre_0040(conn, {})
        await conn.run_sync(lambda c: _run(c, migration, "upgrade", {
            "runtime_role": "ktc_rt_0040", "maintenance_role": "ktc_maint_0040",
        }))
        granted = (await conn.execute(text(
            "SELECT has_table_privilege('ktc_rt_0040', 'system_settings', 'SELECT,INSERT,UPDATE,DELETE')"
        ))).scalar_one()
        assert granted is True
        assert (await conn.execute(text(
            "SELECT has_column_privilege('ktc_rt_0040', 'system_settings', 'hint', 'UPDATE')"
        ))).scalar_one() is True
        await conn.exec_driver_sql("REVOKE ALL ON system_settings FROM ktc_rt_0040")
    with pytest.raises(ValueError, match="runtime_role"):
        migration_ctx = SimpleNamespace(get_x_argument=lambda as_dictionary: {"runtime_role": "x"})
        original = migration.context
        migration.context = migration_ctx
        try:
            migration._roles()
        finally:
            migration.context = original


async def _key_changes(session) -> list[tuple[str, dict]]:
    """`ktcctl`로 바꾼 키의 감사 기록. 다른 세션에서도 보이는 commit된 행만 읽는다."""
    await session.rollback()
    return [
        (log.action, json.loads(log.payload_json))
        for log in await audit_service.list_recent(session)
        if log.actor_type == "cli"
    ]


async def test_rotate_secrets_reencrypts_with_first_key(session, monkeypatch):
    await settings_service.set_setting(session, "kakao_rest_api_key", PLAIN)
    old_key = get_settings().KTC_CREDENTIAL_ENCRYPTION_KEY.get_secret_value()
    before = (await _raw(session, "kakao_rest_api_key")).value
    _with_key(monkeypatch, f"{OTHER_KEY},{old_key}")
    assert await settings_service.rotate_secrets(session) == ["kakao_rest_api_key"]
    assert await _key_changes(session) == [("settings.secret_rotate", {"keys": ["kakao_rest_api_key"]})]
    after = (await _raw(session, "kakao_rest_api_key")).value
    assert after != before
    assert SecretCipher.from_value(OTHER_KEY, required=True).decrypt(after) == PLAIN
    assert (await _raw(session, "kakao_rest_api_key")).hint == "9f3a"


async def _store_foreign(session, key: str, plain: str) -> None:
    """다른 key로 만든 암호문을 그대로 넣는다(key 분실·다른 key 상황)."""
    foreign = SecretCipher.from_value(OTHER_KEY, required=True).encrypt(plain)
    await session.execute(
        text("INSERT INTO system_settings (key, value, updated_at) VALUES (:k, :v, now())"),
        {"k": key, "v": foreign},
    )
    await session.commit()


async def test_rotate_secrets_changes_nothing_when_one_row_is_unreadable(session, monkeypatch):
    await settings_service.set_setting(session, "kakao_rest_api_key", PLAIN)
    before = (await _raw(session, "kakao_rest_api_key")).value
    await _store_foreign(session, "youtube_api_key", "foreign-youtube-key-1234")
    old_key = get_settings().KTC_CREDENTIAL_ENCRYPTION_KEY.get_secret_value()
    # OTHER_KEY가 목록에 없으면 youtube 행을 풀 수 없다 — 아무것도 바꾸지 않고 실패한다.
    new_key = SecretCipher.generate_key()
    _with_key(monkeypatch, f"{new_key},{old_key}")
    with pytest.raises(SecretDecryptError):
        await settings_service.rotate_secrets(session)
    await session.rollback()
    assert (await _raw(session, "kakao_rest_api_key")).value == before
    assert await _key_changes(session) == []


async def test_clear_secret_recovers_unreadable_value_without_key(session, monkeypatch):
    await _store_foreign(session, "kakao_rest_api_key", "foreign-kakao-key-1234")
    _with_key(monkeypatch, "")
    assert await settings_service.clear_secret(session, "kakao_rest_api_key") is True
    row = await _raw(session, "kakao_rest_api_key")
    assert (row.value, row.hint) == ("", None)
    # 지운 뒤에는 .env 값(시험 환경에서는 빈 값)으로 돌아가고 읽기 실패가 없다.
    assert await settings_service.get_secret(session, "kakao_rest_api_key") == (
        getattr(get_settings(), "KAKAO_REST_API_KEY", "") or ""
    )
    assert await settings_service.clear_secret(session, "kakao_rest_api_key") is False
    # 지운 적이 없는 두 번째 호출은 기록하지 않는다.
    assert await _key_changes(session) == [("settings.secret_clear", {"keys": ["kakao_rest_api_key"]})]
    with pytest.raises(ValueError):
        await settings_service.clear_secret(session, "gemini_engine_version")


async def test_llm_runtime_tolerates_unreadable_key_of_unselected_provider(session):
    await settings_service.set_setting(session, "gemini_api_key", "gemini-stored-key-abcd")
    await _store_foreign(session, "deepseek_api_key", "foreign-deepseek-key-1234")
    await settings_service.set_setting(session, "gemini_engine_version", settings_service.GEMINI_ENGINE_VERSION_DEFAULT)
    runtime = await settings_service.get_llm_runtime(session)
    assert runtime.gemini_api_key == "gemini-stored-key-abcd"
    assert runtime.deepseek_api_key == ""  # .env로 대체하지 않는다
    # 선택한 엔진의 키를 못 읽으면 실패한다.
    await settings_service.set_setting(session, "gemini_engine_version", "deepseek-flash")
    with pytest.raises(SecretDecryptError):
        await settings_service.get_llm_runtime(session)


async def test_try_get_secret_reports_code_without_value(session, monkeypatch):
    await settings_service.set_setting(session, "kakao_rest_api_key", PLAIN)
    _with_key(monkeypatch, OTHER_KEY)
    value, error = await settings_service.try_get_secret(session, "kakao_rest_api_key")
    assert value == "" and isinstance(error, SecretDecryptError)
    assert settings_service.secret_error_code(error) == SECRET_DECRYPT_FAILED
    _with_key(monkeypatch, "")
    _value, error = await settings_service.try_get_secret(session, "kakao_rest_api_key")
    assert settings_service.secret_error_code(error) == SECRET_KEY_MISSING


async def test_migration_downgrade_without_key_changes_nothing(engine, monkeypatch):
    migration = _load()
    async with engine.begin() as conn:
        await _pre_0040(conn, {"kakao_rest_api_key": PLAIN})
        await conn.run_sync(lambda c: _run(c, migration, "upgrade"))
        encrypted = await _values(conn)
    _with_key(monkeypatch, "", target=config_module)
    async with engine.begin() as conn:
        with pytest.raises(migration.ProviderKeyMigrationError, match="KTC_CREDENTIAL_ENCRYPTION_KEY") as caught:
            async with conn.begin_nested():
                await conn.run_sync(lambda c: _run(c, migration, "downgrade"))
        assert PLAIN not in str(caught.value)
        assert await _values(conn) == encrypted
    _with_key(monkeypatch, OTHER_KEY, target=config_module)
    async with engine.begin() as conn:
        with pytest.raises(migration.ProviderKeyMigrationError, match="복호화하지 못했습니다"):
            async with conn.begin_nested():
                await conn.run_sync(lambda c: _run(c, migration, "downgrade"))
        assert await _values(conn) == encrypted
