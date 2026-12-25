# 아키텍처

본 문서는 `kor-travel-concierge` 프로젝트의 전체 시스템 설계와 구성 요소 간 데이터 흐름을 다룬다. 기준 문서는 Google Docs `AI유튜브여행_소형프로젝트_SpatiaLite_명세서`이며, 의사결정의 역사는 `decisions.md`의 ADR에서 별도로 관리한다.

---

## 0. 2026-06-10 전환 기준

이 문서의 초기 장들은 SQLite + SpatiaLite 기준으로 작성되었으나, 최신 사용자
요청과 ADR-25에 따라 목표 아키텍처는 PostgreSQL + PostGIS로 전환한다. 코드
전환은 T-061에서 시작되어 backend runtime, Alembic, PostGIS 공간 컬럼, YouTube
source 정규화 테이블이 T-062까지 반영되었다.

후속 구현자는 다음 기준을 우선한다.

- DB 서버는 `python-kraddr-geo`가 쓰는 로컬 PostgreSQL/PostGIS 서버를 재사용한다.
- DB는 `kraddr_geo`와 분리된 `kor_travel_concierge`를 목표로 한다.
- 장소 공간 컬럼은 PostGIS `geometry(Point, 4326)`와 GiST 인덱스를 사용한다.
- 유튜버, YouTube 영상, 재생목록, Gemini 분석 실행은 별도 테이블로 정규화한다.
- `kor-travel-concierge`는 YouTube 장소 후보 provider가 되고, 범용
  `/api/v1/features/*` API를 제공한다. `kor-travel-map`은 이 API를 주기적으로
  pull하는 첫 consumer로서 후보를 feature로 승격한다.
- PinVi는 `kor-travel-map`이 만든 `feature_id`와 `feature_snapshot`을 자체
  feature 연계 POI row에 저장하고, curated plan은 그 POI row들의 모음으로 구성한다.

상세 테이블 후보와 API 계약은 `docs/youtube-feature-pipeline-plan.md`를 따른다.

---

## 1. 설계 기준

`kor-travel-concierge`는 1~2인이 개발·운영하고 동시 사용자가 10명 내외인 소형 프로젝트를 전제로 한다. 따라서 대규모 분산 크롤링보다 운영 단순성, 장애 원인 축소, 재현 가능한 로컬/단일 호스트 배포를 우선한다.

핵심 원칙은 다음과 같다.

- 검색·메타데이터 수집은 공식 YouTube Data API v3를 기본으로 한다.
- 비공식 의존은 공식 대안이 없는 자막 추출과 프레임 추출로만 격리한다.
- 공간 DB는 ADR-25 이후 PostgreSQL + PostGIS를 목표로 한다. 로컬 개발에서는
  `python-kraddr-geo`가 쓰는 PostgreSQL/PostGIS 서버를 재사용하고 별도 DB
  `kor_travel_concierge`를 둔다.
- 백엔드와 ETL은 전면 `asyncio` 기반으로 작성한다.
- 블로킹 라이브러리(`yt-dlp`, `faster-whisper`, FFmpeg)는 executor로 격리한다.
- 실행자는 ADR-48로 공용 Dagster code location(`ktc.dagster.definitions`)에 이관했다. 옛 APScheduler 실행자는
  2026-12-17에 코드에서도 지웠다(ADR-13 실행자 부분 대체). 실제 작업 내구성과 실행 상태는
  계속 `crawl_runs`가 책임진다. Celery, Redis, RabbitMQ, PostgreSQL Advisory Lock은 초기 범위에서 제외한다.
- 사람용 Web REST UX와 AI 에이전트용 MCP UX는 분리하되 같은 작업 테이블과 같은 파이프라인을 공유한다.
- 다운로드한 원본 동영상, 자막 파일, 전사 결과, 대표 프레임은 별도 로컬 Docker 서비스로 구동하는 RustFS에 저장한다.
- RustFS 객체의 보존 기간은 무기한이며, 자동 lifecycle 삭제 정책을 두지 않는다.
- PostgreSQL에는 RustFS 객체 URI, 체크섬, 크기, 추출·보정 결과 메타데이터만
  저장하고 대용량 바이너리는 저장하지 않는다.

---

## 2. 전체 시스템 구조

```
                  ┌────────────────────────────────────────┐
                  │          Next.js 프론트엔드             │
                  │  - React Hook Form / Zod               │
                  │  - shadcn/ui / Tailwind                │
                  │  - TanStack Query 상태 조회·폴링        │
                  │  - vworld-map-web/core 지도 뷰          │
                  └───────────────────┬────────────────────┘
                                      │
                              Web REST API
                                      │
                  ┌───────────────────▼────────────────────┐
                  │          FastAPI API 서버               │
                  │  - 세분 CRUD REST 엔드포인트             │
                  │  - crawl_runs 작업 생성                 │
                  │  - 조회·설정·감사 로그 API              │
                  └─────────┬───────────────────▲──────────┘
                            │                   │
                            │ 공유 도메인 서비스 │ 작업 생성
                            │                   │
                  ┌─────────▼───────────────────┴──────────┐
                  │            MCP 서버                     │
                  │  - 굵은 단위 에이전트 도구              │
                  │  - 수집 실행 / 상태 조회 / 장소 조회     │
                  │  - 보정 / 병합 / Deep Research           │
                  └─────────┬───────────────────▲──────────┘
                            │                   │
                            │ crawl_runs 생성    │ 상태 조회
                            ▼                   │
                  ┌────────────────────────────────────────┐
                  │        Scheduler / Worker              │
                  │  - 공용 Dagster (ktc.dagster, ktc.jobs) │
                  │  - pending 작업 단일 claim              │
                  │  - async ETL 파이프라인 실행             │
                  └──────┬─────────────┬─────────────┬─────┘
                         │             │             │
                         │ 결과 적재    │ 객체 저장    │ 외부 호출
                         ▼             ▼             ▼
           ┌────────────────────┐ ┌────────────────┐ ┌──────────────────────┐
           │PostgreSQL + PostGIS│ │ RustFS 로컬     │ │ 외부 API / 로컬 도구  │
           │ - kor_travel_concierge DB│ │ Docker 서비스   │ │ - YouTube Data API v3 │
           │ - geometry/GiST    │ │ - 원본 동영상   │ │ - Google Gemini API   │
           │ - crawl_runs        │ │ - 자막/전사     │ │ - Kakao/Naver/VWorld  │
           │ - places/mappings   │ │ - 대표 프레임   │ │ - yt-dlp/FFmpeg       │
           │                    │ │ - 무기한 보존   │ │ - faster-whisper      │
           └────────────────────┘ └────────────────┘ └──────────────────────┘
```

