"""기존 원장과 Concierge의 코드 위치·수집 작업 정책을 Common 실행기에 연결한다."""

from hmac import digest
from secrets import token_bytes

import httpx
from fastapi import APIRouter
from kortravelcommon.dagster_ops import GraphQL
from kortravelcommon.http import bounded_request
from kortravelcommon.ops.action_handler import (
    ActionAccess,
    ActionDecision,
    build_action_router,
)
from kortravelcommon.ops.action_store import ActionStore
from kortravelcommon.ops.dagster_actions import (
    DAGSTER_TARGETS,
    DagsterActions,
    validate_dagster_action,
)
from kortravelcommon.ops.failure_actions import (
    FAILURE_TARGETS,
    execute_failure_action,
    validate_failure_action,
)
from kortravelcommon.ops.models import OpsActionRequest
from sqlalchemy.ext.asyncio import AsyncEngine

from ktc.api.ops_access import action_access
from ktc.core import ops_console
from ktc.core.config import Settings

REPOSITORY = "__repository__"
ACTION_TARGETS = {**DAGSTER_TARGETS, **FAILURE_TARGETS}


def controls(settings: Settings) -> DagsterActions:
    # 수집 행 claim은 작업 큐 소유다. 태그가 유실된 실행도 전체 재실행할 수 없다.
    return DagsterActions(
        location=settings.KTC_DAGSTER_LOCATION,
        repository=REPOSITORY,
        app_state_tags=frozenset({"concierge/crawl_run_id", "concierge/dispatch_sensor"}),
        app_state_jobs=frozenset({"concierge_interactive", "concierge_batch"}),
    )


def _validate(req: OpsActionRequest) -> str | None:
    target = req.target.id
    if not target or len(target) > 256 or target != target.strip() or not target.isprintable():
        return "BAD_TARGET"
    if req.action in FAILURE_TARGETS:
        return validate_failure_action(req)
    return validate_dagster_action(req)


def dagster_graphql(client: httpx.AsyncClient, settings: Settings) -> GraphQL:
    """Dagster 응답 본문 전체(`data`와 `errors`)를 돌려주는 공용 함수."""

    async def graphql(document, variables):
        operation = document.split()[1].split("(")[0]
        sink = ops_console.dagster_sink()
        response = await bounded_request(
            client, "POST", settings.KTC_DAGSTER_URL.rstrip("/") + "/graphql",
            json={"query": document, "operationName": operation, "variables": variables},
            sink=sink, call_target="dagster" if sink is not None else None,
            call_operation=operation if sink is not None else None,
        )
        response.raise_for_status()
        return response.json()

    return graphql


def build_actions_router(engine: AsyncEngine, graphql: GraphQL, settings: Settings) -> APIRouter:
    secret = settings.KTC_ADMIN_PROXY_SECRET.strip()
    key = digest(secret.encode(), b"concierge-ops-action-fingerprint", "sha256") if secret else token_bytes(32)
    store = ActionStore(engine, ops_console.LEDGER, fingerprint_key=key)
    dagster = controls(settings)

    async def execute(caller: ActionAccess, req: OpsActionRequest) -> ActionDecision:
        if req.action in FAILURE_TARGETS:
            return await execute_failure_action(engine, ops_console.LEDGER, caller, req)
        return await dagster.execute(graphql, caller, req)

    async def observe(record):
        return await dagster.observe(graphql, record)

    return build_action_router(
        store, authenticate=action_access, targets=ACTION_TARGETS,
        execute=execute, validate=_validate, observe=observe, retryable=frozenset({"run.reexecute"}),
    )
