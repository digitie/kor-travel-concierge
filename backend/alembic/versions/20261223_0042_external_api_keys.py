"""외부에 발급한 API 키에 권한, 만료일, 호출 한도, 허용한 사이트를 더하고 사용량 표를 만든다.

이미 발급한 키는 지금의 조건을 그대로 유지한다. 공개 읽기 권한이고, 만료와 한도가 없고, 헤더와 주소로 모두 통한다.
`scope` 열은 지우지 않는다. 이전 이미지가 넣는 행도 같은 조건이 되므로 이미지만 되돌려도 발급한 키가 통한다. 단,
이전 이미지는 만료일, 한도, 사이트를 모른다. 그런 키가 있으면 되돌리기 전에 폐기하거나 제한을 비운다.

**공개 읽기가 아닌 사용 중인 키가 있으면 아무것도 바꾸지 않고 멈춘다.** 외부 키는 내부 권한을 가질 수 없는데, 그런 키의
권한을 여기서 조용히 줄이면 그 키를 쓰는 곳이 멈춘다. 사람이 확인하고 `API_KEYS`로 옮기거나 폐기한 뒤 다시 실행한다.

downgrade는 제한이 있는 사용 중인 키가 있으면 멈춘다. 사용량 기록은 사라진다.

SQL은 `kortravelcommon.external_keys.store`가 만든 것을 옮겨 적었다. 시험이 같은지 확인한다. 역할을 넘기면
(`-x runtime_role=… -x maintenance_role=…`, 0036~0041과 같다) 새 표 두 개에 앱 역할의 읽기와 쓰기를 준다.

Revision ID: 20261223_0042
Revises: 20261223_0041
"""

from __future__ import annotations

from alembic import context, op

revision = "20261223_0042"
down_revision = "20261223_0041"
branch_labels = None
depends_on = None

GUARD = """DO $$ DECLARE found bigint; BEGIN
  SELECT count(*) INTO found FROM public_api_keys
    WHERE state = 'active' AND scope IS DISTINCT FROM 'read';
  IF found > 0 THEN
    RAISE EXCEPTION '공개 읽기가 아닌 사용 중인 외부 키가 %개 있습니다. 옮기거나 폐기한 뒤 다시 실행하세요', found;
  END IF;
END $$"""

UPGRADE = (
    """ALTER TABLE public_api_keys
  ADD COLUMN scopes text[] NOT NULL DEFAULT ARRAY['public:read'],
  ADD COLUMN expires_at timestamptz,
  ADD COLUMN per_minute integer,
  ADD COLUMN per_day integer,
  ADD COLUMN sites text[],
  ADD CONSTRAINT ck_public_api_keys_scopes CHECK (
    array_to_string(scopes, ',', '') ~ '^public:[a-z0-9:._-]{1,57}(,public:[a-z0-9:._-]{1,57})*$'),
  ADD CONSTRAINT ck_public_api_keys_limits CHECK (per_minute > 0 AND per_day > 0)""",
    """CREATE TABLE public_api_keys_counters (
  key_id integer PRIMARY KEY,
  last_used_at timestamptz NOT NULL,
  day date NOT NULL,
  day_count bigint NOT NULL,
  minute timestamptz NOT NULL,
  minute_count integer NOT NULL
) WITH (fillfactor = 50)""",
    """CREATE TABLE public_api_keys_usage (
  key_id integer NOT NULL,
  day date NOT NULL,
  operation text NOT NULL,
  requests bigint NOT NULL,
  limited bigint NOT NULL,
  PRIMARY KEY (key_id, day, operation)
) WITH (fillfactor = 80)""",
    "CREATE INDEX public_api_keys_usage_day_idx ON public_api_keys_usage (day)",
)

DOWNGRADE = (
    """DO $$ BEGIN
  IF EXISTS (SELECT 1 FROM public_api_keys WHERE state = 'active' AND (expires_at IS NOT NULL
      OR per_minute IS NOT NULL OR per_day IS NOT NULL OR cardinality(sites) > 0
      OR scopes <> ARRAY['public:read'])) THEN
    RAISE EXCEPTION '제한이 있는 키를 먼저 폐기하세요(만료된 키도)';
  END IF;
END $$""",
    "DROP TABLE public_api_keys_usage",
    "DROP TABLE public_api_keys_counters",
    """ALTER TABLE public_api_keys
  DROP CONSTRAINT ck_public_api_keys_limits, DROP CONSTRAINT ck_public_api_keys_scopes,
  DROP COLUMN sites, DROP COLUMN per_day, DROP COLUMN per_minute,
  DROP COLUMN expires_at, DROP COLUMN scopes""",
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
    # 확인하고 바꾸는 사이에 키를 발급하거나 바꾸지 못하게 먼저 잠근다.
    bind = op.get_bind()
    for statement in (
        "SET LOCAL lock_timeout = '5s'",
        "LOCK TABLE public_api_keys IN ACCESS EXCLUSIVE MODE",
        *statements,
    ):
        bind.exec_driver_sql(statement)


def upgrade() -> None:
    roles = _roles()
    _run(GUARD, *UPGRADE)
    if roles is not None:
        op.execute(
            "GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE public_api_keys_counters, public_api_keys_usage "
            f'TO "{roles[0]}"'
        )


def downgrade() -> None:
    _roles()
    _run(*DOWNGRADE)
