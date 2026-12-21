"""기본 카테고리와 행정코드 컬럼 추가.

Revision ID: 20260627_0014
Revises: 20260626_0013
Create Date: 2026-06-27
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "20260627_0014"
down_revision = "20260626_0013"
branch_labels = None
depends_on = None

UNKNOWN_CATEGORY_CODE = "0"
UNKNOWN_CATEGORY_LABEL = "unknown"


def _category_codes() -> tuple[str, ...]:
    """당시 허용한 코드만 동결한다. 이후 Common 추가·비활성화가 과거 UPDATE를 바꾸면 안 된다."""
    codes = """
    01000000 01010000 01010100 01010101 01010102 01010200 01010300 01010301
    01010302 01010400 01020000 01020100 01020101 01020102 01020103 01020200
    01020300 01020400 01030000 01030100 01030101 01030102 01030103 01030200
    01030300 01040000 01040100 01040101 01040102 01040103 01040200 01040201
    01040202 01040300 01040301 01040302 01040400 01040500 01040600 01050000
    01050100 01050200 01050300 01060000 01060100 01060101 01060102 01070000
    01070100 01070200 01070300 01070400 01080000 01080100 01080200 01080300
    01080400 01080500 02000000 02010000 02010100 02010200 02010300 02010400
    02010500 02010600 02010700 02010800 02010900 02011000 02020000 02020100
    02020101 02020102 02020200 02020300 03000000 03010000 03010100 03010200
    03010300 03020000 03020100 03020200 03030000 03030100 03030101 03030200
    03030201 03030300 03030301 03040000 03040100 03050000 03050100 03050200
    03050300 03060000 03060100 03060101 03060102 03060200 03060201 03060202
    03070000 03070100 03070200 03080000 03080100 03080200 04000000 04010000
    04010100 04020000 04020100 04030000 04030100 05000000 05010000 05020000
    05030000 05040000 05050000 05060000 06000000 06010000 06020000 06030000
    06030100 06030200 06030300 06030400 06040000 06040100 06040101 06050000
    07000000 07010000 07010100 07010200 07010300 07020000 07020100
    """
    return (UNKNOWN_CATEGORY_CODE, *codes.split())


def upgrade() -> None:
    op.add_column(
        "source_targets",
        sa.Column("default_category_code", sa.String(length=16), nullable=True),
    )
    op.create_index(
        "ix_source_targets_default_category_code",
        "source_targets",
        ["default_category_code"],
    )

    op.add_column(
        "travel_places",
        sa.Column("legal_dong_code", sa.String(length=10), nullable=True),
    )
    op.add_column(
        "travel_places",
        sa.Column("legal_dong_name", sa.String(length=255), nullable=True),
    )
    op.add_column(
        "travel_places",
        sa.Column("sigungu_code", sa.String(length=5), nullable=True),
    )
    op.add_column(
        "travel_places",
        sa.Column("sigungu_name", sa.String(length=128), nullable=True),
    )
    op.add_column(
        "travel_places",
        sa.Column("admin_code_source", sa.String(length=32), nullable=True),
    )
    op.add_column(
        "travel_places",
        sa.Column("admin_code_updated_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_travel_places_legal_dong_code", "travel_places", ["legal_dong_code"])
    op.create_index("ix_travel_places_sigungu_code", "travel_places", ["sigungu_code"])

    conn = op.get_bind()
    conn.execute(
        sa.text(
            """
UPDATE travel_places
   SET category = :unknown_label
 WHERE category IS NULL OR btrim(category) = ''
"""
        ),
        {"unknown_label": UNKNOWN_CATEGORY_LABEL},
    )
    conn.execute(
        sa.text(
            """
UPDATE travel_places
   SET category_code_suggestion = :unknown_code
 WHERE category_code_suggestion IS NULL
    OR btrim(category_code_suggestion) = ''
    OR category_code_suggestion NOT IN :codes
"""
        ).bindparams(sa.bindparam("codes", expanding=True)),
        {"unknown_code": UNKNOWN_CATEGORY_CODE, "codes": _category_codes()},
    )
    op.alter_column(
        "travel_places",
        "category",
        existing_type=sa.String(length=64),
        nullable=False,
        server_default=UNKNOWN_CATEGORY_LABEL,
    )
    op.alter_column(
        "travel_places",
        "category_code_suggestion",
        existing_type=sa.String(length=16),
        nullable=False,
        server_default=UNKNOWN_CATEGORY_CODE,
    )


def downgrade() -> None:
    op.alter_column(
        "travel_places",
        "category_code_suggestion",
        existing_type=sa.String(length=16),
        nullable=True,
        server_default=None,
    )
    op.alter_column(
        "travel_places",
        "category",
        existing_type=sa.String(length=64),
        nullable=True,
        server_default=None,
    )
    op.drop_index("ix_travel_places_sigungu_code", table_name="travel_places")
    op.drop_index("ix_travel_places_legal_dong_code", table_name="travel_places")
    op.drop_column("travel_places", "admin_code_updated_at")
    op.drop_column("travel_places", "admin_code_source")
    op.drop_column("travel_places", "sigungu_name")
    op.drop_column("travel_places", "sigungu_code")
    op.drop_column("travel_places", "legal_dong_name")
    op.drop_column("travel_places", "legal_dong_code")

    op.drop_index("ix_source_targets_default_category_code", table_name="source_targets")
    op.drop_column("source_targets", "default_category_code")