앱 런타임/배포는 Linux Docker 전용이다(ADR-23). 목표 상태에서는 `frontend`,
`api`, `mcp`, `scheduler` 컨테이너가 같은 PostgreSQL/PostGIS DB를 바라본다.
구현은 `python-kraddr-geo`가 쓰는 PostgreSQL/PostGIS 서버의 별도 DB
`kor_travel_concierge`를 기준으로 작성한다. RustFS는 애플리케이션 컨테이너에 내장하지
않고 별도의 로컬 Docker 서비스로 실행하며, 앱은 S3 호환 엔드포인트로 접근한다.
기본 host port는 고정값으로 API `http://localhost:12601`, MCP
`http://localhost:12602/mcp`, Web `http://localhost:12605`(host가 컨테이너 내부 API
`8000`·Web `3000`으로 매핑), 외부 RustFS S3 API `http://127.0.0.1:12101`,
콘솔 `http://127.0.0.1:12105`이다. 앱 컨테이너는 RustFS를
`http://host.docker.internal:12101`로 호출하고, `http://rustfs:9000`은 선택형
`embedded-rustfs` profile에서만 사용한다(Windows 사용자는 WSL2 안에서 동일하게
구동). 개발·검증·리포지토리 작업 명령은 `git`, `gh`, codegraph 계열 분석까지
포함해 WSL2(Ubuntu)를 포함한 Linux bash에서 실행하고, Playwright E2E는 n150
live/Linux 환경에서 우선 실행하며 불가할 때만 Windows 호스트 fallback을 사용한다(ADR-33).
`scripts/start-live.sh`는 기동 전 `scripts/stop-fixed-ports.sh`로
이 repo 소유 고정 포트 `12601`/`12602`/`12605`를 점유한 리스너를 회수해
재시작을 보장하고 RustFS 포트 `12101`/`12105`는 회수하지 않는다(패턴은 `python-krtour-map`에서 차용).
Compose CORS 허용 origin은 `.env`의 `CORS_ALLOW_ORIGINS`를 우선하고 기본값으로 `3000`, `12605`, `13100`의 local
origin을 포함한다. REST API는 `/api/v1` 프리픽스 아래에 노출되고(`GET /health`·
`GET /`만 버전 없음) `X-API-Key` 인증 경계를 가진다. 브라우저는 키를 직접 다루지
않고 same-origin Next BFF(`/api/v1/*` Route Handler)로 호출하며, BFF가 서버
사이드에서 백엔드로 프록시하면서 서버 전용 `BACKEND_API_KEY`로 `X-API-Key`를
주입한다(키는 브라우저에 노출되지 않음). 직접/외부(비-브라우저) 호출자는
`X-API-Key`를 직접 보내며, 로컬(`APP_ENV=local/test/e2e`)은 무인증 우회, 외부 노출
배포는 `APP_ENV=production`+`API_KEYS`로 인증을 강제한다(ADR-24). 정적 `API_KEYS`와
`BACKEND_API_KEY`는 admin header credential로 취급하고, 외부 소비자는 설정 화면에서 발급한
키를 사용한다. 발급한 키는 명시된 장소·feature·theme·category 공급 GET만
부를 수 있고 다른 모든 경로·method는 정적 키나 관리자 proxy만 부른다(ADR-36). 실제 무거운 작업
실행은 `scheduler`가 claim 방식으로 담당하여 API 서버와 MCP 서버가 직접 장시간
작업을 수행하지 않게 한다.

T-175는 이 scope capability와 관리 UI를 제공했고, T-176에서 production `kor-travel-map`의
Dagster·daemon에만 DB read key를 주입하는 운영 전환을 완료했다. Map API에는 consumer
인증 정보를 주입하지 않으며, 기존 consumer용 정적 admin entry는 새 BFF/operator admin
인증 정보로 교체한 뒤 제거했다. snapshot/changes 전체 순회와 실제 Dagster 가져오기 결과, read 공급
GET 200·write/내부 GET 403, 구 admin key 401을 n150에서 검증했다.

관리자 UI는 관리자 계정([ADR-56](decisions.md))으로 로그인한 뒤 httpOnly `SameSite=Strict` 세션 쿠키로
보호한다(ADR-32). 브라우저는 백엔드 관리자 API를 직접 호출하지 않고 same-origin
Next BFF만 호출한다. BFF는 세션을 검증한 뒤 서버 전용 `KTC_ADMIN_PROXY_SECRET`과
actor header를 주입하고, FastAPI는 trusted proxy peer CIDR과 shared secret이 모두
맞는 요청만 `/api/v1/admin/*`에 허용한다. 공개 REST API는 `X-KTC-Api-Key`(공용 규약 M8.1)나
이미 쓰는 `X-API-Key` 헤더(함께 오면 값이 같아야 한다) 또는
VWorld 호환 `?key=` query parameter를 검증한다. 외부 키의 저장, 확인, 한도, 사용량은 Common
`external_keys`가 맡는다. 원문은 저장하지 않고 SHA-256과 끝 6자리만 둔다. 키마다 만료일, 1분과
하루 호출 한도, 쓸 수 있는 사이트를 정한다. 사이트를 정한 키는 그 사이트의 브라우저에서만 받고(`CORS_ALLOW_ORIGINS`에도 그 사이트가 있어야 한다),
그 밖에 새로 발급하는 키는 헤더로만 받는다. 0042 전에 발급한 키는 전처럼 헤더와 `?key=`로 모두 통한다.
API는 활성 키 목록을 메모리에 두고 5초마다 다시 읽으며, 발급·바꾸기·폐기 직후에도 읽는다. 한도는
서버 보호용이며 정확한 계산에 쓰지 않는다. 사용량은 90일 동안 둔다. 정적 키는 `?key=`로 받지 않고,
무키 신뢰 CIDR 우회는 공급 경로로 제한한다. 거부 사유는 `ktc_public_api_key_checks_total`로 센다.

---

## 3. UX 표면

### 3.1 웹 기반 UX

웹 UX는 사람이 데이터를 입력·검수·조회하는 화면이다.

- 키워드, 유튜버, 재생목록, 수집 옵션을 관리한다.
- 수집 시작 시 `POST /api/v1/harvest`로 작업을 만들고 `job_id`를 즉시 받는다.
- TanStack Query `refetchInterval`로 `GET /api/v1/harvest/{job_id}`를 폴링한다.
- 작업 상태 영역은 단순 진행률뿐 아니라 `current_message`와 `status_logs`를 표시해 Gemini 검색어 보정, YouTube 검색, 영상 상세 조회, DB 적재, 실패·재시도 같은 중간 단계를 사용자가 확인할 수 있게 한다.
- 전역 작업 상태는 `GET /api/v1/runs/queue` 한 번으로 사용자 `running`/`pending` 큐와 정확한 상태별 수·open attention 수를 읽는다. 응답 항목은 100건으로 제한하고 shell observer 하나만 10초 polling하며 수집·상태 화면은 같은 TanStack Query cache를 공유한다. 종료 이력은 `/runs?terminal=true&user_jobs_only=true` cursor 조회로 분리한다.
- 완료된 장소는 리스트와 GitHub 고정 `vworld-map-web/core` wrapper의 VWorld 지도에 함께 표시한다.
- 장소 목록은 확정 장소가 어느 YouTube 영상과 어느 유튜버에서 언급되었는지 보여주고, 영상-장소 매핑 행 수 기준 `mention_count`로 정렬할 수 있다.
- 사용자는 선택한 장소 또는 전체 장소를 `xlsx`, `gpx`, `kml`로 내보낼 수 있다. `xlsx`는 장소-언급 행 단위로 영상 제목·유튜버·타임스탬프를 보존하고, `gpx`/`kml`은 좌표와 소스 요약을 장소 설명에 포함한다.
- 지오코딩 결과가 없거나 모호한 장소는 "매칭 검수" 큐에 표시한다.
- 사용자는 매칭되지 않은 장소의 원문, Gemini 추출명, 위치 단서, 후보 주소, 영상 타임스탬프를 보고 장소명·주소·좌표·카테고리를 직접 수정하거나 제외 처리할 수 있다.
- 수동 보정 결과는 감사 로그와 함께 저장하며, 이후 같은 원문 또는 유사 장소가 등장하면 보정 근거로 재사용한다.
- 실패 작업, 쿼터 사용량, 최근 MCP 쓰기 로그를 운영 패널에서 확인한다.
- 설정 화면에서 외부에 발급한 키를 만들고, 한도와 만료를 바꾸고, 사용량을 보고, 폐기한다.
  발급한 키의 원문은 한 번만 보인다. 로그인
  시도·성공·실패·로그아웃 기록도 같은 화면에서 확인한다.

검수·작업·장소·테마 목록은 공통 `{items,next_cursor,has_more,total,newest_id,newer_than}`
envelope와 filter fingerprint가 묶인 keyset cursor를 사용한다. 첫 page의 `newest_id`를 ID
watermark로 cursor에 보존해 더 큰 ID의 새 행이 기존 순회에 끼어들지 않게 하고, 새 행 수는
`newer_than_id`의 실제 count로 계산한다. 단건 endpoint는 page 밖 대상도 직접 조회한다.
범용 feature 공급 API는 실소비 sequence cursor 계약을 그대로 유지한다. 상세 계약은
`docs/list-api-contract.md`가 정본이다.

