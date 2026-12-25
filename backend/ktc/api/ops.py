"""공용 운영 콘솔 `{ops}` = `/api/v1/admin/ops` — 실시간 채널·Dagster 브리지·capabilities(T-221 PR 2).

정본: kor-travel-common `docs/architecture/ops-console.md` §4.1(경로)·§5(WS)·§6.1(브리지)·§13.2(concierge),
ADR-022. 프리미티브는 common `kortravelcommon.ops.live`·`dagster_bridge`가 갖고, 여기는 concierge 몫만 둔다.

- **인증**: REST(`capabilities`·`live/events` polling 대체)는 BFF 인증과 사용자별 서버 정책을 모두 확인한다.
  WS `live`는 쿠키·proxy 비밀이 아니라 BFF가 발급한 30초 1회용 ticket(`Sec-WebSocket-Protocol`)과 서버 `Origin`
  허용 목록으로만 연다. 브라우저가 API origin에 직접 붙는다(설계 Q1). ticket은 API가 발급하지 않는다(세션이 BFF에 있다).
- **ticket 키**: BFF와 API가 전용 비밀 `KT_OPS_LIVE_TICKET_SECRET`을 공유한다(32바이트 이상, 설계 §5.2·§13.2).
  관리자 proxy 비밀은 별도 값이다.
  쉼표로 여럿을 주면 첫째로 서명하고 모두로 검증한다(교체). 비밀이 짧거나 허용 origin이 없으면 실시간 채널을
  열지 않는다(capability에서 `live`가 빠진다).
- **topic**: 실제로 내는 것만 등록한다 — `dagster.run`·`dagster.step`(브리지), `log.tail`(`ops_log`),
  `x.concierge.crawl_run`(작업 큐 상태, `crawl_runs` trigger — migration 0034).
- **브리지**: 공용 Dagster webserver에서 concierge code location만 읽는다. API 프로세스 하나라 leader도 그 프로세스다.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time
from collections.abc import AsyncIterator
from typing import Any
from urllib.parse import urlsplit

import httpx
from fastapi import APIRouter
from fastapi.responses import JSONResponse
from kortravelcommon.ops.alert_delivery import (
    ClaimedAlert,
    TelegramAlerter,
    claim_alerts,
    finish_alert,
)
from kortravelcommon.ops.capabilities import build_ops_capabilities
from kortravelcommon.ops.collection_console import CollectionConsole
from kortravelcommon.ops.dagster_bridge import BridgeRun, DagsterBridge, DagsterGraphQL
from kortravelcommon.ops.events import read_live_position
from kortravelcommon.ops.failure_processor import DeliveryResult, process_alerts
from kortravelcommon.ops.failure_store import record_run_finished
from kortravelcommon.ops.live import (
    DEFAULT_TOPICS,
    LiveHub,
    app_topic,
    build_live_router,
)
from kortravelcommon.ops.request_id import current_request_id
from kortravelcommon.origins import normalize_origin
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine, create_async_engine
from sqlalchemy.pool import NullPool

from ktc.api.ops_access import Viewer, ops_principal, ticket_scopes
from ktc.api.ops_actions import ACTION_TARGETS, REPOSITORY, build_actions_router, dagster_graphql
from ktc.api.ops_collections import build_collections_router, build_console
from ktc.api.ops_dagster import build_dagster_router
from ktc.api.ops_reads import build_reads_router
from ktc.api.ops_resources import build_resource_reader, build_resources_router
from ktc.core import ops_console
from ktc.core.config import Settings

OPS_PREFIX = "/api/v1/admin/ops"
AUDIENCE = "concierge-ops-live"

CRAWL_RUN_TOPIC = app_topic(
    ops_console.APP_NAME, "crawl_run", durable=True, filter_keys=("job_type", "state", "lane")
)
# `action`(운영 동작)은 등록하지 않는다. 실시간 채널은 권한 범위만 보고 계정으로 거르지 않아 다른 계정의 동작이 보이고,
# 구독하는 화면도 없다(ADR-56).
_PRODUCED = ("dagster.run", "dagster.step", "failure.signature", "log.tail")
TOPICS = (*(spec for spec in DEFAULT_TOPICS if spec.name in _PRODUCED), CRAWL_RUN_TOPIC)

_log = logging.getLogger("ktc.ops")


MIN_TICKET_KEY_BYTES = 32


def ticket_keys(settings: Settings) -> tuple[bytes, ...]:
    """검증 키 목록(첫째가 BFF의 서명 키). 하나라도 32바이트 미만이면 빈 목록 — 실시간 채널을 열지 않는다."""
    keys = tuple(
        part.strip().encode("utf-8")
        for part in settings.KT_OPS_LIVE_TICKET_SECRET.split(",")
        if part.strip()
    )
    proxy = settings.KTC_ADMIN_PROXY_SECRET.strip().encode("utf-8")
    if (
        not keys
        or any(len(key) < MIN_TICKET_KEY_BYTES for key in keys)
        # `.env.example` 자리표시자(`<…>`)를 그대로 복사한 배포는 공개된 값으로 서명하게 된다.
        or any(key.startswith(b"<") for key in keys)
        # 관리자 proxy 비밀과 같은 값이면 키 분리가 무너진다(ticket은 브라우저에 보인다).
        or (proxy and proxy in keys)
    ):
        return ()
    return keys


def allowed_origins(settings: Settings) -> frozenset[str]:
    allow_http = settings.is_local_env
    kept: set[str] = set()
    for raw in settings.KT_OPS_LIVE_ALLOWED_ORIGINS.split(","):
        if not raw.strip():
            continue
        origin = normalize_origin(raw, http="allow" if allow_http else "deny")
        # 요청 Origin은 문자열로 대조한다. IPv6 압축으로 기존과 다른 표기를 허용하지 않는다.
        if origin and "[" in origin:
            configured_host = urlsplit(raw.strip(" ")).hostname
            origin = origin.replace(f"[{urlsplit(origin).hostname}]", f"[{configured_host}]")
        if origin is None:
            _log.warning("운영 콘솔 실시간 채널 허용 origin 하나를 버렸다(형식·scheme 불가)")
        else:
            kept.add(origin)
    return frozenset(kept)


def live_enabled(settings: Settings) -> bool:
    return (
        settings.KTC_OPS_TELEMETRY_ENABLED
        and bool(ticket_keys(settings))
        and bool(allowed_origins(settings))
    )


def _engine(settings: Settings, **kwargs: Any) -> AsyncEngine:
    return create_async_engine(
        settings.DATABASE_URL,
        pool_pre_ping=True,
        hide_parameters=True,
        connect_args={
            "timeout": 5,
            "command_timeout": 30,
            "server_settings": {"statement_timeout": "30000"},
        },
        **kwargs,
    )


class OpsRuntime:
    """프로세스당 하나: 원장 tailer를 가진 `LiveHub`와 Dagster 브리지. 엔진은 업무 pool과 따로다."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.live = live_enabled(settings)
        self.engine = _engine(settings, pool_size=2, max_overflow=2, pool_timeout=5)
        # 실시간 채널이 꺼져 있으면 hub를 만들지 않는다(쓰지 않는 키를 가진 객체를 남기지 않는다).
        self.hub: LiveHub | None = (
            LiveHub(
                self.engine,
                ops_console.SCHEMA,
                audience=AUDIENCE,
                ticket_keys=list(ticket_keys(settings)),
                allowed_origins=allowed_origins(settings),
                topics=TOPICS,
                subject_scopes=lambda sub: ticket_scopes(settings, sub),
            )
            if self.live
            else None
        )
        # local·test·e2e에서는 돌리지 않는다 — 같은 장비의 공용 Dagster를 읽어 시험 DB 원장에 실제 run을 쓰지 않게.
        self.bridge_enabled = (
            settings.KTC_OPS_TELEMETRY_ENABLED
            and settings.KTC_OPS_DAGSTER_BRIDGE_ENABLED
            and not settings.is_local_env
        )
        self.collections: CollectionConsole | None = None  # `build_router`가 채운다.
        self._warm_task: asyncio.Task[None] | None = None
        self._bridge: DagsterBridge | None = None
        self._stop = asyncio.Event()
        self._bridge_task: asyncio.Task[None] | None = None
        self._alert_task: asyncio.Task[None] | None = None
        self._alerter: TelegramAlerter | None = None
        self._leader_engine: AsyncEngine | None = None
        self._http: httpx.AsyncClient | None = None
        self.dagster_http = httpx.AsyncClient(timeout=10, trust_env=False)

    async def start(self) -> None:
        if not self.bridge_enabled:
            return
        if self.collections is not None:
            # 첫 수집 화면이 Dagster를 읽는 동안 기다리지 않게 미리 읽는다. 끝나기를 기다리지 않고, 실패해도 뜬다.
            self._warm_task = asyncio.create_task(self.collections.warm(), name="ktc-ops-warm")
        base = self.settings.KTC_DAGSTER_URL.rstrip("/")
        # 2~5초 polling이라 호출 로그에 남기지 않는다(하루 수만 행의 잡음 — 실패는 `dependency`·경고 로그로 본다).
        # `bounded_request`는 hook·감싼 transport가 아닌 평범한 client를 쓴다.
        self._http = httpx.AsyncClient(timeout=10, trust_env=False)
        # leader 잠금은 세션 advisory lock이라 pool로 돌아가지 않는 전용 연결(NullPool)이어야 한다(§6.1).
        self._leader_engine = _engine(self.settings, poolclass=NullPool)
        try:
            self._alerter = TelegramAlerter(
                self._http,
                app=self.settings.KT_OPS_APP,
                bot_key=self.settings.KT_OPS_TELEGRAM_BOT_TOKEN.get_secret_value(),
                chat_id=self.settings.KT_OPS_TELEGRAM_CHAT_ID.get_secret_value(),
            )
        except ValueError:
            _log.error("운영 경보 설정 형식이 올바르지 않습니다.")
        self._bridge = bridge = DagsterBridge(
            engine=self.engine,
            leader_engine=self._leader_engine,
            cfg=ops_console.LEDGER,
            graphql=DagsterGraphQL(self._http, base + "/graphql"),
            code_locations=[self.settings.KTC_DAGSTER_LOCATION],
            repositories={self.settings.KTC_DAGSTER_LOCATION: REPOSITORY},
            on_run_finished=self._record_run_finished,
            failure_app_prefixes=("ktc",),
            hub=self.hub,
            leader_id=f"concierge-api-{time.monotonic_ns() % 10**9}",
        )
        self._bridge_task = asyncio.create_task(bridge.run(self._stop), name="ktc-ops-bridge")
        if self._alerter is not None and self._alerter.enabled:
            self._alert_task = asyncio.create_task(self._deliver_alerts(self._alerter), name="ktc-ops-alerts")

    async def _record_run_finished(self, conn: AsyncConnection, run: BridgeRun) -> None:
        if run.location != self.settings.KTC_DAGSTER_LOCATION:
            return
        details = run.terminal_details
        await record_run_finished(
            conn, ops_console.LEDGER, run,
            failure=details.failure if details else None,
            trigger_kind=details.trigger_kind if details else "manual",
            trigger_name=details.trigger_name if details else None,
            alerts_enabled=self._alerter is not None and self._alerter.enabled,
        )

    async def _deliver_alerts(self, alerter: TelegramAlerter) -> None:
        async def claim(conn: AsyncConnection) -> list[ClaimedAlert]:
            return await claim_alerts(conn, ops_console.LEDGER)

        async def finish(conn: AsyncConnection, alert: ClaimedAlert, result: DeliveryResult) -> bool:
            return await finish_alert(conn, ops_console.LEDGER, alert, error_code=result.error)

        while not self._stop.is_set():
            try:
                await process_alerts(
                    self.engine, claim, alerter.send, finish, stopping=self._stop.is_set,
                )
            except Exception as exc:  # noqa: BLE001 - 실패한 예약은 lease 뒤 다시 처리한다
                _log.warning("운영 경보 전달 주기 실패(%s)", type(exc).__name__)
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self._stop.wait(), timeout=5)

    async def stop(self) -> None:
        self._stop.set()
        if self._warm_task is not None:
            self._warm_task.cancel()
            await asyncio.gather(self._warm_task, return_exceptions=True)
        if self._alert_task is not None:
            self._alert_task.cancel()
            await asyncio.gather(self._alert_task, return_exceptions=True)
        if self._bridge_task is not None:
            try:
                await asyncio.wait_for(self._bridge_task, timeout=5)
            except (TimeoutError, Exception):  # noqa: BLE001 - 종료는 계속한다
                # 취소되면 `run()`이 `step_down()`에 닿지 못한다 — leader 연결(세션 advisory lock)을 직접 놓는다.
                if self._bridge is not None:
                    with contextlib.suppress(Exception):
                        await asyncio.wait_for(self._bridge.step_down(), timeout=2)
        if self.hub is not None:
            with contextlib.suppress(Exception):
                await asyncio.wait_for(self.hub.shutdown(), timeout=5)
        if self._http is not None:
            await self._http.aclose()
        if self._leader_engine is not None:
            await self._leader_engine.dispose()
        await self.dagster_http.aclose()
        await self.engine.dispose()


