"""DeepSeek V4 (OpenAI 호환) chat completion 호출 헬퍼.

DeepSeek API는 `https://api.deepseek.com`의 OpenAI 호환 `/chat/completions`를 쓴다.
`deepseek-flash`(DeepSeek-V4.1-Flash)/`deepseek-v4-pro` 모두 JSON 출력
(`response_format={"type":"json_object"}`)을 지원한다(`config.DEEPSEEK_ENGINE_OPTIONS`).
재시도(타임아웃/연결오류/응답 중 끊김/429/5xx)는 Gemini와 같은 `gemini_client.post_json_with_retries`
(Common `retrying.call_with_retries`)를 쓴다.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from typing import Any

from ktc.core.config import get_settings
from ktc.etl.gemini_client import RETRYABLE_STATUS, post_json_with_retries

__all__ = [
    "RETRYABLE_STATUS",
    "DeepSeekRequestError",
    "extract_message_content",
    "post_chat_completion",
    "post_chat_completion_payload",
]


class DeepSeekRequestError(RuntimeError):
    """DeepSeek 호출이 재시도 후에도 실패한 경우(상태코드/모델 포함)."""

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


def _deepseek_error_detail(response: Any) -> str | None:
    """OpenAI 호환 오류 응답(`{"error": {"message": ...}}`)에서 message를 추출한다."""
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


def post_chat_completion(
    *,
    api_key: str,
    model: str,
    prompt: str,
    json_mode: bool = False,
    system_instruction: str | None = None,
    base_url: str | None = None,
    timeout_seconds: float = 120.0,
    temperature: float | None = None,
    max_attempts: int | None = None,
    base_delay_seconds: float | None = None,
    max_delay_seconds: float | None = None,
    jitter: float | None = None,
    sleep: Callable[[float], None] = time.sleep,
) -> str:
    """`/chat/completions`를 호출하고 첫 choice의 message content(문자열)를 반환한다.

    `post_chat_completion_payload`의 편의 wrapper. usage 실측이 필요한 게이트웨이
    (`llm_client`)는 payload 변형을 직접 쓴다.
    """
    payload = post_chat_completion_payload(
        api_key=api_key,
        model=model,
        prompt=prompt,
        json_mode=json_mode,
        system_instruction=system_instruction,
        base_url=base_url,
        timeout_seconds=timeout_seconds,
        temperature=temperature,
        max_attempts=max_attempts,
        base_delay_seconds=base_delay_seconds,
        max_delay_seconds=max_delay_seconds,
        jitter=jitter,
        sleep=sleep,
    )
    return extract_message_content(payload, model=model)


def post_chat_completion_payload(
    *,
    api_key: str,
    model: str,
    prompt: str,
    json_mode: bool = False,
    system_instruction: str | None = None,
    base_url: str | None = None,
    timeout_seconds: float = 120.0,
    temperature: float | None = None,
    max_attempts: int | None = None,
    base_delay_seconds: float | None = None,
    max_delay_seconds: float | None = None,
    jitter: float | None = None,
    sleep: Callable[[float], None] = time.sleep,
    cancelled: Callable[[], bool] | None = None,
) -> dict[str, Any]:
    """`/chat/completions`를 호출하고 응답 JSON 전체(dict)를 반환한다(usage 포함).

    `json_mode=True`이면 `response_format={"type":"json_object"}`로 JSON 출력을 강제한다
    (DeepSeek 요구사항상 프롬프트에 "json"이라는 단어가 포함되어야 한다 — 본 프로젝트
    프롬프트는 모두 JSON 출력을 명시한다). 일시 오류는 사람 유사 백오프로 재시도한다.
    """
    if not api_key:
        raise ValueError("DEEPSEEK_API_KEY가 필요하다")
    settings = get_settings()
    base = (base_url or settings.DEEPSEEK_BASE_URL).rstrip("/")
    if max_attempts is None:
        max_attempts = settings.LLM_RETRY_MAX_ATTEMPTS
    if base_delay_seconds is None:
        base_delay_seconds = settings.LLM_RETRY_BASE_DELAY_SECONDS
    if max_delay_seconds is None:
        max_delay_seconds = settings.LLM_RETRY_MAX_DELAY_SECONDS
    if jitter is None:
        jitter = settings.LLM_RETRY_JITTER

    url = f"{base}/chat/completions"
    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {api_key}",
    }
    messages: list[dict[str, str]] = []
    if system_instruction:
        messages.append({"role": "system", "content": system_instruction})
    messages.append({"role": "user", "content": prompt})
    body: dict[str, Any] = {
        "model": model,
        "messages": messages,
        "stream": False,
    }
    if json_mode:
        body["response_format"] = {"type": "json_object"}
    if temperature is not None:
        body["temperature"] = temperature

    return post_json_with_retries(
        target="deepseek",
        url=url,
        headers=headers,
        body=body,
        api_key=api_key,
        model=model,
        label="DeepSeek",
        error_cls=DeepSeekRequestError,
        error_detail=_deepseek_error_detail,
        timeout_seconds=timeout_seconds,
        max_attempts=max_attempts,
        base_delay_seconds=base_delay_seconds,
        max_delay_seconds=max_delay_seconds,
        jitter=jitter,
        sleep=sleep,
        cancelled=cancelled,
    )


def extract_message_content(payload: dict[str, Any], *, model: str) -> str:
    """응답 payload에서 첫 choice의 message content(문자열)를 꺼낸다."""
    choices = payload.get("choices")
    if not isinstance(choices, list) or not choices:
        raise DeepSeekRequestError("DeepSeek 응답에 choices가 없다", model=model)
    message = choices[0].get("message") if isinstance(choices[0], dict) else None
    content = message.get("content") if isinstance(message, dict) else None
    if not isinstance(content, str) or not content.strip():
        raise DeepSeekRequestError("DeepSeek 응답 content가 비어 있다", model=model)
    return content
