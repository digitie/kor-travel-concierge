"""Concierge 코드 위치로 제한한 운영 콘솔 Dagster GraphQL 읽기."""

from datetime import UTC, datetime, timedelta
from hmac import digest
from secrets import token_bytes
from time import monotonic
from typing import Annotated, Literal, get_args
from urllib.parse import quote, urlsplit
from uuid import UUID

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, Response
from kortravelcommon.dagster_diagnostics import TICK_STATUSES, run_phase, step_status
from kortravelcommon.dagster_run_scope import matches_run, matches_run_events
from kortravelcommon.http import bounded_request
from kortravelcommon.ops.cursor import CursorCodec, CursorTampered, query_fingerprint
from kortravelcommon.ops.dagster_actions import switch_allowed_actions
from kortravelcommon.ops.dagster_events import matches_event, next_event_cursor
from kortravelcommon.ops.models import (
    LogLevel,
    OpsCatalogJob,
    OpsCodeLocation,
    OpsDagsterCatalog,
    OpsJobStats7d,
    OpsPageMeta,
    OpsRun,
    OpsRunDetail,
    OpsRunEvent,
    OpsRunListItem,
    OpsRunStripItem,
    OpsRunTrigger,
    OpsScheduleItem,
    OpsScheduleList,
    OpsSourceStatus,
    OpsStep,
    OpsTickSummary,
    RunStatus,
)
from kortravelcommon.ops.redaction import redact_text

from ktc.api.ops_access import Viewer, require_logs, require_viewer
from ktc.api.ops_actions import REPOSITORY, controls
from ktc.api.ops_reads import CURSOR, PAGE, envelope, no_cache
from ktc.core import ops_console
from ktc.core.config import Settings

LEVELS = get_args(LogLevel)
_JOB_LABELS = {
    "concierge_interactive": "즉시 수집",
    "concierge_batch": "대량 수집",
    "concierge_source_scan": "수집원 탐색",
    "concierge_feature_exports": "결과 내보내기",
    "concierge_admin_region_refresh": "행정구역 갱신",
}
# SUSPENDED는 넣지 않는다. Common의 RunStatus에 없어 그런 실행이 목록에 오르면 응답 전체가 실패한다.
_GROUPS = {
    "active": ["NOT_STARTED", "QUEUED", "STARTING", "STARTED", "CANCELING"],
    "finished": ["SUCCESS", "FAILURE", "CANCELED"],
}
_RUN = """runId jobName status creationTime startTime endTime updateTime
          repositoryOrigin { repositoryLocationName repositoryName } tags { key value }"""
# 네 상태를 모두 지정해야 Dagster가 전체 이력 순위 계산 대신 대상별 최신 한 건을 읽는다.
_TICK = (
    "status ticks(limit: 1, statuses: [" + ", ".join(TICK_STATUSES) + "]) { status timestamp runIds }"
)
_OPERATIONS = {
    "KtOpsConciergeRepository": """
        query KtOpsConciergeRepository($selector: RepositorySelector!) {
          repositoryOrError(repositorySelector: $selector) {
            __typename
            ... on Repository {
              name location { name } pipelines { name isJob } assetNodes { id }
              schedules { name pipelineName cronSchedule executionTimezone defaultStatus
                scheduleState { TICK } futureTicks(limit: 1) { results { timestamp } } }
              sensors { name defaultStatus targets { pipelineName }
                sensorState { TICK nextTick { timestamp } } }
            }
          }
        }
    """.replace("TICK", _TICK),
    "KtOpsConciergeRuns": """
        query KtOpsConciergeRuns($filter: RunsFilter!, $cursor: String, $limit: Int!) {
          runsOrError(filter: $filter, cursor: $cursor, limit: $limit) {
            __typename ... on Runs { results { RUN } }
          }
        }
    """.replace("RUN", _RUN),
    "KtOpsConciergeRun": """
        query KtOpsConciergeRun($runId: ID!) {
          runOrError(runId: $runId) {
            __typename ... on Run { RUN parentRunId canTerminate mode solidSelection stepKeysToExecute
              assetSelectionCount assetCheckSelectionCount
              stepStats { stepKey status startTime endTime attempts { startTime endTime } } }
          }
        }
    """.replace("RUN", _RUN),
    "KtOpsConciergeRunEvents": """
        query KtOpsConciergeRunEvents($runId: ID!, $cursor: String, $limit: Int!) {
          logsForRun(runId: $runId, afterCursor: $cursor, limit: $limit) {
            __typename ... on EventConnection { cursor hasMore
              events { ... on MessageEvent { runId message timestamp level stepKey eventType } }
            }
          }
        }
    """,
}
_FAILURE = "Dagster에서 운영 정보를 확인하지 못했습니다."
# 목록 cursor 종류별 길이 상한(query 매개변수 `CURSOR`의 2048과 같다). Dagster 원 cursor가 길어지면 여기만 늘린다.
CURSOR_MAX_LENGTHS = {"dagster-runs": 2048, "dagster-events": 2048}


