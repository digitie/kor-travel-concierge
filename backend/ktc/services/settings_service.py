"""`system_settings` 키-값 설정 서비스.

DB에 저장된 런타임 설정을 읽고 쓴다. 미저장 키는 `.env` 기반 기본값으로 보강한다.
런타임 수정 가능한 키: `gemini_engine_version`(=AI 엔진, Gemini/DeepSeek), `deepseek_api_key`,
`ai_preprompt`(사전 프롬프트). DeepSeek 키 값은 GET 응답에 평문으로 노출하지 않는다.

provider 키(`SECRET_ENV_ATTRS`)는 `kortravelcommon.secrets.SecretCipher`로 암호화해 저장한다
(key env `KTC_CREDENTIAL_ENCRYPTION_KEY`, Common AC-16).

- 쓰기: key가 없으면 아무것도 쓰지 않고 `SecretKeyMissing`(API 503 `SECRET_KEY_MISSING`)이다.
- 읽기: DB에 저장한 값이 있으면 그 값만 쓴다. key가 없거나 복호화하지 못하면 `SecretKeyMissing`·
  `SecretDecryptError`로 실패한다 — `.env` 키로 조용히 넘어가지 않는다(AC-16). DB에 값이 없을 때만 `.env`다.
- 상태(GET /settings): 읽지 못하는 값은 500이 아니라 `SecretStatus.unreadable`(저장 시 남긴 힌트)로 응답한다.
"""

from __future__ import annotations

import logging

from typing import Any

from kortravelcommon.secrets import (
    SECRET_DECRYPT_FAILED,
    SECRET_KEY_MISSING,
    SecretCipher,
    SecretDecryptError,
    SecretKeyMissing,
    credential_key_env_name,
)
from kortravelcommon.settings import SecretStatus
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ktc.core.config import (
    AI_PREPROMPT_DEFAULT,
    GEMINI_ENGINE_VERSION_DEFAULT,
    LLM_ENGINE_OPTIONS,
    Settings,
    get_settings,
    is_deepseek_model,
)
from ktc.etl.llm_client import LlmRuntime
from ktc.models import SystemSetting
from ktc.models.system_setting import PROVIDER_SECRET_KEYS
from ktc.services import audit_service

logger = logging.getLogger(__name__)

# UI에서 관리 가능한 시크릿 설정 키 → `.env` 폴백 속성명.
SECRET_ENV_ATTRS = {
    "youtube_api_key": "YOUTUBE_API_KEY",
    "gemini_api_key": "GEMINI_API_KEY",
    "google_places_api_key": "GOOGLE_PLACES_API_KEY",
    "naver_search_client_id": "NAVER_SEARCH_CLIENT_ID",
    "naver_search_client_secret": "NAVER_SEARCH_CLIENT_SECRET",
    "kakao_rest_api_key": "KAKAO_REST_API_KEY",
    "vworld_service_key": "VWORLD_SERVICE_KEY",
    "kor_travel_geo_v2_api_key": "kor_travel_geo_v2_api_key",
    "deepseek_api_key": "DEEPSEEK_API_KEY",
}

if tuple(SECRET_ENV_ATTRS) != PROVIDER_SECRET_KEYS:  # pragma: no cover - 목록 동기화 실수
    raise RuntimeError("암호문 CHECK 목록(PROVIDER_SECRET_KEYS)과 provider 키 목록이 다르다")

ALLOWED_SETTING_KEYS = frozenset(
    {"gemini_engine_version", "ai_preprompt"} | set(SECRET_ENV_ATTRS)
)
AI_PREPROMPT_MAX_LEN = 4000

#: provider 키 암호화 key 환경 변수(`KTC_CREDENTIAL_ENCRYPTION_KEY`).
CREDENTIAL_KEY_ENV = credential_key_env_name("KTC_")


def credential_cipher(settings: Settings | None = None) -> SecretCipher | None:
    """provider 키 암호화기. key가 없으면 None, 형식이 틀리면 `SecretKeyInvalid`다(조용히 넘기지 않는다)."""
    raw = (settings or get_settings()).KTC_CREDENTIAL_ENCRYPTION_KEY.get_secret_value()
    return SecretCipher.from_value(raw, required=False, env_name=CREDENTIAL_KEY_ENV)


def _require_cipher() -> SecretCipher:
    cipher = credential_cipher()
    if cipher is None:
        raise SecretKeyMissing(CREDENTIAL_KEY_ENV)
    return cipher


async def get_secret(session: AsyncSession, name: str) -> str:
    """관리형 시크릿 키를 해석한다: `system_settings`에 값이 있으면 그것(복호화), 없으면 `.env` 값.

    저장한 값을 읽지 못하면(key 없음·복호화 실패) `SecretKeyMissing`·`SecretDecryptError`다 —
    운영자가 화면에서 바꾼 키 대신 `.env` 키로 조용히 호출하지 않는다(AC-16).
    """
    if name not in SECRET_ENV_ATTRS:
        raise ValueError(f"알 수 없는 시크릿 키: {name}")
    row = await session.get(SystemSetting, name)
    if row is not None and row.value:
        return _require_cipher().decrypt(row.value)
    return getattr(get_settings(), SECRET_ENV_ATTRS[name], "") or ""


