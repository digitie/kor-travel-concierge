"""feature_exports.payload_json GIN 인덱스 제거(T-220).

조회 경로(snapshot·changes)는 sequence·export_state로만 찾고 payload 내용으로 검색하지 않는다.
2026-12-12 n150: idx_scan 0, 6.7MB(테이블 전체 16MB의 42%). 행이 바뀔 때마다 payload 전체를
GIN에 다시 넣는 쓰기 비용만 남는다.

Revision ID: 20261212_0032
Revises: 20261013_0031
"""

from alembic import op

revision = "20261212_0032"
down_revision = "20261013_0031"
branch_labels = None
depends_on = None


def upgrade():
    op.drop_index("ix_feature_exports_payload_json_gin", table_name="feature_exports")


def downgrade():
    op.create_index(
        "ix_feature_exports_payload_json_gin",
        "feature_exports",
        ["payload_json"],
        postgresql_using="gin",
    )
