"""API 인증(인증 코드) 의존성.

외부 호출을 고려해 REST API를 `X-KTC-Api-Key`(공용 규약 M8.1)와 이미 쓰는 `X-API-Key` 헤더로 보호한다. 단,
로컬 실행(`APP_ENV=local` 등)에서는 인증 코드 없이 동작하도록 우회한다
(`Settings.auth_required` 참조).

인증 정책은 설정에만 의존하므로, 라우터에 `Depends(require_api_key)`를 걸면
버전이 다른 라우터에도 동일하게 재사용할 수 있다.
"""

from __future__ import annotations

import logging
import re
from contextlib import suppress

from fastapi import Depends, HTTPException, Query, Request, Security, status
from fastapi.security import APIKeyHeader
from kortravelcommon.auth import constant_time_equal, peer_in_networks
from kortravelcommon.external_keys.runtime import ApiKeyRejected, Via
from kortravelcommon.ops.request_log import route_template
from kortravelcommon.service_tokens import ServiceTokenRejected, match_service_token
from kortravelcommon.web.callers import note_caller
from sqlalchemy.ext.asyncio import AsyncSession

from ktc.core.admin_roles import (
    ADMIN,
    OPERATOR,
    VIEWER,
    AdminRole,
    enforce_proxy_roles,
    request_roles,
    require_at_least,
)
from ktc.core.config import Settings, get_settings
from ktc.core.database import get_session
from ktc.core.request_actor import request_actor
from ktc.services import public_api_key_service

logger = logging.getLogger(__name__)

API_KEY_HEADER_NAME = "X-API-Key"
KTC_API_KEY_HEADER_NAME = "X-KTC-Api-Key"
API_KEY_QUERY_PARAM = "key"
ADMIN_ACTOR_HEADER_NAME = "X-KTC-Actor"
ADMIN_PROXY_SECRET_HEADER_NAME = "X-KTC-Admin-Proxy-Secret"
#: 관리자 proxy만 보내는 헤더의 접두사(ASGI 헤더 이름은 소문자다). 같은 접두사를 쓰는 `X-KTC-Api-Key`는 누구나 보낸다.
PROXY_HEADER_PREFIX = "x-ktc-"
ADMIN_PROXY_ONLY_PATH = "/api/v1/admin"

# 공개 소비자용 read 키는 현재 공급 계약에 속하는 경로만 통과한다. 새 GET 라우트는
# 여기에 명시적으로 추가하기 전까지 admin으로 남는다(deny-by-default).
READ_SCOPE_EXACT_PATHS = frozenset(
    {
        "/api/v1/destinations",
        "/api/v1/destinations/facets",
        "/api/v1/destinations/export",
        "/api/v1/features/snapshot",
        "/api/v1/features/changes",
        "/api/v1/themes",
        "/api/v1/themes/places",
        "/api/v1/categories",
        "/api/v1/categories/match",
    }
)
READ_SCOPE_PATH_PATTERNS = (
    re.compile(r"^/api/v1/destinations/\d+/detail$"),
    re.compile(r"^/api/v1/themes/video/[^/]+/places$"),
)

# auto_error=False: 키가 없어도 여기서 막지 않고, 로컬 우회 여부를 직접 판단한다.
api_key_header = APIKeyHeader(name=API_KEY_HEADER_NAME, auto_error=False)
ktc_api_key_header = APIKeyHeader(
    name=KTC_API_KEY_HEADER_NAME, scheme_name="KtcApiKeyHeader", auto_error=False
)


#: 외부 키를 받지 않은 까닭과 응답. 여기 없는 까닭은 401이다.
_REJECTIONS: dict[str, tuple[int, str]] = {
    "expired": (401, "만료된 API 인증 코드다."),
    "query": (403, "이 API 인증 코드는 주소에 붙여 쓸 수 없다. X-API-Key 헤더로 보내야 한다."),
    "site": (403, "이 API 인증 코드를 쓸 수 있는 사이트가 아니다."),
    "scope": (403, "이 API에는 admin scope가 필요하다."),
    "limit": (429, "호출 한도를 넘었다. 잠시 후 다시 시도한다."),
    "unavailable": (503, "API 인증 코드를 확인할 수 없다. 잠시 후 다시 시도한다."),
}


def _rejection(rejected: ApiKeyRejected) -> HTTPException:
    code, detail = _REJECTIONS.get(rejected.reason, (401, "유효한 API 인증 코드가 필요하다."))
    headers = {"WWW-Authenticate": API_KEY_HEADER_NAME} if code == 401 else {}
    if rejected.retry_after is not None:
        headers["Retry-After"] = str(rejected.retry_after)
    return HTTPException(status_code=code, detail=detail, headers=headers or None)


