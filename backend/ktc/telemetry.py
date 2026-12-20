"""Prometheus용 저카디널리티 운영 지표."""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from kortravelcommon.prometheus_http import (
    gauge_refresh_loop,
    initialize_closed_labels,
    metric_method,
    metric_route,
)
from kortravelcommon.secrets import SECRET_DECRYPT_FAILED, SECRET_KEY_MISSING
from prometheus_client import (
    GC_COLLECTOR,
    PLATFORM_COLLECTOR,
    PROCESS_COLLECTOR,
    REGISTRY,
    Counter,
    Gauge,
    Histogram,
    ProcessCollector,
)
from sqlalchemy import func, select

from ktc.models import CrawlRun, RunState, SystemSetting

# prometheus_client의 기본 수집기(process/platform/gc)는 접두어가 없어 kor-travel
# 계열의 서비스별 네임스페이스 규약(concierge=ktc_, docker-manager=ktdm_)을 벗어난다.
# 기본 수집기를 해제하고, 값이 있는 process 지표만 ktc_ namespace로 다시 등록한다
# (플랫폼 정보·GC 통계는 운영상 가치가 낮아 다시 등록하지 않는다).
for _default_collector in (PROCESS_COLLECTOR, PLATFORM_COLLECTOR, GC_COLLECTOR):
    try:
        REGISTRY.unregister(_default_collector)
    except KeyError:
        pass
ProcessCollector(namespace="ktc")

HTTP_REQUESTS = Counter(
    "ktc_http_requests",
    "HTTP 요청 수",
    ("method", "path", "status"),
)
HTTP_REQUEST_DURATION = Histogram(
    "ktc_http_request_duration_seconds",
    "HTTP 요청 처리 시간(초)",
    ("method", "path"),
)
RUN_ACTIONS = Counter(
    "ktc_run_actions",
    "작업 제어 동작 수",
    ("action", "result"),
)
RUNS_BY_STATE = Gauge(
    "ktc_crawl_runs",
    "현재 작업 수",
    ("job_type", "state"),
)
RUN_ERRORS_BY_KIND = Gauge(
    "ktc_crawl_run_errors",
    "실패 상태 작업의 원인 분류별 수",
    ("job_type", "kind"),
)
GEOCODE_PROVIDER_ERRORS = Counter(
    "ktc_geocode_provider_errors",
    "지오코딩 보조 provider(Kakao·NCP) 호출 실패 수 — 파이프라인은 빈 후보로 계속한다",
    ("provider", "kind"),
)
SECRET_CODES = (SECRET_KEY_MISSING, SECRET_DECRYPT_FAILED)
SECRET_UNREADABLE = Gauge(
    "ktc_secret_unreadable",
    "저장한 공급자 키 중 해당 오류로 읽지 못하는 값이 있으면 1",
    ("code",),
)
initialize_closed_labels(SECRET_UNREADABLE, SECRET_CODES)

RUN_METRICS_REFRESH_SUCCESS = Gauge(
    "ktc_crawl_run_metrics_refresh_success",
    "작업 DB 지표의 마지막 갱신 성공 여부(1=성공, 0=실패)",
)

RUN_METRICS_LAST_SUCCESS = Gauge(
    "ktc_crawl_run_metrics_refresh_last_success_timestamp_seconds",
    "작업 DB 지표를 마지막으로 갱신한 시각(Unix 초)",
)

_LABEL_RE = re.compile(r"[^A-Za-z0-9_.:/{}-]+")


def label_value(value: Any, *, max_length: int = 120) -> str:
    """사용자 입력이 지표 label이 되지 않도록 안전하고 짧게 정규화한다."""
    normalized = _LABEL_RE.sub("_", str(value).strip())
    return normalized[:max_length] or "unknown"


def request_path(request: Any) -> str:
    """FastAPI route template을 쓰고, 매칭되지 않은 요청은 한 시계열로 묶는다."""
    return label_value(metric_route(request.scope, unmatched="/unmatched"))


def record_http_request(
    *, method: str, path: str, status_code: int, duration_seconds: float
) -> None:
    """HTTP 지표를 기록한다. 원시 URL, query, job ID는 label로 저장하지 않는다."""
    normalized_method = metric_method(method)
    normalized_path = label_value(path)
    HTTP_REQUESTS.labels(
        normalized_method, normalized_path, str(int(status_code))
    ).inc()
    HTTP_REQUEST_DURATION.labels(normalized_method, normalized_path).observe(
        max(0.0, duration_seconds)
    )