검수 큐의 서버 조회는 `q`(후보명·위치 단서의 literal 부분 문자열), `sort`(`oldest|newest`),
`is_domestic`(`true|false|전체), `status`(`needs_review|ignored|removed`), 사유·출처·source provenance를
동일한 filter fingerprint에 포함한다. 화면은 FIFO 소진을 위해 `oldest`를 기본으로 쓰고 300건씩
append하되, snapshot이 열린 동안 행을 자동 재배치하지 않는다. 대신 60초 경량 probe가 watermark
뒤 신규 건수와 현재 filter의 정확한 `total` 변화를 확인하고 사용자가 명시적으로 snapshot을
다시 시작하게 한다. 검색·정렬·filter는 URL의 정본 상태라 새로고침·뒤로 가기·공유 링크에서
복원된다. 일반 행 선택은 URL 소음을 만들지 않으며, 명시적 `?candidate=` 딥링크로 진입한 경우에만
목록 page 밖 candidate도 단건 endpoint로 바로 열고 현재 filter 밖이라는 맥락을 함께 표시한다.
저장·제외·삭제 성공 시에는 진행 중인 page/probe 요청을 취소한 뒤 모든 관련 cache에서 처리된 ID를
제거하고 현재 scope를 다시 검증해, 늦은 응답이 처리 완료 행을 되살리지 못하게 한다.

`removed`는 제외(`ignored`)와 soft delete 이력을 합친 복구 전용 목록이다. 이 화면에서는 외부 장소
검색·AI 의견·VWorld 지도를 호출하지 않고, 상세 이력 확인과 `reopen`만 허용한다. 저장·제외·삭제가
성공하면 서버가 발급한 opaque descriptor를 마지막 1건 snackbar에 기한 없이 유지하고, 다음 단건
처리가 이를 대체한다. 복구는 후보를 `needs_review`로 되돌리되 영상의 `is_excluded`는 독립 정책으로
남긴다. forward 응답이 유실됐을 때는 exact detail의 상태·descriptor뿐 아니라 요청 전에 발급한
`client_operation_id`가 서버의 최신 검수 operation과 일치해야만 그 처리를 내 성공으로 승격한다.
이 operation 표식은 resolve core와 audit을 commit한 뒤 행정구역 보강까지 끝난 candidate revision과
연결 place revision에 묶는다. 기대 상태인데 표식만 아직 없는 finalization 구간은 짧고 제한된
재조회로만 기다리며, 409·4xx·preflight 실패·다른 operation·revision 불일치는 다른 작업의 결과로
보고 undo를 만들지 않는다.

검수 일괄 처리는 브라우저가 현재 불러온 ID를 모아 단건 API를 반복 호출하지 않는다. 먼저 서버에
명시 선택(최대 500건) 또는 검수 목록 filter snapshot을 보내 preview를 만들고, 서버는 그 시점의
대상 ID와 candidate revision을 durable operation item으로 고정한다. filter snapshot은 최대
10,000건이며 10,001번째 대상이 확인되면 일부를 자르지 않고 HTTP 413으로 전체 preview를 거부한다.
filter snapshot에는 검색·출처·국내 여부·queue reason·source kind·grounding·상태만 들어가며
cursor·page limit·정렬·딥링크 ID는 membership에 영향을 주지 않는다. 특히 해외 일괄 제외는
queue reason이 아니라
`is_domestic=false`를 사용해 국내 여부 미확인 후보를 함께 제외하지 않는다. preview 응답은 정확한
대상 수와 짧은 만료 시각, 확인용 opaque token을 한 번만 반환하고 DB에는 token hash만 저장한다.
두 bulk endpoint는 `/api/v1/admin/*` 밖에 있지만 로그인한 same-origin BFF가 actor와
`KTC_ADMIN_PROXY_SECRET`을 주입한 요청만 허용하며, 외부 read/static admin key의 직접 호출은 거부한다.

확인 뒤 실행은 operation에 저장된 순서와 revision을 기준으로 최대 100건씩 짧은 transaction으로
처리한다. 각 chunk는 `cursor`와 `request_id`로 식별하며 같은 요청 재전송은 저장된 receipt를 그대로
반환하고, 이전 cursor로 다음 chunk를 우발 실행하지 않는다. 새 후보가 filter에 들어와도 이미 만든
operation에는 합류하지 않으며, 다른 작업으로 revision·상태가 바뀐 item은 conflict로 남겨 나머지
item과 구분한다. 브라우저는 token을 메모리에만 보관하고 실행 완료 뒤 목록 snapshot을 처음부터
다시 열어 서버 total과 선택 상태를 재조정한다. 이 계약은 대량 작업 동안 candidate/place/export
잠금을 한 transaction에 오래 보유하지 않으면서도 응답 유실 retry가 중복 상태 전이를 만들지 않게
한다.

### 3.2 MCP 서버 읽기/쓰기 UX

MCP는 에이전트용 UX다. REST API의 세분 CRUD를 그대로 노출하지 않고, 에이전트가 한 번에 사용할 수 있는 굵은 단위 도구를 제공한다.

대표 도구:

- `harvest_travel_destinations(query, channel_id, playlist_id, max_videos)`:
  검색어·채널·재생목록 기준으로 수집 작업을 만들고 `job_id`를 반환한다.
- `get_harvest_status(job_id)`:
  작업 상태, 진행률, 현재 메시지, 상세 로그, 실패 원인, 완료 요약을 반환한다.
- `search_existing_places(query, radius, category)`:
  이미 적재된 장소를 검색한다.
- `get_place_detail(place_id)`:
  장소 상세, 원본 영상, 유튜버, 대표 프레임, 위치 보정 근거, 언급 횟수를 반환한다.
- `correct_place`, `merge_places`, `trigger_deep_research`:
  보정·병합·심층 조사 쓰기 작업을 생성한다.
- `review_unmatched_place`, `resolve_place_candidate`:
  매칭 실패 후보의 장소명, 주소, 좌표, 카테고리를 보정하거나 제외 처리한다.

모든 MCP 쓰기 도구는 Pydantic 스키마 검증, 멱등 키, 감사 로그, 작업 상태 기록을 거친다.
멱등 키는 `audit_logs.idempotency_key`·`idempotency_state` 전용 컬럼과
`(actor_type, action, idempotency_key)` partial unique index로 조회한다. 외부 admin 보강을 포함하는
장소 보정·후보 확정은 core write와 `pending` 감사 행을 먼저 원자 commit한 뒤 owner/lease fencing으로
후처리하고, 최신 도메인 snapshot과 `final` 전이를 같은 transaction에 묶는다. 손상·만료 lease는 새
owner가 인계할 수 있지만 이전 owner의 늦은 응답은 장소와 감사 결과를 덮을 수 없다.

---

## 4. ETL 파이프라인

### 4.1 검색 의도 확장

사용자가 입력한 시드 키워드에 현재 월·계절 정보를 넣어 Gemini로 2~3개의 파생 키워드를 생성한다. 원본 키워드와 파생 키워드는 `search_keywords`에 1:N으로 저장하고, 계절 맥락은 `season_context`로 남긴다.

### 4.2 공식 YouTube Data API v3 수집

검색·메타데이터 수집은 공식 API를 기본으로 한다.

| 엔드포인트 | 용도 | 쿼터 비용 |
| --- | --- | --- |
| `search.list` | 키워드/채널 검색 | 호출당 100 |
| `playlistItems.list` | 재생목록 항목 나열 | 호출당 1 |
| `channels.list` | 채널 업로드 목록 조회 | 호출당 1 |
| `videos.list` | 영상 상세 메타데이터 조회 | 호출당 1 |

소형 프로젝트에서는 일일 10,000 유닛 한도에 도달할 가능성이 낮다. 따라서 `scrapetube`류 비공식 검색 크롤러는 기본 설계에서 제외한다. 검색 결과의 최신성, 키워드 유사도, 업로드일, 조회수 대비 참여도는 애플리케이션 레벨에서 정규화해 우선순위 큐에 적재한다.

증분 수집은 대상 종류별 watermark를 사용한다. 키워드는 `source_targets.last_crawled_at`을 `search.list`의 `publishedAfter`로 전달하고, 재생목록은 `playlistItems.list` 결과의 영상 공개 시각이 해당 watermark 이하가 되는 지점에서 pagination을 중단한다. 채널은 업로드 재생목록에서 DB의 기존 최신 `youtube_videos.published_at` 이하 항목을 만나면 중단한다. 수집이 성공하면 `source_targets.last_crawled_at`을 현재 실행 시각으로 갱신한다.

### 4.3 자막·전사 폴백

타인 영상 자막은 공식 captions API로 받을 수 없으므로 비공식 의존을 이 구간에만 허용한다.

1. `youtube-transcript-api`로 수동/자동 자막을 우선 확보한다.
2. 차단, 포맷 변경, 자막 부재 시 `yt-dlp --write-auto-sub` 또는 `--write-subs`로 폴백한다.
3. 두 경로 모두 실패하면 `faster-whisper` 로컬 전사를 최종 폴백으로 사용한다.
   소리는 5분쯤씩 말이 쉬는 곳에서 잘라 차례로 전사한다. 자른 조각은 겹치지도 비지도 않고, 문장의 시각은
   조각의 시작 시각을 더한 원본의 시각이다. 조각 하나라도 실패하면 영상 전체를 실패로 적는다.
4. 확보한 자막 원본 파일과 전사 결과 파일은 RustFS에 저장하고, DB에는 `media_assets` 행으로 객체 위치와 체크섬을 기록한다.

### 4.4 Gemini POI 추출

타임스탬프가 포함된 자막을 Gemini에 전달하고 자유 텍스트가 아니라 JSON Schema 기반 출력을 요구한다.

필수 추출 필드:

- 영상 전체 요약
- YouTube 영상 설명 원문
- Gemini가 오탈자와 문맥을 보정한 영상 설명
- 장소명
- 화자 설명
- Gemini가 추가·보강한 장소 설명
- 위치 단서
- 시작/종료 타임스탬프
- 장소 카테고리 후보

Gemini 결과는 원문을 덮어쓰지 않는다. 영상 설명 원문은 `youtube_videos.description_raw`에 보관하고, 오탈자 보정·문맥 정리 결과는 `youtube_videos.description_gemini_corrected`에 별도 저장한다. 장소 설명은 확인된 장소의 기본 설명과 Gemini 보강 설명을 분리하여 저장해 사람이 나중에 비교·수정할 수 있게 한다.

### 4.5 지오코딩·역지오코딩

지오코딩은 공식 Kakao / Naver / VWorld API만 사용한다. `kraddr-geo`는 현재 계획에 포함하지 않는다. 기본 우선순위는 VWorld → Kakao → Naver이며, VWorld는 별도 내부 adapter class를 만들지 않고 `python-vworld-api`의 `AsyncVworldClient`를 서비스 함수에 직접 전달한다. 내부 코드는 VWorld 응답을 `GeocodeCandidate`로 바꾸는 최소 변환 함수만 둔다.

- VWorld API: 1차 주소 좌표 변환, 좌표 기반 행정 주소, 도로명 주소, 지번 주소 보강
- Kakao Local API: VWorld 미매칭 시 주소 검색을 먼저 수행하고, 결과가 없으면 공식 `키워드로 장소 검색`으로 POI명·업체명·카테고리·주소 후보를 보조 조회
- Naver API: 모호한 결과의 보조 검증과 검색 메타데이터 보강
- `pyproj` `always_xy=True`: 모든 좌표를 WGS84(EPSG:4326) 경도/위도 순서로 정규화
- 429 응답: 지수 백오프와 지터 적용
- 지오코딩 실패, 후보 과다, 신뢰도 부족 결과는 자동 확정하지 않고 `extracted_place_candidates.match_status = needs_review`로 남겨 웹 UI와 MCP에서 검수한다.

확정 장소의 행정코드는 Geo reverse와 필요한 within-radius 호출로 보강한다.
현재 헤더 인증·시도 토큰·릴리스 재해결·동시 변경 fence는
backend/ktc/etl/admin_region_service.py와 admin_region_refresh.py가 소유한다.
처음 본 지문은 기준선만 저장하고 후속 변경을 재해결한다. 정상 미해결과 통신 오류를
구분하며 성공한 대상은 중단 재개 때 반복 처리하지 않는다. ADR-49와
[현재 수용 경계](track-acceptance-current.md)를 함께 따른다.

geo 호출 경로(정본은 `docs/decisions.md` ADR-50):

| 호출 | 코드 정본 | 환경 계약 | timeout |
| --- | --- | --- | --- |
| POST /v2/reverse | admin_region_service.fetch_admin_region_lookup | KOR_TRAVEL_GEO_V2_BASE_URL; 비면 보강 skip | connect2초/read10초 |
| POST /v2/regions/within-radius | admin_region_service._fetch_region_within_radius | reverse OK에서 코드가 불완전할 때만 호출 | 동일 |

인증은 DB 설정의 Geo 키, 환경 Geo 키, VWorld 키 순서다. 실제 값은 문서에 기록하지
않는다. 호출은 헤더 인증이며 현재 endpoint 전파와 운영 효과는 별도 수용 근거를 따른다.

호스트 이동은 concierge 코드·compose를 바꾸지 않는다 — env 값 하나이며, 반영은 env_file을 받는 concierge
runtime 컨테이너의 **재생성**이다(`env_file`은 생성 시에만 읽힌다; production Manager `ensure`는 거부되므로
명령은 ADR-50 결정 1·Manager ADR-58 정본). 교차 저장소 정본: Manager ADR-58·geo ADR-070·Map ADR-110.

장소 카테고리는 단일 공급자 결과를 무조건 정답으로 보지 않는다. Kakao Local의 공식 `category_name`은 국내 POI 업종 분류가 풍부하므로 1순위 근거로 사용한다. 다만 VWorld 주소·행정 맥락, Naver 보조 검색 결과, Gemini가 자막 문맥에서 추출한 `candidate_category`를 함께 비교한다. 공급자 간 카테고리가 충돌하거나 좌표·주소 신뢰도가 낮으면 확정하지 않고 검수 큐에서 사용자가 수정하도록 남긴다.

### 4.6 대표 프레임 추출

Gemini가 식별한 시작 타임스탬프에 5~10초 오프셋을 더하고, `yt-dlp`로 직접 스트림 URL을 확보한 뒤 FFmpeg Input Seeking으로 JPEG 대표 프레임을 추출한다.

핵심 규칙:

```powershell
ffmpeg -ss 00:03:25 -i "<STREAM_URL>" -frames:v 1 -q:v 2 -f image2 pipe:1
```

`-ss`는 반드시 `-i` 앞에 둔다. 뒤에 두면 FFmpeg이 시작부터 목표 시점까지 디코딩하여 비용이 커진다.

실행 파일 경로는 코드에 하드코딩하지 않고 `FFMPEG_PATH` 환경변수를 사용한다. 앱 런타임은 Linux Docker 전용이므로(ADR-23) 컨테이너 이미지(`Dockerfile.python`)가 apt로 제공하는 `/usr/bin/ffmpeg`를 기본값으로 사용하고, 호스트 자동 다운로드·경로 분기나 `DOCKER_FFMPEG_PATH` 이원화는 두지 않는다.

대표 프레임 JPEG도 RustFS에 저장한다. 추후 원본 동영상을 다운로드해야 하는 시나리오에서는 동일한 RustFS 저장 계층을 사용하며, 원본 동영상·자막·전사 결과·프레임 모두 무기한 보존한다.

### 4.7 RustFS 미디어 저장

RustFS는 YouTube에서 확보한 대용량 파일을 PostgreSQL DB와 분리해 보관하는 S3
호환 객체 저장소다. 로컬 개발과 단일 호스트 배포에서는 별도 Docker 서비스로
구동한다.

초기 버킷과 prefix 기준:

- `kor-travel-concierge`: 다운로드한 원본 동영상 또는 오디오 파일, 원본 자막, 자동 자막, `yt-dlp` 추출 자막, `faster-whisper` 전사 결과, 대표 프레임 JPEG를 함께 저장하는 단일 버킷
- `features/`: ETL 미디어 객체의 공통 prefix

보존 정책:

- 기본 보존 기간은 무기한이다.
- 객체 저장소 lifecycle 만료 정책을 설정하지 않는다.
- 장소 매칭 실패, 영상 제외, DB 논리 삭제가 발생해도 RustFS 객체를 자동 삭제하지 않는다.
- 삭제 기능이 필요해질 경우 별도 관리자 작업, 감사 로그, 복구 가능성 검토를 거친 뒤 구현한다.

로컬 Docker 기준 RustFS 호스트 포트는 S3 API `12101`, 콘솔 `12105`를 사용한다. 호스트와 로컬 venv에서는 `http://127.0.0.1:12101`으로 접근하고, 공개 객체 URL은 `http://127.0.0.1:12101/kor-travel-concierge/{object_key}` 형식을 사용한다. 앱 컨테이너 내부에서는 외부 고정 RustFS 서비스를 `http://host.docker.internal:12101`로 접근한다. RustFS 컨테이너 자체는 공식 기본 포트인 S3 API `9000`, 콘솔 `9001`을 유지하되 이 repo Compose의 기본 서비스에는 포함하지 않는다. 상태 확인은 `/health/live`를 우선 사용한다.

---

## 5. 비동기 실행 모델

파이프라인의 I/O 작업은 `async def` 코루틴으로 작성한다.

- HTTP 호출: `httpx.AsyncClient`
- 동시성 상한: `asyncio.Semaphore`
- DB 접근: SQLAlchemy 2.0 async + PostgreSQL driver(ADR-25 구현 시 확정)
- 공간 검색: PostGIS `ST_DWithin`, GiST 인덱스
- 일반 인덱스: PostgreSQL FK 컬럼 명시 인덱스, 상태+시간 범위 composite index,
  조회 대상 JSONB의 GIN 또는 expression index
- 블로킹 격리: `asyncio.to_thread()` 또는 `loop.run_in_executor()`
- CPU 집약 전사·자막 다운로드: 취소 가능한 자식 프로세스, Whisper 전역 동시성 1·캡션 최대 3(ADR-46)

API 서버, MCP 서버, 정기 스케줄러는 모두 같은 작업 테이블(`crawl_runs`)을 통해 작업을 만들고 조회한다. 실제 실행은 scheduler가 `pending` 작업을 claim하여 처리한다.

스케줄러는 SIGTERM·SIGINT 뒤 신규 예약 처리를 중단하고 진행 중 작업의 완료·취소 정리를
기다린다. 정상 종료로 중단한 현재 작업과 분석 lease는 `pending`으로 돌려 다음 기동에서
다시 실행한다. DB 저장이 불가능한 종료와 갑작스러운 강제 종료는 heartbeat 만료 복구로
회수한다. 실행 잠금은 작업 내내 동일한 물리 DB 연결로 보유한다.

DB 초기화·예약 등록의 연결 장애는 2·4·8·16·30초 백오프로 복구를 기다리며 종료 요청으로
대기를 중단한다. 예약은 등록을 마칠 때까지 일시 정지한다. 작업 중 DB 연결·복구·트랜잭션
충돌은 기본 최대 3회 재시도하며 이전 세션을 닫고 현재 분석 lease를 회수한 뒤 횟수를
저장해 대기열로 돌린다. 재투입 저장까지 불가능하면 heartbeat 만료 복구를 사용한다.
인증·권한·DB 부재·제약·구문 오류는 자동 재시도에서 제외한다(ADR-47).

Whisper 전사는 조각마다 별도 프로세스에서 하고, 조각이 끝나면 모델 메모리와 실행 자리를 돌려준다. 그래서
메모리는 영상 길이에 비례해 늘지 않고, 긴 영상을 전사하는 동안에도 다른 실행의 자막 요청은 조각 하나나
소리 내려받기 한 번만큼만 기다린다. 자막 요청은 15분까지 기다리므로, 그보다 오래 걸리는 내려받기나 조각과 겹치면
실패할 수 있다. 시간 제한은 조각(`WHISPER_TIMEOUT_SECONDS`)과 영상 전체(`WHISPER_VIDEO_TIMEOUT_SECONDS`)에 따로
둔다. 한 작업의 남은 시간이 영상 하나를 끝낼 만큼 되지 않으면 새 전사를 시작하지 않고, 그 영상은 상태를
그대로 둔 채 같은 조건의 다음 작업이 이어받는다. 작업의 첫 영상은 언제나 전사하므로 작업마다 하나 이상은 끝난다.
YouTube가 요청을 막았거나 이어 만든 횟수가 상한에 닿으면 잇지 않고 남은 영상을 실패로 남긴다.
조각은 임시 폴더에만 두므로 도중에 멈춘 전사는 처음부터 다시 한다. 메모리·시간 제한을 초과하면
전사 실패 관측을 기록하고 기존 폴백으로 이어진다. 자식 프로세스 그룹과 임시 파일은
취소 때도 회수한다. 컨테이너 자원 상한과 신규 claim 메모리 임계값은 ADR-46을 따른다.


---

## 6. 데이터베이스 엔티티 구조

초기 구현 DB는 SQLite + SpatiaLite였으나, ADR-25와 T-061 이후 PostgreSQL +
PostGIS가 기준이다. Alembic migration과 PostGIS 공간 컬럼 기준으로 schema를
관리한다.

### 6.1 `search_keywords`

- `id` (Integer, PK)
- `seed_keyword` (String)
- `derived_keyword` (String, Nullable)
- `season_context` (String, Nullable)
- `is_active` (Boolean)
- `created_at` (DateTime)
- Unique: `seed_keyword`, `derived_keyword`, `season_context`

### 6.2 `source_targets`

- `id` (Integer, PK)
- `target_type` (String) - `keyword`, `channel`, `playlist`, `video`
- `source_value` (String)
- `display_name` (String, Nullable)
- `is_active` (Boolean)
- `last_crawled_at` (DateTime, Nullable) - 키워드·재생목록 증분 수집 기준 시각
- `next_crawl_at` (DateTime, Nullable)
- `scan_interval_minutes` (Integer, Nullable, T-063 이후)
- `last_seen_cursor` (String, Nullable, T-063 이후)
- `last_seen_video_published_at` (DateTime, Nullable, T-063 이후)
- `api_budget_group` (String, Nullable, T-063 이후)
- `scan_failure_count` (Integer, T-063 이후)
- `last_scan_error` (Text, Nullable, T-063 이후)
- `last_scan_at` (DateTime, Nullable, T-063 이후)
- `created_at` (DateTime)
- Unique: `target_type`, `source_value`
- Index: `(is_active, next_crawl_at, id)`, `(api_budget_group, is_active, next_crawl_at, id)`

### 6.3 `youtube_videos`

- `video_id` (String, PK)
- `title` (String)
- `url` (String)
- `channel_id` (String)
- `channel_name` (String, Nullable)
- `published_at` (DateTime, Nullable)
- `view_count` (Integer, Nullable)
- `like_count` (Integer, Nullable)
- `engagement_score` (Float, Nullable)
- `description_raw` (Text, Nullable) - YouTube 영상 설명 원문
- `description_gemini_corrected` (Text, Nullable) - Gemini가 오탈자와 문맥을 보정한 영상 설명
- `description_gemini_corrected_at` (DateTime, Nullable)
- `description_gemini_model` (String, Nullable)
- `crawl_status` (String)
- `crawled_at` (DateTime)

### 6.4 `travel_places`

- `place_id` (Integer, PK)
- `lifecycle_origin` (String) - `candidate_created`, `persistent`, `legacy_unknown`
- `origin_candidate_id` (Integer, FK, Nullable) - 후보 확정 과정에서 생성된 장소의 provenance
- `state_revision` (BigInteger) - 모든 UPDATE마다 DB trigger가 정확히 1 증가
- `name` (String)
- `description` (Text, Nullable)
- `gemini_enriched_description` (Text, Nullable) - Gemini가 추가·보강한 장소 설명
- `description_review_status` (String) - `ai_generated`, `user_reviewed`, `rejected`
- `official_address` (String, Nullable)
- `road_address` (String, Nullable)
- `latitude` (Float)
- `longitude` (Float)
- `geom` (PostGIS `geometry(Point, 4326)`, T-061 이후)
- `api_source` (String, Nullable)
- `category` (String, Nullable)
- `is_geocoded` (Boolean)
- `detailed_research_content` (Text, Nullable)
- `last_reviewed_at` (DateTime, Nullable)
- `created_at` (DateTime)
- 행정구역 코드(kor-travel-geo v2 reverse 산물, `backend/ktc/models/travel_place.py:126-133`):
  `legal_dong_code` (String(10), Nullable), `legal_dong_name` (String(255), Nullable),
  `sigungu_code` (String(5), Nullable), `sigungu_name` (String(128), Nullable),
  `admin_code_source` (String(32), Nullable; 현재 값 `kor-travel-geo-v2`),
  `admin_code_updated_at` (DateTime, Nullable)
- `admin_code_geo_data_token` (String(40), Nullable) —
  의미·`admin_code_source` 새 값·갱신 job은 `docs/decisions.md` ADR-49.

### 6.5 `extracted_place_candidates`

Gemini가 영상에서 추출했지만 아직 확정 장소와 매칭되지 않았거나, 사람이 검수해야 하는 후보를 저장한다.

- `id` (Integer, PK)
- `state_revision` (BigInteger) - 모든 UPDATE마다 DB trigger가 정확히 1 증가
- `video_id` (String, FK)
- `source_text` (Text) - 자막 또는 영상 설명에서 추출한 원문
- `ai_place_name` (String)
- `speaker_note` (Text, Nullable)
- `location_hint` (Text, Nullable)
- `timestamp_start` (String, Nullable)
- `timestamp_end` (String, Nullable)
- `candidate_category` (String, Nullable)
- `match_status` (String) - `matched`, `needs_review`, `user_corrected`, `ignored`
- `matched_place_id` (Integer, FK, Nullable)
- `confidence_score` (Float, Nullable)
- `reviewed_by` (String, Nullable)
- `reviewed_at` (DateTime, Nullable)
- `review_note` (Text, Nullable)
- `deleted_at`, `deletion_reason`, `deleted_by` - hard delete를 대신하는 복구 가능 삭제 상태
- `provider_evidence_json.review.last_client_operation` - 최신 사용자 검수 요청의 UUID·action·시각과
  그 요청이 최종 확정한 candidate/place revision snapshot. 현재 revision과 다르면 API에는 operation
  ID를 노출하지 않는다.
- `created_at` (DateTime)

후보/장소 revision은 ORM이 직접 증가시키지 않고 PostgreSQL trigger가 단독 소유한다. forward
검수는 `expected_revision`, 복구는 후보 상태·revision과 연결 장소 revision을 담은 canonical
base64url descriptor로 stale 요청을 차단한다. 장소 생명주기 쓰기는
`lifecycle advisory(174) → feature export advisory(175) → candidate → place → mapping → asset`
순서를 공유한다. `candidate_created` 장소는 생성 후보의 소유물이 아니라 provenance다. 어느 후보가
마지막 참조를 제거하든 활성 후보 참조와 영상 매핑이 모두 0일 때만 정리하며, `persistent`와
`legacy_unknown`은 자동 정리하지 않는다. 장소를 지워도 `media_assets` 행과 RustFS 객체는 보존하고
장소 링크만 해제한다.

### 6.6 `video_place_mappings`

- `id` (Integer, PK)
- `video_id` (String, FK)
- `place_id` (Integer, FK)
- `place_candidate_id` (Integer, FK, Nullable)
- `ai_summary` (Text)
- `speaker_note` (Text, Nullable)
- `timestamp_start` (String, Nullable)
- `timestamp_end` (String, Nullable)
- `frame_asset_id` (Integer, FK, Nullable)
- `created_at` (DateTime)

같은 영상에서 같은 장소가 여러 구간에 반복 등장할 수 있으므로 `video_id`, `place_id` 조합은 unique로 제한하지 않는다. 중복 장소 정렬과 export의 `mention_count`는 이 테이블의 매핑 행 수를 기준으로 계산한다.

### 6.7 `media_assets`

RustFS에 저장한 동영상, 자막, 전사 결과, 대표 프레임의 메타데이터를 저장한다.

`raw_video`, `subtitle`, `transcript`, `frame`은 모두 `kor-travel-concierge` 버킷에 저장하고 `features/` prefix 아래의 객체 키로 구분한다. `MEDIA_RETENTION_POLICY`는 새 자산 행의 기본 보존 정책이며, 현재는 행 단위 `retention_policy`도 `infinite`로 기록해 RustFS 객체 lifecycle 만료 정책을 두지 않는 운영 계약을 보강한다.

- `id` (Integer, PK)
- `asset_type` (String) - `raw_video`, `subtitle`, `transcript`, `frame`
- `video_id` (String, FK, Nullable)
- `place_id` (Integer, FK, Nullable)
- `storage_provider` (String) - `rustfs`
- `bucket` (String)
- `object_key` (String)
- `object_uri` (String)
- `content_type` (String, Nullable)
- `size_bytes` (BigInteger, Nullable)
- `sha256` (String, Nullable)
- `retention_policy` (String) - `infinite`
- `created_at` (DateTime)

### 6.8 `crawl_runs`

- `id` (Integer, PK)
- `job_type` (String)
- `source` (String) - `web`, `mcp`, `scheduler`
- `lane` (String) - 워커 레인 `interactive`|`batch`(기본 `batch`, T-163). enqueue 지점 기준으로 지정한다(job_type이 아님). 사용자 직접 트리거(재처리·deep research·수동 transcript)는 `interactive`, 스케줄러·수집·대량 발원은 `batch`.
- `target_type` (String, Nullable)
- `target_id` (String, Nullable)
- `state` (String) - `pending`, `running`, `done`, `failed`
- `progress` (Float)
- `current_message` (Text, Nullable) - 사용자가 현재 단계로 보는 짧은 상태 문구
- `status_log_json` (Text, Nullable) - 상태 상세 로그 배열(JSON). 각 항목은 `timestamp`, `level`, `message`, `progress`를 담는다.
- `started_at` (DateTime, Nullable)
- `heartbeat_at` (DateTime, Nullable)
- `finished_at` (DateTime, Nullable)
- `retry_count` (Integer)
- `last_error` (Text, Nullable)

ADR-48의 Dagster는 lane별 job과 dispatch/recovery/maintenance sensor를 사용한다.
owner·attempt·retry·control generation을 domain에 저장하며 상세 계약은 [적용 가이드](dagster-adoption.md)를 따른다.
claim은 `runtime.claim`이 `scheduler_control` admission 아래 lane·retry·attempt CAS로 하고
`orchestrator_run_id`에 native run id를 남긴다. claim된 행의 실행은 Dagster 비의존 모듈이 맡는다.

- `ktc.jobs.handlers`: job_type별 handler(`harvest`·`transcript`·`poi_batch`·`deep_research`·`source_scan`·
  `video_analysis`·`visual_extraction`)와 `DEFAULT_HANDLERS`.
- `ktc.jobs.execution.execute_run`: 삭제와 공유하는 session advisory lock(`crawl_run_execution_lock`),
  heartbeat·`cancel_requested` 폴링(협조적 취소는 `cancelled`), DB 일시 오류 재투입(`ktc.core.db_retry`, 최대
  `SCHEDULER_MAX_RETRIES`). 모든 상태 쓰기는 `orchestrator_run_id`·`retry_count`가 그대로일 때만 하고,
  소유자 없는 행은 거부한다. run worker 종료·시간 상한으로 취소되면 행을 그대로 두고 `runtime.finish_interrupt`가
  인계한다. stale 회수는 `runtime.reconcile_one`이다.

대화형 작업이 배치 백로그에 굶지 않도록 lane별 job(`concierge_interactive`·`concierge_batch`)을 둔다.
옛 APScheduler 실행자(interval job, `apscheduler_jobs` job store, `claim_next_pending`/`requeue_stale`)는
2026-12-17에 지웠다. 운영 DB에 남은 `apscheduler_jobs` 테이블의 정리는 T-341이다.

### 6.9 `system_settings`

- `key` (String, PK)
- `value` (String)
- `updated_at` (DateTime)

비밀이 아닌 설정만 읽고 쓴다. 외부 API 키의 옛 행은 이전 이미지로 되돌릴 때를 위해 남아 있고 앱은 읽지 않는다.

### 6.9.1 `provider_api_keys`

설정 화면에서 저장한 외부 API 키다. 모양과 규칙은 Common `provider_keys`를 따른다.

- `key` (String, PK), `ciphertext` (Text, 암호문만), `hint` (끝 네 글자), `updated_at`, `updated_by`
- 행이 있으면 그 값을 쓰고, 풀 수 없으면 환경 설정으로 대신하지 않고 그 키를 쓰는 작업만 막는다. 행이 없으면 환경 설정을 쓴다.

### 6.9.2 `public_api_keys`, `public_api_keys_counters`, `public_api_keys_usage`

외부에 발급한 키와 그 사용량이다. 모양과 규칙은 Common `external_keys`를 따른다.

- `public_api_keys`: `label`, `key_hash`(고유), `key_hint`, `state`, `scopes`, `expires_at`, `per_minute`, `per_day`,
  `sites`, 만든 때·폐기한 때와 사람. `scope`는 이전 이미지가 읽는 열이라 남겨 둔다.
- `public_api_keys_counters`: 키마다 한 행. 마지막 사용 시각과 지금 분·날의 호출 수
- `public_api_keys_usage`: 키·날짜·API마다 호출 수와 한도에 걸린 수

### 6.9.3 `dagster_schedule_settings`, `collection_run_load`, `collection_run_load_watch`

운영 콘솔 "수집 일정"의 표다. 모양은 Common `schedule_settings`와 `collection_load`를 따른다.

- `dagster_schedule_settings`: 화면에서 바꿀 수 있는 일정이 없어 비어 있다.
- `collection_run_load`: Dagster 코드 서버가 실행마다 쓴 CPU, 메모리, 디스크, DB 양을 적는다. 90일 뒤 지운다.
- `collection_run_load_watch`: 실시간 화면을 보는 중인지 적는 한 행. 보는 동안만 촘촘하게 잰다.

### 6.10 `audit_logs`

- `id` (Integer, PK)
- `actor_type` (String) - `web`, `mcp`, `scheduler`
- `action` (String)
- `target_type` (String)
- `target_id` (String, Nullable)
- `payload_json` (Text, Nullable) - 관리 화면에서 온 요청이면 `actor`에 로그인한 계정의 이름이 있다
- `created_at` (DateTime)

### 6.11 YouTube source 정규화 테이블

`kor-travel-map`과 PinVi feature 연계 POI/curated plan에서 영상·유튜버·재생목록
근거를 사용할 수 있도록 YouTube source를 분리한다. 상세 컬럼은
`docs/youtube-feature-pipeline-plan.md`가 우선한다.

- `youtube_channels`: `channel_id` PK, 채널명, handle, 설명, 썸네일, 구독자 수,
  Gemini 채널 요약, 마지막 확인 시각.
- `youtube_playlists`: `playlist_id` PK, 소유 `channel_id`, 제목, 설명, 썸네일,
  영상 수, 마지막 수집 시각.
- `youtube_playlist_videos`: `(playlist_id, video_id)` PK, 재생목록 내 순서,
  playlist item id, 추가·관측 시각.
- `youtube_video_analysis_runs`: transcript 기반 추출, YouTube URL Gemini 요약,
  reconcile 실행을 추적한다. T-064 이후 scheduler `video_analysis` handler가
  `url_summary`와 `reconcile` pending run을 순서대로 처리하며, 각 run에는
  상태, 모델명, prompt version, summary JSON, summary text, confidence, 오류를
  남긴다. T-184 이후 `owner_crawl_run_id`, `owner_retry_count`, `claim_token`을
  함께 저장한다. parent heartbeat·retry generation과 token을 apply 직전 다시 잠가
  검증하므로 stale 재투입 전 worker의 늦은 성공·실패가 최신 run이나 canonical 결과를
  덮지 않는다. 같은 영상·종류의 중복 run은 먼저 완료된 결과를 정본으로 두고 나머지를
  `superseded` 사유의 terminal 실패로 남긴다.

기존 `youtube_videos`는 channel FK, canonical URL, duration, thumbnail,
Gemini URL summary, transcript summary, reconciled summary를 갖도록 보강한다.
T-065 이후 `extracted_place_candidates`와 `video_place_mappings`에는
`source_channel_id`, `source_playlist_id`, `analysis_run_id`, `source_kind`,
`provider_evidence_json`, `feature_export_status`를 둔다. transcript 후보 생성은
영상 channel과 playlist provenance를 기록하고, 지오코딩 결정은
`provider_evidence_json.geocoding`에 VWorld/Kakao/Naver 후보와 선택 결과를
저장한다.

외부 LLM을 기다리는 URL summary, reconcile, 영상 요약, deep research는 입력 snapshot을
확정한 뒤 DB transaction을 종료한다. 응답 적용 시 export advisory lock과 owner/revision
fence를 다시 잡아 입력 drift면 bounded 재시도하고, 사람 검수나 다른 canonical 결과가 먼저
확정됐으면 AI 결과를 정본에 적용하지 않는다. `review_candidate`와 auto-match audit이 소유한
사람 메모·판정은 reconcile이 덮지 않으며, AI 의견은 provider evidence에만 보존한다. 영상·채널·
재생목록 metadata, 영상 요약, 장소 주소·설명 변경은 연관된 모든 활성 후보를 durable dirty로
표시해 incremental feature export와 전량 sync가 같은 payload에 수렴한다.

T-174 이후 웹·MCP 검수 결과는 기존 evidence를 덮어쓰지 않고
`provider_evidence_json.review.resolutions[]`에 `schema_version=1` 이력으로 누적한다.
각 resolution은 서버가 만든 ID·확정 시각·reviewer, 외부 검색 결과를 선택한 당시의
provider native ID·query·검색/선택 시각·원본 이름/주소/좌표/카테고리, 실제 확정된
`travel_places` 최종값을 서로 분리해 보존한다. 같은 JSONB snapshot은 매핑 생성 전에
`video_place_mappings.provider_evidence_json`에도 복사한다. **사용자 결정(2026-08-13)**으로
검수자가 명시적으로 선택한 Google Places 결과는 다른 provider와 같이 지도 선택과
`travel_places`·review resolution provenance 저장에 사용할 수 있다. 이 예외는 검수
선택·확정 경로에 한정하며 Google/provider 지오코딩 응답 cache와 외부 feature export는
별도 정책 경계를 유지한다.
신규 확정 좌표 100m 안에 장소가 있으면 이름·provider ID·거리를 모두 만족하는 단일
동일성 후보만 자동 병합하고, 나머지는 `409 nearby_place_confirmation_required`로 반환해
사용자가 기존 장소 병합 또는 신규 생성을 명시하도록 한다. 확정 후보 행은 `FOR UPDATE`,
신규 장소 중복 조회·생성 구간은 PostgreSQL transaction advisory lock으로 직렬화해 동시
검수의 resolution 유실과 100m 내 이중 생성을 막는다. 웹과 MCP는 같은 선택 evidence와
근접 중복 결정 계약을 사용하며, `api_source`는 client 기본값이 아니라 검증된 selected
provider에서 서버가 도출한다.

### 6.12 범용 feature export 상태

`kor-travel-concierge`는 feature owner가 아니므로 `feature_id`를 직접 생성하지 않는다.
대신 downstream consumer가 가져갈 export 상태를 관리한다.

- `feature_exports.export_id`: API cursor와 idempotency에 쓰는 안정 ID.
- `sequence`: 증가 cursor용 bigint identity 또는 sequence.
- `candidate_id`: 원본 `extracted_place_candidates.id`.
- `operation`: `upsert`, `reject`, `tombstone`.
- `export_status`: `pending`, `ready`, `exported`, `rejected`.
- `payload_json`: API 응답에 쓰는 정규화 JSONB.
- `payload_hash`: `kor-travel-map`이 `SourceRecord.raw_payload_hash`로 사용할 값.
- `updated_at`: full/incremental cursor 기준.
- Index: `(export_status, updated_at, export_id)`, `(sequence)`, `(candidate_id)`.

Full snapshot API와 incremental changes API는 `/api/v1/features/*` 아래에
추가한다. 특정 consumer 이름을 REST path에 넣지 않으며, 외부 호출은 ADR-36의 DB `read`
키를 `X-API-Key`로 전달한다. 정적 admin 키를 consumer에 배포하지 않는다.

계약 정본은 `docs/feature-export-api.md`다. T-068/T-069 기준 PinVi 소비는
`kor-travel-concierge` DB 직접 접근이나 자동 등록이 아니라, `kor-travel-map`이 만든
`feature_id`와 `feature_snapshot`을 PinVi의 feature 연계 POI row
(`app.trip_day_pois`, `app.notice_pois`)에 저장하는 흐름으로 유지한다. Curated
plan은 feature row 자체가 아니라 그 POI row들의 모음이다. 따라서 export item은 이름,
좌표, 8자리 카테고리 제안, YouTube 영상·채널·재생목록 근거와 confidence를 빠짐없이
포함해야 한다.

### 6.13 검수 일괄 처리 상태

`review_bulk_operations`는 preview가 동결한 action·scope와 실행 진행 상태를 보존한다.
주요 필드는 UUID `operation_id`, 관리자 `actor`, `action`, `scope_kind`, canonical
`scope_json`과 SHA-256 `scope_fingerprint`, confirmation token hash·만료 시각, 전체·처리·
성공·충돌·실패 건수, 다음 cursor, 시작·완료 시각이다. 평문 confirmation token은 저장하지
않는다. 건수 CHECK는
`processed = succeeded + conflict + failed`와 `processed <= total`을 DB에서도 강제한다.

`review_bulk_operation_receipts`는 `(operation_id, request_id)`를 PK로 하고 nullable 요청
cursor, JSONB object 응답, 생성 시각을 보존한다. operation row를 먼저 잠근 뒤 이 ledger를
조회하므로 이후 chunk가 진행되거나 작업이 완료된 뒤 지연 도착한 과거 요청도 동일 응답을
정확히 재생한다. 같은 request ID를 다른 cursor와 함께 재사용하면 conflict로 거부한다.

`review_bulk_operation_items`는 `(operation_id, candidate_id)`를 PK로 하며 preview 당시의
candidate revision·사용자 관점 상태·연결 장소 ID/revision, reopen snapshot descriptor,
`pending|succeeded|conflict|failed` 상태와 오류 코드를 저장한다. 실행기는
`status='pending'` partial index를 사용해 candidate ID 순서로 최대 100건만 잠근다. 후보 FK는
일괄 이력이 남아 있는 동안 hard delete를 막는다. 현재는 검수 감사·응답 유실 판정을 위해
operation, receipt, item을 자동 삭제하지 않는다. operation을 명시적으로 삭제하면 receipt와
item은 함께 cascade한다.

---

## 7. 프론트엔드 아키텍처

프론트엔드는 다음 스택을 기준으로 한다.

| 영역 | 채택 기술 | 역할 |
| --- | --- | --- |
| 프레임워크 | Next.js + React | App Router 기반 화면 구성 |
| 폼 | React Hook Form | 키워드, 타겟, 설정 입력 |
| 검증 | Zod | 폼·API 응답 스키마 검증 |
| UI | common shadcn/ui(Radix) + Tailwind CSS 4.3.5 | 공통 프리미티브·VirtualTable·의미 토큰 |
| 서버 상태 | TanStack Query | 조회 캐싱, 작업 상태 폴링, mutation |
| 지도 | GitHub 고정 `vworld-map-web/core` wrapper | MapLibre GL JS/VWorld 지도 표시 |

클라이언트 상태는 화면 인스턴스별 Zustand store로 관리한다(로그인 오류·영상 자막 확장·지도 카메라). 서버 데이터는 TanStack Query, 입력 검증은 React Hook Form과 Zod 4가 소유한다. 지도 줌은 store에 기록하되 카메라 목표 구독값이 바뀔 때만 화면을 다시 그린다. 글꼴은 @kor-travel/tokens/font.css의 Pretendard Variable이다. 지도는 최신 GitHub 소스로 고정한 vworld-map-web/core wrapper를 소비한다. 배포물·버전 검사와 후보 검증 상태는 ADR-52와 [이관 보고서](reports/common-unification-20261111.md)를 따른다.

검수 undo는 전역 상태 라이브러리 대신 검수 화면 소유의 단일 slot으로 관리한다. mutation 시작
snapshot, queue scope, workflow epoch, 상세 modal generation을 함께 고정해 필터 전환·A→B→A 선택·
늦은 응답이 현재 후보를 덮지 못하게 한다. 모바일 상세 처리 성공은 operation ID와 생성 시각을 포함한
descriptor를 검수 목록으로 session handoff한다. 목록은 값을 읽기 전에 먼저 제거하고 5분이 지난
handoff는 폐기한다. 복구 전용 상태에서는 외부 provider query를 mount하지 않는다.

---

## 8. 대규모 전환 후보

ADR-25로 PostgreSQL/PostGIS 전환은 확정되었다. 이 절은 그 이후에 남는 optional
전환 후보를 다룬다.

- 멀티 워커가 필요해 scheduler 단일 실행자 모델이 병목이 된다.
- 작업 큐 모니터링과 재시도 투명성이 더 중요해진다.

전환 후보:

| 후보 | 도입 기준 | 전환 범위 |
| --- | --- | --- |
| sqlite-vec / SQLite Vec1 | 확정 장소 20,000건 이상 또는 최근 30일 검색 결과 0건/오탐으로 인한 수동 보정 비율 20% 초과 | `place_embeddings` 별도 테이블과 검색 서비스 함수. 기본 API와 `travel_places` 스키마는 유지 |
| PgQueuer | PostgreSQL 전환 이후 pending 대기 작업 최고 연령 5분 초과가 3회 연속 관측되거나 단일 worker가 24시간 내 신규 영상 처리량을 소화하지 못할 때 | `crawl_runs` claim/worker loop를 DB native queue로 이전 |
| APScheduler + PostgreSQL advisory lock | 여러 scheduler 프로세스 중 단일 leader만 보장하면 충분할 때 | scheduler leader election 보조. 여러 consumer queue 처리에는 사용하지 않음 |
| Celery + Beat | DB native queue로 부족하고 외부 worker 격리, 분산 retry, 별도 broker 운영이 필요할 때 | 별도 broker와 worker observability를 포함하는 새 ADR 필요 |
| Airflow / Dagster | 수백 데이터소스와 DAG 의존성, 수동 backfill, 데이터 품질 SLA가 필요할 때 | ETL orchestration 재설계 필요 |

현재 유지 원칙:

- 의미론적 검색과 queue 전환은 optional feature flag 또는 별도 ADR 없이 기본 의존성으로 넣지 않는다.
- 새 adapter/wrapper 계층을 만들지 않고, 실제 병목이 확인된 모듈의 서비스 함수와 DB SQL 경계만 교체한다.
