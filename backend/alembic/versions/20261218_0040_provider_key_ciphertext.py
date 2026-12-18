"""provider 키(`system_settings`)를 평문 대신 Fernet 암호문으로 저장한다(Common `kortravelcommon.secrets`).

설정 화면에서 쓴 provider 키 9종은 지금까지 `system_settings.value`에 평문으로 남았다. 이 revision은

1. `hint`(저장 시 따로 남기는 끝 4자 힌트, `SecretStatus.from_value(...).hint`) 열을 더하고,
2. 남아 있는 평문 행을 `KTC_CREDENTIAL_ENCRYPTION_KEY`(첫 key)로 암호화한 뒤,
3. provider 키 행은 빈 값이거나 Fernet 암호문(`gAAAAA…`)만 받는 CHECK를 건다.

**key가 필요한 경우**: 암호화할 평문 행이 하나라도 있을 때만이다. 그때 key가 없으면 아무것도 바꾸지 않고
실패한다(건너뛰면 새 앱이 그 평문을 암호문으로 읽으려다 실패하고, CHECK도 걸 수 없다). 평문 행이 없으면
key 없이도 끝난다 — standalone(로컬) 배포는 key 없이도 막지 않는다(그때 앱은 키 쓰기만 503이다). 운영(n150)은
Manager compose가 key를 필수 값(`${…:?}`)으로 넘기므로 key 없이 배포되지 않는다.

**배포 순서**: 옛 이미지(평문을 읽고 쓰는 API·MCP·Dagster code server·실행 중 run)를 멈춘 뒤에 이 revision을 돌리고,
그다음 새 이미지를 올린다. 옛 앱이 남아 있으면 암호문을 provider 키로 보내거나 평문 쓰기가 CHECK에 걸려 PostgreSQL
오류 로그(`Failing row contains …`)에 평문이 남는다. 되돌릴 때도 같은 key로 이 revision을 먼저 downgrade한 뒤 옛 이미지를 올린다.

멱등이다. 이미 `gAAAAA`로 시작하는 값은 암호문으로 보고 다시 암호화하지 않는다. key가 있으면 실제로
복호화해 확인하고, 지금 key 목록으로 풀리지 않는 값이 있으면 실패한다(다른 key로 만든 암호문이거나
`gAAAAA`로 시작하는 평문이라 덮어쓰면 안 된다). 오류·로그에는 행 키 이름과 개수만 싣고 값은 싣지 않는다.

runtime 역할은 0036의 기본 권한(`ALTER DEFAULT PRIVILEGES`)과 표 단위 GRANT로 이미 이 표를 읽고 쓴다
(새 열도 표 단위 권한에 들어간다). 역할을 넘기면(`-x runtime_role=… -x maintenance_role=…`, 0036~0038과
같다) 같은 권한을 한 번 더 명시적으로 준다 — 0036 뒤에 표 소유자가 바뀐 DB도 맞춘다.

downgrade는 암호문을 평문으로 되돌린다(직전 이미지는 평문을 읽는다). 암호문 행이 있으면 key가 필요하고,
없으면 실패한다.

Revision ID: 20261218_0040
Revises: 20261218_0039
"""

from __future__ import annotations

import logging
from typing import Any

from sqlalchemy import text

from alembic import context, op

revision = "20261218_0040"
down_revision = "20261218_0039"
branch_labels = None
depends_on = None

TABLE = "system_settings"
CONSTRAINT = "system_settings_secret_ciphertext"
KEY_ENV = "KTC_CREDENTIAL_ENCRYPTION_KEY"  # credential_key_env_name("KTC_") — 시험이 대조한다.
FERNET_PREFIX = "gAAAAA"
# 이 revision 시점의 provider 키 목록(`ktc.models.system_setting.PROVIDER_SECRET_KEYS`) — 고정한다.
SECRET_KEYS: tuple[str, ...] = (
    "youtube_api_key",
    "gemini_api_key",
    "google_places_api_key",
    "naver_search_client_id",
    "naver_search_client_secret",
    "kakao_rest_api_key",
    "vworld_service_key",
    "kor_travel_geo_v2_api_key",
    "deepseek_api_key",
)
CHECK_SQL = (
    "key NOT IN (" + ", ".join(f"'{key}'" for key in SECRET_KEYS) + ") "
    f"OR value = '' OR value LIKE '{FERNET_PREFIX}%'"
)


log = logging.getLogger("alembic.runtime.migration")


class ProviderKeyMigrationError(RuntimeError):
    """값을 싣지 않는 migration 오류(행 키 이름·개수·변수 이름만)."""


