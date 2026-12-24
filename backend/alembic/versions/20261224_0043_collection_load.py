"""운영 콘솔 "수집 일정" 화면의 표 세 개를 만든다.

- `collection_run_load`: 실행마다 쓴 자원. Dagster 코드 서버가 적고 API가 읽는다.
- `collection_run_load_watch`: 실시간 화면을 보는 중인지. 한 행이다.
- `dagster_schedule_settings`: 화면에서 바꾼 Dagster 일정. Concierge에는 일정이 없어 비어 있다.

새 표만 만들어 이전 이미지는 영향을 받지 않는다. 이미지만 되돌릴 때 표를 지우지 않는다. downgrade하면 부하 기록이
사라진다. 업무 자료는 아니다.

SQL은 Common의 `collection_load_tables`와 `schedule_settings_table`이 만든 것을 옮겨 적었다. 시험이 같은지 확인한다.
역할을 넘기면(`-x runtime_role=… -x maintenance_role=…`, 0036~0042와 같다) 앱 역할에 읽기와 쓰기를 준다.
기록 정리는 정비 역할로 돌므로 부하 표의 읽기와 지우기만 준다.

Revision ID: 20261224_0043
Revises: 20261223_0042
"""

from __future__ import annotations

from alembic import context, op

revision = "20261224_0043"
down_revision = "20261223_0042"
branch_labels = None
depends_on = None

UPGRADE = (
    """CREATE TABLE dagster_schedule_settings (
  schedule_name VARCHAR(200) NOT NULL,
  cron VARCHAR(120),
  base_cron VARCHAR(500) NOT NULL,
  revision INTEGER NOT NULL,
  applied_cron VARCHAR(500),
  applied_revision INTEGER,
  applied_at TIMESTAMP WITH TIME ZONE,
  updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
  updated_by VARCHAR(200) NOT NULL,
  reason VARCHAR(500) NOT NULL,
  PRIMARY KEY (schedule_name),
  CONSTRAINT dagster_schedule_settings_revision_check CHECK (revision >= 1),
  CONSTRAINT dagster_schedule_settings_applied_revision_check
    CHECK (applied_revision IS NULL OR applied_revision <= revision),
  CONSTRAINT dagster_schedule_settings_applied_shape_check
    CHECK ((applied_revision IS NULL) = (applied_at IS NULL) AND (applied_revision IS NULL) = (applied_cron IS NULL))
)""",
    """CREATE TABLE collection_run_load (
  run_id VARCHAR(36) NOT NULL,
  job_name VARCHAR(200) NOT NULL,
  started_at TIMESTAMP WITH TIME ZONE NOT NULL,
  sampled_at TIMESTAMP WITH TIME ZONE NOT NULL,
  finished BOOLEAN NOT NULL,
  samples INTEGER NOT NULL,
  cpu_seconds DOUBLE PRECISION NOT NULL,
  peak_rss_bytes BIGINT NOT NULL,
  read_bytes BIGINT NOT NULL,
  write_bytes BIGINT NOT NULL,
  db_active_seconds DOUBLE PRECISION NOT NULL,
  db_lock_seconds DOUBLE PRECISION NOT NULL,
  db_read_bytes BIGINT NOT NULL,
  db_wal_bytes BIGINT NOT NULL,
  now_cpu_cores DOUBLE PRECISION NOT NULL,
  now_rss_bytes BIGINT NOT NULL,
  now_read_per_second DOUBLE PRECISION NOT NULL,
  now_write_per_second DOUBLE PRECISION NOT NULL,
  now_db_sessions INTEGER NOT NULL,
  now_db_active INTEGER NOT NULL,
  now_db_waiting INTEGER NOT NULL,
  PRIMARY KEY (run_id)
)""",
    "CREATE INDEX collection_run_load_job_idx ON collection_run_load (job_name, started_at)",
    "CREATE INDEX collection_run_load_started_idx ON collection_run_load (started_at)",
    """CREATE TABLE collection_run_load_watch (
  id SMALLINT NOT NULL,
  until TIMESTAMP WITH TIME ZONE NOT NULL,
  PRIMARY KEY (id),
  CONSTRAINT collection_run_load_watch_one_row_check CHECK (id = 1)
)""",
)

DOWNGRADE = (
    "DROP TABLE collection_run_load_watch",
    "DROP TABLE collection_run_load",
    "DROP TABLE dagster_schedule_settings",
)


def _roles() -> tuple[str, str] | None:
    args = context.get_x_argument(as_dictionary=True)
    runtime = args.get("runtime_role")
    maintenance = args.get("maintenance_role")
    if runtime is None and maintenance is None:
        return None
    if not runtime or not maintenance or runtime == maintenance:
        raise ValueError("서로 다른 runtime_role과 maintenance_role을 함께 지정해야 합니다.")
    return runtime, maintenance


def _run(*statements: str) -> None:
    bind = op.get_bind()
    for statement in statements:
        bind.exec_driver_sql(statement)


def upgrade() -> None:
    roles = _roles()
    _run(*UPGRADE)
    if roles is not None:
        runtime, maintenance = roles
        op.execute(
            "GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE dagster_schedule_settings, collection_run_load, "
            f'collection_run_load_watch TO "{runtime}"'
        )
        op.execute(f'GRANT USAGE ON SCHEMA public TO "{maintenance}"')
        op.execute(f'GRANT SELECT, DELETE ON TABLE collection_run_load TO "{maintenance}"')


def downgrade() -> None:
    roles = _roles()
    _run(*DOWNGRADE)
    if roles is not None:
        op.execute(f'REVOKE USAGE ON SCHEMA public FROM "{roles[1]}"')