def _header_keys(request: Request) -> list[str] | None:
    """헤더로 받은 키. 두 이름이 같은 값이면 한 번 받은 것이고, 다르면 어느 쪽도 믿지 않고 None이다."""
    received = [request.headers.getlist(name) for name in (KTC_API_KEY_HEADER_NAME, API_KEY_HEADER_NAME)]
    # 빈 헤더도 같은 이름으로 두 번 오면 다른 이름이나 주소의 키로 넘어가지 않는다.
    for values in received:
        if len(values) > 1:
            return values
    sent = [values for values in received if any(value.strip() for value in values)]
    if len(sent) == 2 and sent[0] != sent[1]:
        return None
    return sent[0] if sent else []


def _presented(request: Request) -> tuple[Via, list[str] | None]:
    """받은 키. 비어 있지 않은 헤더가 있으면 주소의 키는 보지 않는다. 틀린 헤더를 주소의 키로 대신하지 않는다."""
    if (sent := _header_keys(request)) != []:
        return "header", sent
    values = request.query_params.getlist(API_KEY_QUERY_PARAM)
    return "query", values if any(value.strip() for value in values) else []


async def require_api_key(
    request: Request,
    _key: str | None = Query(default=None, alias=API_KEY_QUERY_PARAM),
    _api_key: str | None = Security(api_key_header),
    _ktc_api_key: str | None = Security(ktc_api_key_header),
    settings: Settings = Depends(get_settings),
    session: AsyncSession = Depends(get_session),
) -> None:
    """비-local 환경에서 유효한 API 키를 요구한다.

    인증된 관리자 proxy와 키 헤더로 온 `API_KEYS`의 키는 admin이다. 외부에 발급한 키와 명시적으로 신뢰한
    CIDR의 무키 요청은 공개 읽기 경로만 쓴다. `_key`와 두 헤더 인자는 OpenAPI에만 쓰고 값은 request에서 읽는다.
    session은 engine을 찾는 데만 쓰며 여기서 DB를 읽지 않는다.
    """
    # 관리자 proxy(BFF) 요청은 로컬에서도 세션 역할의 메서드 기본 등급을 따른다(ADR-024).
    actor = resolve_admin_proxy_actor(request, settings)
    request_actor.set(actor)
    if actor is not None:
        request.state.actor = actor  # 운영 콘솔 요청 로그 actor(T-221)
        enforce_proxy_roles(request, settings)
        return
    # 관리자 proxy 헤더를 보냈는데 인증하지 못했으면 다른 인증으로 넘어가지 않는다.
    if any(
        name.startswith(PROXY_HEADER_PREFIX) and name != KTC_API_KEY_HEADER_NAME.lower()
        for name in request.headers
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="관리자 proxy 인증이 필요하다.",
        )

    if not settings.auth_required:
        return

    if _is_admin_proxy_only_path(request.url.path):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="관리자 proxy 인증이 필요하다.",
        )

    keys = public_api_key_service.session_public_api_keys(session)
    readable = is_read_scope_path(request.method, request.url.path)
    via, values = _presented(request)
    if values is None:
        # 키가 없는 것과 같은 응답이다. 키 없는 요청을 받는 CIDR에서 와도 통과시키지 않는다.
        raise _rejection(keys.reject("missing"))
    if not values:
        # 키 없는 CIDR 우회는 read로만 취급한다. admin이 필요하면 header key를 써야
        # 하며, client IP는 FORWARDED_ALLOW_IPS 설정에 따라 위조될 수 있어 기본 off다.
        if settings.api_trusted_client_bypass_active and _peer_in_cidrs(
            request, settings.api_trusted_client_cidrs
        ):
            if readable:
                return
            raise _rejection(ApiKeyRejected("scope"))
        raise _rejection(keys.reject("missing"))
    if len(values) > 1:
        raise _rejection(keys.reject("duplicate"))

    # `API_KEYS`의 키는 DB가 멈춰도 통한다.
    with suppress(ServiceTokenRejected):
        caller = match_service_token(public_api_key_service.server_keys(settings), values)
        if via == "query":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="query key에는 read scope만 사용할 수 있다.",
            )
        public_api_key_service.SERVER_KEY_USAGE.accepted(caller)
        note_caller(request, caller)
        return

    if not readable:
        # 외부 키는 어떤 값이어도 들어가지 못한다. 아는 키인지에 따라 403과 401만 나눈다.
        raise _rejection(keys.reject("scope" if keys.recognizes(values[0]) else "invalid"))
    try:
        caller = keys.authenticate(
            values[0], via=via, operation=route_template(request.scope),
            site=request.headers.get("origin") or request.headers.get("referer"),
        )
    except ApiKeyRejected as rejected:
        raise _rejection(rejected) from None
    note_caller(request, caller)


