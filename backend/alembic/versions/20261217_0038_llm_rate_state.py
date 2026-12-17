"""LLM 입장 카운터를 Common `outbound_rate` 표(`llm_rate_state`)로 옮긴다.

`gemini_rate_state`(정수 id 행)를 Common `rate_state_ddl` 표(text key 행)로 바꾼다. id 1→`gemini`,
2→`openai`, 3→`anthropic`(`llm_client._SEARCH_PROVIDERS`), 열은 `minute_window_start`→`minute_start`,
`day_date`→`day`. 옛 표는 ORM이 만들던 것이라 운영 DB에 없을 수도 있다 — 있으면 행만 옮기고, 지우지는
않는다(직전 이미지로 rollback할 때 옛 코드가 계속 쓴다. 정리는 후속 migration).

Revision ID: 20261217_0038
Revises: 20261213_0037
"""

from kortravelcommon.outbound_rate import rate_state_ddl

from alembic import op

revision = "20261217_0038"
down_revision = "20261213_0037"
branch_labels = None
depends_on = None

TABLE = "llm_rate_state"


def upgrade():
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.execute(rate_state_ddl(TABLE))
    op.execute(
        f"""
        DO $$
        BEGIN
          IF to_regclass('gemini_rate_state') IS NOT NULL THEN
            INSERT INTO {TABLE} (key, minute_start, minute_count, minute_tokens, day, day_count)
            SELECT CASE id WHEN 1 THEN 'gemini' WHEN 2 THEN 'openai' WHEN 3 THEN 'anthropic' END,
                   minute_window_start, minute_count, minute_tokens, day_date, day_count
            FROM gemini_rate_state
            WHERE id IN (1, 2, 3)
            ON CONFLICT (key) DO NOTHING;
          END IF;
        END
        $$
        """
    )


def downgrade():
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.execute(f"DROP TABLE IF EXISTS {TABLE}")
