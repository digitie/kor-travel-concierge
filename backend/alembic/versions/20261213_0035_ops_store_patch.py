"""Common dev10 채택 전에 기존 운영 콘솔 저장소를 보강한다."""
from kortravelcommon.ops.events import LedgerConfig
from kortravelcommon.ops.store import store_patch_sql

from alembic import op

revision = "20261213_0035"
down_revision = "20261212_0034"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("SET LOCAL lock_timeout = '5s'")
    for statement in store_patch_sql(LedgerConfig(namespace_key=1263813443, schema="ops_console")):
        op.execute(statement)


def downgrade():
    # 이전 앱도 추가 열과 호환된다. 확정 감사 기록은 보존한다.
    pass
