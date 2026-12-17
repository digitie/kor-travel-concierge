## 2026-12-17 — backend 공용화 1단계: 목록 cursor·준비 확인·LLM 재시도·마스킹

- 목록 API(작업·장소·검수·테마)의 cursor를 Common `ops.cursor`의 서명 cursor(`CursorCodec`, `query_fingerprint`)로 바꿨다. 서명 키는 관리자 proxy 비밀에서 목록 전용으로 도출하고, 비밀이 없는 로컬은 프로세스 수명 키를 쓴다. 배포 직후에는 이전 형식 cursor가 400으로 거절되므로 화면은 첫 페이지부터 다시 읽는다. Common은 2048자를 넘는 cursor를 거절하므로 경로 상한도 2048자로 맞추고, 테마 정렬 키의 긴 제목·검색어는 JSON 360바이트 예산 안의 접두 + 해시로 줄였다(제어 문자 포함). 그래도 넘으면 되읽을 수 없는 cursor를 내보내지 않고 즉시 실패한다.
- `/readyz`를 추가했다. Common `health.bounded_probe`로 DB에 2초 안에 닿는지만 보고, 실패 원문 없이 503을 돌려준다. `/health`는 그대로 생존 확인이다.
- Gemini·DeepSeek 재시도는 429·503의 `Retry-After`를 Common `backoff.retry_after_seconds`로 읽어 재시도 상한 안에서 대기 하한으로 쓴다. 오류 마스킹은 두 클라이언트가 공유하고 Common `ops.redaction`을 쓴다(URL 밖 `?key=`와 scheme 없는 Authorization만 로컬 보강).
- 쓰이지 않던 `ktc/core/logging.py`(`mask_secret`)를 지웠다. `scheduler/db_retry.py`와 `telemetry.py`는 이미 Common `pg_errors`·`backoff`·`prometheus_http`를 쓰고 있어 그대로 둔다.
- 다음: Common `CursorCodec`에 종류별 최대 길이 옵션을 요청한다(장소 이름에 제어 문자가 많은 극단 사례 대비). Common에 일시 DB 오류 판정(SQLSTATE 08·57P0x·40001·40P01·55P03)과 위 두 마스킹 형태를 올리고 로컬 보강을 걷어낸다.
