"""BFF가 인증한 사용자와 실시간 티켓에 같은 서버 정책을 적용한다."""

from collections.abc import Iterable
from hashlib import sha256
from typing import Annotated

from fastapi import Depends, HTTPException, Request
from kortravelcommon.admin_roles import ADMIN, BASELINE_ROLES, OPERATOR, VIEWER, has_role
from kortravelcommon.ops.action_handler import ActionAccess
from kortravelcommon.ops.actions import DEFAULT_ACTION_TIERS
from kortravelcommon.ops.dagster_actions import DAGSTER_TARGETS
from kortravelcommon.ops.failure_actions import FAILURE_TARGETS
from kortravelcommon.ops.live import Principal, can_read_audit

from ktc.core.admin_roles import request_roles
from ktc.core.config import Settings, get_settings
from ktc.core.security import require_admin_proxy

#: 공용 동작 등급 3 이상(실행 강제 종료 등)은 파괴적 작업이라 기준 역할 admin만 쓴다(ADR-024).
DESTRUCTIVE_ACTION_TIER = 3
#: 설정에 이름이 없는 계정의 운영 콘솔 역할. 관리 화면에서 만든 계정은 여기에 속한다(ADR-56).
_VIEWER_ROLES = ["viewer"]
_OPERATOR_ROLES = ["viewer", "log_reader", "metrics_reader", "failure_operator", "destructive_admin"]
_ALL_SCOPES = frozenset({"ops:read", "ops:logs", "ops:metrics"})


def policy(
    settings: Settings, actor: str, session_roles: Iterable[str] = BASELINE_ROLES
) -> ActionAccess:
    """운영 콘솔 역할과 계정의 기준 역할을 함께 만족하는 권한만 준다.

    `KTC_OPS_USER_ROLES`가 비면 아무도 쓰지 못한다. 이름을 적은 계정은 적은 역할을, 적지 않은 계정은 기준 역할에
    맞는 역할을 받는다.
    """
    granted = frozenset(session_roles)
    configured = settings.KTC_OPS_USER_ROLES
    unlisted = _OPERATOR_ROLES if has_role(granted, OPERATOR) else _VIEWER_ROLES
    roles = configured.get(actor, unlisted) if configured else []
    if (
        not actor or actor == "*" or actor != actor.strip() or "viewer" not in roles
        or not has_role(granted, VIEWER)
    ):
        return ActionAccess(actor, frozenset(), frozenset())
    scopes = {"ops:read"}
    actions: set[str] = set()
    if "log_reader" in roles:
        scopes.add("ops:logs")
    if "metrics_reader" in roles:
        scopes.add("ops:metrics")
    if "failure_operator" in roles:
        actions.update(FAILURE_TARGETS)
    if "destructive_admin" in roles:
        actions.update(DAGSTER_TARGETS)
    if not has_role(granted, OPERATOR):
        actions.clear()
    elif not has_role(granted, ADMIN):
        actions = {
            name for name in actions
            if DEFAULT_ACTION_TIERS.get(name, DESTRUCTIVE_ACTION_TIER) < DESTRUCTIVE_ACTION_TIER
        }
    return ActionAccess(actor, frozenset(scopes), frozenset(actions))


def ticket_scopes(settings: Settings, subject: str) -> frozenset[str]:
    # frontend/src/lib/ops-live.ts의 opaqueSubject와 동일하다. 원문 사용자명은 받지 않는다.
    for actor in settings.KTC_OPS_USER_ROLES:
        if sha256(f"concierge-admin:{actor}".encode()).hexdigest()[:24] == subject:
            return policy(settings, actor).scopes
    # 적지 않은 계정의 범위는 BFF가 서명하기 직전에 `/live/session`에서 받아 ticket에 넣은 것이다.
    return _ALL_SCOPES if settings.KTC_OPS_USER_ROLES else frozenset()


async def action_access(
    request: Request,
    actor: Annotated[str, Depends(require_admin_proxy)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> ActionAccess:
    return policy(settings, actor, request_roles(request, settings))


async def require_viewer(access: Annotated[ActionAccess, Depends(action_access)]) -> ActionAccess:
    if "ops:read" not in access.scopes:
        raise HTTPException(403, detail="운영 콘솔 조회 권한이 필요합니다.")
    return access


Viewer = Annotated[ActionAccess, Depends(require_viewer)]


async def require_logs(access: Viewer) -> None:
    if not can_read_audit(access.scopes):
        raise HTTPException(403, detail="운영 로그 조회 권한이 필요합니다.")


#: `record_scope`가 관리자에게 주는 값. 계정 이름으로 쓸 수 없는 글자다.
ALL_RECORDS = "*"


async def record_scope(
    request: Request, access: Viewer, settings: Annotated[Settings, Depends(get_settings)]
) -> str:
    """누가 한 일인지 볼 수 있는 범위. 관리자는 모든 계정, 나머지는 자기 계정이다."""
    return ALL_RECORDS if has_role(request_roles(request, settings), ADMIN) else access.actor


async def ops_principal(access: Viewer) -> Principal:
    return Principal(sub=access.actor, scopes=access.scopes)
