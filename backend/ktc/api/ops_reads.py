"""관리자 운영 콘솔의 로그·호출·로컬 요청 타임라인 읽기."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from hmac import digest
from secrets import token_bytes
from time import monotonic
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Response
from kortravelcommon.ops.action_handler import ActionAccess
from kortravelcommon.ops.action_store import ACTION_VISIBLE_SQL
from kortravelcommon.ops.cursor import CursorCodec, CursorTampered, query_fingerprint
from kortravelcommon.ops.events import read_live_position
from kortravelcommon.ops.failure_actions import failure_allowed_actions
from kortravelcommon.ops.live import can_read_audit
from kortravelcommon.ops.log_models import OpsConsoleLogs, OpsConsoleTimeline
from kortravelcommon.ops.log_query import (
    LogHistoryQuery,
    LogQuery,
    LogQueryEngine,
    LogSearchLimitError,
    read_log_rows,
    timeline_source,
)
from kortravelcommon.ops.models import (
    AlertState,
    LogLevel,
    LogSource,
    OpsAlertDelivery,
    OpsCallRecord,
    OpsEnvelope,
    OpsFailureAck,
    OpsFailureList,
    OpsFailureSignature,
    OpsInboundRequestRecord,
    OpsLogRecord,
    OpsMeta,
    OpsOutboundCallsData,
    OpsOutboundTargetStats,
    OpsPageMeta,
    OpsSourceStatus,
)
from kortravelcommon.ops.redaction import redact_text, redact_url, redact_value
from kortravelcommon.ops.request_id import current_request_id, is_valid_request_id
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from ktc.api.ops_access import Viewer, require_logs, require_viewer
from ktc.core.ops_console import SCHEMA

APP = "concierge"
PAGE = Annotated[int, Query(ge=1, le=200)]
CURSOR = Annotated[str | None, Query(max_length=2048)]
IDENTIFIER = Annotated[str, Path(min_length=1, max_length=128, pattern=r"^[\w.-]+$")]

LOG_COLUMNS = """log_id, level, at, logger, event, message, request_id, run_id, actor, detail"""
# 볼 수 있는 계정의 행인지(`ActionAccess.audit_actor`). 공용 `read_history`는 앱의 bind 인자를 받지 않아 `scoped`가
# 거래 설정으로 넣는다. 모든 계정이면 `*`(계정 이름으로 쓸 수 없는 글자)이고, 설정이 없으면 아무 계정도 보이지 않는다.
VISIBLE = "current_setting('ktc.ops_records', true) IN ('*', actor)"
SHOWN_COLUMNS = LOG_COLUMNS.replace("actor", f"CASE WHEN {VISIBLE} THEN actor END AS actor")
LOGS = {
    "system": f"SELECT {LOG_COLUMNS} FROM ops_console.ops_log WHERE run_id IS NULL",
    "run": f"SELECT {LOG_COLUMNS} FROM ops_console.ops_log WHERE run_id IS NOT NULL",
    "audit": """SELECT id::text AS log_id, created_at AS at, 'INFO' AS level, NULL AS logger,
                       action AS event, concat_ws(' ', action, result) AS message, request_id,
                       NULL AS run_id, actor, NULL::jsonb AS detail
                 FROM ops_console.ops_action
                WHERE """ + VISIBLE,
    "request": """SELECT request_log_id AS log_id, at,
                         CASE WHEN status >= 500 THEN 'ERROR' WHEN status >= 400 THEN 'WARNING'
                              ELSE 'INFO' END AS level,
                         NULL AS logger, NULL AS event, concat_ws(' ', method, route, status) AS message,
                         request_id, NULL AS run_id, actor, NULL::jsonb AS detail
                  FROM ops_console.ops_request_log""",
}


def _log_query(source: str) -> str:
    # 원천마다 열 순서가 달라 합치기 전에 정렬한다.
    return " UNION ALL ".join(
        f"SELECT {SHOWN_COLUMNS}, '{name}' AS source FROM ({sql}) AS entries"
        for name, sql in LOGS.items() if source in ("all", name)
    )


TIMELINE = f"""
    SELECT at, 'request' AS kind, request_log_id AS ref,
           concat_ws(' ', method, route, status) AS summary,
           CASE WHEN status >= 500 THEN 'ERROR' WHEN status >= 400 THEN 'WARNING' ELSE 'INFO' END AS level,
           method, route, status, duration_ms
      FROM ops_console.ops_request_log WHERE request_id = :rid
    UNION ALL
    SELECT started_at, 'call', call_id, concat_ws(' ', method, target, operation, status),
           NULL, NULL, NULL, NULL, NULL
      FROM ops_console.ops_call_log WHERE request_id = :rid
    UNION ALL
    SELECT at, 'log', log_id, left(message, 500), level, NULL, NULL, NULL, NULL
      FROM ops_console.ops_log WHERE request_id = :rid
    UNION ALL
    SELECT created_at, 'action', action_id::text, concat_ws(' ', action, result),
           NULL, NULL, NULL, NULL, NULL
      FROM ops_console.ops_action WHERE request_id = :rid AND {VISIBLE}
