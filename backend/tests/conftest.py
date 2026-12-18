"""백엔드 pytest 공용 픽스처."""

from __future__ import annotations

import os

# provider 키 암호화 key(시험 전용 고정값). 설정이 처음 읽히기 전에 넣어야 lru_cache된 설정에 들어간다.
# key 없는 경로는 시험이 설정을 직접 바꿔 확인한다(test_provider_key_encryption.py).
TEST_CREDENTIAL_KEY = "Q9Q-nQ10sfCx5Sa91n_cZdKKnWrQW_BxtHoxyhaq2ug="
os.environ.setdefault("KTC_CREDENTIAL_ENCRYPTION_KEY", TEST_CREDENTIAL_KEY)

import pytest  # noqa: E402
import pytest_asyncio
from geoalchemy2.elements import WKTElement
from sqlalchemy import event
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.orm import Session

from ktc.core.database import ensure_candidate_place_revision_triggers
from ktc.core.spatial import ensure_postgis_extension
from ktc.models import Base, TravelPlace, YoutubeChannel, YoutubeVideo


def _has_identity_or_row(session, model, key) -> bool:
    pk_name = model.__mapper__.primary_key[0].key
    for obj in list(session.new) + list(session.identity_map.values()):
        if isinstance(obj, model) and getattr(obj, pk_name) == key:
            return True
    with session.no_autoflush:
        return session.get(model, key) is not None


@event.listens_for(Session, "before_flush")
def _ensure_postgis_test_stubs(session, flush_context, instances):
    """직접 시드한 테스트 row를 실제 PostGIS/FK 계약에 맞춘다."""
    for obj in session.new:
        if (
            isinstance(obj, TravelPlace)
            and obj.geom is None
            and obj.latitude is not None
            and obj.longitude is not None
        ):
            obj.geom = WKTElement(f"POINT({obj.longitude} {obj.latitude})", srid=4326)

    missing: dict[str, str] = {}
    for obj in session.new:
        if isinstance(obj, YoutubeVideo) and obj.channel_id:
            missing[obj.channel_id] = obj.channel_name or obj.channel_id
    if not missing:
        return
    for channel_id, title in missing.items():
        if not _has_identity_or_row(session, YoutubeChannel, channel_id):
            session.add(YoutubeChannel(channel_id=channel_id, title=title))


# 시험마다 schema 전체를 drop/create하면 DB 시험 1건당 약 0.2초가 고정으로 든다(전체 pytest의 약 60%).
# 대신 schema는 재생성 직후의 catalog 지문과 같을 때만 재사용하고 데이터만 TRUNCATE로 비운다.
# 시험이 표·열·제약·색인·trigger·함수·schema·확장 등을 바꿨으면 지문이 달라져 예전처럼 전체를 재생성한다.
# 확장(PostGIS) 소속 객체는 시험이 바꾸지 않는 정본이므로 지문에서 뺀다.
_CATALOG_FINGERPRINT_SQL = """
WITH user_ns AS (
    SELECT oid, nspname FROM pg_namespace
    WHERE nspname NOT IN ('pg_catalog', 'information_schema') AND nspname NOT LIKE 'pg\\_%'
),
ext_member AS (
    SELECT classid, objid FROM pg_depend WHERE deptype = 'e'
),
user_rel AS (
    SELECT c.oid, c.relkind, c.relpersistence, c.relrowsecurity, c.reloptions, c.relacl
    FROM pg_class c JOIN user_ns n ON n.oid = c.relnamespace
    WHERE NOT EXISTS (
        SELECT 1 FROM ext_member e WHERE e.classid = 'pg_class'::regclass AND e.objid = c.oid
    )
),
items(x) AS (
    SELECT 'n:' || nspname FROM user_ns
    UNION ALL
    SELECT 'e:' || extname || ':' || extversion || ':' || extnamespace::regnamespace::text
    FROM pg_extension
    UNION ALL
    SELECT 'r:' || oid::regclass::text || ':' || relkind::text || ':' || relpersistence::text || ':'
        || relrowsecurity::text || ':' || coalesce(reloptions::text, '') || ':' || coalesce(relacl::text, '')
    FROM user_rel
    UNION ALL
    SELECT 'a:' || a.attrelid::regclass::text || ':' || a.attnum || ':' || a.attname || ':'
        || format_type(a.atttypid, a.atttypmod) || ':' || a.attnotnull::text || ':' || a.attidentity::text || ':'
        || a.attgenerated::text || ':' || coalesce(pg_get_expr(d.adbin, d.adrelid), '')
    FROM pg_attribute a
    JOIN user_rel r ON r.oid = a.attrelid
    LEFT JOIN pg_attrdef d ON d.adrelid = a.attrelid AND d.adnum = a.attnum
    WHERE a.attnum > 0 AND NOT a.attisdropped
    UNION ALL
    SELECT 'k:' || c.conrelid::regclass::text || ':' || c.conname || ':' || pg_get_constraintdef(c.oid)
    FROM pg_constraint c JOIN user_ns n ON n.oid = c.connamespace
    WHERE c.conrelid = 0 OR c.conrelid IN (SELECT oid FROM user_rel)
    UNION ALL
    SELECT 'i:' || pg_get_indexdef(i.indexrelid)
    FROM pg_index i JOIN user_rel r ON r.oid = i.indrelid
    UNION ALL
    SELECT 't:' || pg_get_triggerdef(t.oid) || ':' || t.tgenabled::text
    FROM pg_trigger t JOIN user_rel r ON r.oid = t.tgrelid
    WHERE NOT t.tgisinternal
    UNION ALL
    SELECT 'v:' || r.oid::regclass::text || ':' || pg_get_viewdef(r.oid)
    FROM user_rel r WHERE r.relkind IN ('v', 'm')
    UNION ALL
    SELECT 'p:' || p.oid::regprocedure::text || ':' || p.prokind::text || ':' || p.provolatile::text || ':'
        || md5(coalesce(p.prosrc, ''))
    FROM pg_proc p JOIN user_ns n ON n.oid = p.pronamespace
    WHERE NOT EXISTS (
        SELECT 1 FROM ext_member e WHERE e.classid = 'pg_proc'::regclass AND e.objid = p.oid
    )
    UNION ALL
    SELECT 'y:' || t.oid::regtype::text || ':' || t.typtype::text || ':'
        || coalesce((SELECT string_agg(enumlabel, ',' ORDER BY enumsortorder)
                     FROM pg_enum WHERE enumtypid = t.oid), '')
    FROM pg_type t JOIN user_ns n ON n.oid = t.typnamespace
    WHERE t.typtype IN ('e', 'd')
      AND NOT EXISTS (
          SELECT 1 FROM ext_member e WHERE e.classid = 'pg_type'::regclass AND e.objid = t.oid
      )
    UNION ALL
    SELECT 'q:' || pol.polrelid::regclass::text || ':' || pol.polname
    FROM pg_policy pol
    UNION ALL
    SELECT 's:' || coalesce(array_to_string(setconfig, ','), '')
    FROM pg_db_role_setting
    WHERE setdatabase = (SELECT oid FROM pg_database WHERE datname = current_database())
)
SELECT md5(coalesce(string_agg(x, '|' ORDER BY x), '')) FROM items
"""

