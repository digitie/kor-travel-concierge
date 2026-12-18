"""Common Python 1.7.0 운영자 확정(operator resolution)에 맞춰 `ops_action`을 보강한다.

Common py-v1.7.0(ddee2322418d)의 `ActionStore`는 `resolution_actor`·`resolution_reason`을 읽고 쓴다.
0033·0035를 그 전 Common으로 적용한 운영 DB에는 열이 없어 동작 조회·실행이 실패하므로 **앱을 올리기 전에**
적용한다. 문장은 그 시점 `store_patch_sql`을 고정한 것이다(시험이 Common 출력과 대조한다) — 이후 Common이
바뀌어도 이 revision은 같은 일을 한다.

- 운영 확정 열, `resolved_by` 허용값 확대, 운영자 확정 제약, 대상별 이력 색인, 새 감사 보호 함수.
- runtime·정비 역할을 분리한 배포(0036)는 0036·0037과 같은 `-x runtime_role=… -x maintenance_role=…`를
  넘긴다. runtime 역할에 새 열 UPDATE 권한을 주고 보호 함수에 정비 역할 판정을 유지한다. 역할을 분리한
  DB에서 인수를 빠뜨리면 정비 역할 판정이 사라지므로 거부한다.
- downgrade는 옛 보호 함수를 먼저 되돌린 뒤 추가 객체를 지운다. 운영자 확정 행이 남아 있어도 막히지
  않도록 좁힌 `resolved_by` 제약은 `NOT VALID`로 건다. 지운 열의 열 단위 권한은 함께 사라진다.

Revision ID: 20261218_0038
Revises: 20261213_0037
"""

from kortravelcommon.ops.events import LedgerConfig

from alembic import context, op

revision = "20261218_0038"
down_revision = "20261213_0037"
branch_labels = None
depends_on = None

SCHEMA = "ops_console"
NAMESPACE_KEY = 1263813443


def _config() -> LedgerConfig:
    args = context.get_x_argument(as_dictionary=True)
    runtime = args.get("runtime_role")
    maintenance = args.get("maintenance_role")
    if (runtime is not None or maintenance is not None) and (
        not runtime or not maintenance or runtime == maintenance
    ):
        raise ValueError("서로 다른 runtime_role과 maintenance_role을 함께 지정해야 합니다.")
    return LedgerConfig(
        namespace_key=NAMESPACE_KEY,
        schema=SCHEMA,
        runtime_roles=(runtime,) if runtime else (),
        maintenance_roles=(maintenance,) if maintenance else (),
    )


def _maint_check(cfg: LedgerConfig) -> str:
    return " OR ".join(
        f"pg_catalog.pg_has_role(current_user, '{role}', 'MEMBER')"
        for role in cfg.maintenance_roles
    ) or "false"


def _grants(cfg: LedgerConfig) -> list[str]:
    s = SCHEMA
    stmts: list[str] = []
    for role in cfg.runtime_roles:
        r = f'"{role}"'
        stmts += [
            f"GRANT USAGE ON SCHEMA {s} TO {r}",
            f"GRANT SELECT, INSERT, DELETE ON TABLE {s}.ops_action TO {r}",
            f"GRANT UPDATE (state, result, http_status, effect, reason_code, lease_until, attempt, attempt_token, recovered_request_id, resolved_by, resolved_request_id, resolution_actor, resolution_reason, updated_at) ON TABLE {s}.ops_action TO {r}",
            f"GRANT SELECT, INSERT ON TABLE {s}.ops_log, {s}.ops_request_log, {s}.ops_call_log TO {r}",
        ]
    for role in cfg.maintenance_roles:
        r = f'"{role}"'
        stmts += [
            f"GRANT USAGE ON SCHEMA {s} TO {r}",
            f"GRANT SELECT, DELETE ON TABLE {s}.ops_action, {s}.ops_log, {s}.ops_request_log, {s}.ops_call_log TO {r}",
            f"GRANT UPDATE (state, result, http_status, lease_until, updated_at) ON TABLE {s}.ops_action TO {r}",
        ]
    return stmts


