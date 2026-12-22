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


def policy(
    settings: Settings, actor: str, session_roles: Iterable[str] = BASELINE_ROLES
) -> ActionAccess:
    """운영 콘솔 역할(`KTC_OPS_USER_ROLES`)과 세션 기준 역할을 함께 만족하는 권한만 준다."""
    granted = frozenset(session_roles)
    roles = settings.KTC_OPS_USER_ROLES.get(actor, [])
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
    return frozenset()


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


async def ops_principal(access: Viewer) -> Principal:
    return Principal(sub=access.actor, scopes=access.scopes)