def secret_status(row: SystemSetting | None, env_value: str, cipher: SecretCipher | None) -> SecretStatus:
    """저장 값(있으면)이나 `.env` 값의 상태. 읽지 못하는 저장 값은 `unreadable`(값·암호문은 싣지 않는다)."""
    if row is None or not row.value:
        return SecretStatus.from_value(env_value)
    if cipher is None:
        return SecretStatus.unreadable(SECRET_KEY_MISSING, hint=row.hint)
    try:
        return SecretStatus.from_value(cipher.decrypt(row.value))
    except SecretDecryptError as exc:
        return SecretStatus.unreadable(exc, hint=row.hint)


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
    """단일 설정 값을 조회한다. provider 키는 암호문이라 `get_secret`으로만 읽는다."""
    if key in SECRET_ENV_ATTRS:
        raise ValueError(f"provider 키는 get_secret으로 읽는다: {key}")
    row = await session.get(SystemSetting, key)
    return row.value if row is not None else default


async def set_setting(
    session: AsyncSession, key: str, value: str, *, commit: bool = True
) -> SystemSetting:
    """설정 값을 upsert한다. provider 키는 암호화하고 힌트만 따로 남긴다(key 없으면 `SecretKeyMissing`)."""
    validate_setting_value(key, value)
    hint: str | None = None
    if key in SECRET_ENV_ATTRS:
        cipher = _require_cipher()
        hint = SecretStatus.from_value(value).hint
        value = cipher.encrypt(value)
    row = await session.get(SystemSetting, key)
    if row is None:
        row = SystemSetting(key=key, value=value, hint=hint)
        session.add(row)
    else:
        row.value = value
        row.hint = hint
    if commit:
        await session.commit()
        await session.refresh(row)
    return row


async def set_many(
    session: AsyncSession, values: dict[str, str], *, commit: bool = True
) -> list[str]:
    """여러 설정을 검증 후 하나의 트랜잭션으로 저장하고 바꾼 키 목록을 돌려준다(값은 돌려주지 않는다).

    감사 기록처럼 함께 저장할 것이 있으면 `commit=False`로 부르고 호출자가 commit한다.

    provider 키가 섞였는데 암호화 key가 없으면 아무것도 쓰기 전에 `SecretKeyMissing`이다.
    """
    for key, value in values.items():
        validate_setting_value(key, value)
    if any(key in SECRET_ENV_ATTRS for key in values):
        _require_cipher()
    rows: list[SystemSetting] = []
    for key, value in values.items():
        rows.append(await set_setting(session, key, value, commit=False))
    if commit:
        await session.commit()
    return [row.key for row in rows]


async def _record_key_change(session: AsyncSession, action: str, names: list[str]) -> None:
    """`ktcctl`로 바꾼 provider 키의 감사 기록. 이름만 싣고 값·암호문·힌트는 싣지 않는다. commit은 호출자가 한다."""
    await audit_service.record(
        session,
        actor_type="cli",
        action=action,
        target_type="system_settings",
        payload={"keys": names},
        commit=False,
    )


async def clear_secret(session: AsyncSession, name: str) -> bool:
    """저장한 provider 키 하나를 지운다(빈 값·힌트 없음). key가 없어도 된다 — 읽을 수 없게 된 값(key 분실·다른 key)을
    지워 `.env` 값이나 새 입력으로 돌아가는 복구 경로다. 지운 행이 있었으면 True. 값은 다루지 않는다.
    지운 사실은 같은 트랜잭션에 감사 기록으로 남긴다.
    """
    if name not in SECRET_ENV_ATTRS:
        raise ValueError(f"알 수 없는 시크릿 키: {name}")
    row = await session.get(SystemSetting, name, with_for_update=True)
    if row is None or (not row.value and row.hint is None):
        return False
    row.value = ""
    row.hint = None
    await _record_key_change(session, "settings.secret_clear", [name])
    await session.commit()
    return True


async def rotate_secrets(session: AsyncSession) -> list[str]:
    """저장한 provider 키를 첫 key로 다시 암호화하고 바꾼 키 이름을 돌려준다(AC-16 key 교체 3단계).

    한 트랜잭션이다. 하나라도 지금 key 목록으로 풀리지 않으면 `SecretDecryptError`로 아무것도 바꾸지 않는다.
    바꾼 키 이름은 같은 트랜잭션에 감사 기록으로 남긴다.
    """
    cipher = _require_cipher()
    rows = (
        await session.execute(
            select(SystemSetting)
            .where(SystemSetting.key.in_(tuple(SECRET_ENV_ATTRS)), SystemSetting.value != "")
            .order_by(SystemSetting.key)
            .with_for_update()
        )
    ).scalars().all()
    for row in rows:
        row.value = cipher.rotate(row.value)
    names = [row.key for row in rows]
    if names:
        await _record_key_change(session, "settings.secret_rotate", names)
    await session.commit()
    return names