def instant(seconds):
    return datetime.fromtimestamp(float(seconds), UTC) if seconds is not None else None


def duration(start, end):
    return max(0, int((end - start).total_seconds() * 1000)) if start and end else None


def tags(node):
    return {item["key"]: item["value"] for item in node.get("tags", [])}


def trigger(values):
    for kind in ("schedule", "sensor"):
        if name := values.get(f"dagster/{kind}_name"):
            return OpsRunTrigger(kind=kind, name=name)
    return OpsRunTrigger(kind="reexecution" if values.get("dagster/parent_run_id") else "manual")


def build_dagster_router(settings: Settings, client: httpx.AsyncClient) -> APIRouter:
    router = APIRouter(prefix="/dagster", dependencies=[Depends(require_viewer), Depends(no_cache)])
    dagster = controls(settings)
    location = settings.KTC_DAGSTER_LOCATION
    secret = settings.KTC_ADMIN_PROXY_SECRET
    key = digest(secret.encode(), b"concierge-ops-dagster-cursors", "sha256") if secret else token_bytes(32)
    # 종류별 cursor 상한. `encode`가 넘는 cursor를 내보내지 않고(ValueError), `decode`도 같은 상한으로 거절한다.
    codec = CursorCodec({"v1": key}, "v1", max_lengths=CURSOR_MAX_LENGTHS)
    selector = {"repositoryName": REPOSITORY, "repositoryLocationName": location}
    repository_tag = {"key": ".dagster/repository", "value": f"{REPOSITORY}@{location}"}

    def native_link(response: Response, path: str):
        # 공용 JSON 계약 밖의 외부 링크다. 내부 GraphQL 주소로 대체하지 않는다.
        base = settings.KTC_DAGSTER_PUBLIC_URL.rstrip("/")
        try:
            url = urlsplit(base)
            if (url.scheme in {"http", "https"} and url.hostname and not url.username
                    and not url.password and not url.query and not url.fragment
                    and base.isascii() and base.isprintable() and not set('<>" @\\').intersection(base)):
                response.headers["Link"] = f'<{base}/{path}>; rel="alternate"'
        except ValueError:
            return

    def job_key(name):
        return f"{location}:{name}"

    async def gql(operation, variables, field, expected=None):
        sink = ops_console.dagster_sink()
        try:
            response = await bounded_request(
                client, "POST", settings.KTC_DAGSTER_URL.rstrip("/") + "/graphql",
                json={"query": _OPERATIONS[operation], "operationName": operation, "variables": variables},
                sink=sink, call_target="dagster" if sink is not None else None,
                call_operation=operation if sink is not None else None,
            )
            response.raise_for_status()
            payload = response.json()
            if payload.get("errors"):
                raise ValueError("GraphQL 오류")
            node = payload["data"][field]
            if not isinstance(node, dict) or (expected and node.get("__typename") != expected):
                raise ValueError("GraphQL 결과 유형 오류")
            return node
        except (httpx.HTTPError, ValueError, KeyError, TypeError, AttributeError) as exc:
            raise HTTPException(status_code=503, detail=_FAILURE) from exc

    def owned(node, expected_run_id=None):
        return matches_run(node, location=location, repository=REPOSITORY, expected_run_id=expected_run_id)

    async def repository():
        repo = await gql("KtOpsConciergeRepository", {"selector": selector}, "repositoryOrError", "Repository")
        if repo.get("name") != REPOSITORY or (repo.get("location") or {}).get("name") != location:
            raise HTTPException(status_code=503, detail=_FAILURE)
        return repo

    async def run_nodes(filters, cursor, limit):
        result = await gql(
            "KtOpsConciergeRuns",
            {"filter": {**filters, "tags": [repository_tag]}, "cursor": cursor, "limit": limit},
            "runsOrError", "Runs",
        )
        rows = result.get("results")
        if not isinstance(rows, list):
            raise HTTPException(status_code=503, detail=_FAILURE)
        return rows

    async def run_node(run_id):
        try:
            UUID(run_id)
        except ValueError as exc:
            raise HTTPException(status_code=404, detail="실행을 찾을 수 없습니다.") from exc
        node = await gql("KtOpsConciergeRun", {"runId": run_id}, "runOrError")
        if node.get("__typename") == "PythonError":
            raise HTTPException(status_code=503, detail=_FAILURE)
        if node.get("__typename") != "Run" or not owned(node, run_id):
            raise HTTPException(status_code=404, detail="실행을 찾을 수 없습니다.")
        return node

    def schedule_items(repo, access):
        for group, kind, state_key in (("schedules", "schedule", "scheduleState"), ("sensors", "sensor", "sensorState")):
            for row in repo[group]:
                state = row[state_key]
                status = "RUNNING" if state["status"] == "RUNNING" else "STOPPED"
                default = row.get("defaultStatus")
                default = default if default in ("RUNNING", "STOPPED") else None
                ticks = state.get("ticks", [])
                last = ticks[0] if ticks else None
                targets = row.get("targets") or []
                job = row.get("pipelineName") or (targets[0]["pipelineName"] if len(targets) == 1 else None)
                future = ((row.get("futureTicks") or {}).get("results") or []) if kind == "schedule" else []
                next_tick = future[0] if future else (state.get("nextTick") or {})
                at = instant(next_tick.get("timestamp")) if status == "RUNNING" else None
                yield OpsScheduleItem(
                    name=row["name"], kind=kind, job_key=job_key(job) if job else None,
                    code_location=location, repository=REPOSITORY, status=status, default_status=default,
                    cron=row.get("cronSchedule"), timezone=row.get("executionTimezone"),
                    flags={"override": bool(default and status != default),
                           "overdue": bool(at and at + timedelta(minutes=5) < datetime.now(UTC))},
                    holds=[], last_tick=OpsTickSummary(
                        status=last["status"], at=instant(last.get("timestamp")),
                        run_id=next(iter(last.get("runIds") or []), None), error_code=None,
                    ) if last else None,
                    next_tick_at=at, src_ver=str(last["timestamp"]) if last else status,
                    allowed_actions=switch_allowed_actions(access, kind, state["status"]),
                )

    def list_item(node):
        start, end = instant(node.get("startTime")), instant(node.get("endTime"))
        return OpsRunListItem(
            run_id=node["runId"], job_key=job_key(node["jobName"]), status=node["status"],
            started_at=start, ended_at=end, duration_ms=duration(start, end), trigger=trigger(tags(node)), signature=None,
        )

    def decode(cursor, kind, fingerprint):
        try:
            return codec.decode(cursor, kind=kind, fingerprint=fingerprint) if cursor else None
        except CursorTampered as exc:
            raise HTTPException(status_code=422, detail={"code": "CURSOR_TAMPERED"}) from exc

    @router.get("/catalog")
    async def catalog(response: Response, access: Viewer):
        started = monotonic()
        repo = await repository()
        since = (datetime.now(UTC) - timedelta(days=7)).timestamp()
        raw = await run_nodes({"createdAfter": since}, None, 501)
        latest = [list_item(node) for node in raw[:500] if owned(node)]
        schedules = list(schedule_items(repo, access))
        jobs = []
        for row in repo["pipelines"]:
            if not row["isJob"]:
                continue
            key = job_key(row["name"])
            history = [run for run in latest if run.job_key == key]
            durations = sorted(run.duration_ms for run in history if run.duration_ms is not None)
            finished = [run for run in history if run_phase(run.status) == "terminal"]
            next_times = [item.next_tick_at for item in schedules if item.job_key == key and item.next_tick_at]
            jobs.append(OpsCatalogJob(
                job_key=key, name=row["name"], label=_JOB_LABELS.get(row["name"]), last_runs=[
                    OpsRunStripItem(run_id=run.run_id, status=run.status, started_at=run.started_at,
                                    duration_ms=run.duration_ms) for run in reversed(history[:20])
                ],
                stats_7d=OpsJobStats7d(
                    runs=len(history),
                    success_rate=sum(run.status == "SUCCESS" for run in finished) / len(finished) if finished else None,
                    avg_ms=sum(durations) // len(durations) if durations else None,
                    p95_ms=durations[(95 * len(durations) + 99) // 100 - 1] if durations else None,
                ),
                next_run_at=min(next_times, default=None),
                schedule_names=[item.name for item in schedules if item.job_key == key and item.kind == "schedule"],
                open_signatures=0,
            ))
        native_link(response, "locations/" + quote(repository_tag["value"], safe=""))
        return envelope(OpsDagsterCatalog(locations=[OpsCodeLocation(
            name=location, load_status="LOADED", error_code=None, updated_at=None, jobs=jobs,
            asset_count=len(repo["assetNodes"]), schedule_count=len(repo["schedules"]),
            sensor_count=len(repo["sensors"]), assets_stale=None,
        )]), started, sources=[OpsSourceStatus(
            name="dagster", status="stale" if len(raw) > 500 else "ok", checked_at=datetime.now(UTC),
        )])

    @router.get("/runs")
    async def runs(
        page_size: PAGE = 50, cursor: CURSOR = None, status: RunStatus | None = None,
        group: Literal["active", "finished"] | None = None,
        job: Annotated[str | None, Query(alias="job_key", max_length=256)] = None,
    ):
        started = monotonic()
        filters = {}
        if job:
            prefix, separator, name = job.partition(":")
            if not separator or prefix != location or not name:
                raise HTTPException(status_code=422, detail="작업 키가 올바르지 않습니다.")
            filters["pipelineName"] = name
        if group and status:
            raise HTTPException(status_code=422, detail="실행 그룹과 상태 중 하나만 지정하세요.")
        if group:
            filters["statuses"] = _GROUPS[group]
        if status:
            filters["statuses"] = [status]
        fp = query_fingerprint("dagster-native", filters)
        after = decode(cursor, "dagster-runs", fp)
        nodes = await run_nodes(filters, after, page_size + 1)
        next_cursor = None
        if len(nodes) > page_size:
            boundary = nodes[page_size - 1]
            last = boundary.get("runId") if isinstance(boundary, dict) else None
            if not isinstance(last, str) or not last.strip() or last == after:
                raise HTTPException(status_code=503, detail=_FAILURE)
            next_cursor = codec.encode(kind="dagster-runs", fingerprint=fp, key=last)
        return envelope({"items": [list_item(node) for node in nodes[:page_size] if owned(node)]},
                        started, page=OpsPageMeta(page_size=page_size, next_cursor=next_cursor))

    @router.get("/runs/{run_id}")
    async def detail(run_id: str, response: Response, access: Viewer):
        started = monotonic()
        node = await run_node(run_id)
        item = list_item(node)
        run_tags = tags(node)
        limit = run_tags.get("dagster/max_runtime", "")
        steps = []
        for step in node.get("stepStats") or []:
            state = step_status(step["status"]) or "PENDING"
            steps.append(OpsStep(
                step_key=step["stepKey"], status=state, started_at=instant(step.get("startTime")),
                ended_at=instant(step.get("endTime")), attempts=[
                    {"n": i, "status": "RETRYING" if i < len(step["attempts"]) else state,
                     "started_at": instant(attempt.get("startTime")), "ended_at": instant(attempt.get("endTime"))}
                    for i, attempt in enumerate(step.get("attempts") or [], 1)
                ],
            ))
        native_link(response, "runs/" + quote(run_id, safe=""))
        return envelope(OpsRunDetail(
            run=OpsRun(
                run_id=item.run_id, job_key=item.job_key, status=item.status,
                created_at=instant(node.get("creationTime")), started_at=item.started_at, ended_at=item.ended_at,
                elapsed_ms=duration(item.started_at, item.ended_at or datetime.now(UTC)),
                max_runtime_ms=int(limit) * 1000 if limit.isascii() and limit.isdigit() and len(limit) <= 9 and 0 < int(limit) <= 86400 else None,
                trigger=item.trigger, parent_run_id=node.get("parentRunId"), root_run_id=run_tags.get("dagster/root_run_id"),
                tags={key: value for key, value in run_tags.items()
                      if key == "concierge/crawl_run_id" and value.isascii() and value.isdigit() and len(value) <= 10
                      and 0 < int(value) <= 2147483647},
                process=None, attempt=None, src_ver=str(node.get("updateTime") or ""),
            ), steps=steps, stall=None, failure=None, signature=None, same_signature_count_30d=None,
            event_cursor=None, allowed_actions=dagster.run_allowed(access, node),
        ), started)

    @router.get("/runs/{run_id}/events", dependencies=[Depends(require_logs)])
    async def events(
        run_id: str, page_size: PAGE = 100, cursor: CURSOR = None, min_level: LogLevel = "DEBUG",
        errors_only: bool = False, step_key: Annotated[str | None, Query(max_length=200)] = None,
    ):
        started = monotonic()
        await run_node(run_id)
        fp = query_fingerprint("dagster-native", {
            "run_id": run_id, "min_level": min_level, "errors_only": errors_only, "step_key": step_key,
        })
        after = decode(cursor, "dagster-events", fp)
        data = await gql("KtOpsConciergeRunEvents", {"runId": run_id, "cursor": after, "limit": page_size},
                         "logsForRun", "EventConnection")
        floor = max(LEVELS.index(min_level), LEVELS.index("ERROR") if errors_only else 0)
        items = []
        try:
            # 다른 실행이 섞였거나 출처가 빠졌으면 필터·커서 발급 전에 페이지 전체를 거부한다.
            rows = data.get("events")
            if not matches_run_events(rows, run_id):
                raise ValueError("실행 이벤트 출처 불일치")
            position = next_event_cursor(
                after=after, has_more=data.get("hasMore"), cursor=data.get("cursor"),
            )
            for index, event in enumerate(rows):
                if any(event.get(field) is not None and not isinstance(event[field], str)
                       for field in ("level", "stepKey", "eventType", "message")):
                    raise TypeError("이벤트 필드 오류")
                level = (event.get("level") or "INFO").upper()
                level = level if level in LEVELS else "INFO"
                key = event.get("stepKey")
                if not matches_event(
                    level=level, allowed_levels=LEVELS[floor:], step=key,
                    steps=(step_key,) if step_key else (),
                ):
                    continue
                ts = event.get("timestamp")
                if ts is None or ts == "":
                    continue
                if type(ts) not in (str, int, float):
                    raise TypeError("이벤트 시각 오류")
                at = datetime.fromtimestamp(float(ts) / 1000, UTC)
                items.append(OpsRunEvent(
                    log_id=f"{run_id}:{ts}:{after or ''}:{index}",
                    at=at, level=level, step_key=key,
                    event=event.get("eventType") or "LOG_MESSAGE",
                    message=redact_text(event.get("message") or "")[:2048],
                ))
        except (TypeError, ValueError, OverflowError, OSError) as exc:
            raise HTTPException(status_code=503, detail=_FAILURE) from exc
        try:
            next_cursor = (
                codec.encode(kind="dagster-events", fingerprint=fp, key=position)
                if position is not None else None
            )
        except ValueError as exc:  # 상한(CURSOR_MAX_LENGTHS)을 넘는 Dagster 원 cursor
            raise HTTPException(status_code=503, detail=_FAILURE) from exc
        return envelope({"items": items}, started, page=OpsPageMeta(page_size=page_size, next_cursor=next_cursor))

    @router.get("/schedules")
    async def schedules(access: Viewer):
        started = monotonic()
        return envelope(OpsScheduleList(items=list(schedule_items(await repository(), access))), started)

    return router
