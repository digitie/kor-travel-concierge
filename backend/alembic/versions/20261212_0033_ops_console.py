"""공용 운영 콘솔(common ops console) 원장·저장 레코드 — `ops_console` 스키마(T-221).

정본은 kor-travel-common `docs/architecture/ops-console.md`(§5.7 원장, §9.2 저장 레코드, §11 보존, §13.2
concierge 채택 메모)와 ADR-022·023이다. DDL은 common 생성기(`ledger_upgrade_sql`·`store_upgrade_sql`)가 만든
문장을 그대로 실행한다 — concierge가 표 모양을 복사하지 않는다. local `init_db`도 같은 생성기를 쓴다
(`ktc.core.ops_console.schema_statements`).

- **스키마 `ops_console`**: 업무 표(`public`)와 섞지 않는다. 운영 관측(재개 창 24시간·로그 14일·요청 7일·
  호출 30일·동작 감사 400일)이라 DB 복원 때 함께 되살릴 대상이 아니다.
- **권한**: concierge DB는 역할 하나(`kor_travel_concierge_app` = 소유자 = runtime)라 runtime 역할 grant가 없다.
  common §5.7 "runtime은 `emit_event` EXECUTE만"은 DB 경계로 강제되지 않는다 — 원장 표 직접 쓰기 금지는
  코드 규칙과 시험(`test_ops_console.py`의 직접 쓰기 grep)으로 지킨다. 보존 삭제도 소유 역할이 직접 한다.
- 스키마 생성에는 DATABASE의 CREATE 권한이 필요하다 — 공용 instance db-init이 앱 역할을 DATABASE 소유자로 만든다.

이 값들은 앱 코드(`ktc.core.ops_console`)와 같아야 한다 — 시험이 둘을 대조한다.

Revision ID: 20261212_0033
Revises: 20261212_0032
"""

from kortravelcommon.ops.events import LedgerConfig, ledger_upgrade_sql
from kortravelcommon.ops.store import store_upgrade_sql

from alembic import op

revision = "20261212_0033"
down_revision = "20261212_0032"
branch_labels = None
depends_on = None

SCHEMA = "ops_console"
NAMESPACE_KEY = 1263813443  # 0x4B544343 'KTCC' — 원장·브리지 advisory 키의 앱 네임스페이스


def upgrade():
    # 새 스키마만 만든다(기존 표 잠금 없음). 그래도 catalog lock과 오래 줄 서지 않는다.
    op.execute("SET LOCAL lock_timeout = '5s'")
    cfg = LedgerConfig(namespace_key=NAMESPACE_KEY, schema=SCHEMA)
    op.execute(f"CREATE SCHEMA {SCHEMA}")
    op.execute(f"REVOKE ALL ON SCHEMA {SCHEMA} FROM PUBLIC")
    for statement in ledger_upgrade_sql(cfg) + store_upgrade_sql(cfg):
        op.execute(statement)


def downgrade():
    # 관측 데이터만 있다 — 스키마를 통째로 지운다.
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.execute(f"DROP SCHEMA IF EXISTS {SCHEMA} CASCADE")
