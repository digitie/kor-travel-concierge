"""`system_settings` 키-값 모델.

Gemini 엔진 버전 등 런타임 설정을 DB에 보관한다. (`docs/architecture.md` 6.9)

외부 API 키는 migration 0041부터 `provider_api_keys`에 저장한다. 이전 이미지로 되돌릴 수 있도록 옛 키 행의
암호문(`value`)과 힌트(`hint`), 평문을 막는 CHECK는 남아 있다. 이 앱은 그 행을 읽지 않는다.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, String
from sqlalchemy.orm import Mapped, mapped_column

from ktc.models.base import Base, utcnow


#: 옛 키 행의 이름. migration 0040의 CHECK와 0041이 옮긴 목록과 같다(시험이 대조).
PROVIDER_SECRET_KEYS: tuple[str, ...] = (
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

#: Fernet token은 버전 바이트 0x80 + 시각이라 base64로 늘 `gAAAAA`로 시작한다.
FERNET_TOKEN_PREFIX = "gAAAAA"

PROVIDER_SECRET_CIPHERTEXT_CHECK = (
    "key NOT IN (" + ", ".join(f"'{key}'" for key in PROVIDER_SECRET_KEYS) + ") "
    f"OR value = '' OR value LIKE '{FERNET_TOKEN_PREFIX}%'"
)


class SystemSetting(Base):
    __tablename__ = "system_settings"
    __table_args__ = (
        CheckConstraint(PROVIDER_SECRET_CIPHERTEXT_CHECK, name="system_settings_secret_ciphertext"),
    )

    key: Mapped[str] = mapped_column(String(128), primary_key=True)
    value: Mapped[str] = mapped_column(String, nullable=False)
    hint: Mapped[str | None] = mapped_column(String(8), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )
