"""API를 부르는 키의 확인. 외부에 발급한 키는 DB에, 운영 자동화와 BFF의 키는 환경 변수 `API_KEYS`에 있다.

확인, 호출 한도, 사용량, 발급은 `kortravelcommon.external_keys`와 `service_tokens`가 맡는다. 여기에는 Concierge가
정하는 것만 둔다: 저장소를 만드는 단위, `API_KEYS`를 읽는 방법, 사용량을 지우는 때.

- 외부 키는 공개 읽기만 할 수 있다. 키 목록은 5초마다 다시 읽으므로 요청이 DB를 기다리지 않는다.
- 발급, 바꾸기, 폐기는 감사 기록과 같은 트랜잭션에서 하고 commit한 뒤 `refresh()`를 부른다.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress
from datetime import UTC, date, datetime, timedelta
from functools import lru_cache

from kortravelcommon.external_keys.runtime import PublicApiKeys
from kortravelcommon.external_keys.store import KST, purge_public_api_key_usage
from kortravelcommon.service_tokens import (
    ServiceKey,
    ServiceTokenUsage,
    require_usable_service_keys,
)
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from ktc.core.config import Settings, get_settings
from ktc.core.database import engine_singleton, session_engine
from ktc.models.public_api_key import PUBLIC_API_KEY_TABLES

logger = logging.getLogger(__name__)

# API_KEYS는 순서로 구분한다. 외부 키와 헤더를 공유하므로 고정 키로 승인한 요청만 센다.
SERVER_KEY_USAGE = ServiceTokenUsage("ktc")

USAGE_KEEP_DAYS = 90
PURGE_INTERVAL_SECONDS = 24 * 60 * 60


@lru_cache(maxsize=4)
def _server_keys(values: tuple[str, ...], strict: bool) -> tuple[ServiceKey, ...]:
    return tuple(
        ServiceKey(f"api-key-{number}", value, actor=f"service:api-key-{number}", strict=strict)
        for number, value in enumerate(values, 1)
    )


def server_keys(settings: Settings) -> tuple[ServiceKey, ...]:
    """`API_KEYS`의 항목마다 하나. 이름은 적힌 순서이고, 인증이 필요한 환경에서는 길이와 예시 값도 본다."""
    return _server_keys(tuple(dict.fromkeys(settings.api_keys)), settings.auth_required)


def require_usable_server_keys(settings: Settings) -> None:
    """쓸 수 없는 키가 있으면 `ValueError`로 기동을 멈춘다. 문구에는 순서와 사유만 있다."""
    require_usable_service_keys(server_keys(settings))


def public_api_keys(engine: AsyncEngine) -> PublicApiKeys:
    """engine마다 하나 둔 저장소. `API_KEYS`와 값이 같은 외부 키는 받지 않는다."""
    return engine_singleton(engine, "ktc_public_api_keys", lambda: PublicApiKeys(
        engine, PUBLIC_API_KEY_TABLES, server_keys=server_keys(get_settings())
    ))


def session_public_api_keys(session: AsyncSession) -> PublicApiKeys:
    return public_api_keys(session_engine(session))


def usage_since(days: int) -> date:
    """오늘(KST)을 넣어 `days`일 치가 시작하는 날."""
    return datetime.now(UTC).astimezone(KST).date() - timedelta(days=days - 1)


async def purge_usage(engine: AsyncEngine) -> int:
    async with engine.begin() as conn:
        return await purge_public_api_key_usage(
            conn, PUBLIC_API_KEY_TABLES, before=usage_since(USAGE_KEEP_DAYS)
        )


async def _purge_daily(engine: AsyncEngine) -> None:
    while True:
        try:
            deleted = await purge_usage(engine)
            if deleted:
                logger.info("외부 API 키의 지난 사용량을 지웠다: %s행", deleted)
        except Exception as exc:  # 다음 날 다시 한다. 오류 문구에는 접속 정보가 있을 수 있어 종류만 적는다.
            logger.warning("외부 API 키의 지난 사용량을 지우지 못했다(%s)", type(exc).__name__)
        await asyncio.sleep(PURGE_INTERVAL_SECONDS)


@asynccontextmanager
async def run_public_api_keys(engine: AsyncEngine) -> AsyncIterator[None]:
    """API 프로세스의 수명. DB를 읽지 못해도 앱은 뜨고, 그동안 외부 키만 503이다."""
    keys = public_api_keys(engine)
    await keys.start()
    purge = asyncio.create_task(_purge_daily(engine), name="ktc-public-api-key-usage-purge")
    try:
        yield
    finally:
        purge.cancel()
        with suppress(asyncio.CancelledError):
            await purge
        await keys.stop()
