"""BFF가 인증한 사용자와 실시간 티켓에 같은 서버 정책을 적용한다."""

from hashlib import sha256
from typing import Annotated

from fastapi import Depends, HTTPException
from kortravelcommon.ops.action_handler import ActionAccess
from kortravelcommon.ops.dagster_actions import DAGSTER_TARGETS
from kortravelcommon.ops.failure_actions import FAILURE_TARGETS
from kortravelcommon.ops.live import Principal, can_read_audit

from ktc.core.config import Settings, get_settings
from ktc.core.security import require_admin_proxy


def policy(settings: Settings, actor: str) -> ActionAccess:
    roles = settings.KTC_OPS_USER_ROLES.get(actor, [])
    if not actor or actor == "*" or actor != actor.strip() or "viewer" not in roles:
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
    return ActionAccess(actor, frozenset(scopes), frozenset(actions))


def ticket_scopes(settings: Settings, subject: str) -> frozenset[str]:
    # frontend/src/lib/ops-live.ts의 opaqueSubject와 동일하다. 원문 사용자명은 받지 않는다.
    for actor in settings.KTC_OPS_USER_ROLES:
        if sha256(f"concierge-admin:{actor}".encode()).hexdigest()[:24] == subject:
            return policy(settings, actor).scopes
    return frozenset()


async def action_access(
    actor: Annotated[str, Depends(require_admin_proxy)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> ActionAccess:
    return policy(settings, actor)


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
