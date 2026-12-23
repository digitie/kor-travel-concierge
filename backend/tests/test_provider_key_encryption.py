"""평문 외부 API 키를 암호문으로 바꾼 migration 0040. 지금 쓰는 저장은 `test_provider_keys.py`가 본다."""

from __future__ import annotations

import importlib.util
import logging
from pathlib import Path
from types import ModuleType, SimpleNamespace

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from kortravelcommon.secrets import SecretCipher, credential_key_env_name
from pydantic import SecretStr
from sqlalchemy import text

from ktc.core import config as config_module
from ktc.core.config import get_settings
from ktc.models.system_setting import PROVIDER_SECRET_KEYS
from ktc.services import provider_key_service

MIGRATION = (
    Path(__file__).resolve().parents[1]
    / "alembic" / "versions" / "20261218_0040_provider_key_ciphertext.py"
)
OTHER_KEY = "IjDIbJMCRHYcbx6CjF5oTAFvkbJtsv0MDKgllxqnV2k="
PLAIN = "plain-kakao-rest-key-9f3a"


def _with_key(monkeypatch, key: str) -> None:
    patched = get_settings().model_copy(update={"KTC_CREDENTIAL_ENCRYPTION_KEY": SecretStr(key)})
    monkeypatch.setattr(config_module, "get_settings", lambda: patched)


def test_key_lists_and_env_name_agree():
    migration = _load()
    assert PROVIDER_SECRET_KEYS == migration.SECRET_KEYS
    assert provider_key_service.CREDENTIAL_KEY_ENV == migration.KEY_ENV == credential_key_env_name("KTC_")
    assert migration.KEY_ENV == "KTC_CREDENTIAL_ENCRYPTION_KEY"
    assert migration.down_revision == "20261218_0039"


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
    _with_key(monkeypatch, "")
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


async def test_migration_downgrade_without_key_changes_nothing(engine, monkeypatch):
    migration = _load()
    async with engine.begin() as conn:
        await _pre_0040(conn, {"kakao_rest_api_key": PLAIN})
        await conn.run_sync(lambda c: _run(c, migration, "upgrade"))
        encrypted = await _values(conn)
    _with_key(monkeypatch, "")
    async with engine.begin() as conn:
        with pytest.raises(migration.ProviderKeyMigrationError, match="KTC_CREDENTIAL_ENCRYPTION_KEY") as caught:
            async with conn.begin_nested():
                await conn.run_sync(lambda c: _run(c, migration, "downgrade"))
        assert PLAIN not in str(caught.value)
        assert await _values(conn) == encrypted
    _with_key(monkeypatch, OTHER_KEY)
    async with engine.begin() as conn:
        with pytest.raises(migration.ProviderKeyMigrationError, match="복호화하지 못했습니다"):
            async with conn.begin_nested():
                await conn.run_sync(lambda c: _run(c, migration, "downgrade"))
        assert await _values(conn) == encrypted
