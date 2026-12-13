"""공용 운영 콘솔(common ops console) 관측 기록 배선 — T-221.

정본: kor-travel-common `docs/architecture/ops-console.md` §9(요청 ID·저장 레코드·호출 로그)·§11(보존)·
§13.2(concierge 채택 메모), ADR-023. 표와 권한은 migration `20261212_0033`(common DDL 생성기)이 만든다.

- 아웃바운드 호출(`ops_call_log`): `http_client()`가 만든 httpx client는 transport가 호출마다(응답 없는
  실패 포함) common `build_call_record` 모양의 기록을 손실 허용 큐(`call_sink`)에 넣는다. target은 요청
  host에서 정한다(한 client가 여러 원천을 부른다). Gemini·DeepSeek는 동기 `requests`라 `recorded_post`가
  같은 모양을 낸다. Dagster GraphQL은 `bounded_request(sink=)`(hook 금지, Q7 A안).
- 인바운드 요청(`ops_request_log`): common `RequestLogMiddleware` → `request_sink`.
- system 로그(`ops_log` + 원장 `log.tail`): common `OpsLogHandler`(기본 `WARNING` 이상).
- 프로세스가 둘이다: API(`api_lifespan`)와 Dagster run worker(`run_telemetry` — run 하나 = 프로세스 하나,
  op 실행 동안만 sink를 연다). 큐는 프로세스마다 하나이고 writer는 `_engine`(그 프로세스가 연 engine)을 쓴다.
- 보존: API의 주기 loop가 common `purge_older_than`·`purge_ledger`를 부른다(설계 §11은 앱 정비 Dagster job을
  권하지만, concierge 정비 job은 sensor가 띄우는 도메인 작업이라 PinVi처럼 API loop에 둔다 — API는 단일 프로세스).
  DB 역할이 하나(소유자 = runtime)라 보존 함수를 따로 열지 않는다(§13.2).

본문(프롬프트·자막·응답)은 저장하지 않는다. URL·로그 message·detail은 common 가림 규칙이 저장 전에 지운다.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import hmac
import logging
import os
import re
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from datetime import timedelta
from typing import Any
from urllib.parse import urlsplit

import httpx
import requests
from kortravelcommon.ops.calllog import (
    QueueCallSink,
    bind_call_context,
    build_call_record,
)
from kortravelcommon.ops.events import LedgerConfig, ledger_upgrade_sql, purge_ledger
from kortravelcommon.ops.failure_store import failure_store_upgrade_sql
from kortravelcommon.ops.log_handler import OpsLogHandler, ops_log_writer
from kortravelcommon.ops.purge import purge_older_than
from kortravelcommon.ops.request_log import request_log_writer
from kortravelcommon.ops.store import call_log_writer, store_upgrade_sql
from prometheus_client import Counter
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine, create_async_engine

from ktc.core.config import get_settings

APP_NAME = "concierge"
SCHEMA = "ops_console"
# 원장·브리지 advisory 키의 앱 네임스페이스(int4). 0x4B544343 = 'KTCC'. migration 0033과 같은 값(시험이 대조).
NAMESPACE_KEY = 1263813443
LEDGER = LedgerConfig(namespace_key=NAMESPACE_KEY, schema=SCHEMA)

# 표: (시각 열, 보존) — common 설계 §11 기본값. 원장(`ops_event`)은 seq 기준 24시간(`purge_ledger`).
RETENTION: dict[str, tuple[str, timedelta]] = {
    "ops_log": ("at", timedelta(days=14)),
    "ops_request_log": ("at", timedelta(days=7)),
    "ops_call_log": ("started_at", timedelta(days=30)),
    "ops_action": ("created_at", timedelta(days=400)),
    "ops_failure_occurrence": ("at", timedelta(days=90)),
    "ops_alert_delivery": ("created_at", timedelta(days=90)),
    "ops_failure_signature": ("last_seen_at", timedelta(days=180)),
    "ops_run_summary": ("recorded_at", timedelta(days=90)),
}
LEDGER_KEEP = timedelta(hours=24)

# 요청 host → 호출 로그 target. 모르는 host는 host 그대로(키·경로는 담지 않는다).
_HOST_TARGETS: tuple[tuple[str, str], ...] = (
    ("youtube.googleapis.com", "youtube"),
    ("www.googleapis.com", "youtube"),
    ("generativelanguage.googleapis.com", "gemini"),
    ("places.googleapis.com", "google-places"),
    ("api.deepseek.com", "deepseek"),
    ("dapi.kakao.com", "kakao"),
    ("openapi.naver.com", "naver"),
    ("naveropenapi.apigw.ntruss.com", "ncp"),
    ("maps.apigw.ntruss.com", "ncp"),
    ("api.vworld.kr", "vworld"),
)

_log = logging.getLogger("ktc.ops_console")

TELEMETRY_RECORDS = Counter(
    "ktc_ops_telemetry_records",
    "운영 콘솔 관측 기록 수(sink별 written/dropped)",
    ("sink", "outcome"),
)

# 이 프로세스가 기록을 쓰는 engine(API: 앱 engine, run worker: run_telemetry가 연 작은 engine).
_engine: AsyncEngine | None = None


def enabled() -> bool:
    return bool(get_settings().KTC_OPS_TELEMETRY_ENABLED)


class MeteredQueueSink(QueueCallSink):
    """common `QueueCallSink` + 버린 수·쓴 수 Prometheus 지표(§9.4 "버린 수를 지표로")."""

    def __init__(
        self,
        name: str,
        writer: Callable[[list[dict[str, Any]]], Awaitable[None]],
        **kwargs: Any,
    ) -> None:
        super().__init__(writer, **kwargs)
        self.name = name
        self._published_dropped = 0
        self._published_written = 0

    async def close(self) -> None:
        """남은 기록을 비우고 멈춘다. 다른 이벤트 루프에서 시작한 task는 기다리지 않는다."""
        try:
            current: asyncio.AbstractEventLoop | None = asyncio.get_running_loop()
        except RuntimeError:
            current = None
        if self._loop is not None and self._loop is not current:
            self._task = None
        await self.stop()
        self.publish_metrics()

    async def flush(self) -> None:
        try:
            await super().flush()
        finally:
            self.publish_metrics()

    def publish_metrics(self) -> None:
        dropped, written = self.dropped, self.written
        if dropped > self._published_dropped:
            TELEMETRY_RECORDS.labels(sink=self.name, outcome="dropped").inc(
                dropped - self._published_dropped
            )
            self._published_dropped = dropped
        if written > self._published_written:
            TELEMETRY_RECORDS.labels(sink=self.name, outcome="written").inc(
                written - self._published_written
            )
            self._published_written = written


def _require_engine() -> AsyncEngine:
    if _engine is None:
        raise RuntimeError("ops console 기록 engine이 없다")
    return _engine


async def _write_calls(records: list[dict[str, Any]]) -> None:
    await call_log_writer(_require_engine(), LEDGER)(records)


async def _write_requests(records: list[dict[str, Any]]) -> None:
    await request_log_writer(_require_engine(), LEDGER)(records)


async def _write_logs(records: list[dict[str, Any]]) -> None:
    await ops_log_writer(_require_engine(), LEDGER)(records)


# SQLAlchemy 오류 문장의 bind 값 덩어리(`[parameters: (...)]`). engine은 `hide_parameters=True`이지만 다른 engine
# (시험·도구)의 예외가 섞여도 값이 `ops_log`에 남지 않게 한 번 더 지운다. common 가림 규칙은 이 모양을 잡지 않는다.
_SQL_PARAMETERS = re.compile(
    # 닫는 `]`에 기대지 않는다(값 안의 `]`·2 KiB 자름) — 다음 SQLAlchemy 안내 줄이나 문장 끝까지 지운다.
    r"\[parameters: .*?(?=\(Background on this error|\Z)", re.DOTALL
)


class ConciergeOpsLogHandler(OpsLogHandler):
    """common `OpsLogHandler` + SQLAlchemy bind 값 제거."""

    def build_record(self, record: logging.LogRecord) -> dict[str, Any]:
        built = super().build_record(record)
        built["message"] = _SQL_PARAMETERS.sub("[parameters: [REDACTED]]\n", built["message"])
        return built


call_sink = MeteredQueueSink("call", _write_calls)
request_sink = MeteredQueueSink("request", _write_requests)
log_handler = ConciergeOpsLogHandler(level=logging.WARNING)


# --- 아웃바운드 호출 -----------------------------------------------------------------------


def target_for(url: Any) -> str:
    """요청 URL의 host → 호출 로그 target(분류 이름). 키·경로·query는 담지 않는다."""
    try:
        host = (urlsplit(str(url)).hostname or "").lower()
    except ValueError:
        return "unknown"
    if not host:
        return "unknown"
    for suffix, name in _HOST_TARGETS:
        if host == suffix or host.endswith("." + suffix):
            return name
    geo = (get_settings().KOR_TRAVEL_GEO_V2_BASE_URL or "").strip()
    if geo:
        try:
            if (urlsplit(geo).hostname or "").lower() == host:
                return "kor-travel-geo"
        except ValueError:
            pass
    rustfs = (get_settings().RUSTFS_ENDPOINT or "").strip()
    if rustfs:
        try:
            if (urlsplit(rustfs).hostname or "").lower() == host:
                return "rustfs"
        except ValueError:
            pass
    return host[:200]


def submit_call(record: dict[str, Any]) -> None:
    """기록 하나를 큐에 넣는다. 막지 않고 실패를 올리지 않는다(관측 때문에 업무 호출이 실패하지 않는다)."""
    if _engine is None or not enabled():
        # sink를 연 프로세스(API·run worker 안의 op)만 기록한다 — MCP·CLI·sensor는 큐에 쌓지 않는다.
        return
    try:
        call_sink.submit(record)
    except Exception:  # noqa: BLE001 - 관측 실패 격리
        _log.debug("호출 기록 제출 실패", exc_info=True)


class CallLogTransport(httpx.AsyncBaseTransport):
    """호출마다(응답 없는 실패 포함) `ops_call_log` 기록을 내는 비동기 transport 래퍼.

    common `AsyncCallLogTransport`와 같은 기록 모양이되 target을 요청 host에서 정한다 — concierge는 한
    client로 YouTube·장소 검색·지오코딩을 함께 부른다.
    """

    def __init__(self, inner: httpx.AsyncBaseTransport) -> None:
        self._inner = inner

    def _record(
        self,
        request: httpx.Request,
        started: float,
        response: httpx.Response | None = None,
        error: BaseException | None = None,
    ) -> None:
        try:
            length = None if response is None else response.headers.get("content-length")
            submit_call(
                build_call_record(
                    target=target_for(request.url),
                    method=request.method,
                    url=str(request.url),
                    started=started,
                    ended=time.time(),
                    status=None if response is None else response.status_code,
                    bytes_in=int(length) if length is not None and length.isdigit() else None,
                    error=error,
                )
            )
        except Exception:  # noqa: BLE001 - 관측 실패 격리
            _log.debug("호출 기록 생성 실패", exc_info=True)

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        started = time.time()
        try:
            response = await self._inner.handle_async_request(request)
        except BaseException as exc:
            self._record(request, started, error=exc)
            raise
        self._record(request, started, response=response)
        return response

    async def aclose(self) -> None:
        await self._inner.aclose()


def http_client(**kwargs: Any) -> httpx.AsyncClient:
    """호출 로그가 달린 `httpx.AsyncClient`. 인자는 `httpx.AsyncClient`와 같다.

    client를 평소처럼 만든 뒤 그 transport(proxy 환경 변수로 생긴 mount 포함)를 감싼다 — limits·trust_env·proxy
    동작이 바뀌지 않는다. 관측을 끄면(`KTC_OPS_TELEMETRY_ENABLED=false`) 평범한 client다.
    """
    client = httpx.AsyncClient(**kwargs)
    if not enabled():
        return client
    try:
        client._transport = CallLogTransport(client._transport)
        client._mounts = {
            pattern: (None if transport is None else CallLogTransport(transport))
            for pattern, transport in client._mounts.items()
        }
    except AttributeError:  # httpx 내부 모양이 바뀌면 기록 없이 평소처럼 쓴다
        _log.warning("httpx client에 호출 로그를 달지 못했다(내부 속성 없음)")
    return client


def _submit_post(target: str, url: str, started: float, attempt: int, response: Any, error: Any) -> None:
    # 기록 생성 실패가 유료 LLM 응답을 오류로 바꾸거나 원래 예외를 가리지 않게 통째로 격리한다.
    try:
        status = None if response is None else getattr(response, "status_code", None)
        headers = None if response is None else getattr(response, "headers", None)
        length = headers.get("content-length") if hasattr(headers, "get") else None
        submit_call(
            build_call_record(
                target=target,
                method="POST",
                url=url,
                started=started,
                ended=time.time(),
                status=status if isinstance(status, int) else None,
                bytes_in=int(length) if isinstance(length, str) and length.isdigit() else None,
                error=error,
                attempt=attempt,
            )
        )
    except Exception:  # noqa: BLE001 - 관측 실패 격리
        _log.debug("호출 기록 생성 실패", exc_info=True)


def recorded_post(target: str, url: str, *, attempt: int = 1, **kwargs: Any) -> requests.Response:
    """`requests.post` + 호출 기록(동기 — Gemini·DeepSeek). 예외·응답은 그대로 돌려준다."""
    started = time.time()
    try:
        response = requests.post(url, **kwargs)
    except BaseException as exc:
        _submit_post(target, url, started, attempt, None, exc)
        raise
    _submit_post(target, url, started, attempt, response, None)
    return response


def dagster_sink() -> MeteredQueueSink | None:
    """`bounded_request(sink=)`에 줄 sink(관측을 끄면 None)."""
    return call_sink if enabled() else None


# --- 인바운드 요청 ---------------------------------------------------------------------------


def request_client_key() -> bytes:
    """요청 로그의 클라이언트 식별 HMAC 키(§10 — IP 해시가 아니라 앱 비밀 키의 HMAC).

    새 비밀을 두지 않고 관리자 proxy 비밀에서 용도를 분리해 파생한다(비밀을 바꾸면 함께 바뀐다). 비밀이 없는
    local은 프로세스마다 임의 키다(재시작하면 같은 client가 다른 값이 된다 — local 관측이라 받아들인다).
    """
    secret = get_settings().KTC_ADMIN_PROXY_SECRET.strip()
    if not secret:
        return os.urandom(32)
    return hmac.new(
        secret.encode("utf-8"), b"kor-travel-concierge/ops-console/request-client/v1", hashlib.sha256
    ).digest()


def trust_request_id(scope: dict[str, Any]) -> bool:
    """수신 `X-Request-ID`는 관리자 BFF 요청에서만 믿는다(§9.1 타임라인 오염 방지).

    판정은 관리자 API 인증과 같다(신뢰 proxy CIDR + proxy 비밀 상수시간 비교 + actor). BFF는 브라우저가 보낸
    `X-Request-ID`를 버리고 자기가 발급한 값만 보낸다(`frontend/src/app/api/v1/[...path]/route.ts`).
    """
    from starlette.requests import Request

    from ktc.core.security import resolve_admin_proxy_actor

    return resolve_admin_proxy_actor(Request(scope), get_settings()) is not None


# --- 스키마(local bootstrap) ----------------------------------------------------------------


def schema_statements() -> list[str]:
    """`ops_console` 최초 설치 DDL. Alembic과 local `init_db`는 같은 Common 생성기를 쓴다."""
    return [
        f"CREATE SCHEMA {SCHEMA}",
        f"REVOKE ALL ON SCHEMA {SCHEMA} FROM PUBLIC",
        *ledger_upgrade_sql(LEDGER),
        *store_upgrade_sql(LEDGER),
        *failure_store_upgrade_sql(LEDGER),
    ]


# 작업 큐 상태 → 원장 `x.concierge.crawl_run`(migration 0034와 같은 문장 — 시험이 대조한다). local bootstrap용.
CRAWL_RUN_TRIGGER_STATEMENTS: tuple[str, ...] = (
    """CREATE OR REPLACE FUNCTION ops_console.crawl_run_event() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $fn$
