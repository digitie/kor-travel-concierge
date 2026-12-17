"""목록 API의 공통 keyset cursor와 응답 구조.

cursor는 첫 페이지의 최신 ID를 snapshot watermark로 보존한다. 다음 페이지는 이
watermark 이하만 조회하므로 페이지를 넘기는 동안 더 큰 ID가 추가돼도 기존 순회에
끼어들지 않는다. 새 행 수는 별도 `newer_than_id` count로 계산한다.

cursor 형식·서명·질의 지문은 Common `ops.cursor`(`CursorCodec`, `query_fingerprint`)를
쓴다. 서명 키는 관리자 proxy 비밀에서 목록 전용으로 도출하고, 비밀이 없는 로컬
실행에서는 프로세스 수명 동안만 유효한 임의 키를 쓴다(운영 콘솔 목록과 같은 방식).
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from hmac import digest
from secrets import token_bytes
from typing import Any, Generic, TypeVar

from kortravelcommon.ops.cursor import CursorCodec, CursorTampered, query_fingerprint
from sqlalchemy.ext.asyncio import AsyncSession

from ktc.core.config import get_settings

T = TypeVar("T")

_CURSOR_KIND = "concierge.list"
# Common `CursorCodec.decode`의 상한과 같다(더 긴 cursor는 서명 검증 전에 거절된다).
CURSOR_MAX_LENGTH = 2048
MAX_DB_INTEGER_ID = 2_147_483_647


@lru_cache(maxsize=1)
def _codec() -> CursorCodec:
    secret = get_settings().KTC_ADMIN_PROXY_SECRET.strip()
    key = (
        digest(secret.encode(), b"concierge-list-cursors", "sha256")
        if secret
        else token_bytes(32)
    )
    return CursorCodec({"v1": key}, "v1")


@dataclass(frozen=True)
class DecodedCursor:
    """검증을 마친 목록 cursor."""

    snapshot_id: int
    keys: tuple[Any, ...]


@dataclass(frozen=True)
class ListPage(Generic[T]):
    """검수·작업·장소·테마 목록의 공통 응답."""

    items: list[T]
    next_cursor: str | None
    has_more: bool
    total: int
    newest_id: int | None
    newer_than: int


async def ensure_repeatable_read(session: AsyncSession) -> None:
    """한 목록 응답 안의 여러 SELECT를 같은 PostgreSQL snapshot에 묶는다.

    API 목록 session은 조회 전에 비어 있으므로 `REPEATABLE READ` connection을 먼저
    획득한다. 이미 transaction을 시작한 내부 호출자는 해당 transaction 경계를 존중한다.
    """
    if not session.in_transaction():
        await session.connection(
            execution_options={"isolation_level": "REPEATABLE READ"}
        )


def filter_fingerprint(
    *, scope: str, sort: str, filters: dict[str, Any]
) -> str:
    """cursor를 endpoint·정렬·filter 조합에 묶는 지문. 값이 None인 filter는 없는 것과 같다."""
    return query_fingerprint({"scope": scope, "sort": sort}, filters)


def encode_cursor(
    *, fingerprint: str, snapshot_id: int, keys: tuple[Any, ...]
) -> str:
    """목록 cursor를 서명된 URL-safe opaque 문자열로 만든다.

    되읽을 수 없는 cursor를 내보내 페이지가 멈추지 않도록 상한을 넘으면 즉시 실패한다.
    """
    cursor = _codec().encode(
        kind=_CURSOR_KIND,
        fingerprint=fingerprint,
        key={"w": snapshot_id, "k": list(keys)},
    )
    if len(cursor) > CURSOR_MAX_LENGTH:
        raise RuntimeError("목록 cursor가 상한을 넘었습니다. 정렬 키 길이를 줄이세요.")
    return cursor


def decode_cursor(
    cursor: str, *, fingerprint: str, key_count: int
) -> DecodedCursor:
    """서명·현재 filter 지문·구조를 검증한다. 실패는 모두 `ValueError`다."""
    try:
        payload = _codec().decode(cursor, kind=_CURSOR_KIND, fingerprint=fingerprint)
    except CursorTampered as exc:
        raise ValueError("유효하지 않은 목록 cursor입니다") from exc
    if not isinstance(payload, dict) or set(payload) != {"w", "k"}:
        raise ValueError("유효하지 않은 목록 cursor입니다")
    if (
        not isinstance(payload["w"], int)
        or isinstance(payload["w"], bool)
        or payload["w"] < 0
        or payload["w"] > MAX_DB_INTEGER_ID
        or not isinstance(payload["k"], list)
        or len(payload["k"]) != key_count
    ):
        raise ValueError("유효하지 않은 목록 cursor입니다")
    return DecodedCursor(snapshot_id=payload["w"], keys=tuple(payload["k"]))


def page_payload(page: ListPage[dict[str, Any]]) -> dict[str, Any]:
    """공통 REST envelope로 직렬화한다."""
    return {
        "items": page.items,
        "next_cursor": page.next_cursor,
        "has_more": page.has_more,
        "total": page.total,
        "newest_id": page.newest_id,
        "newer_than": page.newer_than,
    }