async def _load_db_settings(session: AsyncSession) -> dict[str, str]:
    """엔진·사전 프롬프트 같은 평문 설정만 읽는다(provider 키 암호문은 `secret_status`가 본다)."""
    db: dict[str, str] = {}
    result = await session.execute(select(SystemSetting))
    for row in result.scalars().all():
        if row.key not in ALLOWED_SETTING_KEYS or row.key in SECRET_ENV_ATTRS:
            continue
        try:
            validate_setting_value(row.key, row.value)
        except ValueError:
            continue
        db[row.key] = row.value
    return db


async def get_all(session: AsyncSession) -> dict[str, Any]:
    """DB 설정을 기본값(`.env`) 위에 덮어써 반환한다.

    비밀 키는 평문으로 노출하지 않고 설정 여부와 끝 4자 힌트(`api_keys`)만 반환한다.
    """
    settings = get_settings()
    db = await _load_db_settings(session)

    engine_version = db.get("gemini_engine_version") or settings.GEMINI_ENGINE_VERSION
    if engine_version not in LLM_ENGINE_OPTIONS:
        engine_version = GEMINI_ENGINE_VERSION_DEFAULT

    preprompt = db.get("ai_preprompt")
    if preprompt is None:
        preprompt = settings.AI_PREPROMPT or AI_PREPROMPT_DEFAULT

    # `set`은 기존 계약, `configured`·`hint`·`error`는 공용 `SecretStatus`(끝 4자, 12자 미만이면 없음)다.
    cipher = credential_cipher(settings)
    rows = {
        row.key: row
        for row in (
            await session.execute(
                select(SystemSetting).where(SystemSetting.key.in_(tuple(SECRET_ENV_ATTRS)))
            )
        ).scalars()
    }
    api_keys: dict[str, dict[str, Any]] = {}
    for name, env_attr in SECRET_ENV_ATTRS.items():
        status = secret_status(rows.get(name), getattr(settings, env_attr, "") or "", cipher)
        api_keys[name] = {"set": status.configured, **status.to_dict()}
    deepseek_set = api_keys["deepseek_api_key"]["set"]

    return {
        "gemini_engine_version": engine_version,
        "gemini_engine_default": GEMINI_ENGINE_VERSION_DEFAULT,
        "gemini_engine_options": list(LLM_ENGINE_OPTIONS),
        "ai_preprompt": preprompt,
        "ai_preprompt_default": AI_PREPROMPT_DEFAULT,
        "deepseek_api_key_set": deepseek_set,
        "api_keys": api_keys,
        # provider 키 쓰기 가능 여부. key가 없으면 화면은 키 입력을 읽기 전용으로 둔다(쓰면 503).
        "secret_storage": {
            "writable": cipher is not None,
            "error": None if cipher is not None else SECRET_KEY_MISSING,
            "key_env": CREDENTIAL_KEY_ENV,
        },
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


async def get_deepseek_api_key(session: AsyncSession) -> str:
    """DeepSeek API 키(DB 오버라이드→env). 저장 값을 읽지 못하면 env로 넘어가지 않고 실패한다."""
    return await get_secret(session, "deepseek_api_key")


def secret_error_code(exc: SecretKeyMissing | SecretDecryptError) -> str:
    """읽기 실패의 공용 코드(`SECRET_KEY_MISSING`·`SECRET_DECRYPT_FAILED`). 값·암호문은 싣지 않는다."""
    return SECRET_KEY_MISSING if isinstance(exc, SecretKeyMissing) else SECRET_DECRYPT_FAILED


async def try_get_secret(session: AsyncSession, name: str) -> tuple[str, SecretKeyMissing | SecretDecryptError | None]:
    """`get_secret`과 같되, 저장 값을 읽지 못하면 예외를 던지지 않고 `("", 오류)`를 돌려준다.

    provider 여러 개를 한 번에 준비하는 경로(LLM 런타임, 장소 검색)에서 키 하나를 못 읽어도 나머지 provider는
    그대로 쓰게 한다. 못 읽은 provider는 `.env` 키로 대체하지 않는다(AC-16) — 빈 값과 오류만 넘긴다.
    """
    try:
        return await get_secret(session, name), None
    except (SecretKeyMissing, SecretDecryptError) as exc:
        return "", exc


async def get_llm_runtime(session: AsyncSession) -> LlmRuntime:
    """선택된 엔진 + provider별 키 + 사전 프롬프트를 한 번에 묶어 반환한다.

    선택한 엔진의 provider 키를 읽지 못하면 실패한다(`SecretKeyMissing`·`SecretDecryptError`). 다른 provider 키를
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
                logger.warning("선택하지 않은 LLM provider 키 %s를 읽지 못해 빈 값으로 둡니다(%s)", name, secret_error_code(error))
    return LlmRuntime(
        model=model,
        gemini_api_key=keys["gemini_api_key"],
        deepseek_api_key=keys["deepseek_api_key"],
        deepseek_base_url=settings.DEEPSEEK_BASE_URL,
        preprompt=await get_ai_preprompt(session),
    )