def record_run_action(*, action: str, result: str) -> None:
    """작업 제어 동작을 저카디널리티 label로 기록한다."""
    RUN_ACTIONS.labels(
        label_value(action, max_length=32), label_value(result, max_length=32)
    ).inc()


def classify_error(error: str | None) -> str:
    """사용자에게 노출되는 오류 문자열을 운영용 원인 종류로 분류한다."""
    value = (error or "").lower()
    if any(
        token in value for token in ("timeout", "timed out", "네트워크", "connection")
    ):
        return "network"
    if "youtube api" in value or (
        "youtube" in value
        and ("호출" in value or "quota" in value or "쿼터" in value)
    ):
        if "quota" in value or "쿼터" in value:
            return "youtube_quota"
        return "youtube_api"
    if any(token in value for token in ("validation", "검증", "입력")):
        return "validation"
    return "unknown"


_Counts = dict[tuple[str, str], int]
_Snapshot = tuple[_Counts, _Counts, set[str]]


async def _load_run_metrics() -> _Snapshot:
    """수집 요청은 DB를 열지 않는다. 세션을 반환한 뒤 완전한 집계만 게시한다."""
    from ktc.core.database import async_session_factory
    from ktc.services import settings_service

    async with async_session_factory() as session:
        state_rows = (
            await session.execute(
                select(CrawlRun.job_type, CrawlRun.state, func.count()).group_by(
                    CrawlRun.job_type, CrawlRun.state
                )
            )
        ).all()
        failed_rows = (
            await session.execute(
                select(CrawlRun.job_type, CrawlRun.last_error).where(
                    CrawlRun.state == RunState.FAILED
                )
            )
        ).all()

        # 설정 화면과 같은 판정만 공유한다. 이름·값·힌트는 스냅샷에 넣지 않는다.
        rows = await session.scalars(
            select(SystemSetting).where(
                SystemSetting.key.in_(tuple(settings_service.SECRET_ENV_ATTRS)),
                SystemSetting.value != "",
            )
        )
        cipher = settings_service.credential_cipher()
        unreadable = {
            error
            for row in rows
            if (error := settings_service.secret_status(row, "", cipher).error) is not None
        }

    state_counts: dict[tuple[str, str], int] = defaultdict(int)
    for job_type, state, count in state_rows:
        state_counts[(label_value(job_type), label_value(state))] += int(count)

    error_counts: dict[tuple[str, str], int] = defaultdict(int)
    for job_type, last_error in failed_rows:
        error_counts[(label_value(job_type), classify_error(last_error))] += 1

    return state_counts, error_counts, unreadable


def _publish_run_metrics(snapshot: _Snapshot) -> None:
    state_counts, error_counts, unreadable = snapshot
    for code in SECRET_CODES:
        SECRET_UNREADABLE.labels(code).set(int(code in unreadable))
    RUNS_BY_STATE.clear()
    for (job_type, state), count in state_counts.items():
        RUNS_BY_STATE.labels(job_type, state).set(count)

    RUN_ERRORS_BY_KIND.clear()
    for (job_type, kind), count in error_counts.items():
        RUN_ERRORS_BY_KIND.labels(job_type, kind).set(count)
    RUN_METRICS_LAST_SUCCESS.set_to_current_time()
    RUN_METRICS_REFRESH_SUCCESS.set(1)


def mark_run_metrics_refresh_failed() -> None:
    """DB 집계가 실패했음을 stale gauge와 구분할 상태 지표에 남긴다."""
    RUN_METRICS_REFRESH_SUCCESS.set(0)


@asynccontextmanager
async def run_metrics_lifespan(*, enabled: bool) -> AsyncIterator[None]:
    """수집 요청과 별개로 한 세션씩 열어 마지막 정상 집계를 유지한다."""
    if not enabled:
        yield
        return

    async with gauge_refresh_loop(
        _load_run_metrics,
        _publish_run_metrics,
        interval_seconds=30,
        timeout_seconds=10,
        on_failure=mark_run_metrics_refresh_failed,
    ):
        yield