def is_read_scope_path(method: str, path: str) -> bool:
    """요청이 명시적으로 공개한 read 공급 표면인지 판정한다."""
    if method.upper() not in {"GET", "HEAD"}:
        return False
    if path in READ_SCOPE_EXACT_PATHS:
        return True
    return any(pattern.fullmatch(path) for pattern in READ_SCOPE_PATH_PATTERNS)


def _is_admin_proxy_only_path(path: str) -> bool:
    return path == ADMIN_PROXY_ONLY_PATH or path.startswith(f"{ADMIN_PROXY_ONLY_PATH}/")


def resolve_admin_proxy_actor(request: Request, settings: Settings) -> str | None:
    """신뢰 proxy에서 주입한 관리자 actor를 검증해 반환한다.

    주의: CIDR(peer IP) 검사는 방어심층(defense-in-depth)일 뿐이다. 운영에서
    FORWARDED_ALLOW_IPS=*이면 `request.client.host`가 X-Forwarded-For로 위조될 수
    있으므로, 관리자 권한의 실질 게이트는 상수시간 비교하는 공유 비밀
    `KTC_ADMIN_PROXY_SECRET`이다(아래). FORWARDED_ALLOW_IPS는 실제 프록시 IP로
    고정하는 것을 권장한다.
    """
    if not _peer_in_cidrs(request, settings.admin_trusted_proxy_cidrs):
        return None
    expected_secret = settings.KTC_ADMIN_PROXY_SECRET.strip()
    if not expected_secret:
        return None
    actual_secret = (request.headers.get(ADMIN_PROXY_SECRET_HEADER_NAME) or "").strip()
    if not actual_secret or not constant_time_equal(actual_secret, expected_secret):
        return None
    actor = (request.headers.get(ADMIN_ACTOR_HEADER_NAME) or "").strip()
    return actor or None


async def require_admin_proxy(
    request: Request,
    settings: Settings = Depends(get_settings),
) -> str:
    """관리자 API가 Next.js BFF에서 온 요청인지 검증한다."""
    actor = resolve_admin_proxy_actor(request, settings)
    if actor is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="관리자 proxy 인증이 필요하다.",
        )
    # 운영 콘솔 요청 로그(`ops_request_log.actor`)가 읽는다(scope state — 미들웨어와 task가 달라도 보인다).
    request.state.actor = actor
    request_actor.set(actor)
    return actor


def require_role(required: AdminRole):
    """관리자 proxy(fail-closed)를 확인한 뒤 세션 역할이 ``required`` 이상인지 본다."""

    async def dependency(
        request: Request,
        _actor: str = Depends(require_admin_proxy),
        settings: Settings = Depends(get_settings),
    ) -> tuple[AdminRole, ...]:
        roles = request_roles(request, settings)
        require_at_least(roles, required)
        return roles

    dependency.__name__ = f"require_{required}_role"
    return dependency


require_viewer_role = require_role(VIEWER)
require_operator_role = require_role(OPERATOR)
require_admin_role = require_role(ADMIN)


async def require_prometheus_access(
    request: Request,
    settings: Settings = Depends(get_settings),
) -> None:
    """내부 Prometheus scrape 또는 전용 key를 허용한다."""
    if not settings.PROMETHEUS_METRICS_ENABLED:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Prometheus 지표가 비활성화되어 있다.",
        )

    expected_key = settings.PROMETHEUS_METRICS_API_KEY.strip()
    if expected_key:
        values = _header_keys(request)
        provided_key = values[0].strip() if values and len(values) == 1 else ""
        if provided_key and constant_time_equal(provided_key, expected_key):
            return
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Prometheus scrape 인증이 필요하다.",
        )

    # uvicorn의 proxy header 신뢰 설정이 넓으면 X-Forwarded-For가 request.client를
    # 덮어쓸 수 있다. key 없는 경로에서는 forwarded header 자체를 거부해 loopback/CIDR
    # 우회를 막는다. 프록시 뒤 scrape가 필요하면 전용 key 경로를 사용한다.
    if request.headers.get("x-forwarded-for") or request.headers.get("x-real-ip"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="forwarded peer는 Prometheus 전용 key가 필요하다.",
        )
    if _peer_in_cidrs(request, settings.prometheus_metrics_allowed_cidrs):
        return
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="허용된 Prometheus peer가 아니다.",
    )


def _peer_in_cidrs(request: Request, cidrs: list[str]) -> bool:
    peer = request.client.host if request.client is not None else None
    return peer_in_networks(peer, cidrs, on_invalid_cidr=_warn_invalid_cidr)


def _warn_invalid_cidr(raw: str) -> None:
    logger.warning("잘못된 CIDR 설정을 무시한다: %s", raw)
