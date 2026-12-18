"""관리자 기준 역할(viewer ⊂ operator ⊂ admin)과 관리 경로 가드(공용 ADR-024).

역할 이름·위계·헤더 해석은 `kortravelcommon.admin_roles`가 정본이다.

- ``viewer``: 조회
- ``operator``: 수집 실행·운영 조작(수집 시작·재시도·중지, 검수 처리, Dagster 일정 조작)
- ``admin``: 설정·provider 키·공개 API 키 쓰기와 삭제·강제 종료 같은 파괴적 작업

역할은 관리 웹(Next.js BFF) 서버가 ``KTC_ADMIN_SESSION_ROLES``(쉼표 구분, 없으면 ``admin``)에서 읽어
``X-KTC-Roles`` 헤더로 넘긴다. 이 헤더는 관리자 proxy 비밀(``X-KTC-Admin-Proxy-Secret``)을 통과한
요청에서만 읽는다. 인증이 필요한 환경(``Settings.auth_required``)에서 헤더가 없거나 비었거나 형식이
틀리면 403이다(fail-closed). 로컬 환경에서 헤더가 없을 때만 기존 단일 관리자처럼 ``admin``이다.
"""

from __future__ import annotations

from typing import Literal

from fastapi import HTTPException, Request, status
from kortravelcommon.admin_roles import (
    ADMIN,
    BASELINE_ROLES,
    OPERATOR,
    VIEWER,
    expand_roles,
    has_role,
    parse_roles_header,
    roles_env_name,
    roles_header_name,
)

from ktc.core.config import Settings

AdminRole = Literal["viewer", "operator", "admin"]

#: BFF 서버가 읽는 세션 역할 환경 변수(`KTC_ADMIN_SESSION_ROLES`).
ROLES_ENV = roles_env_name("KTC_")
#: 신뢰 프록시가 넘기는 역할 헤더(`X-KTC-Roles`, OpenAPI M8.1 형식).
ROLES_HEADER_NAME = roles_header_name("KTC")
_MAX_HEADER_LENGTH = 128

# 로그인 경계(세션이 생기기 전)에서 Next 서버가 쓰는 경로. 역할 없이 proxy 비밀만 요구한다.
ROLE_EXEMPT_PATHS = frozenset({("POST", "/api/v1/admin/auth-events")})


def request_roles(request: Request, settings: Settings) -> tuple[AdminRole, ...]:
    """관리자 proxy를 통과한 요청의 실효 역할(낮은 순). 판정할 수 없으면 403이다."""
    raw = request.headers.get(ROLES_HEADER_NAME)
    if raw is None and not settings.auth_required:
        return BASELINE_ROLES  # type: ignore[return-value]
    try:
        if raw is not None and len(raw) > _MAX_HEADER_LENGTH:
            raise ValueError("역할 헤더가 너무 깁니다")
        granted = parse_roles_header(raw, allowed=BASELINE_ROLES)
    except ValueError:
        granted = frozenset()
    if not granted:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="관리자 역할을 확인할 수 없다.",
        )
    expanded = expand_roles(granted)
    return tuple(role for role in BASELINE_ROLES if role in expanded)  # type: ignore[return-value]


def method_role(method: str) -> AdminRole:
    """관리자 proxy 요청의 기본 등급. 조회 viewer, 삭제 admin, 그 밖의 쓰기 operator."""
    upper = method.upper()
    if upper in {"GET", "HEAD", "OPTIONS"}:
        return VIEWER
    if upper == "DELETE":
        return ADMIN
    return OPERATOR


def enforce_proxy_roles(request: Request, settings: Settings) -> tuple[AdminRole, ...] | None:
    """관리자 proxy 요청에 메서드 기본 등급을 적용한다. 로그인 경계 경로는 건너뛴다."""
    if (request.method.upper(), request.url.path) in ROLE_EXEMPT_PATHS:
        return None
    roles = request_roles(request, settings)
    require_at_least(roles, method_role(request.method))
    request.state.admin_roles = roles
    return roles


def require_at_least(roles: tuple[AdminRole, ...], required: AdminRole) -> None:
    """``roles``가 ``required`` 이상이 아니면 403이다."""
    if not has_role(roles, required):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="이 작업을 할 권한이 없다.",
        )
