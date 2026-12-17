"""LLM 나가는 호출 입장 카운터(공급자별 행) — Common `outbound_rate.rate_state_ddl` 표의 ORM 모양.

운영 표는 migration 0038이 `rate_state_ddl("llm_rate_state")`로 만들고, local/test `create_all`은 이
모델로 만든다. 열 이름·타입은 Common DDL과 같아야 한다(`tests/test_llm_client.py`가 대조).
판정·잠금은 `ktc.etl.gemini_rate_limiter`(Common `PgRateLimiter`)가 맡는다.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import BigInteger, DateTime, Integer, Text, text
from sqlalchemy.orm import Mapped, mapped_column

from ktc.models.base import Base


class LlmRateState(Base):
    __tablename__ = "llm_rate_state"

    # 행 키: 공급자 이름(`gemini`·`openai`·`anthropic`). API 키 값 자체를 쓰지 않는다.
    key: Mapped[str] = mapped_column(Text, primary_key=True)
    # 현재 분 창 시작 시각(UTC).
    minute_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    minute_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    minute_tokens: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default=text("0"))
    # 일일 카운터 날짜(PT 기준 "YYYY-MM-DD").
    day: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    day_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
