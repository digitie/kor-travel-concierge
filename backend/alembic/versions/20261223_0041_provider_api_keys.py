"""외부 API 키를 `system_settings`에서 공용 모양의 새 표 `provider_api_keys`로 옮긴다.

암호문은 풀지 않고 그대로 옮긴다. 암호화 키가 필요 없고, 옮긴 뒤에도 같은 키로 풀린다. 값이 있는 키 행이
이름마다 하나씩 같은 암호문으로 옮겨졌는지 확인하고, 다르면 아무것도 바꾸지 않고 실패한다.

**옛 행은 지우지 않는다.** 이전 이미지로 되돌리면 그 이미지는 `system_settings`의 옛 행을 읽는다. 이 revision
뒤에 화면에서 바꾸거나 지운 키는 옛 행에 없으므로, 그런 키가 있으면 이미지만 되돌리지 말고 downgrade한다.
옛 행과 그 CHECK는 다음 배포의 migration이 지운다. 그때까지 `system_settings.hint` 열도 남는다.

downgrade는 새 표의 지금 상태를 암호문 그대로 옛 행에 되돌려 쓰고 새 표를 지운다. 화면에서 지운 키는 옛 행도
비운다. 바꾼 키가 사라지지 않는다.

역할을 넘기면(`-x runtime_role=… -x maintenance_role=…`, 0036~0040과 같다) 앱 역할에 읽기와 쓰기를 준다.

Revision ID: 20261223_0041
Revises: 20261218_0040
"""

from __future__ import annotations

from typing import Any

import sqlalchemy as sa

from alembic import context, op

revision = "20261223_0041"
down_revision = "20261218_0040"
branch_labels = None
depends_on = None

# 이 revision 시점의 이름으로 고정한다. 0040의 CHECK가 암호문을 요구하는 이름과 같다.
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


def _roles() -> tuple[str, str] | None:
    args = context.get_x_argument(as_dictionary=True)
    runtime = args.get("runtime_role")
    maintenance = args.get("maintenance_role")
    if runtime is None and maintenance is None:
        return None
    if not runtime or not maintenance or runtime == maintenance:
        raise ValueError("서로 다른 runtime_role과 maintenance_role을 함께 지정해야 합니다.")
    return runtime, maintenance


def _stored(bind: Any, sql: str) -> dict[str, tuple[Any, ...]]:
    return {row[0]: tuple(row[1:]) for row in bind.execute(sa.text(sql), {"keys": list(SECRET_KEYS)})}


def _require_same(before: dict[str, tuple[Any, ...]], after: dict[str, tuple[Any, ...]]) -> None:
    wrong = sorted(name for name in before.keys() | after.keys() if before.get(name) != after.get(name))
    if wrong:
        # 이름만 싣는다. 값, 암호문, 힌트는 싣지 않는다.
        raise RuntimeError(f"옮긴 외부 API 키가 원래와 다릅니다: {', '.join(wrong)}. 아무것도 바꾸지 않았습니다.")


OLD_ROWS = (
    "SELECT key, value, hint, updated_at FROM system_settings "
    "WHERE key = ANY(:keys) AND value <> '' ORDER BY key"
)
NEW_ROWS = "SELECT key, ciphertext, hint, updated_at FROM provider_api_keys ORDER BY key"


def upgrade() -> None:
    roles = _roles()
    bind = op.get_bind()
    op.execute("SET LOCAL lock_timeout = '5s'")
    # 옮기는 동안 설정 화면의 저장이 끼어들지 않게 한다. 읽기는 막지 않는다.
    op.execute("LOCK TABLE system_settings IN EXCLUSIVE MODE")
    unknown = [
        row[0]
        for row in bind.execute(
            sa.text(
                "SELECT key FROM system_settings "
                "WHERE value LIKE 'gAAAAA%' AND NOT key = ANY(:keys) ORDER BY key"
            ),
            {"keys": list(SECRET_KEYS)},
        )
    ]
    if unknown:
        raise RuntimeError(
            f"목록에 없는 암호문 행이 있습니다: {', '.join(unknown)}. "
            "옮길 이름인지 확인한 뒤 다시 실행하세요(아무것도 바꾸지 않았습니다)."
        )

    op.create_table(
        "provider_api_keys",
        sa.Column("key", sa.String(64), primary_key=True),
        sa.Column("ciphertext", sa.Text(), nullable=False),
        sa.Column("hint", sa.String(8), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_by", sa.String(200), nullable=True),
        sa.CheckConstraint("ciphertext LIKE 'gAAAAA%'", name="ck_provider_api_keys_ciphertext"),
    )
    before = _stored(bind, OLD_ROWS)
    bind.execute(
        sa.text(
            "INSERT INTO provider_api_keys (key, ciphertext, hint, updated_at) "
            "SELECT key, value, hint, updated_at FROM system_settings "
            "WHERE key = ANY(:keys) AND value <> ''"
        ),
        {"keys": list(SECRET_KEYS)},
    )
    _require_same(before, _stored(bind, NEW_ROWS))
    if roles is not None:
        op.execute(f'GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE provider_api_keys TO "{roles[0]}"')


def downgrade() -> None:
    _roles()
    bind = op.get_bind()
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.execute("LOCK TABLE provider_api_keys IN ACCESS EXCLUSIVE MODE")
    op.execute("LOCK TABLE system_settings IN EXCLUSIVE MODE")
    before = _stored(bind, NEW_ROWS)
    bind.execute(
        sa.text(
            "UPDATE system_settings SET value = '', hint = NULL "
            "WHERE key = ANY(:keys) AND NOT EXISTS (SELECT 1 FROM provider_api_keys p WHERE p.key = system_settings.key)"
        ),
        {"keys": list(SECRET_KEYS)},
    )
    bind.execute(
        sa.text(
            "INSERT INTO system_settings (key, value, hint, updated_at) "
            "SELECT key, ciphertext, hint, updated_at FROM provider_api_keys "
            "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value, hint = EXCLUDED.hint, "
            "updated_at = EXCLUDED.updated_at"
        )
    )
    _require_same(before, _stored(bind, OLD_ROWS))
    op.drop_table("provider_api_keys")