"""


class ConciergeLogs(LogQueryEngine):
    # 관리자에게 이미 제공하던 두 열도 공용 가림 규칙을 거친 뒤에만 포함한다.
    def _record(self, row, app: str) -> OpsLogRecord:
        record = super()._record(row, app)
        record.actor = redact_text(row.actor) if row.actor else None
        record.detail = redact_value(row.detail)
        return record


LOG_ENGINE = ConciergeLogs(rows_sql=_log_query("all"), timeline_sql=TIMELINE, timeline_limit=200)


class ConciergeHistory(ConciergeLogs):
    # 기존 이력 계약에서 빈 문자열은 null과 구분한다.
    def _record(self, row, app: str) -> OpsLogRecord:
        record = super()._record(row, app)
        if row.actor == "":
            record.actor = ""
        if row.event == "":
            record.event = ""
        return record


_STATE = "CASE WHEN s.mute_until <= now() THEN 'open' ELSE s.state END"
FAILURES = f"""
    SELECT s.signature, {_STATE} AS state, s.kind, s.job_key, s.first_seen_at, s.last_seen_at,
           s.count_total, s.last_run_id, s.sample_message, s.ack_by, s.ack_at, s.ack_memo,
           CASE WHEN s.mute_until > now() THEN s.mute_until END AS mute_until,
           s.components ->> 'failure_reason' AS reason,
           NULLIF(s.components ->> 'step_key_normalized', '') AS step_key,
           NULLIF(s.components ->> 'root_error_class', '') AS error_class,
           NULLIF(s.components ->> 'sqlstate', '') AS sqlstate,
           NULLIF(s.components ->> 'upstream', '') AS upstream,
           occurrences.count_24h, occurrences.job_keys,
           delivery.channel, delivery.status AS delivery_status, delivery.error_code, delivery.delivery_at
      FROM ops_console.ops_failure_signature AS s
      CROSS JOIN LATERAL (
          SELECT count(*) FILTER (WHERE o.at >= now() - interval '24 hours') AS count_24h,
                 array_agg(DISTINCT o.job_key ORDER BY o.job_key) AS job_keys
            FROM ops_console.ops_failure_occurrence AS o WHERE o.signature = s.signature
      ) AS occurrences
      LEFT JOIN LATERAL (
          SELECT d.channel, d.status, d.error_code, COALESCE(d.sent_at, d.created_at) AS delivery_at
            FROM ops_console.ops_alert_delivery AS d WHERE d.signature = s.signature
            ORDER BY d.created_at DESC, d.run_id DESC LIMIT 1
      ) AS delivery ON true
