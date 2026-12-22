"""Gemini `generateContent` 공용 호출 헬퍼.

여러 ETL 모듈이 동일한 `generateContent` 엔드포인트를 호출하므로, 전송과 일시적
오류 재시도(타임아웃·연결오류·429·5xx 지수 백오프)를 한 곳으로 모은다. 비재시도
오류(그 외 4xx 등)는 즉시 전파한다. Gemini가 과부하 시 반환하는 503은 이 재시도로
완화한다(이슈 대응).

재시도 루프 자체는 Common `retrying.call_with_retries`다(`post_json_with_retries` — DeepSeek와 공용).
과금되는 LLM POST라 "무엇을 다시 보낼지"는 앱이 정한다: 예외는 `requests` 전송 예외(설정 오류 제외),
응답은 `RETRYABLE_STATUS`. 간격은 Common `backoff_seconds`(지수·상한·아래쪽 jitter)와 429·503의
`Retry-After`(상한에서 자른 값) 중 큰 값이다.
"""

from __future__ import annotations

import math
import time
from collections.abc import Callable
from concurrent.futures import CancelledError as ThreadCancelledError
from typing import Any

import requests
from kortravelcommon.backoff import retry_after_seconds
from kortravelcommon.ops.redaction import redact_text
from kortravelcommon.retrying import RetryCancelled, RetryPolicy, call_with_retries

from ktc.core import ops_console
from ktc.core.config import get_settings

GEMINI_API_BASE_URL = "https://generativelanguage.googleapis.com/v1beta"

# Gemini가 일시적으로 반환하는 상태코드(과부하/속도제한). 지수 백오프로 재시도한다.
RETRYABLE_STATUS = frozenset({429, 500, 502, 503, 504})

# URL/스키마 오류 등 재시도해도 절대 성공하지 않는 예외(설정 버그) — 넓힌 RequestException
# 캐치에서 이들만 제외해 즉시 실패시킨다(그 외 ChunkedEncodingError 등 네트워크성 예외는
# 재시도 대상으로 남긴다).
_NON_RETRYABLE_REQUEST_EXC: tuple[type[Exception], ...] = (
    requests.exceptions.MissingSchema,
    requests.exceptions.InvalidSchema,
    requests.exceptions.InvalidURL,
    requests.exceptions.InvalidHeader,
    requests.exceptions.URLRequired,
    requests.exceptions.TooManyRedirects,
)


