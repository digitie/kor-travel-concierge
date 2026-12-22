"""Manager가 만든 runtime·정비 역할에 Concierge DB 권한을 분리한다."""

from kortravelcommon.ops.events import LedgerConfig, ledger_upgrade_sql
from kortravelcommon.ops.store import store_patch_sql

from alembic import context, op

revision = "20261213_0036"
down_revision = "20261213_0035"
branch_labels = None
depends_on = None

SCHEMA = "ops_console"
NAMESPACE_KEY = 1263813443


def _roles() -> LedgerConfig | None:
    args = context.get_x_argument(as_dictionary=True)
    runtime = args.get("runtime_role")
    maintenance = args.get("maintenance_role")
    if runtime is None and maintenance is None:
        return None  # 역할을 분리하지 않는 개발·독립 배포는 기존 소유자 설정을 유지한다.
    if not runtime or not maintenance or runtime == maintenance:
        raise ValueError("서로 다른 runtime_role과 maintenance_role을 함께 지정해야 합니다.")
    return LedgerConfig(namespace_key=NAMESPACE_KEY, schema=SCHEMA,
                        runtime_roles=(runtime,), maintenance_roles=(maintenance,))


def _app_objects(kind: str) -> list[str]:
    return list(op.get_bind().exec_driver_sql(f"""
        SELECT pg_catalog.format('%I.%I', n.nspname, c.relname)
        FROM pg_catalog.pg_class AS c
        JOIN pg_catalog.pg_namespace AS n ON n.oid = c.relnamespace
        WHERE n.nspname = 'public' AND c.relkind IN ({kind})
          AND c.relowner = current_user::regrole AND c.relname <> 'alembic_version'
          AND NOT EXISTS (
              SELECT 1 FROM pg_catalog.pg_depend AS d
              WHERE d.classid = 'pg_class'::regclass AND d.objid = c.oid AND d.deptype = 'e'
          )
        ORDER BY c.relname
    """).scalars())


def upgrade():
    cfg = _roles()
    if cfg is None:
        return
    op.execute("SET LOCAL lock_timeout = '5s'")
    runtime = cfg.runtime_roles[0]
    maintenance = cfg.maintenance_roles[0]
    for role in (runtime, maintenance):
        checks = op.get_bind().exec_driver_sql(f"""
            SELECT rolcanlogin AND NOT (rolsuper OR rolcreatedb OR rolcreaterole OR rolreplication OR rolbypassrls)
              AND r.oid <> current_user::regrole
              AND NOT EXISTS (SELECT 1 FROM pg_catalog.pg_auth_members WHERE member = r.oid)
              AND NOT pg_catalog.has_schema_privilege(r.oid, 'public', 'CREATE')
              AND NOT pg_catalog.has_schema_privilege(r.oid, '{SCHEMA}', 'CREATE')
            FROM pg_catalog.pg_roles AS r WHERE rolname = '{role}'
        """).scalar_one_or_none()
        if checks is not True:
            raise ValueError(f"제한된 로그인 역할을 먼저 준비해야 합니다: {role}")

    # 기존 원장 구조와 데이터는 그대로 유지하고 Common이 만든 GRANT만 실행한다.
    for statement in ledger_upgrade_sql(cfg):
        if statement.startswith("GRANT "):
            op.execute(statement)
    for statement in store_patch_sql(cfg):
        op.execute(statement)
    _app_grants(runtime, grant=True)


def _app_grants(runtime: str, *, grant: bool) -> None:
    verb, direction = ("GRANT", "TO") if grant else ("REVOKE", "FROM")
    role = f'"{runtime}"'
    op.execute(f"{verb} USAGE ON SCHEMA public {direction} {role}")
    for kind, object_type, permissions in (
        ("'r', 'p'", "TABLE", "SELECT, INSERT, UPDATE, DELETE"),
        ("'S'", "SEQUENCE", "USAGE"),
    ):
        for name in _app_objects(kind):
            op.execute(f"{verb} {permissions} ON {object_type} {name} {direction} {role}")
        op.execute(
            f"ALTER DEFAULT PRIVILEGES IN SCHEMA public {verb} {permissions} "
            f"ON {object_type}S {direction} {role}"
        )


def downgrade():
    cfg = _roles()
    if cfg is None:
        return
    op.execute("SET LOCAL lock_timeout = '5s'")
    _app_grants(cfg.runtime_roles[0], grant=False)
    for role in (*cfg.runtime_roles, *cfg.maintenance_roles):
        op.execute(f'REVOKE ALL PRIVILEGES ON ALL TABLES IN SCHEMA {SCHEMA} FROM "{role}"')
        op.execute(f'REVOKE ALL PRIVILEGES ON ALL FUNCTIONS IN SCHEMA {SCHEMA} FROM "{role}"')
        op.execute(f'REVOKE USAGE ON SCHEMA {SCHEMA} FROM "{role}"')
    for statement in store_patch_sql(LedgerConfig(namespace_key=NAMESPACE_KEY, schema=SCHEMA)):
        op.execute(statement)
