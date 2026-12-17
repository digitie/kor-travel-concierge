"""conftest `engine`의 schema 재사용 계약.

DB 시험 사이에 schema를 재사용하려면 catalog 지문이 행 변경에는 그대로이고 schema 변경에는
반드시 달라져야 한다. 그렇지 않으면 앞 시험이 바꾼 schema를 다음 시험이 물려받는다.
"""

from __future__ import annotations

from sqlalchemy import select, text

from ktc.models import Base, YoutubeChannel
from tests.conftest import _catalog_fingerprint, _truncate_schema


async def test_fingerprint_ignores_rows_and_detects_schema_changes(engine):
    async with engine.begin() as conn:
        base = await _catalog_fingerprint(conn)
        await conn.execute(YoutubeChannel.__table__.insert().values(channel_id="fp", title="fp"))
        assert await _catalog_fingerprint(conn) == base

        changes = [
            (
                "ALTER TABLE youtube_channels ADD COLUMN fp_probe integer",
                "ALTER TABLE youtube_channels DROP COLUMN fp_probe",
            ),
            ("CREATE INDEX fp_probe_idx ON youtube_channels (title)", "DROP INDEX fp_probe_idx"),
            ("CREATE SCHEMA fp_probe", "DROP SCHEMA fp_probe"),
            ("CREATE TABLE fp_probe (id integer)", "DROP TABLE fp_probe"),
            (
                "CREATE FUNCTION fp_probe() RETURNS integer LANGUAGE sql AS 'SELECT 1'",
                "DROP FUNCTION fp_probe()",
            ),
            (
                "ALTER TABLE youtube_channels ADD CONSTRAINT fp_probe CHECK (title <> '')",
                "ALTER TABLE youtube_channels DROP CONSTRAINT fp_probe",
            ),
        ]
        for apply_sql, revert_sql in changes:
            await conn.exec_driver_sql(apply_sql)
            assert await _catalog_fingerprint(conn) != base, apply_sql
            await conn.exec_driver_sql(revert_sql)
            assert await _catalog_fingerprint(conn) == base, revert_sql


async def test_truncate_restores_empty_tables_and_sequence_start(engine):
    async with engine.begin() as conn:
        await conn.execute(YoutubeChannel.__table__.insert().values(channel_id="t", title="t"))
        sequences = list(Base.metadata._sequences.values())
        for sequence in sequences:
            await conn.scalar(select(sequence.next_value()))
        await _truncate_schema(conn)
        assert await conn.scalar(text("SELECT count(*) FROM youtube_channels")) == 0
        for sequence in sequences:
            assert await conn.scalar(select(sequence.next_value())) == (sequence.start or 1)
