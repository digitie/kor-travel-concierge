"""0038 운영자 확정 migration — 고정 문장과 Common 대조, 왕복 적용."""

from __future__ import annotations

import importlib.util
import os
import uuid
from pathlib import Path
from types import ModuleType, SimpleNamespace

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from kortravelcommon.ops.events import LedgerConfig
from kortravelcommon.ops.store import store_patch_downgrade_sql, store_patch_sql
from ktc.core import ops_console
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

MIGRATION = (
    Path(__file__).resolve().parents[1]
    / "alembic" / "versions" / "20261218_0038_ops_operator_resolution.py"
)
ROLES = {"runtime_role": "ktc_rt", "maintenance_role": "ktc_maint"}


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("ops_operator_resolution_0038", MIGRATION)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _cfg(roles: dict[str, str]) -> LedgerConfig:
    return LedgerConfig(
        namespace_key=ops_console.NAMESPACE_KEY,
        schema=ops_console.SCHEMA,
        runtime_roles=tuple(v for k, v in roles.items() if k == "runtime_role"),
        maintenance_roles=tuple(v for k, v in roles.items() if k == "maintenance_role"),
    )


@pytest.mark.parametrize("roles", [{}, ROLES])
def test_frozen_sql_matches_common_patch(roles):
    migration = _load()
    cfg = _cfg(roles)
    assert migration.upgrade_sql(cfg) == store_patch_sql(cfg)
    assert (migration.SCHEMA, migration.NAMESPACE_KEY) == (ops_console.SCHEMA, ops_console.NAMESPACE_KEY)
    assert migration.down_revision == "20261213_0037"


@pytest.mark.parametrize("roles", [{}, ROLES])
def test_downgrade_is_common_store_patch_downgrade(roles):
    migration = _load()
    cfg = _cfg(roles)
    statements = migration.downgrade_sql(cfg)
    assert statements == store_patch_downgrade_sql(cfg)
    # 운영자 확정 행 검사 → 옛 보호 함수 → 열 삭제 순서다.
    assert statements[0].startswith("LOCK TABLE ops_console.ops_action")
    guard = next(i for i, sql in enumerate(statements) if "ops_action_guard()" in sql)
    drop = next(i for i, sql in enumerate(statements) if "DROP COLUMN" in sql)
    assert guard < drop
    assert "resolution_actor" not in statements[guard]
    if roles:
        assert "pg_has_role(current_user, 'ktc_maint', 'MEMBER')" in statements[guard]


def test_partial_role_arguments_are_rejected(monkeypatch):
    migration = _load()
    monkeypatch.setattr(migration, "context", _context({"runtime_role": "ktc_rt"}))
    with pytest.raises(ValueError):
        migration._config()


def _context(args: dict[str, str]) -> SimpleNamespace:
    return SimpleNamespace(get_x_argument=lambda as_dictionary: dict(args))


def _run(sync_connection, module: ModuleType, direction: str, args: dict[str, str]) -> None:
    original = module.op, module.context
    module.op = Operations(MigrationContext.configure(sync_connection))
    module.context = _context(args)
    try:
        getattr(module, direction)()
    finally:
        module.op, module.context = original


@pytest.fixture
async def ops_engine():
    dsn = os.getenv("KTC_TEST_PG_DSN")
    if not dsn:
        pytest.skip("KTC_TEST_PG_DSN이 없어 PostGIS DB 테스트를 건너뜁니다.")
    eng = create_async_engine(dsn)
    async with eng.begin() as conn:
        await conn.exec_driver_sql(f"DROP SCHEMA IF EXISTS {ops_console.SCHEMA} CASCADE")
        await ops_console.ensure_schema(conn)
    yield eng
    async with eng.begin() as conn:
        await conn.exec_driver_sql(f"DROP SCHEMA IF EXISTS {ops_console.SCHEMA} CASCADE")
    await eng.dispose()