BEGIN
  IF TG_OP = 'UPDATE' AND NEW.state IS NOT DISTINCT FROM OLD.state THEN
    RETURN NULL;
  END IF;
  PERFORM ops_console.emit_event(
    'x.concierge.crawl_run',
    NEW.id::text,
    'crawl_run.state',
    pg_catalog.jsonb_build_object(
      'crawl_run_id', NEW.id, 'job_type', NEW.job_type, 'lane', NEW.lane, 'state', NEW.state),
    NULL,  -- dedupe_key: 상태 변화마다 한 번만 불리므로 두지 않는다(실행별 키면 첫 이벤트 뒤를 모두 버린다)
    NULL); -- data_ref: 잘라 낸 payload가 없다
  RETURN NULL;
END
$fn$""",
    "REVOKE ALL ON FUNCTION ops_console.crawl_run_event() FROM PUBLIC",
    "DROP TRIGGER IF EXISTS crawl_runs_ops_event ON public.crawl_runs",
    """CREATE TRIGGER crawl_runs_ops_event AFTER INSERT OR UPDATE OF state ON public.crawl_runs
  FOR EACH ROW EXECUTE FUNCTION ops_console.crawl_run_event()""",
)


async def ensure_crawl_run_trigger(conn: AsyncConnection) -> None:
    """local·test·e2e: `crawl_runs` 상태 trigger를 (다시) 만든다(멱등)."""
    for statement in CRAWL_RUN_TRIGGER_STATEMENTS:
        await conn.exec_driver_sql(statement)


async def ensure_schema(conn: AsyncConnection) -> bool:
    """local·test·e2e(`create_all` bootstrap)에서 스키마가 없으면 만든다. 만들었으면 True."""
    exists = (
        await conn.execute(text("SELECT to_regnamespace(:s) IS NOT NULL"), {"s": SCHEMA})
    ).scalar_one()
    if exists:
        has_failures = (
            await conn.execute(text("SELECT to_regclass('ops_console.ops_run_summary') IS NOT NULL"))
        ).scalar_one()
        if not has_failures:
            for statement in failure_store_upgrade_sql(LEDGER):
                await conn.exec_driver_sql(statement)
        return False
    for statement in schema_statements():
        await conn.exec_driver_sql(statement)
    return True


# --- 보존 ------------------------------------------------------------------------------------


async def _purge_done_actions(engine: AsyncEngine, keep: timedelta, batch: int) -> int:
    # 감사 행은 완료(`done`)만 지운다 — 진행 중 행은 guard trigger가 거부해 batch 전체가 실패한다.
    sql = text(
        f"DELETE FROM {SCHEMA}.ops_action WHERE id = ANY(ARRAY(SELECT id FROM {SCHEMA}.ops_action "  # noqa: S608
        "WHERE state = 'done' AND created_at < now() - make_interval(secs => :k) ORDER BY id LIMIT :b))"
    )
    async with engine.begin() as conn:
        return (await conn.execute(sql, {"k": keep.total_seconds(), "b": batch})).rowcount


async def purge_once(
    engine: AsyncEngine, *, batch: int = 5000, budget_seconds: float = 30.0
) -> dict[str, int]:
    """보존 기간이 지난 관측 행을 지운다(§11). 표마다 따로 실패한다 — 한 표의 실패가 다른 표를 막지 않는다.

    원장(24시간 재개 창)이 먼저다. seq 기준(watermark 먼저 commit → 나눠 삭제).
    """
    totals: dict[str, int] = {}
    failed: list[str] = []
    try:
        _, totals["ops_event"] = await purge_ledger(
            engine, SCHEMA, keep=LEDGER_KEEP, batch=batch, budget_seconds=budget_seconds
        )
    except Exception:  # noqa: BLE001 - 다음 표로 계속
        failed.append("ops_event")
    for table, (column, keep) in RETENTION.items():
        try:
            if table == "ops_action":
                totals[table] = await _purge_done_actions(engine, keep, batch)
            else:
                totals[table] = await purge_older_than(
                    engine, f"{SCHEMA}.{table}", column, keep, batch=batch,
                    budget_seconds=budget_seconds,
                )
        except Exception:  # noqa: BLE001 - 다음 표로 계속
            failed.append(table)
    if failed:
        _log.warning("ops console 보존 삭제 일부 실패: %s", ",".join(failed))
    return totals


async def _purge_loop(engine: AsyncEngine, stop: asyncio.Event, interval: float) -> None:
    # 첫 삭제는 기동 직후가 아니라 한 주기 뒤(배포 직후 부하를 피한다).
    while not stop.is_set():
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(stop.wait(), timeout=interval)
        if stop.is_set():
            return
        try:
            totals = await purge_once(engine)
            if any(totals.values()):
                _log.info("ops console 보존 삭제 %s", totals)
        except Exception as exc:  # noqa: BLE001 - 보존 삭제 실패가 API를 멈추지 않는다
            _log.warning("ops console 보존 삭제 실패(%s)", type(exc).__name__)


# --- 수명 ------------------------------------------------------------------------------------


def _start_writers(engine: AsyncEngine) -> None:
    global _engine
    _engine = engine
    log_handler.setLevel(logging.getLevelName(get_settings().KTC_OPS_LOG_LEVEL.upper()))
    root = logging.getLogger()
    if log_handler not in root.handlers:
        root.addHandler(log_handler)
    if log_handler.sink is None:
        log_handler.start(_write_logs)
    call_sink.start()
    request_sink.start()


# 종료 때 남은 기록을 비우는 전체 상한. DB가 응답하지 않으면 남은 기록을 버린다 — 관측 때문에 op 종료·API 종료가
# 늦어지지 않는다(common `QueueCallSink.stop`의 마지막 flush에는 상한이 없다).
STOP_BUDGET_SECONDS = 5.0


async def _stop_writers() -> None:
    global _engine
    logging.getLogger().removeHandler(log_handler)
    try:
        # 세 sink를 함께 기다린다 — 시간이 다 되면 gather 취소가 셋 모두에 닿는다(하나씩이면 첫 sink만 취소된다).
        await asyncio.wait_for(
            asyncio.gather(
                log_handler.stop(), call_sink.close(), request_sink.close(), return_exceptions=True
            ),
            timeout=STOP_BUDGET_SECONDS,
        )
    except TimeoutError:
        pass  # 남은 기록은 버린다(손실 허용 관측)
    finally:
        log_handler.sink = None
        _engine = None


def _telemetry_engine() -> AsyncEngine:
    """관측 기록 전용 작은 engine — 업무 pool을 쓰지 않고, 연결·문장·잠금 대기에 상한을 둔다."""
    return create_async_engine(
        get_settings().DATABASE_URL,
        pool_size=1,
        max_overflow=1,
        pool_pre_ping=True,
        pool_timeout=5,
        hide_parameters=True,
        connect_args={
            "timeout": 5,
            "command_timeout": 30,
            "server_settings": {"statement_timeout": "30000", "lock_timeout": "2000"},
        },
    )


@contextlib.asynccontextmanager
async def api_lifespan(engine: AsyncEngine | None = None) -> AsyncIterator[None]:
    """API 프로세스: 세 큐와 보존 삭제 loop의 수명. engine을 주지 않으면 전용 작은 engine을 연다."""
    if not enabled():
        yield
        return
    owned = engine is None
    engine = engine or _telemetry_engine()
    _start_writers(engine)
    stop = asyncio.Event()
    interval = get_settings().KTC_OPS_PURGE_INTERVAL_SECONDS
    purge_task = (
        asyncio.create_task(_purge_loop(engine, stop, float(interval)), name="ktc-ops-purge")
        if interval > 0
        else None
    )
    try:
        yield
    finally:
        stop.set()
        if purge_task is not None:
            purge_task.cancel()
            await asyncio.gather(purge_task, return_exceptions=True)
        try:
            await _stop_writers()
        finally:
            if owned:
                await engine.dispose()


@contextlib.asynccontextmanager
async def run_telemetry(*, run_id: str | None, step_key: str | None) -> AsyncIterator[None]:
    """Dagster run worker: op 실행 동안 호출·로그 기록을 열고 상관 키(`run_id`·`step_key`)를 단다.

    run worker는 run 하나 = 프로세스 하나라 작은 전용 engine(연결 최대 2)을 연다. 종료 때 남은 기록을 비운다.
    """
    if not enabled():
        with bind_call_context(run_id=run_id, step_key=step_key):
            yield
        return
    engine = _telemetry_engine()
    _start_writers(engine)
    try:
        with bind_call_context(run_id=run_id, step_key=step_key):
            yield
    finally:
        try:
            await _stop_writers()
        finally:
            await engine.dispose()