def upgrade_sql(cfg: LedgerConfig) -> list[str]:
    return [*UPGRADE_SQL, GUARD_V170.format(maint_check=_maint_check(cfg)), *_grants(cfg)]


def downgrade_sql(cfg: LedgerConfig) -> list[str]:
    return [GUARD_PRE170.format(maint_check=_maint_check(cfg)), *DOWNGRADE_SQL]


def _require_roles_if_split(cfg: LedgerConfig) -> None:
    if cfg.maintenance_roles:
        return
    source = op.get_bind().exec_driver_sql(
        f"SELECT prosrc FROM pg_catalog.pg_proc WHERE oid = to_regprocedure('{SCHEMA}.ops_action_guard()')"
    ).scalar_one_or_none()
    if source is not None and "IF OLD.state = 'done' AND ((false) OR" not in source:
        raise ValueError(
            "역할을 분리한 DB입니다. 0036과 같은 runtime_role·maintenance_role 인수를 함께 지정해야 합니다."
        )


def upgrade():
    cfg = _config()
    op.execute("SET LOCAL lock_timeout = '5s'")
    _require_roles_if_split(cfg)
    for statement in upgrade_sql(cfg):
        op.execute(statement)


def downgrade():
    cfg = _config()
    op.execute("SET LOCAL lock_timeout = '5s'")
    _require_roles_if_split(cfg)
    for statement in downgrade_sql(cfg):
        op.execute(statement)


UPGRADE_SQL: tuple[str, ...] = (
    "ALTER TABLE ops_console.ops_action ADD COLUMN IF NOT EXISTS resolved_by text NULL",
    "ALTER TABLE ops_console.ops_action ADD COLUMN IF NOT EXISTS resolved_request_id text NULL",
    "ALTER TABLE ops_console.ops_action ADD COLUMN IF NOT EXISTS resolution_actor text NULL",
    "ALTER TABLE ops_console.ops_action ADD COLUMN IF NOT EXISTS resolution_reason text NULL",
    "ALTER TABLE ops_console.ops_action DROP CONSTRAINT IF EXISTS ops_action_resolved_by_check",
    "ALTER TABLE ops_console.ops_action ADD CONSTRAINT ops_action_resolved_by_check CHECK (resolved_by IN ('requery', 'operator'))",
    "ALTER TABLE ops_console.ops_action DROP CONSTRAINT IF EXISTS ops_action_operator_resolution",
    "ALTER TABLE ops_console.ops_action ADD CONSTRAINT ops_action_operator_resolution CHECK ((resolved_by IS NOT DISTINCT FROM 'operator') = (resolution_actor IS NOT NULL) AND (resolution_reason IS NULL OR resolved_by = 'operator'))",
    "CREATE INDEX IF NOT EXISTS ops_action_target_idx ON ops_console.ops_action (target_kind, target_id, created_at DESC, id DESC)",
)

DOWNGRADE_SQL: tuple[str, ...] = (
    "DROP INDEX IF EXISTS ops_console.ops_action_target_idx",
    "ALTER TABLE ops_console.ops_action DROP CONSTRAINT IF EXISTS ops_action_operator_resolution",
    "ALTER TABLE ops_console.ops_action DROP COLUMN IF EXISTS resolution_reason",
    "ALTER TABLE ops_console.ops_action DROP COLUMN IF EXISTS resolution_actor",
    "ALTER TABLE ops_console.ops_action DROP CONSTRAINT IF EXISTS ops_action_resolved_by_check",
    "ALTER TABLE ops_console.ops_action ADD CONSTRAINT ops_action_resolved_by_check CHECK (resolved_by IN ('requery')) NOT VALID",
)

