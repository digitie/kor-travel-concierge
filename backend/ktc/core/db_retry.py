"""작업 실행 중 DB 일시 오류의 판정·제한된 백오프·종료 가능한 복구 대기."""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from typing import TypeVar

from kortravelcommon.backoff import exponential_delay
from kortravelcommon.provider_errors import Verdict, pg_verdict
from sqlalchemy.exc import PendingRollbackError

logger = logging.getLogger(__name__)
T = TypeVar("T")


def transient_root(exc: BaseException) -> BaseException:
    """PendingRollbackError면 그것이 가린 앞선 flush 실패를 돌려준다(실패 기록용 이름)."""
    if isinstance(exc, PendingRollbackError) and exc.__context__ is not None:
        return exc.__context__
    return exc


def is_transient_database_error(exc: BaseException) -> bool:
    """인증·schema 오류를 제외하고 연결 장애·복구·트랜잭션 충돌만 재시도한다.

    판정은 Common `pg_verdict`(SQLSTATE 08·40001·40P01·55P03·57P01~03·53300(연결 수 초과, py 1.8.0부터),
    SQLSTATE 없는 연결 단절, pool timeout, `PendingRollbackError`가 가린 원인)가 정본이다. 08P01(protocol
    위반)은 py 1.8.0부터 판정 없음이라 재시도하지 않는다.
    """
    return pg_verdict(exc) is Verdict.TRANSIENT


def retry_delay(attempt: int, *, base: float = 2) -> float:
    """2·4·8·16·30초 백오프. 장기 장애에서도 수치가 무한히 커지지 않는다."""
    return exponential_delay(base, min(max(attempt - 1, 0), 5), cap=30)


async def retry_database(
    operation: Callable[[], Awaitable[T]],
    *,
    context: str,
    max_retries: int | None = None,
) -> T:
    """매 시도마다 새 연결·세션을 여는 작업에만 사용한다. None 한도는 복구 대기다."""
    failures = 0
    while True:
        try:
            return await operation()
        except Exception as exc:
            # operation은 DB 처리이므로 driver의 원시 연결 timeout도 재시도한다.
            if not isinstance(exc, TimeoutError) and not is_transient_database_error(
                exc
            ):
                raise
            if max_retries is not None and failures >= max_retries:
                raise
            failures += 1
            delay = retry_delay(failures)
            # SQL·접속 문자열·비밀이 들어갈 수 있는 원문은 기록하지 않는다.
            logger.warning(
                "%s DB 일시 오류(%s): %s초 뒤 재시도(%s).",
                context,
                type(exc).__name__,
                delay,
                failures,
            )
            await asyncio.sleep(delay)
