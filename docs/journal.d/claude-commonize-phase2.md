## 2026-12-17 — Common 공용화 2단계 backend 채택(임시 통합 pin)

- Python Common을 임시 통합 브랜치 `claude/commonize-integration` `8b0797f`(#228·#229·#231·#232·#235·#236·#239·#243·#249 합본)에 고정했다. backend·Dagster extra에 `pg`를 더했고 프런트 정책·psycopg 정책 CI 참조도 같은 SHA다. 릴리스가 나오면 릴리스 커밋으로 다시 고정한다.
- 호출 로그: `ops_console`의 자체 `CallLogTransport`·`target_for`를 Common `AsyncCallLogTransport(target=host_target(...))`로 바꿨다. 설정 URL(geo·RustFS) host는 client를 만들 때 더한다. `recorded_post`(requests)는 Common `record_call`로 기록한다.
- 가림: `mask_provider_secret`의 맨 `?key=`·scheme 없는 `Authorization:` 보강 정규식을 지웠다(Common #229가 덮는다).
- 재시도: Gemini·DeepSeek 루프를 `gemini_client.post_json_with_retries`(Common `call_with_retries`) 하나로 합쳤다. `human_like_retry_delay`와 `rng` 인자는 없어졌다. 간격은 Common `backoff_seconds`(아래쪽 jitter)이고 429·503 `Retry-After`는 상한에서 자른 하한이다. 취소는 기존처럼 `concurrent.futures.CancelledError`다. YouTube Data API `_get`과 지오코딩 `request_with_backoff`도 `acall_with_retries`로 바꿨다(YouTube는 이제 응답 `Retry-After`를 하한으로 따른다).
- provider 실패 판정: `admin_region_refresh.is_transient_http_error`와 `classify_geocode_exception`의 HTTP 분기를 Common `provider_errors.is_transient`로 바꿨다. 501·505 등 목록 밖 5xx는 이제 일시 오류가 아니다. `transcript._classify_exception`은 자막 결과 코드(no_captions·blocked 등) 문자열 판정이라 그대로 둔다.
- 입장 제한: `gemini_rate_limiter`를 Common `outbound_rate.PgRateLimiter`로 위임했다. 표는 새 `llm_rate_state`(text key: `gemini`·`openai`·`anthropic`)이고 migration `20261218_0039`가 `rate_state_ddl`로 만들고 옛 `gemini_rate_state` 행이 있으면 옮긴다. 옛 표는 rollback 이미지를 위해 지우지 않는다(후속 정리). ORM은 `LlmRateState`로 바꿨고 Common DDL과 열이 같은지 시험한다.
- 그 밖: `region_gate`는 Common 모듈로 교체·삭제, `process_slots`는 Common `reserve` 위에 concierge 정책(pool·단위)만 남긴 adapter, `ktc.process_guard`는 지우고 `python -m kortravelcommon.process_guard --env KTC_PROVIDER_GUARD_PID`로 띄운다. DB bootstrap lock은 Common `xact_advisory_lock`.
- 문서 조각: `scripts/assemble_fragments.py`·시험을 지우고 `docs/fragments.toml` + Common `fragments-check.yml` 재사용 workflow로 바꿨다. 명령 예시는 `python3 ../kor-travel-common/tools/fragments.py …`다.
- 남긴 것: `dagster/runtime.py` claim·lease(`CrawlRun` 상태 기계와 한 몸 — Common도 앱에 두라고 함), `hashtextextended` 키 advisory lock들(Common 키 유도와 값이 달라 배포 중 혼재 위험), `autoflush=False`로 잡는 서비스 xact lock.
- 다음: Common 릴리스 뒤 Python·npm 고정을 릴리스 커밋으로 바꾸고 ready로 전환한다. 운영 DB의 `gemini_rate_state` 정리 migration은 관측 뒤 별도 PR.