class GeminiRequestError(RuntimeError):
    """Gemini 호출이 재시도 후에도 실패한 경우(상태코드/모델 포함)."""

    def __init__(
        self,
        message: str,
        *,
        status_code: int | None = None,
        model: str | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.model = model


def _clip(value: Any, limit: int = 240) -> str:
    """외부 provider 오류를 진단 로그/last_error에 남길 짧은 한 줄로 정리한다."""
    return " ".join(str(value).split())[:limit]


def mask_provider_secret(value: str, api_key: str) -> str:
    """`last_error`(DB·운영 콘솔에 노출)에 API 키가 그대로 남지 않도록 가린다.

    키는 헤더로만 보내지만 provider 오류 응답이 요청 컨텍스트를 반향할 수 있다. 이번 호출의
    키 원문을 먼저 지우고, 나머지 키·Authorization 형태(URL 밖의 맨 `?key=`, scheme 없는
    `Authorization:` 포함)는 Common 가림 규칙(`ops.redaction`)에 맡긴다(Gemini·DeepSeek 공용).
    """
    if api_key:
        value = value.replace(api_key, "[REDACTED]")
    return redact_text(value)


def retry_after_floor(response: Any, *, max_delay_seconds: float) -> float:
    """429·503의 `Retry-After`(초 또는 HTTP-date)를 상한 안에서 대기 하한으로 돌려준다.

    헤더가 없거나 해석할 수 없으면 0이다. 서버 값을 무한정 따르지 않도록 재시도 상한에서 자른다.
    """
    headers = getattr(response, "headers", None)
    value = headers.get("Retry-After") if headers is not None else None
    seconds = retry_after_seconds(value if isinstance(value, str) else None)
    return 0.0 if seconds is None else min(seconds, max_delay_seconds)


def _gemini_error_detail(response: Any) -> str | None:
    """Gemini 표준 오류 응답(`{"error": {"message": ...}}`)에서 message를 추출한다."""
    try:
        payload = response.json()
    except ValueError:
        return None
    if not isinstance(payload, dict):
        return None
    error = payload.get("error")
    if isinstance(error, str):
        return _clip(error)
    if not isinstance(error, dict):
        return None
    message = error.get("message")
    return _clip(message) if message is not None else None


def _policy(
    max_attempts: int, base_delay_seconds: float, max_delay_seconds: float, jitter: float
) -> RetryPolicy:
    # Common은 0초 간격을 받지 않는다 — 0(시험·즉시 재시도)은 가장 작은 양수로 둔다.
    base = base_delay_seconds if base_delay_seconds > 0 else math.ulp(0.0)
    cap = max(max_delay_seconds, base)
    return RetryPolicy(
        max_attempts=max(1, max_attempts),
        base_seconds=base,
        cap_seconds=cap,
        jitter=min(max(jitter, 0.0), 1.0),
        max_retry_after_seconds=cap,
    )


def post_json_with_retries(
    *,
    target: str,
    url: str,
    headers: dict[str, str],
    body: dict[str, Any],
    api_key: str,
    model: str,
    label: str,
    error_cls: type[Exception],
    error_detail: Callable[[Any], str | None],
    timeout_seconds: float,
    max_attempts: int,
    base_delay_seconds: float,
    max_delay_seconds: float,
    jitter: float,
    sleep: Callable[[float], None],
    cancelled: Callable[[], bool] | None,
) -> dict[str, Any]:
    """LLM JSON POST 하나를 Common `call_with_retries`로 보내고 2xx JSON을 돌려준다(Gemini·DeepSeek 공용).

    `error_cls(message, status_code=..., model=...)`로 실패를 올린다. 취소는 기존과 같은
    `concurrent.futures.CancelledError`다(`llm_client._call_in_thread`가 기대).
    """

    def attempt(number: int) -> Any:
        try:
            return ops_console.recorded_post(
                target, url, attempt=number, headers=headers, json=body, timeout=timeout_seconds
            )
        except _NON_RETRYABLE_REQUEST_EXC as exc:
            # URL/스키마 설정 오류는 재시도해도 항상 같은 방식으로 실패한다 — 즉시 실패시킨다.
            raise error_cls(
                f"{label} 호출 실패(요청 구성 오류, model={model}, "
                f"error={type(exc).__name__}: {mask_provider_secret(_clip(exc), api_key)})",
                model=model,
            ) from exc

    def hinted_wait(outcome: object) -> float | None:
        # 429·503 응답의 `Retry-After`만 따르고, 상한에서 자른다(상한을 넘었다고 포기하지 않는다).
        if isinstance(outcome, BaseException) or getattr(outcome, "status_code", None) not in {429, 503}:
            return None
        return retry_after_floor(outcome, max_delay_seconds=max_delay_seconds) or None

    try:
        response = call_with_retries(
            attempt,
            policy=_policy(max_attempts, base_delay_seconds, max_delay_seconds, jitter),
            # ChunkedEncodingError 등 응답 중 끊김도 `RequestException` 하위라 함께 재시도한다.
            should_retry=lambda exc: isinstance(exc, requests.exceptions.RequestException),
            retry_result=lambda resp: resp.status_code in RETRYABLE_STATUS,
            retry_after=hinted_wait,
            cancelled=cancelled,
            sleep=sleep,
        )
    except RetryCancelled as exc:
        raise ThreadCancelledError("실행 종료로 LLM 재시도를 중단합니다.") from exc
    except requests.exceptions.RequestException as exc:
        raise error_cls(
            f"{label} 호출 실패(일시 오류 재시도 소진, status=None, model={model}, "
            f"error={type(exc).__name__}: {mask_provider_secret(_clip(exc), api_key)})",
            status_code=None,
            model=model,
        ) from exc
    status = response.status_code
    if 200 <= status < 300:
        return response.json()
    detail = error_detail(response)
    if status in RETRYABLE_STATUS:
        message = f"{label} 호출 실패(일시 오류 재시도 소진, status={status}, model={model}"
    else:
        message = f"{label} 호출 실패(status={status}, model={model}"
    if detail:
        message += f", message={mask_provider_secret(detail, api_key)}"
    raise error_cls(message + ")", status_code=status, model=model)


def post_generate_content(
    *,
    api_key: str,
    model: str,
    body: dict[str, Any],
    timeout_seconds: float = 120.0,
    max_attempts: int | None = None,
    base_delay_seconds: float | None = None,
    max_delay_seconds: float | None = None,
    jitter: float | None = None,
    sleep: Callable[[float], None] = time.sleep,
    cancelled: Callable[[], bool] | None = None,
) -> dict[str, Any]:
    """`generateContent`를 호출하고 JSON 응답(dict)을 반환한다.

    일시적 오류(타임아웃/연결오류/429/5xx)는 느린 지수 백오프로 최대 `max_attempts`회
    재시도한다. 그 외 HTTP 오류(4xx 등)는 즉시 `GeminiRequestError`로 던진다. 재시도
    파라미터를 주지 않으면 `Settings`의 `LLM_RETRY_*` 값을 쓴다. `sleep`은 테스트에서 주입한다.
    """
    if not api_key:
        raise ValueError("GEMINI_API_KEY가 필요하다")
    settings = get_settings()
    return post_json_with_retries(
        target="gemini",
        url=f"{GEMINI_API_BASE_URL}/models/{model}:generateContent",
        headers={"Content-Type": "application/json", "X-goog-api-key": api_key},
        body=body,
        api_key=api_key,
        model=model,
        label="Gemini",
        error_cls=GeminiRequestError,
        error_detail=_gemini_error_detail,
        timeout_seconds=timeout_seconds,
        max_attempts=settings.LLM_RETRY_MAX_ATTEMPTS if max_attempts is None else max_attempts,
        base_delay_seconds=(
            settings.LLM_RETRY_BASE_DELAY_SECONDS if base_delay_seconds is None else base_delay_seconds
        ),
        max_delay_seconds=(
            settings.LLM_RETRY_MAX_DELAY_SECONDS if max_delay_seconds is None else max_delay_seconds
        ),
        jitter=settings.LLM_RETRY_JITTER if jitter is None else jitter,
        sleep=sleep,
        cancelled=cancelled,
    )
