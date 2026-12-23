"""AI 엔진과 사전 프롬프트처럼 비밀이 아닌 런타임 설정(`system_settings`).

DB에 저장된 값을 읽고 쓰며, 저장하지 않은 설정은 `.env` 기반 기본값으로 채운다. 외부 API 키는
`provider_key_service`가 따로 저장한다.
"""

from __future__ import annotations

import logging
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ktc.core.config import (
    AI_PREPROMPT_DEFAULT,
    GEMINI_ENGINE_VERSION_DEFAULT,
    LLM_ENGINE_OPTIONS,
    get_settings,
    is_deepseek_model,
)
from ktc.etl.llm_client import LlmRuntime
from ktc.models import SystemSetting
from ktc.services.provider_key_service import get_secret, try_get_secret

logger = logging.getLogger(__name__)

ALLOWED_SETTING_KEYS = frozenset({"gemini_engine_version", "ai_preprompt"})
AI_PREPROMPT_MAX_LEN = 4000


def validate_setting_key(key: str) -> None:
    """런타임에서 수정 가능한 설정 키인지 검증한다."""
    if key not in ALLOWED_SETTING_KEYS:
        raise ValueError(f"지원하지 않는 설정 키: {key}")


def validate_setting_value(key: str, value: str) -> None:
    """설정 키와 값을 함께 검증한다."""
    validate_setting_key(key)
    if key == "gemini_engine_version" and value not in LLM_ENGINE_OPTIONS:
        allowed = ", ".join(LLM_ENGINE_OPTIONS)
        raise ValueError(f"지원하지 않는 AI 엔진: {value} (허용: {allowed})")
    if key == "ai_preprompt" and len(value) > AI_PREPROMPT_MAX_LEN:
        raise ValueError(f"사전 프롬프트가 너무 깁니다({AI_PREPROMPT_MAX_LEN}자 이하)")


async def get_setting(
    session: AsyncSession, key: str, default: str | None = None
) -> str | None:
    """단일 설정 값을 조회한다."""
    row = await session.get(SystemSetting, key)
    return row.value if row is not None else default


async def set_setting(
    session: AsyncSession, key: str, value: str, *, commit: bool = True
) -> SystemSetting:
    """설정 값을 upsert한다."""
    validate_setting_value(key, value)
    row = await session.get(SystemSetting, key)
    if row is None:
        row = SystemSetting(key=key, value=value)
        session.add(row)
    else:
        row.value = value
    if commit:
        await session.commit()
        await session.refresh(row)
    return row


async def set_many(
    session: AsyncSession, values: dict[str, str], *, commit: bool = True
) -> list[str]:
    """여러 설정을 검증 후 하나의 트랜잭션으로 저장하고 바꾼 키 목록을 돌려준다(값은 돌려주지 않는다).

    감사 기록처럼 함께 저장할 것이 있으면 `commit=False`로 부르고 호출자가 commit한다.
    """
    for key, value in values.items():
        validate_setting_value(key, value)
    rows: list[SystemSetting] = []
    for key, value in values.items():
        rows.append(await set_setting(session, key, value, commit=False))
    if commit:
        await session.commit()
    return [row.key for row in rows]


async def _load_db_settings(session: AsyncSession) -> dict[str, str]:
    """허용한 설정 가운데 값이 올바른 것만 읽는다."""
    db: dict[str, str] = {}
    result = await session.execute(select(SystemSetting))
    for row in result.scalars().all():
        if row.key not in ALLOWED_SETTING_KEYS:
            continue
        try:
            validate_setting_value(row.key, row.value)
        except ValueError:
            continue
        db[row.key] = row.value
    return db


async def get_all(session: AsyncSession) -> dict[str, Any]:
    """DB 설정을 기본값(`.env`) 위에 덮어써 반환한다."""
    settings = get_settings()
    db = await _load_db_settings(session)

    engine_version = db.get("gemini_engine_version") or settings.GEMINI_ENGINE_VERSION
    if engine_version not in LLM_ENGINE_OPTIONS:
        engine_version = GEMINI_ENGINE_VERSION_DEFAULT

    preprompt = db.get("ai_preprompt")
    if preprompt is None:
        preprompt = settings.AI_PREPROMPT or AI_PREPROMPT_DEFAULT

    return {
        "gemini_engine_version": engine_version,
        "gemini_engine_default": GEMINI_ENGINE_VERSION_DEFAULT,
        "gemini_engine_options": list(LLM_ENGINE_OPTIONS),
        "ai_preprompt": preprompt,
        "ai_preprompt_default": AI_PREPROMPT_DEFAULT,
    }


async def get_gemini_engine_version(session: AsyncSession) -> str:
    """실제 AI 호출에 사용할 런타임 엔진명을 반환한다(Gemini 또는 DeepSeek)."""
    settings = await get_all(session)
    return settings["gemini_engine_version"]


async def get_ai_preprompt(session: AsyncSession) -> str:
    """모든 AI 프롬프트 앞에 붙는 사전 프롬프트(DB→env→기본 예제)."""
    value = await get_setting(session, "ai_preprompt")
    if value is not None:
        return value
    settings = get_settings()
    return settings.AI_PREPROMPT or AI_PREPROMPT_DEFAULT


async def get_llm_runtime(session: AsyncSession) -> LlmRuntime:
    """선택된 엔진 + provider별 키 + 사전 프롬프트를 한 번에 묶어 반환한다.

    선택한 엔진의 provider 키를 읽지 못하면 실패한다(`ProviderKeyUnavailable`). 다른 provider 키를
    읽지 못하면 그 키만 빈 값으로 두고 진행한다 — 쓰지 않는 provider의 키 하나 때문에 모든 LLM 호출이 막히지 않게
    한다(멀티모달처럼 Gemini가 꼭 필요한 경로는 빈 키로 "키 없음" 실패가 된다). `.env`로는 대체하지 않는다(AC-16).
    """
    settings = get_settings()
    model = await get_gemini_engine_version(session)
    selected = "deepseek_api_key" if is_deepseek_model(model) else "gemini_api_key"
    keys: dict[str, str] = {}
    for name in ("gemini_api_key", "deepseek_api_key"):
        if name == selected:
            keys[name] = await get_secret(session, name)
        else:
            keys[name], error = await try_get_secret(session, name)
            if error is not None:
                # 이 provider가 꼭 필요한 경로(멀티모달 등)의 "키 없음" 실패와 원인을 구분할 수 있게 코드만 남긴다(값 없음).
                logger.warning("선택하지 않은 LLM provider 키 %s를 읽지 못해 빈 값으로 둡니다(%s)", name, error.code)
    return LlmRuntime(
        model=model,
        gemini_api_key=keys["gemini_api_key"],
        deepseek_api_key=keys["deepseek_api_key"],
        deepseek_base_url=settings.DEEPSEEK_BASE_URL,
        preprompt=await get_ai_preprompt(session),
    )
