# kor-travel-common 공용 운영 콘솔(ops console) — concierge 채택 포인터

> **정본은 kor-travel-common이다.** 설계 [`docs/architecture/ops-console.md`](https://github.com/digitie/kor-travel-common/blob/main/docs/architecture/ops-console.md)
> (accepted 2026-12-12; concierge 행은 common PR #121 — §1.3·§13 "P1 Concierge"·§13.2 채택 메모),
> 결정 [ADR-022](https://github.com/digitie/kor-travel-common/blob/main/docs/adr/022-ops-live-websocket-protocol-and-fanout.md)(WS 실시간 채널·이벤트 원장·fan-out),
> [ADR-023](https://github.com/digitie/kor-travel-common/blob/main/docs/adr/023-ops-telemetry-commonization-reopens-adr-020.md)(요청 ID·로그·호출 로그 공통화).
> 이 문서는 concierge에 무엇을 뜻하는지만 요약하고 계약을 복사하지 않는다. 작업은 [`tasks.md`](tasks.md) T-221.

## 단계

소유자가 2026-12-12 concierge를 **P1**에 더했다(Map·PinVi와 같은 단계). common P0(py `ops` extra, ui `@kor-travel/ui/ops`)는 py
`0.1.0.dev8`(`060ee844`)·ui 0.2.10/tokens 0.1.11/toast 0.1.10으로 나왔다. 공용 화면 부품(파이프라인·로그·호출·타임라인)은 common에서
만들어지는 중이며 concierge는 그것을 소비만 한다.

## concierge에 뜻하는 것

- **대체되는 자산**: `GET /admin/dagster/summary` + `/dagster` 화면(common `DagsterOperations`, polling) → 공용 카탈로그·실행 상세·
  실패 알림 + 원장 WS. 앱 로컬 system 로그 표·요청 ID는 없으므로 새로 생긴다(`ops_log`·`ops_request_log`·`ops_call_log`).
- **남는 자산**: `crawl_runs`(업무 작업 큐·단계 로그 JSON)는 업무 정본으로 그대로 두고, 관리자 셸 "운영" 묶음의 **앱 확장 칸**으로 보인다.
  상태 변화는 앱 확장 topic `x.concierge.crawl_run`(같은 transaction `emit_event`). Prometheus `/metrics`(`ktc_*`)도 그대로다.
- **`{ops}` 접두**: API `/admin/ops`(BFF 전용 `/admin/*` 아래 — 기존 admin proxy 인증 그대로). 제공 capability는 `dagster`·`failures`·
  `calls`·`logs`·`live`(+ 나중 `overview`·`resources`). 데이터셋 레지스트리가 없어 `datasets`는 두지 않는다.
- **WS `{ops}/live`**: 브라우저가 concierge **API origin에 직접** 붙는다. 세션이 Next BFF에 있으므로 ticket은 BFF가 발급한다
  (BFF ↔ API 공유 비밀 하나 추가). 서버 `Origin` 허용 목록은 관리자 화면 origin만.
- **이벤트 원장·저장 레코드**: concierge DB의 `ops_console` 스키마(common DDL 생성기). **DB 역할이 하나**(`kor_travel_concierge_app` = 소유자 = runtime)라
  common §5.7 "runtime은 `emit_event` EXECUTE만"이 DB 경계로 강제되지 않는다 — 원장 표 직접 쓰기 금지는 코드 규칙 + CI grep으로 지킨다.
- **Dagster 브리지**: 공용 Dagster plane(Manager ADR-54)의 concierge code location(`ktc.dagster.definitions`)만 읽는다. API 프로세스 중 leader 하나.
- **호출 로그**: API 프로세스와 Dagster run worker 둘 다에 sink. YouTube Data API·geo REST·Dagster는 httpx(`calllog.instrument`),
  Gemini·DeepSeek는 동기 `requests`라 호출 지점에서 `build_call_record`로 같은 모양을 낸다. 키(URL `key=`·헤더)는 common 가림 규칙이
  저장 전에 지우고, 본문(프롬프트·자막)은 저장하지 않는다.
- **경보**: 공용 Telegram 운영 bot·그룹(Manager가 `KT_OPS_TELEGRAM_*`로 주입), 메시지 첫 줄 `[concierge]`.
- **Manager 몫**: registry `conc` target의 `ops_console` 블록과 concierge DB의 `ops-monitor provision` — Manager #691 뒤 별도 PR.
- **배포**: Manager `conc` target(n150), 배포는 Claude가 맡는다(소유자 결정 2026-12-12). PR마다 배포 메모를 남긴다.

## 구현 상태(2026-12-12)

- #299 데이터 평면(원장·로그·요청·호출 기록), #300 `{ops}` 실시간 채널·Dagster 브리지·`x.concierge.crawl_run`, #301 화면(ui 0.2.10, BFF ticket,
  실시간 작업 큐 갱신·연결 배지). 실시간 채널 env: API·UI `KT_OPS_LIVE_TICKET_SECRET`(정본, 전환 동안 옛 `KTC_OPS_LIVE_TICKET_SECRET` 대체)·`KT_OPS_LIVE_ALLOWED_ORIGINS`, UI `KTC_OPS_LIVE_URL`
  (Manager #693이 root `.env`에서 파생). 남은 일은 [`tasks.md`](tasks.md) T-221, 인계(Codex)는 [`ops-console-adoption-guide.md`](ops-console-adoption-guide.md).
