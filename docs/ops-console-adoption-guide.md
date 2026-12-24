# 공용 운영 콘솔 채택 — Codex 인계 가이드 (T-221)

> 2026-12-12 소유자 결정으로 concierge 운영 콘솔의 남은 일은 Codex가 맡는다. 이 문서는 지금까지 병합된 것, 남은 일,
> env 이름, n150 배포 순서, 다른 앱 리뷰에서 반복된 지적을 한곳에 모은다. 계약 정본은 kor-travel-common
> [`docs/architecture/ops-console.md`](https://github.com/digitie/kor-travel-common/blob/main/docs/architecture/ops-console.md)
> (§13.1 체크리스트, §13.2 concierge 메모)와 ADR-022·023이다. 짧은 포인터는 [`ops-console-adoption.md`](ops-console-adoption.md).

## 1. 병합된 것

| PR | 내용 |
|---|---|
| common #121 | 설계에 concierge를 여섯 번째 채택 앱(P1)으로: §1.3 조사 행, §13 "P1 Concierge", §13.2 채택 메모 |
| #298 | 채택 포인터 `ops-console-adoption.md`, T-221 등록 |
| #299 | **데이터 평면.** Common py `0.1.0.dev8`(`060ee844`) + `ops` extra. migration `20261212_0033` — `ops_console` 스키마(common DDL 생성기: 원장 `ops_event`·pending·txmark·watermark, `ops_live_ticket_claim`, `ops_bridge_state`, `ops_action`, `ops_log`, `ops_request_log`, `ops_call_log`). `ktc/core/ops_console.py`: `RequestIdMiddleware`(수신 `X-Request-ID`는 관리자 API 인증과 같은 판정일 때만 신뢰, BFF가 자체 발급), `RequestLogMiddleware`(actor = 관리자 proxy actor), `OpsLogHandler`(WARNING 이상 + `log.tail`, SQLAlchemy `[parameters: …]` 제거), 호출 로그(`http_client()` — 요청 host로 target 분류, 응답 없는 실패도 기록 / Gemini·DeepSeek `recorded_post` / Dagster `bounded_request(sink=)`), API 전용 작은 engine, Dagster run worker `run_telemetry`(op 동안 sink + `run_id`·`step_key`), 종료 flush 상한 5초, 보존 loop(원장 24시간 seq·로그 14일·요청 7일·호출 30일·동작 400일 `done`만). 모든 engine `hide_parameters=True` |
| #300 | **실시간 채널.** `{ops}` = `/api/v1/admin/ops`(`ktc/api/ops.py`): `GET capabilities`(관리자 proxy 인증, `meta.live_cursor`·`ledger_id`), common `build_live_router`로 `WS live`·`GET live/events`(`issue_tickets=False`). topic은 실제로 내는 것만: `dagster.run`·`dagster.step`(브리지), `log.tail`, `x.concierge.crawl_run`. migration `20261212_0034` — `crawl_runs` 행 trigger가 `state` 변화 때만 원장에(데이터는 id·job_type·lane·state 코드, dedupe·data_ref NULL). Dagster 브리지(common `DagsterBridge`, NullPool leader, local·test·e2e에서는 꺼짐, 호출 로그 미기록). run worker DB 세션 `application_name = dagster-run:<id8>`, geo 호출 `X-Request-ID` 전달 |
| #301 | **화면.** ui 0.2.10·tokens 0.1.11(common artifact 16603492602, catalog `02d08af8`). BFF `POST /api/ops/live-ticket`(세션 → same-origin → Origin 허용 목록 → `Sec-Fetch-Site: same-origin` 필수 → 주체별 분당 10회 → `issueOpsTicket`, `sub`은 관리자 이름의 SHA-256 hex). `OpsLiveProvider`(capabilities 시작점부터 `x.concierge.crawl_run` 구독, 이벤트·reset 때 작업 질의 재조회 400ms 묶음, reset은 `resume`, `error:*`는 멈추고 polling), rail 아래 `OpsLiveBadge` |
| #302 | T-221 진행 갱신 |
| #303 | ticket 비밀 정본 이름 `KT_OPS_LIVE_TICKET_SECRET` 우선, 옛 `KTC_OPS_LIVE_TICKET_SECRET`은 정본이 비었을 때만(거부 규칙은 정본에도 그대로, 거부되면 옛 이름으로 넘어가지 않음) |
| Manager #693 | registry `conc` `ops_console` 블록(app `concierge`, API `kor-travel-concierge-api`, origin `KTDM_PROD_URL_CONCIERGE`, DB `kor_travel_concierge`, runtime `kor_travel_concierge_app`), API compose env = 파생물 `KT_OPS_*` 다섯, UI도 ticket 발급 env 셋, `activate-concierge` canonical env 계약에 반영 |
| #306, #307 | n150 라이브 Playwright 추가와 Common dev9·UI 0.2.11 통합 재고정 |
| #308, #309 | Common dev10·UI 0.2.12·tokens 0.1.13, 0035, 로그·호출·로컬 타임라인·Dagster REST와 공용 화면 |
| #310, #311 | 0036 runtime·정비 권한 분리, WebSocket 실행 의존성, 옛 티켓 키 퇴역 |
| #313 | Common Python 0.1.0.dev11·UI 0.2.13·tokens 0.1.14, 0037, 실패 원인별 조회와 Telegram 경보 |

n150에서 Concierge `023c8e5`와 0037을 확인하고 로그인 POST와 공개 HTTPS Playwright 5건을 검증했다. 배포 시점에 Manager는 n150과 odroid 모두 `689c162`였다.
API·MCP·Dagster의 DB 주체는 `kor_travel_concierge_runtime`이다. 옛 Manager root 티켓 키와 API·UI의 이행 별칭을 제거했다.

채택 버전은 Common Python 0.1.0.dev16과 UI 0.2.25·tokens 0.1.26·toast 0.1.25이다. 0037을 유지하고 실패 서명 이벤트를 수신하면 REST로 목록과 상세를 다시 조회한다.

## 2. env 이름

| env | 받는 곳 | 출처(운영) | 비면 |
|---|---|---|---|
| `KT_OPS_LIVE_TICKET_SECRET` | API·UI | Manager 주입(#694, root `.env`) — 32바이트 이상, `KTC_ADMIN_PROXY_SECRET`과 다른 값 | 실시간 채널 꺼짐 |
| `KT_OPS_LIVE_ALLOWED_ORIGINS` | API·UI | `${KTDM_PROD_URL_CONCIERGE}` (scheme://host[:port]만, 경로 금지) | 실시간 채널 꺼짐 |
| `KTC_OPS_LIVE_URL` | UI | root `KOR_TRAVEL_CONCIERGE_UI_OPS_LIVE_URL` = `wss://<concierge API 공개 host>/api/v1/admin/ops/live` | 화면이 live를 쓰지 않음 |
| `KT_OPS_APP`·`KT_OPS_PROMETHEUS_URL`·`KT_OPS_TELEGRAM_BOT_TOKEN`·`KT_OPS_TELEGRAM_CHAT_ID` | API | Manager 파생 | Telegram 두 값이 모두 있을 때 전송한다. 자원 화면은 Prometheus를 읽는다 |
| `KTC_OPS_TELEMETRY_ENABLED`(true)·`KTC_OPS_LOG_LEVEL`(WARNING)·`KTC_OPS_REQUEST_LOG_SAMPLE_RATE`(0.1)·`KTC_OPS_PURGE_INTERVAL_SECONDS`(3600)·`KTC_OPS_DAGSTER_BRIDGE_ENABLED`(true) | API(+ run worker) | 기본값 그대로 | — |

## 3. 실패 원인과 알림

Common Python 0.1.0.dev11의 저장소를 0037로 설치한다. Dagster 브리지는 새로 관측한 종료 이벤트를 실행별로 기록한다. 실패 원인을 서명별로 묶어 `/ops?view=failures`에서 조회한다. 취소는 기본 목록에서 숨긴다. 과거 실행을 일괄 발송하지 않는다.

`KT_OPS_TELEGRAM_BOT_TOKEN`과 `KT_OPS_TELEGRAM_CHAT_ID`를 모두 설정하면 `ops_alert_delivery`에 대기 행을 먼저 커밋한다. 별도 작업이 예약한 뒤 `[concierge]`로 시작하는 경보를 보내고 결과를 기록한다. 전송 직후 결과 기록이 실패하면 예약 만료 후 중복 전송될 수 있다.

### 타임라인과 Dagster

- 요청 타임라인은 Concierge 자체 기록만 읽는다. Geo 호출이 있으면 상대 기록을 포함하지 않았다고 표시한다. `local_only=true`에서는 출처도 Concierge만 표시한다. Geo 서비스 자격은 설정하지 않는다.
- [#319](https://github.com/digitie/kor-travel-concierge/pull/319)에서 검색·주기 갱신·공개 로그 연결을 `/ops?view=dagster`로 합쳤다. 기존 `/dagster` 즐겨찾기는 새 화면으로 이동한다. 기존 요약 API는 제거했다.

### 운영 개요와 메뉴

[Common #158](https://github.com/digitie/kor-travel-common/pull/158)의 공용 메뉴를 레일과 모바일 서랍에서 함께 사용한다.
`/ops/overview`는 관리자가 조회한 Concierge의 실행·대기 목록과 최근 실패 알림만 표시한다.
다음 페이지가 있으면 전체 실행 수를 추정하지 않는다. 인스턴스 전체 대기열은 자원 화면에서만 제공한다.
`/ops` 로그와 기존 상세 주소를 유지하며 스케줄과 센서는 `/ops?view=schedules`로 분리했다.
공용 `OpsLogConsole`은 전체·시스템·실행·감사·요청을 최근 15분·1시간·24시간 단위로 검색한다. 가린 뒤 검색하고 후보 1만 건 안에 페이지를 확정하지 못하면 범위를 좁히도록 안내한다. 검색어가 없을 때만 원천별 건수를 집계한다. 요청 상세는 `local_only=true`로 최초 200건까지 표시한다.
공용 조회 엔진은 첫 행을 고정하지만 DB 전체 스냅샷을 보장하지 않는다. 기간을 생략하거나 다른 분 단위를 쓰는 기존 REST 요청은 이전 방식을 유지한다. 로그와 호출 화면은 탭 복귀 시 관리자 세션을 다시 확인하며 권한 거부 시 기존 기록을 지운다.
데이터셋 신선도는 조회 API가 없어 메뉴에서 제외한다.

### 수집 일정

`/ops/collections`에서 반복 수집의 간격, 다음 확인 때, 최근 실행과 부하를 본다. 화면과 API는 Common 것을 쓴다.

- Concierge에는 정해진 시각에 도는 일정이 없다. 감지기 `concierge_maintenance`가 때가 된 대상을 찾아 큐에 넣고
  `concierge_batch`가 받는다. 그래서 목록에는 "반복 수집" 하나가 있고, 간격은 대상마다 수집 화면에서 바꾼다. 이 화면은 보기만 한다.
- 목록은 `backend/ktc/services/collection_catalog.py`에 적는다. 감지기, job, 일정을 더하거나 이름을 바꾸면 여기도 고친다.
  CI가 `python -m kortravelcommon.collection_spec ktc.services.collection_catalog:CATALOG`로 빠진 설명을 확인한다.
- 대상 수, 때가 된 수, 간격의 범위, 다음 확인 때는 켜 둔 `source_targets`에서 요청할 때마다 센다. Dagster가 답하지 않아도 보인다.
- 실행마다 쓴 CPU, 메모리, 디스크, DB 양은 코드 서버가 재서 `collection_run_load`에 적고, 기록 정리 명령(`ktcctl ops-purge`)이 90일 지난 것을 지운다(migration 0043).

### 자원 조회

Common Python 0.1.0.dev16과 UI 0.2.25, tokens 0.1.26, toast 0.1.25를 사용한다.

관리자 화면 `/ops/resources`에서 `GET /api/v1/admin/ops/resources`를 30초마다 읽는다.
Prometheus는 Manager가 주입한 `KT_OPS_PROMETHEUS_URL`로만 조회한다.
호스트별 I/O 압력과 루트 디스크를 확인하고, 앱별 컨테이너 이름이 수집되지 않으면 표본 누락으로 표시한다.
Odroid는 커널이 PSI를 제공하지 않아 대기율만 확인 불가로 표시한다. 다른 지표의 누락은 계속 감지한다.
호스트 네트워크의 송수신량을 컨테이너별 트래픽으로 더하지 않는다.
Dagster 대기열과 한도는 공유 인스턴스 범위다.

PostgreSQL은 현재 DB의 `ops_monitor.db_activity()`와 통계 뷰를 읽는다.
SQL 원문은 반환하지 않는다. n150에서 비가용인 `pg_stat_statements`는 필요하지 않다.
원천별 장애 시 다른 원천의 정상값과 실제 0은 보존한다.

## 4. n150 배포 순서

배포 절차·rollback의 정본은 [`dagster-adoption.md`](dagster-adoption.md) "전환 절차"·"장애와 rollback"과 로컬 전용 `docs/deploy-runbook.local.md`.

1. **비밀**: n150 root `.env`(`/opt/kor-travel-docker-manager/.env`)에 `KT_OPS_LIVE_TICKET_SECRET_CONCIERGE`(`openssl rand -base64 48`, 값 비출력, admin proxy 비밀과 다른 값)과 `KOR_TRAVEL_CONCIERGE_UI_OPS_LIVE_URL`. 비워 두면 live만 꺼진다. provider 키 저장 암호화 key `KOR_TRAVEL_CONCIERGE_CREDENTIAL_ENCRYPTION_KEY`(Fernet, 값 비출력 생성)도 이 root `.env`가 정본이다 — Manager compose의 필수 값(`${…:?}`)이라 없으면 compose 해석이 멈춘다.
2. **Manager 설치**: n150과 odroid에 같은 병합 리비전을 설치하고 확인한다. n150에서 실행 → `ktdctl targets validate` → `sudo ktdctl ops-monitor provision --dry-run` → `provision` → `verify`. 0036 이후 API는 `kor_travel_concierge_runtime`으로 접속하고 소유자 `kor_travel_concierge_app`은 마이그레이션에 사용한다.
3. **이미지**: 병합 commit `git archive`로 API(`--target api`)·code server(`--target dagster`)·UI 빌드. code server 사용자로 `import ktc.dagster.definitions, kortravelcommon.ops.events` 확인.
4. **drain·중지**: concierge API·MCP·code server의 진행 중 작업이 없게 한 뒤, **0040, 0041, 0042 가운데 하나라도 포함하는 배포는 옛 API·MCP·code server를 멈춘다**(migration부터 새 이미지 활성화까지 옛 이미지가 돌지 않게). 0041 뒤에 옛 API가 저장한 외부 API 키는 새 앱에서 보이지 않고, 0042 뒤에 옛 API가 발급한 키는 새 앱에서 권한이 달라질 수 있다. 0040보다 앞선 앱은 provider 키를 평문으로 읽고 써서, 0040 뒤에는 암호문을 provider 키로 보내거나(호출 실패) 평문 쓰기가 CHECK에 걸려 공용 PostgreSQL 오류 로그(`Failing row contains …`)에 평문이 남는다. 같은 구간에 옛 앱은 `gemini_rate_state`, 새 앱은 `llm_rate_state`로 Gemini 입장을 따로 센다(겹치면 잠깐 한도가 두 배).
5. **migration**: one-shot, 작업 디렉터리 `/app`, `python -m alembic -c /app/alembic.ini upgrade head`(0032 → 0033 → 0034 → 0035, 0036 이후(0036~0043)는 아래 두 역할 인수를 모두 지정한다. 각각 `lock_timeout` 5초 — 실패하면 drain 확인 후 재실행). 0040은 평문 provider 키 행이 있으면 `KTC_CREDENTIAL_ENCRYPTION_KEY`가 있어야 한다. 운영 정본은 Manager root `.env`의 `KOR_TRAVEL_CONCIERGE_CREDENTIAL_ENCRYPTION_KEY` 하나이고, Manager compose가 API·MCP·code server의 `KTC_CREDENTIAL_ENCRYPTION_KEY`로 넘긴다(concierge `.env`의 같은 이름을 덮는다 — concierge `.env`에는 두지 않는다). one-shot은 `docker compose run … kor-travel-concierge-api`로 돌려 같은 값을 받는다. 없으면 아무것도 바꾸지 않고 실패한다. 0041은 저장한 외부 API 키의 암호문을 `provider_api_keys`로 복사한다. 암호화 키가 필요 없고 옛 행은 그대로 둔다. 목록에 없는 암호문 행이 있으면 멈춘다. 0042는 외부 키 표에 열을 더하고 사용량 표를 만든다. 공개 읽기가 아닌 사용 중인 외부 키가 있으면 아무것도 바꾸지 않고 멈춘다. 그런 키는 `API_KEYS`로 옮기거나 폐기한 뒤 다시 실행한다. 0043은 수집 일정과 부하 기록의 새 표만 만들어 옛 이미지에 영향이 없다. 옛 이미지가 도는 동안 올려도 된다. 정비 역할이 부하 기록을 지우므로 두 역할 인수를 빼지 않는다. migration 전에 **새 API 이미지**의 one-shot으로 `python -m kortravelcommon.service_tokens API_KEYS`를 돌려 정적 키의 길이와 예시 값을 확인한다(이전 이미지에는 이 명령이 없다. 값은 출력하지 않는다). 맞지 않으면 새 API가 뜨지 않는다. 화면 서버의 `BACKEND_API_KEY`는 `API_KEYS`의 항목 하나와 같은 값이므로 같은 규칙을 따른다. 바꿀 때는 둘을 함께 바꾼다.
6. **재생성**: Manager root `.env`의 `KOR_TRAVEL_CONCIERGE_{API,MCP,DAGSTER,UI}_IMAGE` 갱신 → `sudo ktdctl compose-boundary activate-concierge --confirm`.
7. **확인**: 로그인 POST 200 + `Set-Cookie`(AGENTS DO NOT 10), API `/health` 응답 헤더 `X-Request-ID`, `ops_console.ops_request_log`·`ops_call_log`에 행(유지보수 run 뒤 `run_id` 채움), `ops_event`에 `dagster.run`·`x.concierge.crawl_run`, `ops_event_pending` 0, `pg_stat_activity`에 `dagster-run:%`(run 중), API 로그에 `Dagster 조회 실패` 반복 없음, 관리자 화면 배지 `live`, 작업 시작 시 목록 즉시 갱신, 다른 Origin으로 ticket route 403, 같은 ticket 재사용 4401, `ktc_ops_telemetry_records_total{outcome="dropped"}` 증가 없음.
   code server location이 적재되지 않으면(Dagster UI에 location 오류) `KTC_CREDENTIAL_ENCRYPTION_KEY` 형식(쉼표로 구분한 Fernet 44자 key)을 먼저 확인한다 — API처럼 정의 적재 때 key 형식을 검사한다.
   Playwright의 `E2E_BASE_URL`은 실시간 티켓 허용 목록과 같은 공개 HTTPS UI origin을 사용한다.
8. 소유자: OPNsense HAProxy concierge API backend의 WS upgrade 허용·`timeout tunnel` ≥ 60초.
9. **되돌리기**: 아래 셋 가운데 맞는 것을 고른다. `alembic downgrade`는 새 이미지의 one-shot으로 돌린다.
   - **이미지만 되돌린다.** 배포한 뒤 화면에서 외부 API 키를 넣거나 바꾸거나 지우지 않았고, `provider-keys rotate` 뒤에 옛 암호화 키를 빼지도 않았을 때만 한다. 이전 이미지는 남아 있는 옛 행을 읽는다. 발급한 외부 키도 통한다. 단, 이전 이미지는 만료일·한도·사이트를 모르므로 그런 키는 먼저 폐기하거나 제한을 비운다.
   - **0043은 되돌리지 않는다.** 새 표만 있어 이전 이미지는 0043이 적용된 DB에서 그대로 뜬다. 내리면(`alembic -x runtime_role=… -x maintenance_role=… downgrade 20261223_0042`) 부하 기록만 사라진다. 역할 인수를 빼면 정비 역할에 준 `public` 스키마 사용 권한이 남는다.
     이전 이미지에는 0043 파일이 없어 그 이미지의 `alembic` 명령은 실패한다. 내릴 때도 새 이미지로 돌리고, 기록 정리 이미지를 먼저 이전 것으로 바꾼다.
   - **0041까지 되돌린다.** 위 조건에 하나라도 맞지 않으면 새 앱을 멈추고 `alembic downgrade 20261218_0040`을 돌린 뒤 이전 이미지를 띄운다. 저장한 외부 API 키의 지금 상태가 옛 행에 반영된다. 0042도 함께 내려가므로 사용량 기록이 지워지고, 제한이 있는 사용 중인 외부 키가 있으면 멈춘다. 그런 키는 먼저 폐기하거나 제한을 비운다.
   - **0040까지 되돌린다.** **먼저** 새 앱을 멈추고 같은 key로 `alembic downgrade 20261218_0039`(암호문 → 평문, CHECK·hint 제거)를 돌린 뒤 이전 이미지 태그 → `activate-concierge`(옛 이미지는 평문을 읽는다). 더 내려야 하면 `alembic downgrade 20261212_0032`(trigger·`ops_console` 스키마 제거 — 관측 데이터만; 0038 downgrade는 운영자 확정 행이 있으면 55000으로 거절한다). env만 비우면 live만 꺼진다.
10. **암호화 키 분실 복구**: 저장한 외부 API 키를 지금 암호화 키 목록으로 풀 수 없으면 설정 화면은 "읽을 수 없음"으로 보이고 `ktcctl provider-keys rotate`도 아무것도 바꾸지 않고 실패한다. 화면의 "저장한 값 지우기"나 `ktcctl provider-keys clear <이름>`(암호화 키 불필요)으로 지우고 다시 저장한다. 상태는 `ktcctl provider-keys status`로 값 없이 본다.

## DB 역할 전환

Manager #700의 one-shot으로 `kor_travel_concierge_runtime`을 준비한다. 운영 관측 보존 작업에는 같은 DB에 별도 로그인
`kor_travel_concierge_ops_maintenance`를 준비한다. 두 역할에 필요한 접속 권한을 주고, 객체 소유와 역할 구성원 자격을 두지 않는다.

1. 기존 소유자 접속으로 0036을 적용한다. 두 역할 설정을 함께 넘긴다.

   ```bash
   python -m alembic -c /app/alembic.ini \
     -x runtime_role=kor_travel_concierge_runtime \
     -x maintenance_role=kor_travel_concierge_ops_maintenance upgrade head
   ```

2. runtime 접속으로 업무 읽기·쓰기, 운영 콘솔 조회, `emit_event` 실행, 원장 직접 쓰기 거부를 확인한다. 새 runtime 역할의
   `ops_monitor.contract_version()`도 확인한다.
3. 격리된 one-shot에서 정비 전용 DB 접속을 `DATABASE_URL`로 받아 `python -m ktc.cli ops-purge`를 실행한다. 현행 1시간
   주기로 실행할 수 있고 모든 보존 대상이 성공하는지 확인한다. 정비·소유 접속 값은 API·MCP·Dagster에 넘기지 않는다.
4. `KTC_OPS_PURGE_INTERVAL_SECONDS=0`으로 API 자체 삭제를 끈다. Manager root `.env`의
   `KOR_TRAVEL_CONCIERGE_DOCKER_DATABASE_URL`을 runtime 접속으로 바꾸고 `activate-concierge` 후 운영 검증을 반복한다.

되돌릴 때 앱 접속과 API 보존 주기를 먼저 원복한다. 권한까지 회수할 때는 0036 적용 때와 같은 `-x` 설정으로
`downgrade 20261213_0035`를 실행한다. 별도 역할을 쓰지 않는 배포는 `-x`를 생략해 기존 동작을 유지한다.

## 5. 리뷰에서 반복된 지적(다른 앱 채택 때도 나온 것)

- **예외 문장으로 비밀 유출**: `OpsLogHandler`는 예외 문장을 저장한다. SQLAlchemy는 bind 값을 문장에 싣는다 → 모든 engine `hide_parameters=True` + handler에서 한 번 더 제거.
- **요청 ID 신뢰 경계**: BFF가 브라우저 헤더를 통째로 넘기면 브라우저가 고른 `X-Request-ID`가 "신뢰" 경로로 들어온다 → BFF가 버리고 자체 발급, API는 관리자 인증과 같은 판정일 때만 신뢰.
- **종료 상한**: `QueueCallSink.stop`의 마지막 flush에는 상한이 없다 → 여러 sink를 `gather`로 함께 `wait_for`(하나씩 timeout을 걸면 첫 sink만 취소된다).
- **업무 pool 분리**: 관측 기록·보존 삭제·브리지는 업무 engine을 쓰지 않는다(작은 전용 engine, 문장·잠금 timeout).
- **`emit_event` 인자 순서**: `(topic, key, kind, data, dedupe_key, data_ref)` — 5번째는 dedupe다. 실행별 키를 dedupe에 넣으면 첫 이벤트 뒤가 모두 버려진다.
- **ticket 비밀 분리**: ticket은 브라우저에 보인다 → 관리자 쓰기 경계 비밀에서 파생하지 않는다. 길이·자리표시자·같은 값 거부. 정본 값이 유효하지 않으면 실시간 채널을 끈다.
- **Origin 정규화 일치**: BFF(JS `URL`)와 API(Python `urlsplit`)가 같은 결과를 내야 한다 — 비 ASCII·`//` 없는 형식·역슬래시·경로·`null`·wildcard는 거부.
- **원장 reset 처리**: reset 뒤 subs를 갈아끼우면 hook이 같은 키로 보고 무시한다 → 클라이언트 `resume(since, ledgerId)`. capabilities `ledger_id`와 hello `ledger_id`가 같아야 한다(시험 있음).
- **React Doctor `no-fetch-in-effect`**: 시작점 조회는 effect가 아니라 `useQuery`(`retryDelay`).
- **Manager 계약**: UI·API env를 더하면 `c6c_deployment.py`의 concierge canonical env 정확 allowlist와 시험(`test_docker_service_config`·`test_concierge_activation`·`test_compose_references`)도 같이 고친다 — 빠뜨리면 `activate-concierge`가 거부한다.
- **브리지 호출 로그 잡음**: 2~5초 polling을 호출 로그에 남기면 하루 수만 행 → 브리지 GraphQL은 기록하지 않는다.
