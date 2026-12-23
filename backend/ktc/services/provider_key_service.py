"""설정 화면에서 바꾸는 외부 API 키. 저장, 읽기, 교체는 `kortravelcommon.provider_keys`가 맡는다(Common AC-16).

여기에는 Concierge가 정하는 것만 둔다: 키 목록, 환경 설정에서 대신할 값, 감사 기록, 저장소를 만드는 단위.

- 쓰는 값은 DB에 저장한 값이고, 저장한 값이 없을 때만 환경 설정이다. 저장한 값을 풀 수 없으면
  `ProviderKeyUnavailable`이며 환경 설정으로 넘어가지 않는다.
- 바꾼 값은 저장한 프로세스가 바로, 나머지 프로세스는 30초 안에 쓴다.
"""

from __future__ import annotations

import json
from itertools import groupby

from kortravelcommon.provider_keys import (
    PROVIDER_KEYS_NOT_LOADED,
    AsyncProviderKeys,
    ProviderKey,
    ProviderKeyChange,
    ProviderKeyUnavailable,
)
from kortravelcommon.secrets import SecretCipher, credential_key_env_name
from sqlalchemy import insert
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine, AsyncSession

from ktc.core.config import Settings, get_settings
from ktc.models import AuditLog
from ktc.models.provider_api_key import provider_api_keys

#: 외부 API 키를 암호화하는 키의 환경 변수(`KTC_CREDENTIAL_ENCRYPTION_KEY`).
CREDENTIAL_KEY_ENV = credential_key_env_name("KTC_")
#: `ktcctl`로 바꿨을 때 감사 기록에 남는 사용자.
CLI_ACTOR = "ktcctl"

#: 화면에 보이는 순서다.
PROVIDER_KEYS: tuple[ProviderKey, ...] = (
    ProviderKey("youtube_api_key", "YouTube Data API", "YOUTUBE_API_KEY"),
    ProviderKey("gemini_api_key", "Gemini API", "GEMINI_API_KEY"),
    ProviderKey("deepseek_api_key", "DeepSeek API", "DEEPSEEK_API_KEY"),
    ProviderKey("google_places_api_key", "Google Places API", "GOOGLE_PLACES_API_KEY"),
    ProviderKey("kakao_rest_api_key", "Kakao REST API", "KAKAO_REST_API_KEY"),
    ProviderKey("naver_search_client_id", "Naver 검색 Client ID", "NAVER_SEARCH_CLIENT_ID"),
    ProviderKey("naver_search_client_secret", "Naver 검색 Client Secret", "NAVER_SEARCH_CLIENT_SECRET"),
    ProviderKey("vworld_service_key", "VWorld 서비스 키", "VWORLD_SERVICE_KEY"),
    ProviderKey("kor_travel_geo_v2_api_key", "kor travel geo v2 API", "KOR_TRAVEL_GEO_V2_API_KEY"),
)
_ENV_VARS = {key.name: key.env_var for key in PROVIDER_KEYS}
_ACTIONS = {
    "set": "settings.secret_set",
    "clear": "settings.secret_clear",
    "rotate": "settings.secret_rotate",
}


def credential_cipher(settings: Settings | None = None) -> SecretCipher | None:
    """암호화기. 암호화 키가 없으면 None, 형식이 틀리면 `SecretKeyInvalid`다."""
    raw = (settings or get_settings()).KTC_CREDENTIAL_ENCRYPTION_KEY.get_secret_value()
    return SecretCipher.from_value(raw, required=False, env_name=CREDENTIAL_KEY_ENV)


def _environment(name: str) -> str:
    settings = get_settings()
    if name == "kor_travel_geo_v2_api_key":
        # 따로 정하지 않으면 환경 설정의 VWorld 키를 쓴다. DB에 저장한 VWorld 키로는 대신하지 않는다.
        return settings.kor_travel_geo_v2_api_key
    return getattr(settings, _ENV_VARS[name])


async def _record_changes(conn: AsyncConnection, changes: tuple[ProviderKeyChange, ...]) -> None:
    """저장과 같은 트랜잭션에 이름과 사용자만 남긴다."""
    await conn.execute(insert(AuditLog), [
        {
            "actor_type": "cli" if actor == CLI_ACTOR else "web",
            "action": _ACTIONS[action],
            "target_type": "provider_api_keys",
            "payload_json": json.dumps(
                {"keys": [change.name for change in group], "actor": actor}, ensure_ascii=False
            ),
        }
        for (action, actor), group in groupby(changes, key=lambda change: (change.action, change.actor))
    ])


def create_provider_keys(engine: AsyncEngine) -> AsyncProviderKeys:
    return AsyncProviderKeys(
        engine, provider_api_keys, PROVIDER_KEYS,
        environment=_environment, cipher=credential_cipher(), key_env=CREDENTIAL_KEY_ENV,
        audit=_record_changes,
    )


def provider_keys(engine: AsyncEngine) -> AsyncProviderKeys:
    """engine마다 하나 둔 저장소.

    저장소는 이벤트 루프 하나에서만 쓸 수 있고 engine도 그렇다. API와 MCP는 프로세스에 engine이 하나이고,
    Dagster는 op마다 새 engine을 만든다. engine과 함께 사라지도록 engine에 붙여 둔다.
    """
    holder = engine.sync_engine.__dict__
    if "ktc_provider_keys" not in holder:
        holder["ktc_provider_keys"] = create_provider_keys(engine)
    return holder["ktc_provider_keys"]


def session_provider_keys(session: AsyncSession) -> AsyncProviderKeys:
    bind = session.bind
    if not isinstance(bind, AsyncEngine):
        raise RuntimeError("engine에 묶인 session이 필요합니다")
    return provider_keys(bind)


async def get_secret(session: AsyncSession, name: str) -> str:
    """외부 호출 직전에 쓸 값. 설정이 없으면 빈 문자열, 쓸 수 없으면 `ProviderKeyUnavailable`이다."""
    if name not in _ENV_VARS:
        raise ValueError(f"알 수 없는 외부 API 키: {name}")
    return await session_provider_keys(session).get(name) or ""


async def try_get_secret(session: AsyncSession, name: str) -> tuple[str, ProviderKeyUnavailable | None]:
    """`get_secret`과 같되 쓸 수 없는 키는 빈 값과 오류로 돌려준다.

    여러 제공기관을 한 번에 준비할 때 키 하나 때문에 나머지까지 멈추지 않게 한다. 환경 설정으로 대신하지 않는다.
    """
    try:
        return await get_secret(session, name), None
    except ProviderKeyUnavailable as exc:
        return "", exc


def is_not_loaded(exc: BaseException) -> bool:
    """DB를 아직 읽지 못해 생긴 오류인가. 다시 시도하면 풀릴 수 있다."""
    return isinstance(exc, ProviderKeyUnavailable) and exc.code == PROVIDER_KEYS_NOT_LOADED