async def _columns(conn) -> set[str]:
    return set((await conn.execute(text(
        "SELECT column_name FROM information_schema.columns "
        "WHERE table_schema = 'ops_console' AND table_name = 'ops_action'"
    ))).scalars())


async def _unknown_action(conn) -> int:
    return (await conn.execute(text(
        "INSERT INTO ops_console.ops_action (actor, action_id, action, target_kind, target_id, tier, "
        "request_fingerprint, state, result, http_status) VALUES ('admin', :aid, 'run.cancel', 'run', "
        "'r1', 1, 'f', 'done', 'unknown', 202) RETURNING id"
    ), {"aid": uuid.uuid4()})).scalar_one()


async def _resolve(conn, row_id: int, sets: str) -> None:
    await conn.execute(text(
        f"UPDATE ops_console.ops_action SET result = 'accepted', {sets} WHERE id = :id"
    ), {"id": row_id})


async def test_round_trip_refuses_to_drop_operator_resolution_rows(ops_engine):
    migration = _load()
    new_columns = {"resolution_actor", "resolution_reason"}
    async with ops_engine.begin() as conn:
        # 최신 Common으로 만든 스키마를 1.7.0 이전 모양으로 내린다.
        await conn.run_sync(lambda c: _run(c, migration, "downgrade", {}))
        assert not new_columns & await _columns(conn)
        legacy = await _unknown_action(conn)
        await _resolve(conn, legacy, "resolved_by = 'requery', resolved_request_id = 'q1'")
        with pytest.raises(Exception, match="재조회 확정 표시"):
            async with conn.begin_nested():
                await _resolve(conn, await _unknown_action(conn), "resolved_by = 'operator'")

        await conn.run_sync(lambda c: _run(c, migration, "upgrade", {}))
        await conn.run_sync(lambda c: _run(c, migration, "upgrade", {}))  # 다시 적용해도 같다.
        assert new_columns <= await _columns(conn)
        assert (await conn.execute(text(
            "SELECT to_regclass('ops_console.ops_action_target_idx') IS NOT NULL"
        ))).scalar_one()
        operator = await _unknown_action(conn)
        await _resolve(conn, operator, "resolved_by = 'operator', resolution_actor = 'admin', "
                                       "resolution_reason = '수동 확인'")
        with pytest.raises(Exception, match="operator_resolution"):
            async with conn.begin_nested():
                await _resolve(conn, await _unknown_action(conn), "resolved_by = 'operator'")

        # 운영자 확정 행이 있으면 감사 기록을 잃지 않도록 내리기를 거절하고 아무것도 바꾸지 않는다.
        with pytest.raises(Exception, match="운영자 확정 행"):
            async with conn.begin_nested():
                await conn.run_sync(lambda c: _run(c, migration, "downgrade", {}))
        assert new_columns <= await _columns(conn)

        # 운영자가 정리한 뒤에는 내릴 수 있고, 옛 보호 함수가 남은 열만 참조한다.
        await conn.execute(text("DELETE FROM ops_console.ops_action WHERE id = :id"), {"id": operator})
        await conn.run_sync(lambda c: _run(c, migration, "downgrade", {}))
        assert not new_columns & await _columns(conn)
        await _resolve(conn, await _unknown_action(conn), "resolved_by = 'requery'")
        assert (await conn.execute(text(
            "SELECT resolved_by FROM ops_console.ops_action WHERE id = :id"
        ), {"id": legacy})).scalar_one() == "requery"


async def test_split_role_database_requires_role_arguments(ops_engine):
    migration = _load()
    guard = migration.GUARD_V170.format(maint_check="pg_catalog.pg_has_role(current_user, 'ktc_maint', 'MEMBER')")
    async with ops_engine.begin() as conn:
        await conn.exec_driver_sql(guard)
        with pytest.raises(ValueError, match="maintenance_role"):
            await conn.run_sync(lambda c: _run(c, migration, "upgrade", {}))