def _roles() -> tuple[str, str] | None:
    args = context.get_x_argument(as_dictionary=True)
    runtime = args.get("runtime_role")
    maintenance = args.get("maintenance_role")
    if runtime is None and maintenance is None:
        return None
    if not runtime or not maintenance or runtime == maintenance:
        raise ValueError("서로 다른 runtime_role과 maintenance_role을 함께 지정해야 합니다.")
    return runtime, maintenance


def _cipher() -> Any:
    """앱과 같은 출처(설정 모델: 환경 변수와 `.env`)에서 key를 읽는다. 없으면 None."""
    from kortravelcommon.secrets import SecretCipher

    from ktc.core.config import get_settings

    raw = get_settings().KTC_CREDENTIAL_ENCRYPTION_KEY.get_secret_value()
    return SecretCipher.from_value(raw, required=False, env_name=KEY_ENV)


def _hint(plaintext: str) -> str | None:
    from kortravelcommon.settings import SecretStatus

    return SecretStatus.from_value(plaintext).hint


def _secret_rows(bind: Any) -> list[tuple[str, str]]:
    return [
        (row[0], row[1])
        for row in bind.execute(
            text(f"SELECT key, value FROM {TABLE} WHERE key = ANY(:keys) AND value <> '' ORDER BY key FOR UPDATE"),
            {"keys": list(SECRET_KEYS)},
        )
    ]


def upgrade() -> None:
    roles = _roles()
    bind = op.get_bind()
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.execute(f"ALTER TABLE {TABLE} ADD COLUMN IF NOT EXISTS hint varchar(8) NULL")

    rows = _secret_rows(bind)
    plaintext = [key for key, value in rows if not value.startswith(FERNET_PREFIX)]
    encrypted = [key for key, value in rows if value.startswith(FERNET_PREFIX)]
    cipher = _cipher()
    if plaintext and cipher is None:
        raise ProviderKeyMigrationError(
            f"평문 provider 키 {len(plaintext)}개({', '.join(plaintext)})를 암호화하려면 {KEY_ENV}가 필요합니다. "
            "key를 설정한 뒤 다시 실행하세요(아무것도 바꾸지 않았습니다)."
        )
    if cipher is not None and encrypted:
        from kortravelcommon.secrets import SecretDecryptError

        unreadable: list[str] = []
        for key, value in rows:
            if key not in encrypted:
                continue
            try:
                cipher.decrypt(value)
            except SecretDecryptError:
                unreadable.append(key)
        if unreadable:
            raise ProviderKeyMigrationError(
                f"provider 키 {len(unreadable)}개({', '.join(unreadable)})가 암호문 꼴인데 {KEY_ENV}의 어느 key로도 "
                "풀리지 않습니다. 다른 key로 만든 값이면 그 key를 목록에 더하고, 평문이면 화면에서 다시 저장하세요."
            )
    for key, value in rows:
        if key not in plaintext:
            continue
        bind.execute(
            text(f"UPDATE {TABLE} SET value = :value, hint = :hint WHERE key = :key"),
            {"value": cipher.encrypt(value), "hint": _hint(value), "key": key},
        )
    op.execute(f"ALTER TABLE {TABLE} DROP CONSTRAINT IF EXISTS {CONSTRAINT}")
    op.execute(f"ALTER TABLE {TABLE} ADD CONSTRAINT {CONSTRAINT} CHECK ({CHECK_SQL})")
    if roles is not None:
        op.execute(f'GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE {TABLE} TO "{roles[0]}"')
    if plaintext:
        log.info("provider 키 %d개를 암호화했습니다: %s", len(plaintext), ", ".join(plaintext))


def downgrade() -> None:
    _roles()
    bind = op.get_bind()
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.execute(f"ALTER TABLE {TABLE} DROP CONSTRAINT IF EXISTS {CONSTRAINT}")
    rows = [(key, value) for key, value in _secret_rows(bind) if value.startswith(FERNET_PREFIX)]
    if rows:
        cipher = _cipher()
        if cipher is None:
            raise ProviderKeyMigrationError(
                f"암호화한 provider 키 {len(rows)}개를 평문으로 되돌리려면 {KEY_ENV}가 필요합니다."
            )
        from kortravelcommon.secrets import SecretDecryptError

        restored: list[tuple[str, str]] = []
        for key, value in rows:
            try:
                restored.append((key, cipher.decrypt(value)))
            except SecretDecryptError:
                raise ProviderKeyMigrationError(
                    f"provider 키 {key}를 {KEY_ENV}로 복호화하지 못했습니다(아무것도 바꾸지 않았습니다)."
                ) from None
        for key, plain in restored:
            bind.execute(text(f"UPDATE {TABLE} SET value = :value WHERE key = :key"), {"value": plain, "key": key})
    op.execute(f"ALTER TABLE {TABLE} DROP COLUMN IF EXISTS hint")