GUARD_V170 = """CREATE OR REPLACE FUNCTION ops_console.ops_action_guard() RETURNS trigger LANGUAGE plpgsql
SET search_path = pg_catalog, pg_temp AS $fn$
BEGIN
  IF TG_OP = 'DELETE' THEN
    -- 첫 시도의 진행 중 거절만(lease 안 — 만료된 시도는 효과가 있었을 수 있다)
    IF OLD.state = 'in_progress' AND OLD.attempt = 1 AND OLD.lease_until >= pg_catalog.now() THEN
      RETURN OLD;
    END IF;
    IF OLD.state = 'done' AND (({maint_check}) OR pg_catalog.pg_has_role(
         current_user, (SELECT c.relowner FROM pg_catalog.pg_class c WHERE c.oid = TG_RELID),
         'MEMBER')) THEN
      RETURN OLD;  -- 보존 삭제(purge_older_than)는 정비 역할만
    END IF;
    RAISE EXCEPTION 'ops_action: 완료된 감사 행은 지울 수 없다'
      USING ERRCODE = 'insufficient_privilege';
  END IF;
  -- 확정 표시(재조회·운영자)는 unknown → 확정 전이에서만 붙는다(위조·떼기 금지).
  IF (NEW.resolved_by IS DISTINCT FROM OLD.resolved_by
      OR NEW.resolved_request_id IS DISTINCT FROM OLD.resolved_request_id
      OR NEW.resolution_actor IS DISTINCT FROM OLD.resolution_actor
      OR NEW.resolution_reason IS DISTINCT FROM OLD.resolution_reason)
     AND NOT (OLD.state = 'done' AND OLD.result = 'unknown' AND NEW.state = 'done'
              AND NEW.result IS DISTINCT FROM 'unknown'
              AND NEW.resolved_by IN ('requery', 'operator')) THEN
    RAISE EXCEPTION 'ops_action: 확정 표시는 unknown 확정에서만 바꿀 수 있다'
      USING ERRCODE = 'insufficient_privilege';
  END IF;
  -- 정비 역할(표 소유자 아님)은 purge 전 lease 만료 시도를 unknown(202)으로 확정하는 것만 한다.
  IF ({maint_check}) AND NOT pg_catalog.pg_has_role(current_user,
       (SELECT c.relowner FROM pg_catalog.pg_class c WHERE c.oid = TG_RELID), 'MEMBER') THEN
    IF OLD.state = 'in_progress' AND OLD.lease_until < pg_catalog.now()
       AND NEW.state = 'done' AND NEW.result = 'unknown' AND NEW.http_status = 202
       AND NEW.attempt = OLD.attempt AND NEW.attempt_token IS NOT DISTINCT FROM OLD.attempt_token
       AND NEW.effect IS NOT DISTINCT FROM OLD.effect
       AND NEW.reason_code IS NOT DISTINCT FROM OLD.reason_code THEN
      RETURN NEW;
    END IF;
    RAISE EXCEPTION 'ops_action: 정비 역할은 만료 시도의 unknown 확정만 할 수 있다'
      USING ERRCODE = 'insufficient_privilege';
  END IF;
  -- 같은 시도 안의 전이(renew·완료·lease 만료 확정·같은 시도의 늦은 확정): 시도·토큰 고정
  IF NEW.attempt = OLD.attempt AND NEW.attempt_token IS NOT DISTINCT FROM OLD.attempt_token
     AND ((OLD.state = 'in_progress' AND NEW.state = 'done')
          OR (OLD.state = 'in_progress' AND NEW.state = 'in_progress'
              AND OLD.lease_until >= pg_catalog.now())  -- 만료된 lease는 되살리지 않는다
          OR (OLD.state = 'done' AND OLD.result = 'unknown' AND NEW.state = 'done')) THEN
    RETURN NEW;
  END IF;
  -- recover: unknown → 새 시도(시도 +1, 새 토큰)
  IF OLD.state = 'done' AND OLD.result = 'unknown' AND NEW.state = 'in_progress'
     AND NEW.attempt = OLD.attempt + 1
     AND NEW.attempt_token IS DISTINCT FROM OLD.attempt_token THEN
    RETURN NEW;
  END IF;
  RAISE EXCEPTION 'ops_action: 허용되지 않는 상태 전이 % → %', OLD.state, NEW.state
    USING ERRCODE = 'insufficient_privilege';
END
$fn$"""

