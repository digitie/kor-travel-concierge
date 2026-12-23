"""외부에 발급한 API 키.

원문은 저장하지 않고 SHA-256과 끝 6자리만 둔다. 열과 규칙은 `kortravelcommon.external_keys`가 정하고, 읽고 쓰는
코드는 `ktc.services.public_api_key_service`에 있다. migration 0042가 권한, 만료일, 호출 한도, 사이트 열과 사용량
표 두 개를 더했다.
"""

from __future__ import annotations

from datetime import datetime

from kortravelcommon.external_keys.store import public_api_key_tables
from sqlalchemy import CheckConstraint, DateTime, Index, Integer, String, Text, text
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Mapped, mapped_column

from ktc.models.base import Base, TimestampMixin


class PublicApiKey(TimestampMixin, Base):
    __tablename__ = "public_api_keys"
    __table_args__ = (
        CheckConstraint(
            "scope IN ('read', 'admin')",
            name="ck_public_api_keys_scope",
        ),
        CheckConstraint(
            "array_to_string(scopes, ',', '') ~ "
            "'^public:[a-z0-9:._-]{1,57}(,public:[a-z0-9:._-]{1,57})*$'",
            name="ck_public_api_keys_scopes",
        ),
        CheckConstraint("per_minute > 0 AND per_day > 0", name="ck_public_api_keys_limits"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    label: Mapped[str | None] = mapped_column(String(120), nullable=True)
    key_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    key_hint: Mapped[str] = mapped_column(String(12), nullable=False)
    # 이전 이미지가 읽는 열이다. 지금 코드는 `scopes`를 보고, 새 키는 늘 'read'로 저장된다.
    scope: Mapped[str] = mapped_column(
        String(16), nullable=False, default="read", server_default="read"
    )
    state: Mapped[str] = mapped_column(String(16), nullable=False, default="active")
    created_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    scopes: Mapped[list[str]] = mapped_column(
        ARRAY(Text), nullable=False, server_default=text("ARRAY['public:read']")
    )
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    per_minute: Mapped[int | None] = mapped_column(Integer, nullable=True)
    per_day: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # NULL은 헤더와 주소 모두(0042 전에 발급한 키), 빈 배열은 헤더만, 값이 있으면 그 사이트의 브라우저에서만 받는다.
    sites: Mapped[list[str] | None] = mapped_column(ARRAY(Text), nullable=True)


PUBLIC_API_KEY_TABLES = public_api_key_tables(
    Base.metadata, id_column="id", id_type="integer", keys=PublicApiKey.__table__
)
Index("public_api_keys_usage_day_idx", PUBLIC_API_KEY_TABLES.usage.c.day)