# 이 pytest 프로세스에서 마지막으로 전체 재생성한 직후의 catalog 지문. None이면 아직 재생성 전이다.
_baseline_fingerprint: str | None = None


async def _catalog_fingerprint(conn) -> str:
    return (await conn.exec_driver_sql(_CATALOG_FINGERPRINT_SQL)).scalar_one()


async def _rebuild_schema(conn) -> None:
    await ensure_postgis_extension(conn)
    await conn.run_sync(Base.metadata.drop_all)
    await conn.run_sync(Base.metadata.create_all)
    await ensure_candidate_place_revision_triggers(conn)


async def _truncate_schema(conn) -> None:
    """재생성 직후와 같은 빈 상태로 되돌린다(행 삭제, identity·Sequence 처음 값)."""
    tables = ", ".join(
        conn.dialect.identifier_preparer.format_table(table) for table in Base.metadata.sorted_tables
    )
    # 이전 시험이 남긴 연결이 잠금을 쥐고 있으면 무한 대기하지 않고 실패한다.
    await conn.exec_driver_sql("SET LOCAL lock_timeout = '30s'")
    await conn.exec_driver_sql(f"TRUNCATE TABLE {tables} RESTART IDENTITY CASCADE")
    for sequence in Base.metadata._sequences.values():
        name = conn.dialect.identifier_preparer.format_sequence(sequence)
        await conn.exec_driver_sql(f"ALTER SEQUENCE {name} RESTART")


@pytest_asyncio.fixture
async def engine():
    """테스트용 disposable PostgreSQL/PostGIS 엔진.

    시험마다 빈 최신 schema를 보장한다. catalog가 마지막 재생성 직후와 같으면 TRUNCATE만 하고,
    다르면(첫 시험, 또는 앞 시험이 schema를 바꾼 경우) 예전처럼 drop_all/create_all로 재생성한다.
    `KTC_TEST_PG_FULL_REBUILD=1`이면 매번 재생성한다(격리 의심 시 대조용).
    """
    global _baseline_fingerprint
    dsn = os.getenv("KTC_TEST_PG_DSN")
    if not dsn:
        pytest.skip("KTC_TEST_PG_DSN이 없어 PostGIS DB 테스트를 건너뜁니다.")
    eng = create_async_engine(dsn, pool_pre_ping=True)
    async with eng.begin() as conn:
        reuse = (
            _baseline_fingerprint is not None
            and os.getenv("KTC_TEST_PG_FULL_REBUILD") != "1"
            and await _catalog_fingerprint(conn) == _baseline_fingerprint
        )
        if reuse:
            await _truncate_schema(conn)
        else:
            _baseline_fingerprint = None
            await _rebuild_schema(conn)
    if not reuse:
        async with eng.begin() as conn:
            _baseline_fingerprint = await _catalog_fingerprint(conn)
    yield eng
    await eng.dispose()


@pytest_asyncio.fixture
async def session_factory(engine):
    return async_sessionmaker(engine, expire_on_commit=False)


@pytest_asyncio.fixture
async def session(session_factory):
    async with session_factory() as s:
        yield s


ADMIN_PROXY_SECRET = "test-admin-proxy-secret"


@pytest_asyncio.fixture
async def settings_client(client):
    """각 모듈의 ``client``에 관리자 proxy 헤더를 더한다.

    런타임 설정 API는 관리자 proxy(BFF) 전용이다. 로컬은 역할 헤더가 없으면 admin이다.
    """
    from ktc.core.config import Settings, get_settings
    from main import app

    settings = Settings(APP_ENV="local", KTC_ADMIN_PROXY_SECRET=ADMIN_PROXY_SECRET)
    app.dependency_overrides[get_settings] = lambda: settings
    client.headers.update(
        {"X-KTC-Actor": "admin", "X-KTC-Admin-Proxy-Secret": ADMIN_PROXY_SECRET}
    )
    yield client