# Common 03be9191(1.7.0 직전 채택본)의 보호 함수. downgrade가 열을 지우기 전에 되돌린다.
GUARD_PRE170 = """CREATE OR REPLACE FUNCTION ops_console.ops_action_guard() RETURNS trigger LANGUAGE plpgsql
SET search_path = pg_catalog, pg_temp AS $fn$
BEGIN
  IF TG_OP = 'DELETE' THEN
    -- 첫 시도의 진행 중 거절만(lease 안 — 만료된 시도는 효과가 있었을 수 있다)
    IF OLD.state = 'in_progress' AND OLD.attempt = 1 AND OLD.lease_until >= pg_catalog.now() THEN
      RETURN OLD;
    END IF;
    IF OLD.state = 'done' AND (({maint_check}) OR pg_catalog.pg_has_role(
         current_user, (SELECT c.relowner FROM pg_catalog.pg_class c WHERE c.oid = TG_RELID),
         'MEMBER')) THEN
      RETURN OLD;  -- 보존 삭제(purge_older_than)는 정비 역할만
    END IF;
    RAISE EXCEPTION 'ops_action: 완료된 감사 행은 지울 수 없다'
      USING ERRCODE = 'insufficient_privilege';
  END IF;
  -- 재조회 확정 표시는 unknown → 확정 전이에서만 붙는다(위조·떼기 금지).
  IF (NEW.resolved_by IS DISTINCT FROM OLD.resolved_by
      OR NEW.resolved_request_id IS DISTINCT FROM OLD.resolved_request_id)
     AND NOT (OLD.state = 'done' AND OLD.result = 'unknown' AND NEW.state = 'done'
              AND NEW.result IS DISTINCT FROM 'unknown' AND NEW.resolved_by = 'requery') THEN
    RAISE EXCEPTION 'ops_action: 재조회 확정 표시는 unknown 확정에서만 바꿀 수 있다'
      USING ERRCODE = 'insufficient_privilege';
  END IF;
  -- 정비 역할(표 소유자 아님)은 purge 전 lease 만료 시도를 unknown(202)으로 확정하는 것만 한다.
  IF ({maint_check}) AND NOT pg_catalog.pg_has_role(current_user,
       (SELECT c.relowner FROM pg_catalog.pg_class c WHERE c.oid = TG_RELID), 'MEMBER') THEN
    IF OLD.state = 'in_progress' AND OLD.lease_until < pg_catalog.now()
       AND NEW.state = 'done' AND NEW.result = 'unknown' AND NEW.http_status = 202
       AND NEW.attempt = OLD.attempt AND NEW.attempt_token IS NOT DISTINCT FROM OLD.attempt_token
       AND NEW.effect IS NOT DISTINCT FROM OLD.effect
       AND NEW.reason_code IS NOT DISTINCT FROM OLD.reason_code THEN
      RETURN NEW;
    END IF;
    RAISE EXCEPTION 'ops_action: 정비 역할은 만료 시도의 unknown 확정만 할 수 있다'
      USING ERRCODE = 'insufficient_privilege';
  END IF;
  -- 같은 시도 안의 전이(renew·완료·lease 만료 확정·같은 시도의 늦은 확정): 시도·토큰 고정
  IF NEW.attempt = OLD.attempt AND NEW.attempt_token IS NOT DISTINCT FROM OLD.attempt_token
     AND ((OLD.state = 'in_progress' AND NEW.state = 'done')
          OR (OLD.state = 'in_progress' AND NEW.state = 'in_progress'
              AND OLD.lease_until >= pg_catalog.now())  -- 만료된 lease는 되살리지 않는다
          OR (OLD.state = 'done' AND OLD.result = 'unknown' AND NEW.state = 'done')) THEN
    RETURN NEW;
  END IF;
  -- recover: unknown → 새 시도(시도 +1, 새 토큰)
  IF OLD.state = 'done' AND OLD.result = 'unknown' AND NEW.state = 'in_progress'
     AND NEW.attempt = OLD.attempt + 1
     AND NEW.attempt_token IS DISTINCT FROM OLD.attempt_token THEN
    RETURN NEW;
  END IF;
  RAISE EXCEPTION 'ops_action: 허용되지 않는 상태 전이 % → %', OLD.state, NEW.state
    USING ERRCODE = 'insufficient_privilege';
END
$fn$"""