"""


def _failure_item(row, access) -> OpsFailureSignature:
    logs = can_read_audit(access.scopes)
    return OpsFailureSignature(
        signature=row["signature"], state=row["state"], job_keys=row["job_keys"] or [row["job_key"]],
        reason=row["reason"], step_key=row["step_key"], error_class=row["error_class"],
        sqlstate=row["sqlstate"], upstream=row["upstream"], first_seen_at=row["first_seen_at"],
        last_seen_at=row["last_seen_at"], count_24h=row["count_24h"], count_total=row["count_total"],
        last_run_id=row["last_run_id"], mute_until=row["mute_until"],
        allowed_actions=failure_allowed_actions(access, row["state"]),
        sample_message=redact_text(row["sample_message"]) if logs and row["sample_message"] else None,
        ack=OpsFailureAck(
            by=row["ack_by"], at=row["ack_at"],
            memo=redact_text(row["ack_memo"]) if logs and row["ack_memo"] else None,
        ) if logs and row["ack_by"] and row["ack_at"] else None,
        delivery=OpsAlertDelivery(
            channel=row["channel"], status=row["delivery_status"],
            at=row["delivery_at"], error_code=row["error_code"],
        ) if row["channel"] else None,
    )


def no_cache(response: Response) -> None:
    response.headers["Cache-Control"] = "no-store"


def envelope(data, started, *, page=None, sources=None, position: tuple[str, str] | None = None):
    return OpsEnvelope(
        data=data,
        meta=OpsMeta(
            request_id=current_request_id() or "-", duration_ms=int((monotonic() - started) * 1000),
            page=page, sources=sources,
            live_cursor=position[0] if position else None,
            ledger_id=position[1] if position else None,
        ),
    )


async def rows(engine, sql, params):
    async with engine.connect() as conn:
        return (await conn.execute(text(sql), params)).mappings().all()


@asynccontextmanager
async def scoped(engine: AsyncEngine, access: ActionAccess) -> AsyncIterator[AsyncConnection]:
    """`VISIBLE`이 읽는 계정을 이 거래에만 넣은 연결."""
    async with engine.connect() as conn:
        await conn.execute(
            text("SELECT set_config('ktc.ops_records', COALESCE(CAST(:audit_actor AS text), '*'), true)"),
            {"audit_actor": access.audit_actor},
        )
        yield conn


def build_reads_router(engine: AsyncEngine, secret: str) -> APIRouter:
    router = APIRouter(dependencies=[Depends(require_viewer), Depends(no_cache)])
    # 관리자 자격에서 목록 전용 HMAC 키를 도출한다. 로컬에서는 프로세스 수명 동안만 유효하다.
    key = digest(secret.encode(), b"concierge-ops-list-cursors", "sha256") if secret else token_bytes(32)
    codec = CursorCodec({"v1": key}, "v1")

    async def page(sql, *, kind, filters, size, cursor, time_col, id_col, params):
        fingerprint = query_fingerprint("newest", filters)
        after = None
        if cursor:
            try:
                at, row_id = codec.decode(cursor, kind=kind, fingerprint=fingerprint)
                after = (datetime.fromisoformat(at), row_id)
            except (CursorTampered, TypeError, ValueError) as exc:
                raise HTTPException(status_code=422, detail={"code": "CURSOR_TAMPERED"}) from exc
        # 열 이름과 SQL 조각은 아래 고정 호출 지점의 값만 사용한다.
        async with engine.connect() as conn:
            records, more = await read_log_rows(
                conn, f"SELECT * FROM ({sql}) AS records WHERE TRUE", params,
                at_column=time_col, key_column=id_col, after=after, page_size=size,
            )
        result = [row._mapping for row in records]
        next_cursor = None
        if more:
            last = result[-1]
            next_cursor = codec.encode(
                kind=kind, fingerprint=fingerprint, key=[last[time_col].isoformat(), last[id_col]]
            )
        return result, OpsPageMeta(page_size=size, next_cursor=next_cursor)

    @router.get("/failures", response_model=OpsEnvelope[OpsFailureList])
    async def failures(
        access: Viewer,
        state: AlertState | None = None,
        include_canceled: bool = False,
        page_size: PAGE = 50,
        cursor: CURSOR = None,
    ):
        started = monotonic()
        filters = {"state": state, "include_canceled": include_canceled}
        result, meta = await page(
            FAILURES + f"""
                WHERE (:include_canceled OR s.kind <> 'canceled_manual')
                  AND (CAST(:state AS text) IS NULL OR {_STATE} = :state)
            """,
            kind="failures", filters=filters, size=page_size, cursor=cursor,
            time_col="last_seen_at", id_col="signature", params=filters,
        )
        return envelope(OpsFailureList(items=[_failure_item(row, access) for row in result]), started, page=meta)

    @router.get("/failures/{signature}", response_model=OpsEnvelope[OpsFailureSignature])
    async def failure_detail(access: Viewer, signature: Annotated[str, Path(min_length=1, max_length=256)]):
        started = monotonic()
        result = await rows(engine, FAILURES + " WHERE s.signature = :signature", {"signature": signature})
        if not result:
            raise HTTPException(status_code=404, detail={"code": "FAILURE_NOT_FOUND"})
        return envelope(_failure_item(result[0], access), started)

    @router.get("/logs", dependencies=[Depends(require_logs)], response_model=OpsEnvelope[OpsConsoleLogs])
    async def logs(
        access: Viewer,
        source: LogSource | Literal["all"] = "system",
        min_level: LogLevel = "DEBUG",
        minutes: Annotated[int | None, Query(ge=1, le=1440)] = None,
        q: Annotated[str, Query(max_length=200, pattern=r"^[^\x00-\x1f\x7f]*$")] = "",
        page_size: PAGE = 50,
        cursor: Annotated[str | None, Query(max_length=5120)] = None,
    ):
        started = monotonic()
        # 첫 시스템 목록보다 먼저 읽어 조회 중 도착한 log.tail을 놓치지 않는다.
        # 서명된 첫 쪽 복귀 커서도 저장 검색이므로 실시간 시작점으로 쓰지 않는다.
        position = None
        if source == "system" and cursor is None:
            async with engine.connect() as conn:
                position = await read_live_position(conn, SCHEMA)
        filters = {
            "source": source, "minutes": minutes, "min_level": min_level, "q": q,
            "page_size": page_size, "cursor": cursor,
        }
        try:
            if minutes in (15, 60, 1440):
                async with scoped(engine, access) as conn:
                    data, meta = await LOG_ENGINE.read_logs(conn, APP, codec, LogQuery.model_validate(filters))
                truncated = False
            else:
                # 기존 이력은 원천별 ID 중복을 허용하고 검색 한도까지의 결과를 유지한다.
                history = ConciergeHistory(rows_sql=_log_query(source), timeline_sql=TIMELINE)
                async with scoped(engine, access) as conn:
                    data, meta, truncated = await history.read_history(
                        conn, APP, codec, LogHistoryQuery.model_validate(filters),
                    )
        except CursorTampered as exc:
            raise HTTPException(status_code=422, detail={"code": "CURSOR_TAMPERED"}) from exc
        except LogSearchLimitError as exc:
            raise HTTPException(status_code=422, detail={"code": "LOG_SEARCH_LIMIT"}) from exc
        status = OpsSourceStatus(name=APP, status="ok", checked_at=datetime.now(UTC))
        if truncated:
            status.status = "stale"
            status.reason = "SEARCH_LIMIT"
        return envelope(data, started, page=OpsPageMeta(**meta), position=position, sources=[status])

    @router.get("/calls/outbound", response_model=OpsEnvelope[OpsOutboundCallsData])
    async def outbound(window_hours: Annotated[int, Query(ge=1, le=168)] = 24):
        started = monotonic()
        end = datetime.now(UTC)
        start = end - timedelta(hours=window_hours)
        result = await rows(
            engine,
            """SELECT target, count(*) AS calls, count(*) FILTER (WHERE status >= 400 OR error_class IS NOT NULL)
                       AS errors, percentile_disc(0.95) WITHIN GROUP (ORDER BY duration_ms) AS p95_ms,
                       max(started_at) AS last_call_at
                 FROM ops_console.ops_call_log
                WHERE direction = 'outbound' AND started_at >= :start AND started_at < :end
                GROUP BY target ORDER BY calls DESC, target LIMIT 200""",
            {"start": start, "end": end},
        )
        return envelope(OpsOutboundCallsData(
            window_from=start, window_to=end, targets=[OpsOutboundTargetStats.model_validate(row) for row in result],
        ), started)

    @router.get("/calls/outbound/records", dependencies=[Depends(require_logs)])
    async def outbound_records(
        target: Annotated[str | None, Query(max_length=256)] = None,
        page_size: PAGE = 50,
        cursor: CURSOR = None,
    ):
        started = monotonic()
        condition = "AND target = :target" if target else ""
        result, meta = await page(
            f"SELECT * FROM ops_console.ops_call_log WHERE direction = 'outbound' {condition}",
            kind="outbound-records", filters={"target": target}, size=page_size, cursor=cursor,
            time_col="started_at", id_col="call_id", params={"target": target} if target else {},
        )
        return envelope({"items": [OpsCallRecord.model_validate({**row, "url": redact_url(row["url"])}) for row in result]},
                        started, page=meta)

    @router.get("/calls/inbound", dependencies=[Depends(require_logs)])
    async def inbound(access: Viewer, page_size: PAGE = 50, cursor: CURSOR = None):
        started = monotonic()
        shown = f"CASE WHEN {ACTION_VISIBLE_SQL} THEN actor END AS actor"
        result, meta = await page(
            f"SELECT request_log_id, request_id, at, method, route, status, duration_ms, {shown}, client, bytes_out, "
            "error_code FROM ops_console.ops_request_log",
            kind="inbound", filters={}, size=page_size, cursor=cursor, time_col="at", id_col="request_log_id",
            params={"audit_actor": access.audit_actor},
        )
        return envelope({"items": [OpsInboundRequestRecord.model_validate(row) for row in result]}, started, page=meta)

    @router.get("/calls/{call_id}", dependencies=[Depends(require_logs)], response_model=OpsEnvelope[OpsCallRecord])
    async def call_detail(call_id: IDENTIFIER):
        started = monotonic()
        result = await rows(engine, "SELECT * FROM ops_console.ops_call_log WHERE call_id = :id", {"id": call_id})
        if not result:
            raise HTTPException(status_code=404, detail="호출 기록을 찾을 수 없습니다.")
        row = result[0]
        return envelope(OpsCallRecord.model_validate({**row, "url": redact_url(row["url"])}), started)

    @router.get("/timeline/{request_id}", dependencies=[Depends(require_logs)], response_model=OpsEnvelope[OpsConsoleTimeline])
    async def timeline(request_id: IDENTIFIER, access: Viewer, local_only: bool = False):
        started = monotonic()
        if not is_valid_request_id(request_id):
            raise HTTPException(status_code=422, detail="요청 ID 형식이 올바르지 않습니다.")
        async with scoped(engine, access) as conn:
            data, truncated = await LOG_ENGINE.read_timeline(conn, APP, request_id)
        sources = [timeline_source(APP, truncated)]
        if not local_only and await rows(engine, """
            SELECT 1 FROM ops_console.ops_call_log WHERE request_id = :rid
            AND direction = 'outbound' AND target = 'kor-travel-geo' LIMIT 1
        """, {"rid": request_id}):
            # Geo 서비스 간 조회 계약 활성화 전에도 누락을 완전한 결과로 표시하지 않는다.
            sources.append(OpsSourceStatus(
                name="geo", status="unavailable", reason="NOT_CONFIGURED", checked_at=sources[0].checked_at,
            ))
        return envelope(data, started, sources=sources)

    return router
