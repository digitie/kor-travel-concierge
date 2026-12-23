"""외부 API 키 시험이 함께 쓰는 것. 값은 모두 시험에서 만든다."""

from __future__ import annotations

from kortravelcommon.external_keys.store import IssuedKey, issue_public_api_key
from kortravelcommon.public_api_keys import generate_public_api_key, hash_public_api_key
from sqlalchemy import text

from ktc.models import PUBLIC_API_KEY_TABLES
from ktc.services import public_api_key_service

#: 이 기능 전의 이미지가 키를 넣는 SQL. 새 열을 모른다.
OLD_INSERT = (
    "INSERT INTO public_api_keys (label, key_hash, key_hint, scope, state, created_by, created_at) "
    "VALUES (:label, :key_hash, :key_hint, :scope, 'active', 'admin', now()) RETURNING id"
)


async def issue_key(session_factory, **options) -> IssuedKey:
    """지금 코드로 발급하고 이 프로세스에 반영한다."""
    options = {"label": "시험 키", "created_by": "admin", "per_minute": None, "per_day": None} | options
    async with session_factory() as session:
        issued = await issue_public_api_key(session, PUBLIC_API_KEY_TABLES, **options)
        await session.commit()
        assert await public_api_key_service.session_public_api_keys(session).refresh()
    return issued


async def insert_old_key(executor, *, scope: str = "read", label: str | None = "예전 키") -> tuple[str, int]:
    """이전 이미지가 발급한 키. (원문, 번호)"""
    value = generate_public_api_key()
    key_id = (await executor.execute(text(OLD_INSERT), {
        "label": label, "key_hash": hash_public_api_key(value), "key_hint": value[-6:], "scope": scope,
    })).scalar_one()
    return value, key_id
