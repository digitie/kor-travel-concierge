"""색인 정리: 쓰이지 않는 feature_exports GIN 제거, crawl_runs job_type 색인(T-220).

- `ix_feature_exports_payload_json_gin`: 조회 경로(snapshot·changes)는 sequence·export_state로만 찾고 payload
  내용으로 검색하지 않는다. 2026-12-12 n150 idx_scan 0, 6.7MB(테이블 전체 16MB의 42%). 행이 바뀔 때마다
  payload 전체를 GIN에 다시 넣는 쓰기 비용만 남는다.
- `ix_crawl_runs_job_type_id`: 행 42,521개 중 42,095개가 source_scan이라 `job_type='harvest' ORDER BY id DESC
  LIMIT 50`이 pkey 역순 scan에서 16,491행을 버렸다(325ms). 작업 목록 count·max도 job_type IN 조건이다.
- `ix_crawl_runs_state`: `ix_crawl_runs_claim_pending(state, id)`의 선두 컬럼과 같아 중복이다.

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
    op.create_index("ix_crawl_runs_job_type_id", "crawl_runs", ["job_type", "id"])
    op.drop_index("ix_crawl_runs_state", table_name="crawl_runs")


def downgrade():
    op.create_index("ix_crawl_runs_state", "crawl_runs", ["state"])
    op.drop_index("ix_crawl_runs_job_type_id", table_name="crawl_runs")
    op.create_index(
        "ix_feature_exports_payload_json_gin",
        "feature_exports",
        ["payload_json"],
        postgresql_using="gin",
    )
