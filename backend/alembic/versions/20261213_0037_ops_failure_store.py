"""Dagster 실행 요약과 실패 서명·Telegram 전달 저장소."""

from kortravelcommon.ops.events import LedgerConfig
from kortravelcommon.ops.failure_store import (
    failure_store_downgrade_sql,
    failure_store_upgrade_sql,
)

from alembic import context, op

revision = "20261213_0037"
down_revision = "20261213_0036"
branch_labels = None
depends_on = None


def _config() -> LedgerConfig:
    args = context.get_x_argument(as_dictionary=True)
    runtime = args.get("runtime_role")
    maintenance = args.get("maintenance_role")
    if (runtime is not None or maintenance is not None) and (not runtime or not maintenance):
        raise ValueError("runtime_role과 maintenance_role을 함께 지정해야 합니다.")
    return LedgerConfig(
        namespace_key=1263813443,
        schema="ops_console",
        runtime_roles=(runtime,) if runtime else (),
        maintenance_roles=(maintenance,) if maintenance else (),
    )


def upgrade():
    op.execute("SET LOCAL lock_timeout = '5s'")
    for statement in failure_store_upgrade_sql(_config()):
        op.execute(statement)


def downgrade():
    op.execute("SET LOCAL lock_timeout = '5s'")
    for statement in failure_store_downgrade_sql(_config()):
        op.execute(statement)