def build_router(runtime: OpsRuntime) -> APIRouter:
    router = APIRouter(prefix=OPS_PREFIX, tags=["ops"])

    @router.get("/capabilities")
    async def capabilities(access: Viewer) -> JSONResponse:
        started = time.monotonic()
        rid = current_request_id() or "-"
        meta: dict[str, Any] = {"request_id": rid}
        if runtime.hub is not None:
            # 목록 무효화용 시작점이다. log.tail은 시스템 로그 첫 목록의 위치에서 재개한다.
            try:
                async with runtime.engine.connect() as conn:
                    meta["live_cursor"], meta["ledger_id"] = await read_live_position(conn, ops_console.SCHEMA)
            except Exception as exc:  # noqa: BLE001 - 원장 조회 실패는 capability 응답을 막지 않는다
                _log.warning("운영 콘솔 live_cursor 조회 실패(%s)", type(exc).__name__)
        return JSONResponse(
            {
                "data": build_ops_capabilities(
                    access,
                    capabilities=("logs", "calls", "dagster", "collections", "failures", "resources", "live"),
                    topics=TOPICS,
                    actions=sorted(ACTION_TARGETS),
                    live_enabled=runtime.live,
                ).model_dump(),
                "meta": {**meta, "duration_ms": int((time.monotonic() - started) * 1000)},
            },
            headers={"Cache-Control": "no-store"},
        )

    router.include_router(build_dagster_router(runtime.settings, runtime.dagster_http))
    router.include_router(build_reads_router(runtime.engine, runtime.settings.KTC_ADMIN_PROXY_SECRET))
    graphql = dagster_graphql(runtime.dagster_http, runtime.settings)
    router.include_router(build_actions_router(runtime.engine, graphql, runtime.settings))
    resources = build_resource_reader(runtime.engine, runtime.settings)
    router.include_router(build_resources_router(resources))
    runtime.collections = build_console(runtime.engine, graphql, resources, runtime.settings)
    router.include_router(build_collections_router(runtime.collections))
    if runtime.hub is not None:
        @router.get("/live/session", include_in_schema=False)
        async def live_session(access: Viewer) -> JSONResponse:
            # BFF의 서명 직전 전용 조회다. 사용자명이나 인증 비밀은 내려보내지 않는다.
            return JSONResponse({"scopes": sorted(access.scopes)}, headers={"Cache-Control": "no-store"})

        router.include_router(
            build_live_router(runtime.hub, authenticate=ops_principal, issue_tickets=False)
        )
    return router


@contextlib.asynccontextmanager
async def ops_lifespan(runtime: OpsRuntime) -> AsyncIterator[None]:
    await runtime.start()
    try:
        yield
    finally:
        await runtime.stop()
