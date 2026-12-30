# DECISIONS — Architecture Decision Records

본 문서는 `kor-travel-concierge` 프로젝트의 아키텍처 및 구현 의사결정을 시간순으로 누적한다. 결정이 뒤집힐 때도 이전 기록은 지우지 않고 `superseded by ADR-XXX`로 표시한다.

가독성을 위해 **핵심 구조·기능 ADR은 본문을 그대로 유지**하고, **대체·보류·이력 ADR은 문서 말미 `이력·대체·보류 ADR (요약)` 섹션에 한 줄 요약으로 보존**한다. 어떤 ADR 번호도 사라지지 않으며, 요약으로 옮긴 ADR도 번호·제목·상태(또는 superseded-by 포인터)를 그대로 남긴다.

---

## ADR-1: Next.js (React) 기반의 프론트엔드 및 App Router 채택

- 상태: accepted
- 날짜: 2026-06-03
- 결정자: AI agent, human

### 컨텍스트
사용자는 수집된 유튜브 정보 리스트, 키워드 CRUD, 유튜버 CRUD, 상세 설정 화면 및 인터랙티브한 지도 연동 기능이 포함된 프리미엄 UI가 필요하다. 렌더링 성능이 높고 상태 관리가 용이하며 컴포넌트 단위 개발이 유리한 모던 React 생태계의 도입이 요구되었다.

### 결정
**Next.js 14+ App Router**를 프론트엔드 웹 프레임워크로 채택하고 React Client Component 기반으로 UI 및 상태 관리를 구현한다.

### 근거
- Next.js의 App Router 구조를 도입하여 설정 페이지(`/settings`), 지도/목록 뷰 페이지(`/`) 등으로의 라우팅 구조를 직관적으로 설계할 수 있다.
- 모던 Typography, Layout, Custom CSS를 활용하여 프리미엄 테마를 제공하기 쉽다.
- 브라우저 DOM 조작이 필수적인 지도 라이브러리(`maplibre-gl + VWorld WMTS`, 초기 검토명 `maplibre-vworld-js`)와 Client Component 경계를 명확하게 구분하여 연동할 수 있다.

### 결과 (긍정)
- 최상의 UX를 만족하는 마이크로 애니메이션 및 지도 뷰 결합 UI 제공 가능.
- 페이지 컴포넌트 단위의 폴더 관리로 유지보수성 향상.

### 결과 (부정)
- SSR과 CSR의 경계 설정에 따른 Next.js `'use client'` 지시어의 적절한 배치가 요구된다.

---

## ADR-2: FastAPI 및 SQLAlchemy 2.0 (SQLite3) 백엔드 스택 선정

- 상태: accepted
- 날짜: 2026-06-03
- 결정자: AI agent, human

### 컨텍스트
ETL 파이프라인에서 수집한 데이터는 로컬 데이터베이스에 유연하게 적재되어야 하며, 프론트엔드가 이를 고속으로 조회할 수 있는 REST API 엔드포인트가 필요하다. 또한 윈도우 환경에서 평가 및 조작이 간편해야 한다.

### 결정
Python 기반의 **FastAPI**를 API 백엔드로 선정하고, ORM으로 **SQLAlchemy 2.0**을 사용하여 로컬 파일 기반의 **SQLite3** 데이터베이스에 연동한다.

### 근거
- FastAPI는 비동기 요청 처리에 우수하고 Pydantic v2를 내장하여 엄격한 데이터 유효성 검사 및 OpenAPI 문서를 자동으로 제공한다.
- SQLAlchemy 2.0의 신규 syntax를 활용해 타입 안전하고 현대적인 ORM 쿼리를 작성할 수 있다.
- SQLite3는 별도의 데이터베이스 프로세스 실행(Docker, 외부 호스팅 등)이 불필요하므로 Windows 로컬 환경에서의 포터블한 실행 및 평가에 최적이다.

### 결과 (긍정)
- Windows 환경에서 단일 `.db` 파일로 전체 데이터 관리가 가능하여 배포 및 초기 셋업 비용이 0에 수렴.
- 백엔드 코드 베이스 크기 축소로 인한 신속한 개발 속도.

### 결과 (부정)
- SQLite3는 동시 쓰기(Write) 작업 시 락(Lock)에 걸릴 위험이 있어, 백그라운드 ETL 구동과 사용자 API 호출 간의 Write 정합성 제어가 필요하다. (WAL 모드 도입 검토)

---

## ADR-3: Gemini API 기반의 키워드 정제 및 여행지 정보 지능형 요약

- 상태: accepted
- 날짜: 2026-06-03
- 결정자: AI agent, human

### 컨텍스트
사용자가 정의한 여행 키워드("부산 맛집" 등)로 유튜브를 단순 검색하면 노이즈가 많다. 또한 영상 스크립트나 설명 란에서 실제 지리학적인 장소(식당, 명소)를 추출하고 요약하는 로직을 하드코딩된 정규식으로 처리하는 것은 불가능하다.

### 결정
**Google Gemini API**를 ETL 핵심 LLM 파이프라인 및 Deep Research 모듈로 도입하여 검색 키워드 고도화, 텍스트 요약, 상세 장소 추출, 여행지 백과 수준의 심층 조사(Deep Research)를 수행한다.

### 근거
- Gemini의 뛰어난 한글 이해도와 넓은 Context Window를 활용해 유튜브 자막 전체를 파싱하고 정확한 장소명과 특징을 추출할 수 있다.
- 사용자가 설정 화면에서 Gemini 엔진 버전(`gemini-2.0-flash`, `gemini-1.5-pro` 등)을 커스텀으로 관리 및 저장하도록 함으로써 모델 업데이트에 신속히 적응한다.

### 결과 (긍정)
- 자연어 텍스트에서 불완전한 위치 정형화 성능 극대화.
- 사용자가 선택한 특정 장소에 대한 정교한 "Deep Research"를 트리거하여 매력적인 소개 정보 확장 가능.

### 결과 (부정)
- Gemini API 토큰 소모 비용 발생 및 네트워크 지연(Latency)이 수반된다.

---

## ADR-7: MCP 서버를 읽기/쓰기 UX로 채택

- 상태: accepted
- 날짜: 2026-06-04
- 결정자: AI agent, human

### 컨텍스트
초기 계획은 사람이 브라우저에서 사용하는 웹 UX를 중심으로 작성되었다. 그러나 이 프로젝트는 AI 에이전트가 여행 데이터베이스를 직접 조회하고 운영 작업을 수행하는 자동화 UX도 필요하다. 단순 REST API만으로는 에이전트가 사용할 도구 설명, 입력 스키마, 작업 결과 표현을 일관되게 제공하기 어렵다.

### 결정
FastAPI 백엔드의 도메인 서비스를 재사용하는 **MCP 서버**를 별도 UX 표면으로 제공한다. MCP 서버는 읽기 도구와 쓰기 도구를 모두 제공하며, 웹 UI에서 가능한 주요 운영 작업을 에이전트도 수행할 수 있게 한다.

### 근거
- AI 에이전트가 여행지 검색, 영상별 장소 조회, ETL 상태 확인, 실패 작업 점검을 도구 호출로 수행할 수 있다.
- 검색 키워드, 유튜버, 재생목록, 여행지 보정, 중복 병합, Deep Research 실행 같은 쓰기 작업도 구조화된 스키마와 감사 로그로 관리할 수 있다.
- 웹 UI와 MCP 서버가 같은 도메인 서비스를 호출하면 권한, 검증, 멱등성, 실패 처리 로직을 중복 구현하지 않아도 된다.

### 결과 (긍정)
- 사람용 브라우저 UX와 에이전트용 도구 UX가 같은 데이터와 작업 상태를 공유한다.
- 운영 자동화, 대량 정리, 반복 보정 작업을 에이전트가 안전하게 수행할 수 있다.

### 결과 (부정)
- 쓰기 도구가 실제 DB를 변경하므로 감사 로그, 입력 검증, 멱등 키, 실패 복구 설계가 필수다.

---

## ADR-11: 소형 프로젝트 기준 공식 YouTube Data API 우선

- 상태: accepted
- 날짜: 2026-06-05
- 결정자: AI agent, human

### 컨텍스트
이전 계획은 YouTube Data API 쿼터를 과도하게 우려하여 비공식 검색/스크래퍼를 수집 경로의 주요 백업 수단으로 두었다. 그러나 최신 Google Docs 명세는 1~2인 운영, 동시 사용자 10명 내외, 3~7일 주기 수집을 전제로 한다. 이 규모에서는 일일 10,000 유닛 한도에 도달할 가능성이 낮고, 비공식 검색 크롤러 파손 대응 시간이 더 큰 비용이다.

### 결정
검색과 메타데이터 수집은 공식 YouTube Data API v3를 기본으로 한다. 비공식 의존은 공식 대안이 없는 자막 추출과 대표 프레임 추출에만 격리한다.

구체 기준:

- 키워드 검색: `search.list`
- 재생목록 항목: `playlistItems.list`
- 채널 업로드 목록: `channels.list`
- 영상 상세: `videos.list`
- 자막: `youtube-transcript-api` → `yt-dlp` 폴백
- 자막 최종 폴백: `faster-whisper`
- 대표 프레임: `yt-dlp` 직접 스트림 URL + FFmpeg

### 근거
- 소형 프로젝트에서는 공식 API 쿼터보다 비공식 크롤러 파손 대응 시간이 더 비싸다.
- 공식 API는 응답 계약, 인증, 쿼터, 오류 처리가 명확하다.
- 자막은 공식 captions API가 타인 영상에 적합하지 않으므로 예외적으로 비공식 경로를 둔다.

### 결과 (긍정)
- 수집 경로의 불확실성이 줄어든다.
- 장애 원인이 공식 API 응답, 자막 추출, 전사 폴백으로 분리되어 추적이 쉬워진다.

### 결과 (부정)
- `search.list` 호출은 비용이 높으므로 키워드 확장 수, 수집 주기, 검색 대상 수를 설정으로 제한해야 한다.

---

## ADR-13: 전면 asyncio와 APScheduler 단일 실행자 채택

- 상태: 실행자 부분은 superseded by ADR-48(2026-12-17 APScheduler 코드 퇴역). 전면 `asyncio`·`crawl_runs` 단일 정본·
  API/MCP는 `job_id`만 반환한다는 부분은 유효하다.
- 날짜: 2026-06-05
- 결정자: AI agent, human

> 2026-12-17: 아래 APScheduler 실행자(`scheduler/worker.py`, interval job·SQLAlchemyJobStore·`run_once`)는
> 코드에서 지웠다. handler와 실행 코어는 `ktc.jobs.handlers`/`ktc.jobs.execution`으로 옮겨 Dagster run worker만
> 부른다. 본문은 이력으로 남긴다.

### 컨텍스트
YouTube API, Gemini, 지오코딩, DB 접근은 대부분 네트워크 또는 파일 I/O 대기다. 기존 문서에는 작업 상태 추적과 stale 재시도는 있었지만, 실행 주체가 API 서버, MCP 서버, 스케줄러 사이에서 어떻게 일원화되는지가 명확하지 않았다.

### 결정
백엔드와 ETL은 전면 `asyncio` 기반으로 작성한다. REST API, MCP 서버, 정기 스케줄러는 모두 `crawl_runs` 작업 행을 생성하거나 조회하고, 실제 실행은 APScheduler 기반 scheduler 실행자가 단일 claim 방식으로 처리한다.

T-063 이후 APScheduler interval job 정의는 SQLAlchemyJobStore로 PostgreSQL에
저장한다. 이 persistent job store는 주기 job 정의와 next run time만 보존하며, 실제
작업 payload, heartbeat, 재시도, 완료/실패 상태의 source of truth는 계속 `crawl_runs`다.
T-163 이후 워커 interval job은 레인별로 2개다(`crawl-run-worker-interactive`,
`crawl-run-worker-batch`, 각 `max_instances=1`). 각 job은 `run_once(lane=…)`로 해당
lane의 pending만 claim해(`crawl_runs.lane` + `FOR UPDATE SKIP LOCKED`) 대화형 작업이
배치 백로그에 굶지 않게 한다. 구 단일 `crawl-run-worker` job id는 기동 시 제거한다.

동기·블로킹 라이브러리는 다음처럼 격리한다.

- `yt-dlp`: executor
- FFmpeg subprocess: executor 또는 비동기 subprocess 래퍼
- `faster-whisper`: CPU/GPU 부하에 따라 프로세스풀 검토
- SpatiaLite 동기 호출: 필요한 경우 executor로 격리

### 근거
- API/MCP 요청은 즉시 `job_id`를 반환해야 하며 장시간 수집을 직접 수행하면 안 된다.
- 단일 실행자가 pending 작업을 claim하면 소형 단계에서 분산 락이 필요 없다.
- 하나의 비동기 파이프라인을 공유하면 REST, MCP, 정기 크롤 경로가 어긋나지 않는다.

### 결과 (긍정)
- 작업 생성과 작업 실행의 책임이 분리된다.
- 중복 실행과 API 요청 타임아웃 위험이 줄어든다.

### 결과 (부정)
- executor 경계, 동시성 상한, 취소 처리, heartbeat 갱신을 구현 규칙으로 강제해야 한다.

---

## ADR-15: RustFS 기반 원본 미디어 저장과 무기한 보존

- 상태: accepted
- 날짜: 2026-06-05
- 결정자: AI agent, human

### 컨텍스트
ETL은 자막 파일, 전사 결과, 대표 프레임뿐 아니라 필요 시 원본 동영상 또는 오디오 파일도 확보한다. 이 파일들은 SQLite DB에 넣기에는 크고, 로컬 파일 경로만 저장하면 Docker 컨테이너와 Windows 호스트 사이의 경로 정합성이 깨지기 쉽다. 사용자는 받은 동영상 및 자막 파일을 RustFS에 저장하고, 보존 기간을 무기한으로 하며, RustFS를 별도의 로컬 Docker 서비스로 구동하도록 요구했다.

### 결정
대용량 미디어 파일 저장소로 S3 호환 RustFS를 채택한다. RustFS는 `api`, `mcp`, `scheduler` 애플리케이션 컨테이너에 내장하지 않고 별도의 로컬 Docker 서비스로 구동한다.

초기 저장 대상은 다음이다.

- 다운로드한 원본 동영상 또는 오디오 파일
- `youtube-transcript-api`, `yt-dlp`, `faster-whisper`로 확보한 자막·전사 결과 파일
- FFmpeg으로 추출한 대표 프레임 JPEG

SQLite + SpatiaLite에는 `media_assets` 테이블을 두고 RustFS 버킷, 객체 키, URI, MIME 타입, 파일 크기, SHA-256 체크섬, 보존 정책만 저장한다. 보존 정책 값은 기본적으로 `infinite`이며 자동 lifecycle 삭제를 설정하지 않는다.

### 근거
- DB 파일 크기 증가와 백업 시간을 통제할 수 있다.
- Docker 컨테이너 간 파일 경로 공유 문제를 S3 호환 API로 단순화할 수 있다.
- 자막·원본 미디어를 무기한 보존하면 Gemini 재처리, 프롬프트 개선, 장소 재검수 시 외부 YouTube 상태에 덜 의존한다.
- RustFS를 별도 서비스로 분리하면 앱 재배포와 객체 저장소 수명 주기를 독립적으로 운영할 수 있다.

### 결과 (긍정)
- 대용량 파일과 구조화 데이터를 분리해 SQLite 운영 안정성이 높아진다.
- 수집 결과를 재처리할 때 같은 원본 파일과 자막을 재사용할 수 있다.
- 추후 S3 호환 객체 저장소로 이전할 때 저장 계층 추상화가 쉬워진다.

### 결과 (부정)
- 로컬 Docker 서비스와 접근 키, 버킷 초기화 절차가 추가된다.
- 무기한 보존은 디스크 사용량 증가를 의미하므로 운영 패널에서 저장 용량과 객체 수를 보여줘야 한다.

---

## ADR-16: 장소 매칭 검수 UX와 Gemini 설명 보정 필드 분리

- 상태: accepted
- 날짜: 2026-06-05
- 결정자: AI agent, human

### 컨텍스트
영상 자막과 설명에서 추출한 장소명은 불완전하거나 애매할 수 있다. Kakao, Naver, VWorld 공급자가 결과를 찾지 못하거나 후보가 여러 개인 경우 자동 확정하면 잘못된 좌표와 주소가 DB에 남는다. 또한 YouTube 영상 설명에는 오탈자와 광고성 문구가 섞여 있어 원문 보존과 Gemini 보정 결과를 분리할 필요가 있다.

### 결정
매칭되지 않은 장소는 자동으로 `travel_places`에 확정하지 않고 `extracted_place_candidates`에 저장한다. 웹 UI에는 "매칭 검수" 큐를 제공해 사용자가 원문, Gemini 추출명, 위치 단서, 후보 주소, 영상 타임스탬프를 보고 직접 장소명·주소·좌표·카테고리를 수정하거나 제외 처리할 수 있게 한다. MCP에도 동일한 보정 도구를 제공한다.

영상 설명과 장소 설명은 다음처럼 원문과 AI 보정 결과를 분리한다.

- `youtube_videos.description_raw`: YouTube 영상 설명 원문
- `youtube_videos.description_gemini_corrected`: Gemini가 오탈자와 문맥을 보정한 영상 설명
- `travel_places.gemini_enriched_description`: Gemini가 추가·보강한 장소 설명
- `travel_places.description_review_status`: AI 생성 설명의 사람 검수 상태

### 근거
- 원문과 보정 결과를 분리해야 Gemini 오류를 추적하고 재처리할 수 있다.
- 자동 지오코딩이 실패한 후보를 사람이 확정하면 데이터 품질이 올라간다.
- 웹 UI와 MCP가 같은 후보 테이블과 감사 로그를 쓰면 사람 검수와 에이전트 자동화가 충돌하지 않는다.

### 결과 (긍정)
- 잘못 매칭된 장소가 지도에 바로 노출되는 위험이 줄어든다.
- 사용자가 판단한 수정값을 이후 유사 후보 매칭 근거로 활용할 수 있다.
- 영상 설명 원문, Gemini 보정 설명, 장소 보강 설명의 책임 경계가 명확해진다.

### 결과 (부정)
- 장소 확정 전 단계가 추가되어 UI와 작업 상태 모델이 복잡해진다.
- 수동 검수 전까지 일부 장소는 지도에 표시되지 않거나 "검수 필요" 상태로만 보인다.

---

## ADR-18: 단일 호스트 Docker Compose 실행 계약

- 상태: accepted (ADR-23과 2026-06-12 포트 고정 계약으로 보강)
- 날짜: 2026-06-05
- 결정자: AI agent

> 보강(2026-06-09, ADR-23): 본 계약 중 `ensure-windows-ffmpeg.ps1` 기반 호스트 FFmpeg 부트스트랩, Windows live 재시작 PowerShell 스크립트 항목은 ADR-23으로 대체되었다. FFmpeg은 컨테이너 `/usr/bin/ffmpeg`로 단일화했으며 PowerShell 스크립트는 제거했다.
>
> 보강(2026-06-12): 로컬/WSL2 Docker host port는 API `12401`, 추가 MCP `12402`, Web UI `12405`, RustFS S3 API `12101`, RustFS 콘솔 `12105`로 고정한다. PostgreSQL/PostGIS 접속 포트는 표준 `5432`를 사용한다. 이 repo Compose는 기본적으로 `api`/`mcp`/`scheduler`/`frontend`만 띄우고, RustFS는 같은 host의 별도 고정 Docker 서비스로 둔다. 앱 컨테이너에서 호스트 DB는 `host.docker.internal:5432`, 외부 RustFS는 `http://host.docker.internal:12101`로 접근한다. 선택형 내장 RustFS는 `embedded-rustfs` profile에서만 사용한다. 포트 override 변수는 Compose 호환성 때문에 남기지만 일반 개발·검증·라이브 실행에서는 고정값을 바꾸지 않는다.

### 컨텍스트
T-014 통합 검증에서 Windows 호스트에는 이미 다른 로컬 프로젝트가 `3000`, `8000`, `12101`, `12105` 포트를 사용 중일 수 있음이 확인되었다. 또한 RustFS는 호스트에서 접근하는 포트와 컨테이너 내부 서비스 포트가 다르며, MCP 서버는 로컬 `stdio` transport로는 Compose에서 장기 실행 서비스가 되기 어렵다. API, MCP, scheduler가 같은 SQLite 파일을 공유하며 동시에 시작하면 테이블 생성과 SpatiaLite 초기화가 충돌할 수도 있다.

### 결정
Docker Compose 실행 계약을 다음으로 확정한다.

- RustFS는 이 repo Compose의 기본 서비스가 아니라 별도 고정 Docker 서비스로 실행한다. 호스트 포트는 S3 API `12101`, 콘솔 `12105`로 고정하고, RustFS 컨테이너 자체의 내부 포트는 S3 API `9000`, 콘솔 `9001`을 유지한다.
- 앱 컨테이너의 `RUSTFS_ENDPOINT`는 기본적으로 `http://host.docker.internal:12101`로 override하고, 컨테이너 밖 Linux/WSL2에서 직접 실행하는 `.env` 기본값은 `http://127.0.0.1:12101`으로 둔다. `http://rustfs:9000`은 선택형 `embedded-rustfs` profile에서만 사용한다.
- 미디어 자산은 단일 `kor-travel-concierge` 버킷과 `features/` prefix를 사용한다. 공개 객체 URL은 `http://127.0.0.1:12101/kor-travel-concierge` 기준으로 조립한다.
- API와 Web의 고정 포트는 각각 `12401`, `12405`다. Compose 내부 포트는 API `8000`, Web `3000`을 유지하되 host port 기본값을 `12401`, `12405`로 매핑한다.
- Docker Compose의 `CORS_ALLOW_ORIGINS`는 `.env` 값을 우선하며, 기본값에는 Web 고정 포트 `12405`, 로컬 개발 `3000`, Playwright E2E `13100`의 `localhost`와 `127.0.0.1` origin을 포함한다.
- `scripts/start-live.sh`는 이 repo가 소유한 고정 포트(`12401`/`12402`/`12405`)를 기동 전에 정리한다. RustFS 포트 `12101`/`12105`는 외부 서비스가 소유하므로 기본 회수 대상이 아니다.
- `RUSTFS_HOST_PORT`, `RUSTFS_CONSOLE_HOST_PORT`는 선택형 `embedded-rustfs` profile 호환성을 위해 남기고, `API_HOST_PORT`, `MCP_HOST_PORT`, `FRONTEND_HOST_PORT`는 repo 서비스 포트 변수로 남긴다. 일반 실행에서는 고정값을 유지한다.
- Compose의 MCP 서버는 `streamable-http` transport를 사용하고 `0.0.0.0:12402/mcp`로 실행한다. 로컬 개발 기본값은 기존처럼 `stdio`로 유지한다.
- API 서비스에 `/health` healthcheck를 두고, MCP/scheduler/frontend는 API healthy 이후 시작한다.
- RustFS smoke 검증은 기본 버킷 생성과 객체 업로드·조회까지 수행하되, 무기한 보존 원칙에 따라 smoke 객체도 자동 삭제하지 않고 같은 key로 덮어쓴다.

### 근거
- 호스트 포트와 컨테이너 내부 포트를 분리하면 기존 로컬 서비스와 충돌하지 않고 검증할 수 있다.
- Compose 내부에서 `localhost`를 사용하면 앱 컨테이너 자신을 바라보므로 RustFS 서비스명 endpoint가 필요하다.
- MCP `stdio`는 컨테이너 서비스로 실행하기에 적합하지 않으며, `streamable-http`가 health와 접근성을 확인하기 쉽다.
- API가 DB 스키마를 먼저 초기화하면 SQLite DDL race와 SpatiaLite 초기화 경고를 줄일 수 있다.

### 결과 (긍정)
- 단일 호스트에서 `rustfs`, `api`, `mcp`, `scheduler`, `frontend`를 반복 실행·검증할 수 있다.
- 고정 포트 계약이 문서·Compose·검증 스크립트에 함께 반영되어 접속 URL 혼선을 줄인다.
- RustFS 버킷과 객체 저장 경로가 실제 S3 API 수준에서 검증된다.

### 결과 (부정)
- `.env`의 호스트용 endpoint와 Compose 컨테이너 endpoint가 다르므로 문서와 스크립트가 이 차이를 계속 명확히 설명해야 한다.
- MCP endpoint는 일반 브라우저 GET에서 406을 반환할 수 있어, 단순 HTTP 200 health 대신 port listening 또는 MCP client protocol로 확인해야 한다.

---

## ADR-19: VWorld 우선 지오코딩과 `python-vworld-api` 직접 사용

- 상태: accepted
- 날짜: 2026-06-05
- 결정자: 사용자, AI agent

### 컨텍스트
최신 요청에서 지오코딩·역지오코딩은 VWorld API를 최우선으로 사용하고, `F:\dev\python-vworld-api` 로컬 패키지를 활용하라는 요구가 추가되었다. 동시에 adapter/wrapper는 만들지 않거나 필요하더라도 최소화해야 한다. Kakao는 공식 [Local API 개발 가이드](https://developers.kakao.com/docs/ko/local/dev-guide)의 `키워드로 장소 검색` 기능을 사용해야 한다.

### 결정
- VWorld 호출은 `python-vworld-api`의 `AsyncVworldClient`를 직접 사용한다.
- 내부에는 별도 `VWorldGeocoder`/`VWorldReverseGeocoder` adapter class를 두지 않는다. 서비스 함수는 `AsyncVworldClient`를 직접 받고, 응답 dict를 내부 `GeocodeCandidate`와 주소 dict로 바꾸는 최소 변환 함수만 둔다.
- `backend/requirements.txt`에는 Docker 이미지에 `git` 바이너리를 요구하지 않는 `python-vworld-api` GitHub archive commit pin을 추가한다. 로컬 패키지 변경분 검증이 필요할 때만 `pip install -e F:\dev\python-vworld-api`로 editable 설치한다.
- 지오코딩 우선순위는 VWorld → Kakao → Naver로 둔다.
- Kakao는 주소 검색을 먼저 호출하고 결과가 없을 때 공식 Local API의 `GET /v2/local/search/keyword.json` 키워드 장소 검색을 사용한다. 장소명, 도로명 주소, 지번 주소, 카테고리를 후보에 보존한다.
- Naver는 모호한 후보의 좌표 근접 검증과 최종 fallback으로만 사용한다.

### 근거
- VWorld가 국내 주소·좌표 변환과 공공 공간 데이터 보강의 기준 경로가 되면 지도·역지오코딩 결과와 일관성이 높아진다.
- 이미 존재하는 `python-vworld-api` 클라이언트를 직접 쓰면 URL 조립, 인증 key 주입, 좌표 순서 실수를 줄일 수 있다.
- 내부 wrapper를 줄이면 외부 클라이언트 API와 우리 코드 사이의 중복 추상화가 줄어든다.
- Kakao 키워드 장소 검색은 주소 문자열이 아니라 POI명·업체명으로 추출된 후보를 보완하는 데 적합하다.

### 결과 (긍정)
- VWorld 호출 경로가 단순해지고 테스트 fake도 `AsyncVworldClient`의 공개 메서드만 흉내내면 된다.
- Kakao fallback이 주소 검색 실패 시 POI명 기반 후보를 확보할 수 있다.
- `kraddr-geo` 미연계 방침과 최신 공급자 우선순위가 코드·문서에 명확해진다.

### 결과 (부정)
- `python-vworld-api`가 아직 PyPI 배포본으로 확인되지 않아 GitHub archive commit pin 또는 로컬 editable 설치를 관리해야 한다.
- VWorld 장애나 할당량 문제 시 Kakao/Naver fallback으로 넘어가기 전 오류 처리 정책을 계속 세밀하게 조정해야 한다.

---

## ADR-22: 장소 언급 소스 집계와 export 계약

- 상태: accepted
- 날짜: 2026-06-07
- 결정자: 사용자, AI agent

### 컨텍스트
사용자는 확정 장소가 어느 YouTube 영상과 어느 유튜버에서 언급되었는지 확인하고, 같은 장소가 여러 번 등장하는 경우 그 횟수로 정렬하며, 선택 또는 전체 장소를 `xlsx`, `gpx`, `kml`로 내보내길 원했다. 또한 장소 카테고리를 추가하고, Kakao 검색 기반 추정이 적절한지 검토가 필요했다.

### 결정
- 장소 언급 근거는 새 테이블을 만들지 않고 기존 `video_place_mappings`와 `youtube_videos`를 집계한다.
- 같은 영상 안에서 같은 장소가 여러 구간에 반복 등장할 수 있으므로 `video_place_mappings`의 `video_id`, `place_id` unique 제약을 제거한다.
- `/api/destinations`는 `mention_count`, `source_channel_count`, `source_videos`를 반환하고 `sort=mention_count|latest|name|category`를 지원한다.
- `/api/destinations/export`는 `format=xlsx|gpx|kml`, 선택 ID 목록(`ids`)을 받아 선택 장소만 내보내며, ID가 없으면 전체 장소를 내보낸다.
- `xlsx`는 장소-언급 행 단위로 영상 제목, 유튜버, URL, 타임스탬프, 요약을 포함한다. `gpx`/`kml`은 지도 앱 호환성을 우선해 장소별 waypoint 또는 placemark를 만들고, 언급 소스는 설명 필드에 넣는다.
- 카테고리 추정은 Kakao Local 공식 `category_name`을 1순위 근거로 사용한다. 다만 Gemini가 문맥에서 추출한 `candidate_category`, VWorld 주소·행정 맥락, Naver 보조 검증 결과를 함께 비교하고, 충돌하거나 신뢰도가 낮으면 자동 확정하지 않고 검수 큐에 남긴다.

### 근거
- `video_place_mappings`는 이미 영상, 장소, 후보, 타임스탬프, 대표 프레임을 연결하는 도메인 테이블이다. 이 테이블을 집계하면 웹, MCP, export가 같은 기준으로 언급 횟수를 계산할 수 있다.
- 같은 영상에서 장소가 여러 번 등장하는 것은 여행 브이로그와 맛집 투어에서 자연스러운 데이터다. unique 제약을 유지하면 반복 등장 횟수와 구간별 타임스탬프를 잃는다.
- Kakao Local은 국내 POI 업종 카테고리가 강하지만, 관광지·자연지명·행정구역성 장소는 Gemini 문맥 또는 VWorld 주소 맥락이 더 안정적일 수 있다.
- `xlsx`는 사람이 검토하기 좋은 표 형식이고, `gpx`/`kml`은 지도·내비게이션 도구와 교환하기 좋다.

### 결과 (긍정)
- 사용자는 장소별로 어느 영상과 유튜버에서 언급되었는지 웹 UI와 export 파일에서 확인할 수 있다.
- 여러 영상 또는 같은 영상의 반복 언급이 `mention_count`에 반영되어 인기·중복 등장 장소를 우선 검토할 수 있다.
- 카테고리 자동 추정의 공급자별 책임이 명확해지고, 불확실한 결과를 검수 큐로 넘기는 기존 품질 원칙이 유지된다.

### 결과 (부정)
- 기존 DB에 이미 생성된 unique index가 있는 경우에는 별도 스키마 마이그레이션 또는 DB 재초기화가 필요할 수 있다.
- `mention_count`는 매핑 행 수 기준이므로 ETL이 같은 후보를 중복 생성하지 않도록 후보 멱등성은 계속 관리해야 한다.
- GPX/KML은 표 형식보다 속성 표현력이 낮아 상세 소스 목록은 설명 문자열에 직렬화된다.

---

## ADR-23: Windows 네이티브 실행 배제와 Linux Docker/WSL 전용 실행 모델

- 상태: accepted
- 날짜: 2026-06-09
- 결정자: 사용자, AI agent

> 보강(2026-06-28, ADR-33): 개발·검증·리포지토리 작업 명령은 `git`, `gh`,
> codegraph 계열 분석 명령까지 포함해 모두 WSL2(Ubuntu)를 포함한 Linux bash에서
> 실행한다. E2E Playwright는 Windows 호스트 고정 예외가 아니라 n150 live/Linux
> 환경에서 우선 실행하고, 불가할 때만 Windows 호스트 fallback을 사용한다.

### 컨텍스트
초기 설계는 Windows 호스트에서 직접 빌드·평가하는 것을 전제로 했고(ADR-6), 이를 위해 PowerShell 라이브 런처(`scripts/start-windows-live.ps1`), Windows용 FFmpeg 자동 다운로드 스크립트(`scripts/ensure-windows-ffmpeg.ps1`), 호스트와 컨테이너 FFmpeg 경로 이원화(`FFMPEG_PATH` vs `DOCKER_FFMPEG_PATH`), `.mjs`·playwright 설정의 `process.platform === 'win32'` 분기 등 Windows 전용 자산이 누적되었다. 이 경로는 공급망 검증(FFmpeg 아카이브 해시), 라이브 포트 점유 프로세스 종료, Python launcher fallback 등 Windows 고유의 복잡도와 운영 부담을 키웠다. 단일 호스트 Docker Compose 실행 계약(ADR-18)이 이미 자리잡았으므로, 실행·평가 환경을 하나로 수렴할 필요가 있었다.

### 결정
- 실행/평가 환경은 **Linux Docker 전용**으로 한다. Windows 네이티브 실행 경로는 배제한다.
- Windows 호스트 사용자는 **WSL2(Ubuntu) 안에서 Linux/Docker로 구동**한다. 모든 신규 스크립트·명령은 bash·Linux 기준으로 작성하고 PowerShell(`*.ps1`) 전용 자산은 제거하거나 bash로 대체한다.
- 기본 실행은 단일 호스트 Docker Compose(ADR-18): `docker compose up -d --build`로 `api`/`mcp`/`scheduler`/`frontend`를 띄우고, RustFS는 외부 고정 Docker 서비스로 사용한다. Compose host port는 고정 `12401`(API)/`12402`(MCP)/`12405`(Web)을 유지하고, 외부 RustFS는 `12101`·`12105`를 유지한다. 컨테이너 내부 포트는 API `8000`, Web `3000`을 유지하므로 host가 `12401→8000`, `12405→3000`으로 매핑한다.
- `scripts/start-live.sh`는 이 repo가 소유한 고정 포트(`12401`/`12402`/`12405`)를 기동 전에 정리한다. RustFS 포트 `12101`/`12105`는 외부 서비스가 소유하므로 기본 회수 대상이 아니다.
- FFmpeg은 컨테이너 이미지(`Dockerfile.python` apt)가 `/usr/bin/ffmpeg`로 제공한다. 호스트 자동 다운로드·경로 분기와 `DOCKER_FFMPEG_PATH` 이원화를 제거하고 단일 override 변수 `FFMPEG_PATH`(기본 `/usr/bin/ffmpeg`)만 둔다.
- PowerShell 라이브/FFmpeg/검증 스크립트는 삭제하고, Compose smoke 검증은 bash `scripts/verify-docker-compose.sh`, 라이브 기동은 bash `scripts/start-live.sh`로 대체한다.
- 이 결정은 `AGENTS.md`의 "Windows 호스트 직접 진행" 정책과 기존 DO-NOT #4("Windows 비호환 명령어 금지")를 뒤집는다. DO-NOT #4는 반대 방향(= bash/Linux 기준으로 작성, Windows 전용 분기 금지)으로 다시 쓴다.

### 근거
- 실행 환경을 하나(Linux Docker)로 수렴하면 호스트 OS별 분기, 공급망 검증, 포트 점유 처리 같은 Windows 고유 복잡도를 제거할 수 있다.
- ADR-18의 단일 호스트 Compose 계약은 `api`/`mcp`/`scheduler`/`frontend` 앱 런타임과 외부 RustFS 연계를 포괄하므로, 동일 계약을 유일한 실행 경로로 강화하는 것이 자연스럽다.
- WSL2는 Windows에서 Linux/Docker를 그대로 구동하는 표준 경로이므로 Windows 사용자 경험도 끊기지 않는다.

### 결과 (긍정)
- 실행/평가 경로가 단일화되어 문서와 코드가 일관된다. Windows 전용 스크립트·분기 유지보수 부담이 사라진다.
- FFmpeg은 컨테이너가 항상 제공하므로 호스트 바이너리 준비·무결성 검증 단계가 불필요하다.
- bash·Docker 기준 명령으로 통일되어 CI/로컬/평가 환경 간 차이가 줄어든다.

### 결과 (부정)
- Windows 사용자는 WSL2 + Docker 설치가 선행되어야 한다(네이티브 실행 불가).
- ADR-6, T-030, T-041, T-055 등 Windows 전제 작업 산출물(FFmpeg 자동 준비, PowerShell launcher)은 본 ADR로 보정·대체된다. T-027의 고정 포트 `12401`/`12405`는 폐기하지 않고 OS 중립적인 Compose 표준 host port로 유지하며, 포트 회수는 bash `scripts/stop-fixed-ports.sh`로 옮긴다.

### 보강 — Codex 명령 실행 위치 (2026-06-12)
- 에이전트/Codex가 이 저장소에서 실행하는 작업 명령은 WSL2(Ubuntu)를 포함한 Linux bash에서 수행한다.
- 2026-06-28 ADR-33 이후 과거 예외였던 `git` 명령도 Linux 실행 대상에 포함한다.
- `gh`, Docker, Python, Node.js, 테스트, 빌드, 파일 검색·확인, codegraph 계열 인덱싱/분석 명령도 Linux에서 실행한다. 이 규칙은 Windows 네이티브 앱 실행 경로를 되살리지 않기 위한 운영 규칙이다.

### 예외 — E2E Playwright는 n150 우선, Windows fallback (2026-06-28 보강)
- 위 "Linux Docker 전용" 모델은 **애플리케이션 런타임/배포**에 적용된다(backend, frontend, mcp, scheduler, rustfs).
- **E2E Playwright 테스트 하니스는 n150 live/Linux 환경에서 우선 실행한다.** 즉 `cd tests; npm install; npx playwright install; npx playwright test`를 n150 또는 이에 준하는 Linux 환경에서 먼저 실행해 실제 live 배포와 가까운 화면 검증을 수행한다.
- n150 접근, 브라우저 설치, 네트워크, DB, 계정 상태 때문에 n150 검증이 불가능할 때만 Windows 호스트에서 같은 Playwright 스위트를 fallback 실행한다.
- 이 fallback은 Windows 네이티브 **앱**(backend/frontend/mcp/scheduler) 실행 경로나 앱 런타임 코드의 `win32` 분기를 되살리지 않는다. 다만 **E2E 런처 스크립트(`tests/scripts/start-backend.mjs`·`start-frontend.mjs`)는 fallback 하니스 호환성 때문에 OS별 처리(venv interpreter 경로 해석, `taskkill` 기반 자식 프로세스 트리 정리)를 유지할 수 있다.** 이는 테스트 하니스에 한정된 분기이며 앱 코드에는 적용되지 않는다. E2E backend는 `APP_ENV=e2e`로 무인증 동작한다(ADR-24).
- 따라서 ADR-6의 "Playwright E2E를 Windows에서 검증" 의도는 **fallback 하니스 차원으로 축소**되고, 기본 E2E 검증 호스트는 n150 live/Linux로 이동한다.

### 관련
- ADR-18(단일 호스트 Docker Compose 실행 계약)을 유일 실행 경로로 강화한다.
- ADR-6(Windows 환경 Playwright E2E 파이프라인) 중 앱 구동 환경 부분을 supersede 한다. 단, **E2E 테스트 하니스의 Windows 호스트 실행은 n150 실행 불가 시 fallback으로만 유지**한다.
- ADR-24(REST API 버저닝과 외부 호출용 인증)의 `APP_ENV` 기반 로컬 우회는 n150/Windows E2E 하니스(`APP_ENV=e2e`)에 동일하게 적용된다.

---

## ADR-24: REST API 버저닝(`/api/v1`)과 외부 호출용 API 인증(인증 코드)

- 상태: accepted
- 날짜: 2026-06-09
- 결정자: 사용자, AI agent

### 컨텍스트
초기 REST API는 버전 프리픽스 없이 `/api/...` 경로로 노출되었고(`POST /api/harvest`, `/api/destinations` 등), 외부 호출용 인증 장치가 없었다. 단일 호스트 Docker Compose 실행 계약(ADR-18)과 Linux Docker 전용 실행 모델(ADR-23)을 정리하면서, 앱을 외부에 노출하는 배포 시나리오가 현실화되었다. 외부 노출 시에는 (1) 향후 비호환 변경을 안전하게 도입할 버저닝 경계와 (2) 무인증 공개를 막을 최소한의 인증 코드가 필요하다. 동시에 1~2인 소형 프로젝트의 로컬 개발·E2E 흐름은 인증 코드 없이도 마찰 없이 동작해야 한다.

### 결정
- **버전 프리픽스**: 모든 REST 엔드포인트를 `/api/v1` 아래로 옮긴다(`router = APIRouter(prefix="/api/v1", ...)`). 운영 점검용 `GET /health`와 루트 `GET /`는 버전 없이 유지한다. 향후 비호환 변경은 같은 패턴으로 `/api/v2` 라우터를 추가해 도입한다.
- **인증 코드(`X-API-Key`)**: 라우터 전체에 `Depends(require_api_key)`를 걸어 `X-API-Key` 헤더 기반 인증을 적용한다(`ktc.core.security`). 인증은 설정에만 의존하므로 다른 버전 라우터에도 그대로 재사용된다.
- **APP_ENV 기반 로컬 우회**: 새 설정 `APP_ENV`(기본 `local`), `API_AUTH_ENABLED`(기본 `false`), `API_KEYS`(쉼표 구분)를 둔다. `APP_ENV`가 `local`/`test`/`e2e`이면 인증 코드 없이 통과한다. 비-local(예: `production`)에서는 유효한 `X-API-Key`를 요구한다. `API_AUTH_ENABLED=true`이면 환경과 무관하게 인증을 강제한다(로컬에서 인증 동작 검증용).
- **안전 측 실패**: 인증이 필요한 환경인데 `API_KEYS`가 비어 있으면 모든 요청을 401로 거부한다(무인증 노출 방지).
- **외부 배포 활성화**: 외부에 노출하는 운영자는 `.env`/Compose에 `APP_ENV=production`과 `API_KEYS=<쉼표 구분 키>`를 설정한다. `docker-compose.yml`은 `APP_ENV`/`API_AUTH_ENABLED`/`API_KEYS`를 환경 변수로 전달하며 기본값은 로컬 친화적(`local`/`false`/빈 값)이다.
- **프론트엔드 연동**: 브라우저는 API 키를 직접 다루지 않고 same-origin Next BFF Route Handler(`/api/v1/*`, `frontend/src/app/api/v1/[...path]/route.ts`)로 호출한다. BFF가 서버 사이드에서 백엔드(`BACKEND_ORIGIN`)로 프록시하면서 서버 전용 `BACKEND_API_KEY`로 `X-API-Key` 헤더를 주입한다. 키는 브라우저 번들·네트워크에 노출되지 않는다. export(top-level navigation) 다운로드도 BFF를 거치므로 인증 환경에서 401 없이 정상 동작한다.

### 근거
- 버전 프리픽스는 외부 소비자가 생긴 뒤에도 비호환 변경을 안전하게 도입할 경계를 제공한다.
- `APP_ENV` 기반 우회는 소형 프로젝트의 로컬·E2E 마찰을 0으로 유지하면서, 외부 노출 배포에서만 인증을 강제하는 단일 스위치를 준다.
- 인증을 라우터 의존성과 설정에만 의존시키면 헤더 검사 로직이 한 곳에 모이고 버전 라우터 간 재사용이 쉽다.

### 결과 (긍정)
- 외부 노출 배포에 버저닝 경계와 최소 인증이 생긴다. 무인증 공개가 안전 측 실패로 차단된다.
- 로컬/E2E 개발은 인증 코드 없이 그대로 동작한다(`APP_ENV=local`/`e2e`).
- 인증 정책이 설정 한 곳(`Settings.auth_required`)으로 모여 `/api/v2` 등 신규 라우터에도 재사용된다.

### 결과 (부정)
- 엔드포인트 경로가 `/api/v1`로 바뀌어 기존 `/api/...` 경로를 가정한 클라이언트·문서·테스트는 갱신이 필요하다.
- `API_KEYS` 발급·배포·로테이션은 운영자의 추가 책임이 된다(소형 프로젝트 범위에서는 단순 정적 키 목록으로 운용).
- 브라우저 호출이 same-origin BFF를 한 단계 더 거치므로(`frontend`→Next 서버→백엔드) 프론트엔드 컨테이너가 백엔드에 도달할 수 있어야 하고 BFF 프록시 라우트를 유지·관리해야 한다(아래 "보강(2026-06-09)" 참조).

### 보강 (2026-06-09) — 브라우저 키 노출 제거를 위한 same-origin BFF 프록시 (PR #54 리뷰 반영)
- **배경**: PR #54 리뷰에서 두 가지 문제가 제기되었다. (P1-2) `NEXT_PUBLIC_*` 환경 변수는 빌드 시 브라우저 번들에 인라인되어 누구나 볼 수 있으므로 `NEXT_PUBLIC_API_KEY`는 보안 경계가 되지 못한다. (P1-1) export 등 top-level navigation 다운로드는 fetch 헤더를 붙일 수 없어 인증 환경에서 `X-API-Key` 없이 요청되어 401이 발생한다.
- **결정**: 브라우저는 API 키를 더 이상 전송하지 않는다. 프론트엔드는 same-origin Next BFF(catch-all Route Handler `frontend/src/app/api/v1/[...path]/route.ts`)를 호출하고, BFF가 서버 사이드에서 백엔드로 프록시하며 `X-API-Key`를 주입한다.
- **서버 전용 환경 변수**: 키는 `BACKEND_API_KEY`(서버 전용, `NEXT_PUBLIC_*` 아님)로 둔다. 외부 배포 시 이 값은 백엔드 `API_KEYS` 중 하나와 동일해야 한다. 프록시 대상은 `BACKEND_ORIGIN`(서버 전용)으로, Docker Compose에서는 `http://api:8000`, 로컬 기본값은 `http://localhost:12401`이다. `NEXT_PUBLIC_API_KEY`는 제거했다.
- **브라우저 API base**: `NEXT_PUBLIC_API_BASE_URL`은 기본 빈 값으로 두어 브라우저가 same-origin(`/api/v1`)으로 호출하게 한다. 백엔드를 직접 호출해야 하는 경우에만 설정한다.
- **효과**: (P1-2) 키가 브라우저 번들·네트워크에 절대 노출되지 않는다. (P1-1) export 다운로드도 same-origin BFF를 거치므로 인증 환경에서 401 없이 동작한다. 직접/외부(비-브라우저) 호출자는 여전히 `X-API-Key`를 직접 보내야 하며, 로컬 백엔드(`APP_ENV=local/test/e2e`)는 인증을 우회한다.

### 관련
- ADR-13(작업 생성/폴링 REST 흐름)·ADR-22(장소 export 계약)의 엔드포인트는 모두 `/api/v1` 프리픽스 아래로 이동한다(계약 자체는 불변).
- ADR-18/ADR-23의 Docker Compose 실행 계약에 `APP_ENV`/`API_AUTH_ENABLED`/`API_KEYS` 전달을 추가한다.

---

## ADR-25: PostgreSQL/PostGIS 전환과 `python-kraddr-geo` DB 서버 재사용

- 상태: accepted
- 날짜: 2026-06-10
- 결정자: 사용자, AI agent

### 컨텍스트
초기 구현은 SQLite + SpatiaLite를 기준으로 만들어졌다(ADR-12/ADR-17). 그러나 최신 요청에서 사용자는 `kor-travel-concierge`의 DB를 PostgreSQL/PostGIS 기반으로 전환하고, 별도 DB 서버를 새로 만들지 말고 `python-kraddr-geo`가 사용 중인 로컬 PostgreSQL/PostGIS 서버를 활용하라고 지시했다. 동시에 `tripmate`의 POI/curated plan 흐름과 `python-krtour-map`의 feature schema를 확인해 장소 데이터 구조를 보강해야 한다.

참조한 sibling repo 기준:

- `python-kraddr-geo` 개발 PostgreSQL/PostGIS 서버는 host `localhost`, 표준 port `5432`, 개발 사용자 `addr`, 개발 DB `kraddr_geo`를 사용한다.
- `tripmate`의 여행 POI와 curated plan POI는 `feature_id TEXT`와 `feature_snapshot JSONB`로 `python-krtour-map` feature를 참조한다.
- `python-krtour-map`은 `feature.features`, `provider_sync.source_records`, `provider_sync.source_links`, `provider_sync.provider_sync_state`를 중심으로 `FeatureBundle`을 적재한다.

### 결정
- `kor-travel-concierge`의 목표 DB는 PostgreSQL + PostGIS로 전환한다. SQLite + SpatiaLite는 전환 전 legacy 구현으로만 남긴다.
- 로컬 개발 DB 서버는 `python-kraddr-geo`의 PostgreSQL/PostGIS 서버를 재사용한다. 단, `kraddr_geo` DB를 같이 쓰지 않고 별도 DB `kor_travel_concierge`를 생성한다.
- 목표 개발 DSN은 `postgresql+asyncpg://addr:addr@localhost:5432/kor_travel_concierge`로 문서화한다. 실제 값은 `DATABASE_URL`로 주입한다.
- SQLAlchemy 2.0 async 패턴은 유지하되, DB driver와 migration 체계를 PostgreSQL 기준으로 정리한다.
- 스키마 변경은 Alembic으로 관리한다. 기존 경량 `schema_migrations` registry는 SQLite 보정 전용이므로 Postgres 전환 후 제거하거나 Alembic bootstrap으로 흡수한다.
- `travel_places`는 PostGIS `geometry(Point, 4326)` 컬럼과 GiST 인덱스를 가진다. 근접/중복 검색은 `ST_DWithin`을 사용한다.
- PostgreSQL은 FK 컬럼을 자동으로 인덱싱하지 않으므로 YouTube source, 후보, mapping, export ledger의 FK에는 migration에서 명시 인덱스를 둔다.
- scheduler claim, `source_scan`, feature incremental export처럼 상태와 시간 범위를 함께 쓰는 조회는 composite index로 설계한다.
- `crawl_runs` claim은 PostgreSQL의 원자적 update 또는 `FOR UPDATE SKIP LOCKED`를 사용해 단일/다중 worker 양쪽에 안전한 형태로 정리한다.
- `docker-compose.yml`은 앱과 RustFS를 계속 띄우되, DB는 기본적으로 외부 PostgreSQL 서버를 바라보게 한다. repo 내부 PostgreSQL 컨테이너는 필요하면 테스트 전용으로만 추가한다.

### 근거
- 사용자가 DB 서버를 명시했으므로 ADR-20의 “수치 트리거가 생길 때만 전환” 조건보다 최신 사용자 요청이 우선한다.
- PostgreSQL/PostGIS를 도입하면 장소 중복 탐지, 반경 검색, 증분 export cursor, 향후 `python-krtour-map` 연동에 같은 공간 DB 어휘를 쓸 수 있다.
- `python-kraddr-geo` 서버를 재사용하면 로컬에 PostGIS 서버를 중복 운영하지 않아도 된다.
- 별도 DB를 쓰면 `python-kraddr-geo`의 주소 정본 스키마와 `kor-travel-concierge`의 YouTube/ETL 스키마가 충돌하지 않는다.

### 결과 (긍정)
- 공간 검색과 증분 동기화 구현이 PostGIS 기준으로 단순해진다.
- 향후 `python-krtour-map`과 `tripmate`가 소비할 feature 후보 payload를 더 안정적으로 만들 수 있다.
- SQLite 파일 공유, SpatiaLite extension loading, WAL 설정 같은 런타임 분기가 사라진다.

### 결과 (부정)
- 로컬 개발에 PostgreSQL/PostGIS 서버가 필수가 된다.
- 기존 SQLite 개발 DB는 자동 호환 대상이 아니며, 필요하면 별도 one-off migration 또는 재수집을 해야 한다.
- Alembic bootstrap, PostGIS extension 준비, optional real DB integration test가 새 작업 범위로 추가된다.

### 재확인 필요
- `kor_travel_concierge` DB 이름을 그대로 쓸지 사용자가 다른 이름을 원하는지 확인한다.
- SQLAlchemy async driver를 `asyncpg`로 확정할지, `python-kraddr-geo`와 같은 `psycopg` 계열로 맞출지 구현 직전에 확인한다.
- 운영 환경에서 DB 서버를 `python-kraddr-geo`와 계속 공유할지, 로컬 개발에만 공유하고 운영은 별도 DB로 분리할지 확인한다.

### 관련
- ADR-12(SQLite + SpatiaLite 채택)를 supersede 한다.
- ADR-17(SpatiaLite DDL을 ORM 밖에서 관리)은 PostGIS 전환 후 폐기 또는 PostGIS helper로 대체한다.
- ADR-20의 PostgreSQL/PostGIS 전환 유보 결정은 최신 사용자 요청으로 supersede 한다.
- 상세 구현 순서는 `docs/youtube-feature-pipeline-plan.md`와 `docs/tasks.md` T-061 이후 항목을 따른다.

---

## ADR-26: YouTube 장소 후보를 범용 feature 공급원으로 노출

- 상태: accepted
- 날짜: 2026-06-10
- 결정자: 사용자, AI agent

### 컨텍스트
사용자는 `kor-travel-concierge`가 뽑아낸 장소 정보를 TripMate feature 연계 POI로 저장하고, curated plan은 그 POI들의 모음으로 만들 수 있게 하라고 요청했다. 장소 후보에는 YouTube 동영상 정보, 유튜버 정보, 플레이리스트 정보를 연결해야 한다. 또한 `python-krtour-map`에는 이 결과를 feature로 추가하되, `python-krtour-map`이 `kor-travel-concierge`를 주기적으로 긁어가는 구조를 원했다. 따라서 `kor-travel-concierge`는 source provider 역할을 하고, `python-krtour-map`은 feature owner 역할을 유지해야 한다.

### 결정
- `kor-travel-concierge`는 `youtube_channels`, `youtube_playlists`, `youtube_playlist_videos`, `youtube_video_analysis_runs`를 추가해 유튜버·영상·재생목록·분석 실행을 정규화한다.
- 기존 `youtube_videos`는 channel FK, canonical URL, duration, thumbnail, Gemini URL summary, transcript summary, reconciled summary를 갖도록 보강한다.
- 기존 `extracted_place_candidates`와 `video_place_mappings`는 어떤 채널·플레이리스트·분석 실행에서 유래했는지 추적하는 FK/상태 컬럼을 갖는다.
- 범용 full/incremental feature API는 `feature_exports` 같은 export ledger를 사용해 안정적인 `export_id`, sequence cursor, payload hash, reject/tombstone 재전송 상태를 관리한다.
- 주기 scan job(`source_scan`)을 추가한다. 이 job은 active source를 훑고 새 영상 또는 변경 영상을 발견해 수집·분석 작업을 enqueue한다.
- 영상 분석은 두 축으로 수행한다.
  - 자막·전사 기반 POI 추출
  - Gemini에 YouTube URL을 직접 전달한 영상 상세 요약
- 두 결과는 별도 reconcile 단계에서 비교한다. 불일치, 낮은 신뢰도, 지오코딩 충돌은 자동 확정하지 않고 `needs_review`로 남긴다.
- `kor-travel-concierge`는 `/api/v1/features/snapshot`과 `/api/v1/features/changes` API를 제공한다. REST path에는 특정 downstream 이름을 넣지 않는다. `python-krtour-map`은 full snapshot 또는 incremental changes를 선택해 주기적으로 가져가는 첫 consumer다.
- API payload에는 `python-krtour-map`이 `FeatureBundle`을 만들 수 있도록 place, address, coordinate, category suggestion, YouTube evidence, source record metadata를 포함한다.
- `feature_id` 생성과 최종 `feature.features` 적재는 `python-krtour-map` 책임으로 둔다. `kor-travel-concierge`는 안정적인 `export_id`, `source_entity_id`, `raw_payload_hash`를 제공한다.
- TripMate는 직접 `kor-travel-concierge` DB를 보지 않고, `python-krtour-map`에 생성된 `feature_id`와 `feature_snapshot`을 자체 POI row(`app.trip_day_pois`, `app.notice_pois`)에 저장한다. Curated plan은 feature row 자체가 아니라 이 POI row들의 모음이다.

### 근거
- `python-krtour-map`이 feature schema와 `FeatureBundle` 계약을 소유하므로, `kor-travel-concierge`가 feature 테이블에 직접 쓰면 schema 책임이 흐려진다.
- pull 방식은 `python-krtour-map`의 provider cursor, full/incremental sync, source_records/source_links 패턴과 맞는다.
- YouTube 영상/채널/플레이리스트 근거를 별도 테이블로 정규화해야 TripMate POI와 curated plan에서 “왜 이 장소가 추천되었는지”를 설명할 수 있다.
- Gemini URL summary와 transcript 결과를 비교하면 자막 누락, 자동 전사 오류, 영상 설명란 과장 정보를 더 잘 걸러낼 수 있다.

### 결과 (긍정)
- `kor-travel-concierge`는 YouTube 장소 intelligence provider로 독립적으로 발전할 수 있다.
- `python-krtour-map`은 기존 feature/source lineage 모델을 유지하면서 YouTube 기반 장소 후보를 수집할 수 있다.
- TripMate는 feature_id 기반 POI와 curated plan 흐름을 그대로 유지한다.

### 결과 (부정)
- 이 작업은 `kor-travel-concierge`, `python-krtour-map`, `tripmate` 세 repo의 순차 PR이 필요하다.
- category 8자리 코드 mapping, Gemini YouTube URL 입력 안정성, Google API 보강 여부는 구현 전 재확인이 필요하다.
- full/incremental API cursor와 tombstone 정책을 잘못 설계하면 `python-krtour-map` 쪽 중복 feature 또는 누락이 생길 수 있다.

### 재확인 필요
- 2026-06-11 T-068/T-069 정렬에서 TripMate feature 연계 POI와 curated plan 소비 흐름을
  재확인했다. 자동 등록은 하지 않고, admin이 `python-krtour-map`에 생성된 feature를
  선택해 `app.trip_day_pois` 또는 `app.notice_pois`에 `feature_id`와
  `feature_snapshot`으로 저장하는 수동 흐름을 유지한다. Curated plan은 저장된
  POI row들의 모음이다.
- Google Places API를 보강 provider로 도입할지 확인한다. 도입 시 과금, 저장 정책, 라이선스, API 키 이름을 별도 ADR로 확정한다.
- YouTube URL 직접 Gemini 호출의 공식 지원 범위는 T-064 구현 직전에 확인했다.
  공개 YouTube URL은 preview 기능이며 REST payload는 `file_data.file_uri`를
  사용한다. 실제 API key smoke는 아직 남은 확인 항목이다.
- `python-krtour-map` category mapping 표를 어느 repo에서 관리할지 결정한다.
  2026-06-11 T-070에서는 provider↔consumer 순환참조를 피하기 위해
  `python-krtour-map` 8자리 코드표를 `kor-travel-concierge`에 복사해 사용한다.

### 관련
- ADR-22(장소 언급 소스 집계와 export 계약)를 확장한다.
- ADR-24(`/api/v1`와 `X-API-Key`)의 외부 호출 인증을 범용 feature pull API에도 적용한다.
- 상세 API와 테이블 후보는 `docs/youtube-feature-pipeline-plan.md`를 따른다.

---

## ADR-27: 포트 대역을 통합 `kor-travel-docker-manager` 정책(126xx)으로 정렬

- **상태**: 채택 (2026-06-14)
- **맥락**: `kor-travel-docker-manager`가 TripMate 계열 통합 로컬 인프라의 포트 정책을 단일 출처로 정의한다(`docs/ports.md`, `config/docker-targets.yml`). 로컬 포트는 `12000`부터 target마다 `100` 단위 대역을 배정하고 API는 `+1`, 추가 서비스는 `+2`부터, Web UI는 `+5`를 쓴다. `kor-travel-concierge`에는 `conc` 대역 `12600-12699`가 배정되어 API `12601`, MCP `12602`, Web UI `12605`가 정책 포트다. 통합 docker-manager compose는 이미 이 포트로 concierge를 빌드·기동했으나, concierge repo 자체 설정(`docker-compose.yml`, `.env.example`, 스크립트, 문서)은 이전 ADR-18/ADR-23의 `124xx` 고정 포트를 사용해 불일치가 있었다.
- **결정**:
  - concierge host 고정 포트를 API `12601`(컨테이너 `8000`), MCP `12602`(컨테이너 내부 streamable-http bind `12402` 유지), Web `12605`(컨테이너 `3000`)로 이관한다.
  - 컨테이너 내부 포트와 MCP bind 포트(`MCP_PORT=12402`)는 유지한다. 참조 서비스 포트는 통합 정책과 이미 일치하므로 유지한다(PostgreSQL host `5432`, RustFS S3 API `12101`/콘솔 `12105`).
  - 본 ADR은 ADR-18(단일 호스트 Compose)과 ADR-23(Linux Docker 실행 모델)에 명시된 `124xx`(`12401`/`12402`/`12405`) 고정 포트 값을 대체한다. 두 ADR의 나머지 실행 모델 결정은 그대로 유효하다.
  - 포트 정책의 단일 출처는 `kor-travel-docker-manager`이며 concierge는 이를 따른다. 새 포트 변경은 docker-manager 정책을 먼저 갱신한 뒤 본 repo에 반영한다.
- **결과 (긍정)**: 통합 docker-manager 스택과 concierge 단독 `docker compose`가 동일한 포트 계약을 사용한다. 대역 충돌 없이 geo/map/pinvi 등 형제 서비스와 공존한다.
- **결과 (부정)**: 과거 문서·이력에 남은 `124xx` 참조와 새 `126xx`가 공존한다(이력은 의도적으로 보존). 외부에서 `124xx`를 가정한 사용자 설정/북마크는 갱신이 필요하다.
- **개정 (2026-12-22)**: 컨테이너 내부 MCP bind 포트도 `12602`로 바꾼다(`MCP_PORT=12602`). `124xx`는 kor-travel-forest에 배정할 예정이고(Manager #753, 병합 전), 운영 Manager Compose는 이미 `12602`를 쓴다. host 포트는 그대로다. `.env`에 `MCP_PORT=12402`를 직접 적어 두고 Compose 없이 MCP 서버를 띄우는 환경은 그 값을 직접 `12602`로 바꿔야 한다.
- **관련**: ADR-18, ADR-23을 보강·대체한다. 포트 정책 출처는 `kor-travel-docker-manager`의 `docs/ports.md`.

---

## ADR-28: 프로덕션 공개 도메인 노출(리버스 프록시 + TLS)과 도메인 비밀 유지

- **상태**: 채택 (2026-06-20)
- **맥락**: 외부 노출 배포에서 다섯 개의 공개 서비스 도메인(Web, REST API, MCP, RustFS S3 API, RustFS 콘솔)을 쓴다. 실제 도메인 값은 외부에 노출하지 않아야 하고(git 커밋 금지), 앱은 기존 단일 호스트 Docker Compose 고정 포트(API `12601`, MCP `12602`, Web `12605`, RustFS `12101`/`12105`, ADR-27)를 그대로 유지한 채 prod에서 그 도메인으로 동작해야 한다. 앱 설정은 이미 CORS(`CORS_ALLOW_ORIGINS`), 인증(`APP_ENV`/`API_KEYS`, ADR-24), RustFS 공개 URL(`RUSTFS_PUBLIC_BASE_URL`/`RUSTFS_CONSOLE_URL`, ADR-15), BFF origin(`BACKEND_ORIGIN`, ADR-24)이 전부 환경변수 기반이라 앱 코드 변경 없이 prod 구성이 가능하다.
- **결정**:
  - **dev/prod 오케스트레이션 구분**: 별도 지시가 없으면 이 repo의 실행/스크립트는 **dev**를 의미한다. dev는 여기에서 직접(`scripts/start-live.sh`/`docker compose`/`ktcctl`) 띄우고 **내부 주소 `127.0.0.1` + 고정 12xxx 포트**로 접속한다. **prod**는 **`kor-travel-docker-manager`**가 도커를 올리고 **공식 도메인**을 적용한다(포트 정책 단일 출처도 docker-manager, ADR-27). prod도 같은 12xxx host 포트를 쓰되 공식 도메인 + TLS 프록시로 노출한다(포트 번호 동일, 접속 주소만 다름).
  - **dev 기동 안전장치**: `scripts/start-live.sh`/`stop-fixed-ports.sh`는 고정 포트가 이미 사용 중이면 **새 포트로 바꾸지 않고**, prod 인스턴스 유무와 무관하게 강제 종료 여부를 사용자에게 묻는다. 거부하면(또는 비대화형이고 `FORCE_KILL_PORTS=1` 미설정) 종료 코드로 빠져 기동을 중지하고 떠 있는 인스턴스를 보존한다. dev 검증/접속 주소는 `127.0.0.1`로 통일한다.
  - **토폴로지**: 단일 호스트 앞에 TLS 종단 **리버스 프록시(Caddy 권장, `deploy/Caddyfile`)**를 두고, 공개 도메인 5개를 Host 기반으로 고정 host port에 라우팅한다. 앱/Compose는 포트 계약(ADR-27)을 바꾸지 않는다. 다섯 도메인이 같은 IP를 공유하므로 Host 기반 프록시는 필수다.
  - **env_file 경로 override**: compose `env_file` 경로를 `${APP_ENV_FILE:-.env}`로 두어, 복사 없이 `APP_ENV_FILE=.env.production`으로 prod env를 주입할 수 있게 한다(`--env-file`은 `${...}` 보간 소스만 바꾸고 컨테이너 비밀 키는 `env_file:`이 결정하므로, 둘을 함께 지정해야 한다).
    - `<web>` → `127.0.0.1:12605`, `<api>` → `12601`, `<mcp>` → `12602`(streamable-http `/mcp`, SSE 버퍼링 off), `<s3-api>` → `12101`, `<s3-console>` → `12105`.
  - **RustFS 도메인 매핑**: `s3-api.<...>` = S3 API/공개 객체 URL(`RUSTFS_PUBLIC_BASE_URL`), `s3.<...>` = 관리 콘솔(`RUSTFS_CONSOLE_URL`). 백엔드 boto3 연결(`RUSTFS_ENDPOINT`/`RUSTFS_DOCKER_ENDPOINT`)은 같은 호스트 내부 경로(`host.docker.internal:12101`)를 유지해 프록시/TLS를 우회한다.
  - **same-origin BFF 유지**: 브라우저는 공개 API 도메인을 직접 호출하지 않는다. `NEXT_PUBLIC_API_BASE_URL`은 비워 두고(상대 경로) Next BFF가 컨테이너 내부 `http://api:8000`으로 프록시하며 `X-API-Key`를 주입한다. 따라서 공개 Web 도메인이 무엇이든 프론트는 그대로 동작한다.
  - **인증 강제**: prod는 `APP_ENV=production`(+선택적으로 `API_AUTH_ENABLED=true`)와 `API_KEYS`를 설정하고, BFF의 `BACKEND_API_KEY`를 그중 하나와 동일하게 둔다(ADR-24).
  - **프록시 헤더**: TLS 종단 뒤에서 `FORWARDED_ALLOW_IPS=*`를 설정한다. uvicorn이 `os.environ["FORWARDED_ALLOW_IPS"]`를 직접 읽고 `proxy_headers`가 기본 활성이라 앱 코드 변경이 없다.
  - **도메인 비밀 유지**: 실제 공개 도메인/비밀은 git에 커밋하지 않는다. 커밋 파일(`.env.example`, `deploy/Caddyfile`, 문서)에는 placeholder/`{$ENV}`만 둔다. 실제 값은 gitignore된 `.env`(또는 `.env.production`)에만 둔다. Caddy는 `--envfile`로 같은 파일에서 도메인을 읽는다.
  - **MCP 노출 보안**: MCP는 앱 자체 인증이 없다. `deploy/Caddyfile`은 MCP 도메인에 `basic_auth`를 **기본 ON**으로 두고, `MCP_BASIC_AUTH_HASH`(`caddy hash-password` bcrypt)를 주입하지 않으면 커밋된 **잠금 기본 해시**가 적용되어 Caddy는 정상 기동하되 아무도 인증할 수 없다(익명 노출 방지, fail-safe). `MCP_WRITE_ENABLED=false`도 유지한다. 잠금 기본 해시는 폐기된 무작위 비밀번호의 bcrypt 값이라 커밋해도 안전하다.
- **결과 (긍정)**: 앱 코드 변경 없이 환경변수 + 프록시 설정만으로 prod 도메인 운영이 가능하다. 실제 도메인이 git/공개 산출물에 남지 않는다. 로컬/E2E는 기존 무인증·localhost 동작을 그대로 유지한다.
- **결과 (부정)**: 프록시(TLS, 동적 DNS A 레코드, 80/443 개방)는 repo 밖 인프라 책임이다. 실제 도메인이 gitignore된 두 곳(`.env`와, 필요 시 Caddy envfile)에 나뉘어 들어갈 수 있다. RustFS `s3`/`s3-api` 역할 매핑을 반대로 두면 미디어 링크/콘솔 링크가 깨진다.
- **관련**: ADR-24(인증), ADR-27(포트), ADR-15(RustFS), ADR-18/ADR-23(Compose/실행 모델)을 prod 노출 관점에서 보강한다.

---

## ADR-29: `kor-travel-geo` UI 지침(StyleSeed) 채택과 Tailwind v4 전환

- **상태**: 채택 (2026-06-20)
- **맥락**: 프런트엔드는 stock shadcn `base-nova` neutral(oklch 무채색) 테마였고, accent·semantic 토큰·운영 콘솔 규칙이 없었다. 사용자가 형제 프로젝트 `kor-travel-geo`(`kor-travel-geo-ui/docs/DESIGN-RULES.md`)의 UI 지침을 **그대로 따르고**, 빌드 엔진을 **Tailwind v4**로 바꾸도록 요청했다. 지침의 원본은 StyleSeed(`styleseed-demo.vercel.app/llms.txt`) 해석본으로 단일 accent, 의미 토큰, 카드 구조, 낮은 그림자, 일관된 모션을 강조한다.
- **결정**:
  - **디자인 시스템 이식**: geo-ui의 semantic 토큰을 `src/app/globals.css` `:root`에 단일 출처로 둔다 — 단일 accent `--brand`(teal `#0f766e`), 5단계 `--text-*`, `--surface-*`, status(`--ok/--warn/--danger/--info`), `--shadow-*`(4/6/8/12%), `--duration-*`/`--ease-default`. shadcn 토큰(`--background/--primary/--border/--ring` 등)을 이 brand 팔레트에 매핑해 기존 컴포넌트가 자동으로 brand+light를 채택한다. `tailwind.config.ts`에 `text.*/surface.*/brand/info/success/warn/danger`와 `shadow-card|button|modal`, `duration-fast|normal`, `ease-default` 토큰을 추가한다.
  - **primitive 규칙 정렬**: `button/input/label/badge/select`를 DESIGN-RULES에 맞춘다 — 44px touch(`min-h-11`), 8px radius(`--radius: 0.5rem`), 약한 shadow, named motion 토큰, label은 12px·`tracking-[0.05em]`·uppercase, focus ring은 brand.
  - **하드코딩 색 제거**: 페이지/컴포넌트의 잔여 hex/raw color(`emerald/amber/green`, map marker `#111827/#2563eb`)를 `success/warn/brand` 등 semantic으로 치환한다. 선택 marker는 단일 accent(brand), 그림자는 색 없는 중립으로 둔다.
  - **Tailwind v3.4 → v4 전환**: PostCSS는 `@tailwindcss/postcss`, CSS는 `@import "tailwindcss"`. 기존 JS config는 `@config "../../tailwind.config.ts"`로 유지하되, v3 전용 `cssVariableColor`(opacity callback) helper를 제거한다(v4는 `var()` 색상에 opacity modifier를 color-mix로 native 처리). animation은 `tailwindcss-animate` 대신 `tw-animate-css`(`@import`)를 쓴다. `@custom-variant dark (&:is(.dark *))`로 `dark:`를 클래스 기준으로 좁혀 OS dark-mode와 무관하게 **light 전용**으로 둔다(geo는 light 운영 콘솔).
  - **정본 문서**: `frontend/docs/DESIGN-RULES.md`를 concierge 프런트의 디자인 규칙 정본으로 추가한다.
- **결과 (긍정)**: geo와 동일한 디자인 언어(brand teal·light surface·uppercase label·dot+text status·낮은 그림자)를 단일 토큰 출처로 적용했다. `npm run build`/`lint`/`type-check` 통과, 설정·메인 화면을 실제 렌더로 시각 검증했다. 빌드 엔진은 v4로 현대화했다.
- **결과 (부정)**: geo-ui 자체는 아직 Tailwind v3(`@tailwind` directives)이라 엔진 버전은 다르다(클래스 규칙·토큰은 동일하게 맞춤). dark 테마는 비활성(light 전용). shadcn CLI(devDep) 전이 의존 `hono` advisory는 런타임 미배포·기존 항목으로 본 작업과 무관하다.
- **관련**: ADR-14(프런트 스택: shadcn/ui·Tailwind·RHF·Zod·TanStack)를 디자인 시스템·Tailwind v4 관점에서 보강한다.

---

## ADR-30: AI 엔진 다중 provider(Gemini/DeepSeek) + 사전 프롬프트 + JSON 출력 + 느린 재시도

- **상태**: 채택 (2026-06-20)
- **결정자**: 사용자, AI agent
- **맥락**: 그동안 ETL·Deep Research의 모든 LLM 호출은 Gemini 단일 provider에 묶여 있었다(ADR-3). 사용자는 (1) Gemini 외에 DeepSeek V4를 대안 LLM provider로 추가해 웹 설정에서 엔진을 전환할 수 있게 하고, (2) 모든 AI 프롬프트 앞에 사용자가 편집 가능한 공통 지침(사전 프롬프트)을 붙이며, (3) 두 provider 모두에서 안정적인 JSON 출력을 받고, (4) 외부 LLM 429/일시 오류에 사람처럼 충분히 느리게 재시도하고, (5) Next 기본 오류 화면 대신 형제 프로젝트 geo의 한국어 에러 복구 UI를 적용하길 요청했다. DeepSeek는 OpenAI 호환 API(`base_url=https://api.deepseek.com`)를 제공하므로 별도 SDK 없이 chat completion으로 연동할 수 있다.
- **결정**:
  - **DeepSeek provider 디스패치**: DeepSeek V4(`deepseek-v4-flash`, `deepseek-v4-pro`)를 OpenAI 호환 chat completion으로 호출하는 `ktc/etl/deepseek_client.py`(JSON mode 포함)와, provider를 선택해 `complete_json`을 노출하는 `ktc/etl/llm_client.py`(`LlmRuntime`, 사전 프롬프트 prepend)를 추가한다. `config.py`에 `DEEPSEEK_API_KEY`/`DEEPSEEK_BASE_URL`, `DEEPSEEK_ENGINE_OPTIONS`, 통합 `LLM_ENGINE_OPTIONS`, `is_deepseek_model` 판별을 둔다. 웹 설정(`/settings`)에서 엔진을 Gemini/DeepSeek로 전환하고 DeepSeek API 키를 저장하되 평문은 노출하지 않고 감사 로그에서 마스킹한다.
  - **사전 프롬프트(pre-prompt)**: 모든 AI 프롬프트 앞에 붙는 사용자 편집 가능 지침을 런타임 설정 `ai_preprompt`(`system_settings`)로 두고 기본 예제 `AI_PREPROMPT_DEFAULT`를 제공한다. 웹 설정에서 수정한다.
  - **JSON 출력 보강**: Gemini는 기존 `responseSchema`를, DeepSeek는 `response_format=json_object` + 스키마를 프롬프트에 첨부하는 방식을 쓴다. 기본 사전 프롬프트도 "코드펜스 없이 JSON만" 출력을 강조한다.
  - **느린 사람 유사 재시도**: `LLM_RETRY_*` env(base 15s, max 90s, jitter 0.3, 4회)와 `gemini_client.human_like_retry_delay`를 Gemini·DeepSeek 공용으로 둔다. 기존 2/4/8초 백오프를 충분히 늦은 사람 유사 지연으로 바꾼다.
  - **에러 복구 UI**: Next App Router 기본 오류 화면 대신 `frontend/src/app/error.tsx`, `global-error.tsx`, `components/layout/AppErrorPanel.tsx`, `lib/error-recovery.ts`를 추가한다(geo PR #391 동등 이식). chunk/RSC/network 런타임 오류 시 같은 pathname에서 1회만 hard reload하고, 반복 실패 시 재시도/이전 화면/오류 정보를 제공한다. Tailwind + shadcn으로 적용한다.
  - **키 비밀 유지**: DeepSeek 키는 gitignore된 `.env`/`.env.production`에 `DEEPSEEK_API_KEY=sk-...`로 두고, 커밋된 `.env.example`에는 placeholder만 둔다. git과 감사 로그에 평문으로 남기지 않는다.
- **결과 (긍정)**: Gemini 단일 의존을 끊고 DeepSeek를 동등한 대안으로 운영할 수 있다. 사전 프롬프트로 두 provider의 출력 형식·톤을 한곳에서 통제한다. JSON 강제와 느린 재시도로 파싱 실패·일시 오류 내성이 높아진다. 사용자는 한국어 에러 화면에서 복구 행동을 직접 고를 수 있다.
- **결과 (부정)**: 두 provider의 응답 차이를 `llm_client` 디스패치가 흡수해야 하므로 호출 경로가 한 단계 늘어난다. DeepSeek 키 발급·로테이션·과금이 새 운영 책임이 된다. 느린 재시도는 실패 시 작업 지연을 키운다. provider별 JSON mode 동작 차이를 계속 검증해야 한다.
- **관련**: ADR-3(Gemini LLM 파이프라인)을 다중 provider로 확장한다. ADR-9(ETL 복원력 보강 — 429 지수 백오프·지터)의 재시도 원칙을 LLM 호출의 사람 유사 느린 재시도로 강화한다.

---

## ADR-31: 검수 멀티-provider 비교 페이지 + 작업/반복 관리 UX + API 키 DB 관리

- **상태**: 채택 (2026-06-21)
- **결정자**: 사용자, AI agent
- **맥락**: 메인 한 화면에 수집·장소·지도·검수·반복·운영이 몰려 있어 검수(장소 좌표 보정)가 비좁았고, 반복 작업의 주기·횟수 수정과 작업별 누적 영상 확인 수단이 없었다. 또 각종 API 키를 `.env` 편집으로만 바꿀 수 있었다. 사용자는 (1) 검수를 별도 페이지로 빼서 Google Places·Kakao·Naver 검색과 Gemini 의견을 한 번에 비교하며 좌표를 보정하고, (2) 메인 기존 검수 자리에는 실행 큐를, 작업은 반복/1회성 탭으로 모두 표시하며 항목 클릭 시 상세(대상·키워드·최대수·간격·누적 영상)와 중지/재시작을 제공하고, (3) 반복 작업의 주기·횟수를 수정(0=무한)하고, (4) 자막 확인 단계 없이 자동 완료하고, (5) 운영 수치를 별도 모달로, (6) 설정 모달에서 8종 API 키를 저장/수정하길 요청했다. 각 UI 단계는 스샷 검토를 받으며 진행한다.
- **결정**:
  - **검수 별도 페이지(`/review`)**: 후보 목록 + 선택 후보 정보 + 멀티-provider 비교(클릭→좌표 선택) + 직접 검색 + 지도 + 확정/제외. 백엔드 `GET /api/v1/place-search?q=`를 신설하고 `ktc/etl/place_search.py`에서 Google Places(New)·Kakao 키워드·Naver 지역검색을 병렬 호출(결함 격리, 정규화 `{provider,name,address,road_address,latitude,longitude,category}`, Naver mapx/mapy÷1e7)하고 Gemini 의견을 덧붙인다. 키 미설정 provider는 빈 결과 + `errors`.
  - **메인 재편**: 좌측 수집 사이드바 접이식(48px), 장소 목록을 지도 왼쪽 좁은 칼럼으로, 하단을 실행 큐 | 작업(반복/1회성 탭)으로. 검수는 사이드바 검수 버튼→페이지, 운영은 사이드바 운영 버튼→모달.
  - **작업 상세·반복 관리**: 작업/반복 클릭→상세 모달(`GET /runs/{id}/videos`, `GET /source-targets/{id}/videos`로 누적 영상). 반복 수정 모달은 `PATCH /api/v1/source-targets/{id}`로 주기·횟수를 바꾼다. `source_targets.max_runs`(0=무한)/`run_count`를 추가(migration `20260621_0009`; alembic 이전 DB는 직접 ALTER), `scan_due_targets`가 enqueue마다 run_count를 올리고 max_runs 도달 시 비활성화한다. 생성 폼의 반복 간격은 1시간·12시간·1일·1주일·2주일·1달·3달.
  - **자동 완료**: 수집 시작이 `skip_transcript=false`로 자막→POI→지오코딩→DB까지 자동 진행한다(별도 확인 단계 제거).
  - **운영 지표**: `GET /api/v1/metrics`(RustFS 객체/용량/타입별 + DB 카운트·후보상태·작업상태)를 운영 모달이 소비한다.
  - **API 키 DB 관리**: `settings_service.get_secret(session, name)`가 `system_settings`→`.env` 순으로 해석하고, `GET /settings`가 8종 키의 `api_keys.{name}.set`만(값 비노출) 내려준다. POST는 빈 값은 미변경, 감사 로그는 비밀을 마스킹한다. 소비처(harvest YouTube, place-search, geocoding postprocess, `get_llm_runtime`)가 `get_secret`로 해석하되 DB에 값이 없으면 env로 폴백해 동작이 바뀌지 않는다. NCP geocoding의 `NAVER_CLIENT_ID/SECRET`은 검색용 `naver_search_*`와 구분되는 별개 키라 env에 둔다.
  - **UI 프리미티브**: base-ui 기반 `Dialog`/`Tabs`(`components/ui/dialog.tsx`, `tabs.tsx`)를 추가해 모달·탭 공용으로 쓴다.
- **결과 (긍정)**: 검수가 넓은 전용 화면에서 4개 출처를 한눈에 비교·보정할 수 있다. 모든 작업을 탭으로 보고 상세·중지·재시작·반복 수정까지 한 화면에서 처리한다. 운영자가 `.env` 편집 없이 키를 교체할 수 있고, env 폴백으로 무중단 호환된다.
- **결과 (부정)**: place-search가 외부 4 provider에 의존해 지연·할당량 변동이 검수 UX에 노출된다. 키를 DB와 env 두 곳에서 관리하게 되어 우선순위(DB>env)를 문서로 명확히 유지해야 한다. 비밀이 `system_settings`에 평문 저장되므로 DB 접근 통제가 중요하다.
- **관련**: ADR-22(장소 언급·검수 UX), ADR-24(`/api/v1`·`X-API-Key`), ADR-29(StyleSeed UI)를 확장한다. ADR-30의 `get_llm_runtime`·설정 저장 모델을 API 키 전반으로 일반화한다.

---

## ADR-32: 관리자 로그인, 관리자 BFF proxy, 공개 API 키 발급

- **상태**: 채택 (2026-06-23)
- **결정자**: 사용자, AI agent
- **맥락**: 외부 공급용 REST API는 ADR-24에서 `X-API-Key` 인증과 same-origin Next BFF 경계를 정했지만, 관리자 화면 자체는 별도 로그인 없이 열려 있었고 공개 API 키도 `.env` 기반 정적 목록에 의존했다. 사용자는 형제 프로젝트 `kor-travel-geo` PR #399와 같은 형태로 단일 관리자 로그인, 보안 세션, 로그인 기록 조회, Web UI 기반 공개 API 키 생성·폐기, 관리자 API의 프론트엔드 전용 호출 제한, `kor travel geo v2` 키 설정을 요구했다.
- **결정**:
  - **단일 관리자 계정**: 관리자 아이디는 기본 `admin` 하나만 둔다. 초기 비밀번호는 평문을 코드·문서·git에 남기지 않고, `KTC_ADMIN_PASSWORD_HASH`에 PBKDF2-SHA256 해시로만 저장한다. 해시와 세션 secret은 gitignore된 `.env`에만 둔다.
  - **Next 서버 세션**: 로그인은 Next Route Handler(`/api/auth/login`)가 처리한다. 성공 시 httpOnly `SameSite=Strict` HMAC 세션 쿠키를 발급하고, 세션 payload에는 audience, issue/expire time, session id, admin subject, user-agent fingerprint를 넣는다. 로그아웃과 재로그인은 서버 프로세스 메모리의 revoked session id Map으로 현재 세션을 폐기한다. 로그인 요청은 same-origin Origin, JSON-only, 실패 rate-limit을 통과해야 한다.
  - **관리자 화면 보호**: Next `proxy.ts`가 `/login`, `/api/auth/*`, 정적 자산을 제외한 모든 페이지와 BFF API 요청에 세션을 요구한다. 세션이 없으면 페이지는 `/login?next=...`로 보내고 API는 401을 반환한다. 프런트 API 클라이언트는 401을 받으면 로그인 화면으로 이동한다.
  - **로그인 감사 로그**: `login_events` 테이블을 만들고 로그인 시도·성공·실패·거부·로그아웃을 저장한다. 사용자는 설정 UI에서 최근 로그인 기록을 조회한다. client IP는 기본적으로 `X-Forwarded-For`를 신뢰하지 않으며, 운영 리버스 프록시가 클라이언트 제공 헤더를 덮어쓴다는 확신이 있을 때만 `KTC_UI_TRUST_FORWARDED_IPS=true`로 켠다.
  - **관리자 API proxy 인증**: 백엔드 `/api/v1/admin/*`는 공개 API key로 접근할 수 없다. Next BFF가 유효 세션을 확인한 뒤 서버 전용 `KTC_ADMIN_PROXY_SECRET`과 actor header를 주입하고, 백엔드는 peer IP가 `KTC_ADMIN_TRUSTED_PROXY_CIDRS` 안에 있으며 shared secret이 일치할 때만 관리자 API를 허용한다. BFF는 브라우저가 보낸 `x-api-key`/관리자 proxy 헤더를 그대로 전달하지 않는다.
  - **공개 API 키 발급**: Web UI에서 VWorld와 같은 wire shape의 32자 영문/숫자 key를 CSPRNG로 생성한다. 평문 key는 생성 응답에서 1회만 보여 주고, DB `public_api_keys`에는 SHA-256 hash와 끝 6자리 hint, 상태, 생성/폐기 actor만 저장한다. 공개 API는 `X-API-Key` 또는 VWorld식 `?key=`를 받는다.
  - **성능과 갱신 전략**: 공개 API hot path는 활성 key hash 목록을 `PUBLIC_API_KEY_CACHE_TTL_SECONDS` 동안 프로세스 메모리에 캐시한다. key 생성·폐기 직후에는 캐시를 즉시 무효화하고, 설정 UI는 화면이 열릴 때와 mutation 완료 후 목록을 다시 불러온다.
  - **신뢰 클라이언트 우회**: 외부 노출 API라도 운영자가 `API_TRUSTED_CLIENT_CIDRS`에 명시한 CIDR에서 들어온 요청은 공개 API key 검증을 생략할 수 있다. 기본값은 비어 있어 명시 설정 없이는 우회가 없다.
  - **kor-travel-geo v2 키**: `KOR_TRAVEL_GEO_V2_API_KEY`와 런타임 설정명 `kor_travel_geo_v2_api_key`를 추가한다. 값이 비어 있으면 현재 요구대로 `VWORLD_SERVICE_KEY`와 동일하게 사용한다.
- **결과 (긍정)**: 관리자 UI는 브라우저에 백엔드 비밀을 노출하지 않고 세션으로 보호된다. 공개 API key는 사용자가 UI에서 발급·폐기할 수 있고, DB에는 평문 key가 남지 않는다. 관리자 API는 Next BFF와 백엔드 shared secret을 모두 통과해야 하므로 공개 API key만으로는 관리자 기능에 접근할 수 없다.
- **결과 (부정)**: 세션 폐기와 공개 key cache는 프로세스 메모리라 서버 재시작 또는 다중 replica 환경에서는 공유되지 않는다. 현재 단일 호스트·소형 운영에는 충분하지만 다중 인스턴스가 되면 Redis/PostgreSQL 기반 세션 폐기 저장소와 cache invalidation이 필요하다. 관리자 계정은 단일 계정이므로 세분 권한과 개인별 추적은 후속 범위다.
- **관련**: ADR-24(`/api/v1`와 `X-API-Key`)를 관리자 UI 인증과 DB 발급 공개 key로 확장한다. ADR-28(공개 도메인 노출), ADR-31(API 키 DB 관리)와 함께 적용한다.

---

## ADR-33: 개발 명령 Linux 전용과 Playwright n150 우선 실행 정책

- **상태**: 채택 (2026-06-28)
- **결정자**: 사용자, AI agent

### 맥락
ADR-23은 Windows 네이티브 앱 실행 경로를 제거하고 Linux Docker/WSL 실행 모델로 수렴했지만,
2026-06-12 보강에서는 `git` 명령과 Windows 호스트 Playwright E2E를 예외로 남겼다.
최근 운영은 n150 live 환경에서 UI와 로그인, 배포 상태를 직접 검증하는 흐름이 늘었고,
사용자는 과거 예외였던 `git`/codegraph도 Linux에서 실행하며 Playwright도 n150에서 우선
실행하도록 정책을 명확히 하라고 요청했다.

### 결정
- 모든 개발·검증·리포지토리 작업 명령은 WSL2(Ubuntu)를 포함한 Linux bash에서 실행한다.
- `git`, `gh`, codegraph 계열 인덱싱/분석 명령도 예외 없이 Linux에서 실행한다.
- Windows PowerShell/cmd 직접 작업은 금지한다. 단, n150에서 Playwright를 실행할 수 없을 때의
  Windows 호스트 fallback E2E 하니스만 예외로 둔다.
- E2E Playwright는 n150 live/Linux 환경에서 우선 실행한다. n150 접근, 브라우저 설치, 네트워크,
  DB, 계정 상태 등으로 불가능할 때만 Windows 호스트에서 같은 Playwright 스위트를 fallback 실행한다.
- fallback을 사용한 경우에는 n150 실행이 불가했던 이유와 fallback 결과를 PR 또는
  `docs/journal.md`에 남긴다.
- Windows fallback은 테스트 하니스에 한정되며, 앱 런타임 코드나 신규 개발 스크립트에
  Windows 전용 실행 경로를 추가하는 근거가 될 수 없다.

### 근거
- 개발 명령 실행 위치를 Linux로 고정하면 `git`, codegraph, 빌드, 테스트 결과의 경로·권한·줄바꿈
  차이를 줄일 수 있다.
- n150 live 환경은 실제 배포 상태, 인증, 프록시, 데이터베이스, 브라우저 렌더링을 함께 확인할 수 있어
  현재 운영 검증에 더 직접적이다.
- Windows Playwright는 여전히 유용한 비상 검증 경로지만, 기본 경로로 두면 Windows 네이티브 앱 실행
  경로가 되살아난 것처럼 문서가 읽힐 수 있다.

### 결과 (긍정)
- 에이전트와 사람이 같은 Linux 실행 계약을 따른다.
- PR 검증 기록에서 n150 live 검증과 Windows fallback 검증의 의미가 구분된다.
- Windows 전용 앱 분기나 스크립트를 새로 만들 유인이 줄어든다.

### 결과 (부정)
- n150 접근 권한, 브라우저 설치, 라이브 데이터 상태가 E2E 검증의 선행 조건이 된다.
- n150이 일시적으로 불안정하면 Windows fallback을 쓰고 그 사유를 기록해야 한다.

### 관련
- ADR-23의 Codex 명령 실행 위치와 E2E Playwright 예외를 보강한다.
- ADR-6의 Windows Playwright 검증은 기본 경로가 아니라 fallback 하니스로 축소한다.
- prod/n150 접속 세부와 민감정보는 gitignore된 `docs/deploy-runbook.local.md`에만 둔다.

---

## ADR-34: 유지보수 UI 공용 컴포넌트·확인 다이얼로그·필드 도움말 규약

- **상태**: 채택 (2026-07-04)
- **결정자**: 사용자, AI agent

### 맥락
운영 화면(수집·설정·상태·검수·상세)이 화면마다 `MetricCard`/`Panel`/`EmptyState` 등 같은 조각을
복붙하고, 파괴적 액션은 `window.confirm`·무확인 삭제·인라인 확인이 혼재했으며, raw
`<input type="checkbox">`/`<textarea>`가 shadcn 프리미티브와 섞여 있었다. 설명 문구도 화면 상시
노출과 생략이 뒤섞여 비전문가가 흐름을 예측하기 어려웠다. 사용자는 유사 기능의 유기적·일관적
구성, shadcn 컴포넌트의 적재적소 활용과 공용화, 데이터 형태 기반 validation·assist 강화,
간결한 한국어 카피와 툴팁형 도움말을 요구했다(2026-07-03).

### 결정
- **프리미티브 단일 계열**: 폼/오버레이 프리미티브는 `@base-ui/react` 기반 `components/ui/*`
  (checkbox·switch·textarea·popover·alert-dialog 추가)만 사용한다. raw `<input type="checkbox">`,
  raw `<textarea>`, `window.confirm`을 새 코드에 쓰지 않는다.
- **Checkbox vs Switch**: 저장 버튼으로 제출되는 폼 값은 Checkbox, 토글 즉시 적용되는 상태·표시
  필터는 Switch를 쓴다(`ui/switch.tsx` 주석이 규약의 정본).
- **파괴적 액션 확인**: 되돌릴 수 없는 액션(삭제·폐기·재실행)은 공용 `ConfirmActionButton`
  (AlertDialog)으로 확인받는다. 한 줄 제목 + 필요한 경우에만 결과 설명 한 문장.
- **대시보드 조각 공용화**: `Section`/`Panel`/`PanelHeader`/`MetricCard`/`Metric`/`CountList`/
  `EmptyState`는 `components/panels.tsx`, 상세 화면 조각은 `components/detail.tsx`, 포맷터는
  `lib/format.ts`가 단일 출처다. 화면 로컬 재정의를 금지한다.
- **설명 문구 규약**: 화면 상시 노출 문구는 동작에 필요한 정보(보안 안내, 빈 상태, 검증 오류)로
  제한한다. 배경 설명·긴 도움말은 라벨 옆 `HelpTip`(클릭형 popover, 터치 동작)으로 옮긴다.
- **입력 assist**: 수집 대상 입력의 자동 판별 미리보기는 backend `source_resolve`와 같은 규칙을
  유지한다(`lib/youtube.ts` — 판별 힌트는 참고용, 최종 판별은 backend). 형식이 정해진 입력
  (영상 ID, 재생목록 URL, 좌표, 글자 수 상한)은 제출 전에 프런트에서 검증·안내한다.

### 근거
- 조각 공용화는 화면 간 시각·행동 일관성을 코드 수준에서 강제하고 중복 유지보수를 없앤다.
- AlertDialog 통일은 브라우저 네이티브 confirm의 스타일 불일치·차단 문제를 없애고 E2E에서
  결정적으로 검증 가능하다.
- HelpTip은 정보를 잃지 않으면서 화면 밀도를 낮춘다 — 내부 도구에서 반복 사용자는 설명을
  다시 읽지 않는다.

### 결과 (긍정)
- 사장 코드 제거(AppNav/SettingsDialog/OpsMetricsDialog)와 로컬 중복 정의 삭제로 프런트가 얇아졌다.
- 무확인 삭제(반복 작업·공개 API 키)가 사라져 오조작 위험이 줄었다.
- backend와 프런트 판별 규칙이 테스트로 고정됐다(vitest + backend 폴백 수정).

### 결과 (부정)
- Base UI 프리미티브 계약(role=checkbox 버튼 렌더 등)에 E2E 셀렉터가 결합된다 — 프리미티브
  교체 시 live 스펙 갱신 필요.
- Python `urlparse`와 WHATWG URL의 변칙 입력 차이는 완전히 좁힐 수 없어, 자동 인식 힌트는
  참고용이라는 한계를 코드 주석으로 명시했다.

### 관련
- ADR-29(StyleSeed 디자인 규칙)를 컴포넌트 구성·도움말 규약으로 보강한다.
- ADR-16(검수 UX)의 확인 흐름을 AlertDialog 기준으로 갱신한다.

---

## ADR-35: 테마 중심 POI 공급 API

- **상태**: 채택 (2026-07-05)
- **결정자**: 사용자, AI agent

### 맥락
외부 소비자는 전체 feature 스트림(`/features/snapshot`·`/changes`, ADR-26)뿐 아니라 **특정 테마를
중심으로 POI를** 가져가려 한다. 테마는 (1) 유튜버·재생목록·보정 검색어처럼 출처를 묶는 것과
(2) 특정 동영상 하나가 소개한 장소 모음 두 종류다. 동영상 테마는 아직 확정이 적은 영상을 섣불리
공개하지 않도록 하한이 필요하다는 사용자 요구가 있었다.

### 결정
- `/api/v1` 아래 X-API-Key(ADR-24) 규약을 그대로 상속하는 3개 엔드포인트를 추가한다:
  - `GET /themes` — 공급 가능한 테마 목록(유튜버/재생목록/보정 검색어)과 각 확정 POI 수(discovery).
  - `GET /themes/places?kind={channel|playlist|keyword}&value=` — 그 테마의 확정 POI 목록.
  - `GET /themes/video/{video_id}/places` — 동영상 테마 POI. **매치되거나 검수 완료된 POI가
    5개 이상(`VIDEO_THEME_MIN_POIS`)일 때에만** `places`를 채우고, 미만이면 `sufficient=false`와
    빈 목록을 반환한다(이유를 명시적으로 노출).
- 확정 POI와 출처 근거는 결과 보기와 동일한 출처 필터(`place_service.list_place_summaries`,
  `video_place_mappings ↔ youtube_videos` 조인)를 재사용한다. 별도 저장/집계 컬럼을 만들지 않는다.
- POI payload는 확정 장소(travel_places) 중심으로 좌표·주소·8자리 카테고리 제안·출처 동영상
  근거를 담는다. `feature_id` 확정은 여전히 consumer 책임(ADR-26)이다.

### 근거
- 기존 확정·출처 로직 재사용으로 계약과 데이터 정합을 한 곳에서 유지한다.
- 동영상 테마의 5개 하한은 소개 밀도가 낮은 영상을 걸러 소비자가 받는 테마 품질을 지킨다.
- REST path에 특정 consumer 이름을 넣지 않아 범용 공급 계약을 유지한다(ADR-26).

### 결과
- (긍정) 외부에서 테마 단위로 POI를 바로 pull할 수 있고, 관리 `/api-test` 페이지로 계약을 즉시
  검증한다. (부정) 동영상 테마의 하한(5)은 정책값이라 소비자 기대와 어긋나면 조정이 필요하다.

### 관련
- ADR-24(REST 버저닝·X-API-Key), ADR-26(YouTube feature 범용 공급)을 테마 축으로 확장한다.

---

## ADR-36: 공개 API 키 read/admin scope와 공급 경로 deny-by-default

- **상태**: 채택 (2026-07-13)
- **결정자**: 사용자, AI agent

### 맥락

ADR-24·ADR-32의 정적 `API_KEYS`와 DB 공개 키는 유효 여부만 판정해, 외부 feature 소비자에게
전달한 키 하나가 수집 생성·검수 확정·설정 변경·삭제 같은 쓰기와 내부 운영 조회까지 실행할 수
있었다. 단일 키 유출의 영향 범위를 공급 API 읽기로 제한하고, 새 GET route가 의도 없이 공개되는
것도 막아야 한다.

### 결정

- `public_api_keys.scope`는 `read|admin`만 허용하는 `NOT NULL` TEXT 계열 column과 DB CHECK로
  관리한다. 기존 DB 키는 `read`로 backfill하고 신규 발급 기본값도 `read`다. scope는 발급 뒤
  변경하지 않으며, 잘못 발급했으면 폐기 후 재발급한다.
- 활성 키 cache는 hash 집합이 아니라 `key_hash → scope` mapping을 저장한다. 생성·폐기 직후
  프로세스 cache를 무효화하고, 평문 키는 기존처럼 생성 응답에서 한 번만 노출한다.
- `read`의 scope 판정은 `GET`/`HEAD`라고 일괄 허용하지 않는다. `/destinations` 공급 목록·facet·export·숫자
  ID detail, `/features/snapshot|changes`, 현재 `/themes` 3종, `/categories|categories/match`의
  명시된 정확 경로·제한 정규식만 허용한다. 다른 모든 route와 method는 `admin`을 요구한다.
  신규 공급 route는 이 목록을 코드와 테스트에서 함께 갱신해야 한다. 현재 FastAPI 공급 route는
  GET만 등록되어 있어 HEAD 요청은 405이며, 향후 HEAD route를 명시적으로 등록할 때 같은 read
  policy를 적용한다.
- DB `read|admin` 키는 `X-API-Key` header로 전달한다. VWorld 호환 `?key=`는 DB `read` 키만
  허용하며 DB admin 키와 정적 키는 403으로 거부한다. header와 query가 함께 오면 header를
  우선하고, 빈 credential은 source 판정 전에 제거한다.
- env `API_KEYS`는 BFF·운영 자동화용 `admin` header 키로 취급한다. 결정 당시 T-176 전환 기간에는
  BFF/operator와 consumer가 공유하던 구 정적 항목을 잠시 호환한다. 외부 consumer를 DB read 키로
  교체하고 새 BFF/operator용 정적 admin 항목을 먼저 추가·전환한 뒤 구 공유 항목을 env 목록에서
  제거한다. BFF/operator용 정적 admin 항목 자체는 새 값으로 계속 유지한다.
- 신뢰 관리자 proxy는 `admin`, 명시적으로 활성화한 무키 CIDR 우회는 `read`로 판정한다.
  `/api/v1/admin/*`는 scope와 관계없이 계속 신뢰 BFF proxy만 허용한다. 로컬·테스트·E2E의
  무인증 우회는 기존 개발 계약을 유지한다.

### 결과

- (긍정) 외부 소비자 키 유출이 공급용 읽기 표면으로 제한되고, 내부 route 추가가 자동 공개되지
  않는다. 인증 실패 401과 인증됐지만 권한이 부족한 403도 구분된다.
- (부정) 공급 route를 추가할 때 정책 목록과 부정 테스트를 함께 관리해야 한다. 기존 정적 키는
  T-176 운영 적용 전까지 넓은 admin 권한을 유지했다. cache
  generation도 프로세스 로컬이므로 단일 Uvicorn worker 계약을 벗어날 때는 DB epoch나 pub/sub
  기반 replica 전체 무효화를 선행해야 한다.

### 운영 적용 (2026-07-13)

- T-176에서 production `kor-travel-map` Dagster·daemon을 DB read key로 전환하고 Map API에서는
  consumer 인증 정보를 제거했다. snapshot/changes 전체 순회와 실제 Dagster 가져오기 경로, read 공급 GET
  200·write/내부 GET 403을 n150에서 확인했다.
- BFF/operator용 새 정적 admin 인증 정보를 먼저 전환한 뒤 구 consumer 공유 값을 env
  allowlist에서 제거했다. 구 값은 401, 새 admin 설정 GET은 200이며 `/admin/*` proxy 전용 경계는
  직접 접근 403으로 유지됐다. 따라서 위 전환 기간은 종료됐고 기존 정적 consumer 호환은 더는
  production 계약이 아니다.

### 바뀐 점 (2026-12-23)

- 설정 화면에서 발급하는 키는 모두 공개 읽기다. `admin` 키는 더 발급하지 않고, 운영 자동화는 `API_KEYS`를 쓴다.
- 키의 저장, 확인, 한도, 사용량을 Common `external_keys`로 옮겼다. 새 키의 `?key=`는 쓸 수 있는 사이트를 정한
  키만 받는다. 이미 발급한 키의 조건은 그대로다. 공급 경로 목록과 나머지 경로를 막는 규칙은 바뀌지 않는다.
- 키 목록은 프로세스마다 5초 간격으로 DB에서 다시 읽는다. API를 여러 개 띄워도 폐기가 5초 안에 닿는다.

### 공용 읽기 정책 적용 (2026-12-31, T524)

- 운영 공개 API는 IP만으로 인증을 생략하지 않는다. 허용한 공급 경로와 실제 라우트 템플릿을 모두 확인한다.
- 사이트 미등록 키는 이전에 발급한 키도 헤더로만 받는다. 브라우저에서 `?key=`를 쓰려면 허용 사이트를 지정한다.
  두 헤더의 동시 사용, 중복 전달, 헤더와 쿼리 혼용은 빈 값이 있어도 거부한다.
- `/metrics`의 전용 인증은 별도다. 기존 두 헤더 이름의 값이 같으면 허용하고, 같은 이름을 반복하거나
  값이 서로 다르면 거부한다. 주소로 보낸 키는 지표 인증에 쓰지 않는다.

### 관련

- ADR-24의 `X-API-Key` 인증과 ADR-32의 공개 키 발급·cache를 scope 기반으로 보강한다.
- T-175는 capability를 구현하고, T-176은 실제 소비자 read key 교체·구 정적 키 제거로 보안
  전환을 마감한다.

---

## ADR-37: 목록 공통 envelope와 watermark keyset cursor

- **상태**: 채택 (2026-07-13)
- **결정자**: 사용자, AI agent

### 맥락

검수·작업·장소 목록은 raw 배열과 임의 `limit`만 반환했고, 테마 목록은 서로 다른 세 배열을
한 객체에 담았다. 전체 수·마지막 page 여부·새 항목 수를 알 수 없고 offset 없이 101/501번째
항목에 도달할 수도 없었다. 검수 화면은 현재 받은 배열 길이로 “전부 처리”를 추측해 실제 backlog를
숨길 수 있었다.

### 결정

- 검수·작업·장소·테마 목록은
  `{items,next_cursor,has_more,total,newest_id,newer_than}` envelope를 기본 응답으로 쓴다.
- cursor는 endpoint·정렬·정규화 filter의 fingerprint, 첫 page ID watermark, 마지막 항목의
  전체 안정 정렬 key를 보존한다. 다른 filter·정렬·endpoint 재사용과 malformed 값은 400이다.
- `total`은 cursor 경계 전 현재 filter와 watermark의 전체 수, `newest_id`는 filter 집합 최대 단조 ID다. 테마는
  파생 catalog이므로 최신 `video_place_mappings.id`를 watermark로 쓴다.
- `newer_than_id`는 같은 filter에서 strict `>`인 행을 실제 count해 `newer_than`으로 반환한다.
  sequence ID의 차이를 count로 오인하지 않는다.
- page 밖 검수 후보·작업·장소·테마는 기존 단건·테마 조회 endpoint로 직접 접근한다.
- feature snapshot/changes는 외부 consumer가 사용하는 기존 sequence cursor와 3필드 응답을
  변경하지 않는다.

### 결과

- (긍정) 301/501건 목록에서 끝·전체 수·새 항목 수를 정확히 알고 offset drift 없이 순회한다.
  프런트는 후속 태스크에서 목록별로 metadata를 채택할 수 있다.
- (부정) ID watermark는 더 큰 ID의 insert가 기존 순회에 끼는 것만 막는다. 상태 전이·삭제·filter
  값 또는 장소의 가변 집계 정렬 key가 page 사이에 수정되면 `total`과 위치가 바뀔 수 있으며
  stateless cursor만으로 완전한 반복 읽기를 보장하지 않는다. T-188 SQL pushdown에서 collation이 바뀌면 cursor version도 올린다.
  cursor fingerprint는 오사용 방지이며 인증이나 서명으로 간주하지 않는다.

### 관련

- 상세 REST 계약은 `docs/list-api-contract.md`, 실행 순서는 T-177·T-178·T-183·T-190·T-192다.

---

## ADR-38: 자동확정 identity 게이트와 ADR-16 경계 재정의 (이름·행정구역·is_domestic)

- **상태**: 채택 (2026-07-13)
- **결정자**: 사용자, AI agent

### 맥락

지오코딩 자동확정(`geocode_service.apply_geocode_to_candidate`)은 Kakao 단일 결과를 무조건
`matched/1.0`으로 확정했고, 이름 검증(`_names_compatible`)은 100m 내 기존 장소가 있을 때만
발동해 **신규 장소 생성 경로는 이름 무검증 통과**였다(D2). 그 `_names_compatible(a,b,c)`도
세 값 중 아무 한 쌍만 호환이면 통과(any-pair)라 provider 결과 이름이 틀려도 확정될 수 있었다
(C8). `location_hint`("대구 동성로")와 확정 좌표(서울)의 지역 교차 검증도 없었고(D4),
`is_domestic` 미확인(None)은 국내로 간주해 해외 후보가 국내 지오코딩으로 자동확정될 수
있었다(D7). 이 거짓 양성(FP)은 export를 타고 downstream(PinVi)까지 전파됐다. T-165는 이미
자동확정 직전에 raw grounding 게이트를 두었으나, 이름·지역·국내 여부 신호는 여전히 버려졌다.

### 결정

**근본 원칙**: 신규 장소 자동확정은 **POI identity 검증을 요구**한다. 신규 장소 자동확정을
허용하는 경로는 (a) `result_kind=poi` ∧ 이름 게이트 통과, (b) 근접 중복 재사용(기존 장소명
대조 통과) 둘뿐이다.

- provider 결과를 `result_kind`(poi | address | coordinate)로 구분한다. Kakao 주소검색·VWorld
  정제 결과의 `place_name`은 POI명이 아니라 주소일 수 있어, kind별로 다른 이름 게이트를
  적용한다.
- **이름 게이트(D2·C8·G4)**: any-pair `_names_compatible`를 비교 목적별 **pairwise** `_names_match`
  로 분리한다. 신규 장소 생성 경로에도 이름 게이트를 강제해 `result_kind=poi`면 후보 AI명과
  provider POI명이 호환해야 확정하고(불일치 시 `name_mismatch`), 근접 중복 재사용은 후보 AI명과
  기존 확정 장소명만 대조한다(불일치 시 `nearby_place_name_mismatch`). **신규 장소 + 주소·좌표
  결과는 place_name이 POI명이 아니라 POI identity를 검증할 수 없으므로 자동확정을 금지하고
  `name_unverified`로 검수 큐에 남긴다**(근접 재사용은 기존명으로 검증되므로 예외). 이로써
  "검색 이름과 다른 장소가 1.0으로 자동확정"이 주소 결과를 포함해 실제로 불가능해진다(G4 충족).
- **행정구역 게이트(D4)**: `location_hint`의 시도 토큰과 확정 주소의 시도 토큰을 대조한다.
  토큰 정규화 규칙과 축약 별칭("대구"↔"대구광역시", "전북"↔"전라북도")은 명시적 alias asset
  (`ktc/etl/region_gate.py`)에 고정한다. hint에 시도 신호가 없으면 통과, 있는데 불일치면
  `region_mismatch`. 역지오코딩 추가 API 호출은 하지 않는다(주소 문자열로 충분).
- **is_domestic fail-closed(D7)**: 미확인(None)을 국내로 간주하지 않는다. 명시적 `True`만
  자동확정을 통과하고 None/False는 `needs_review`로 남긴다(사유는 기존 FOREIGN "해외 후보"에
  합류 — 안정 enum을 늘리지 않는다).
- **ADR-16 경계 재정의**: 다건(ambiguous) 결과에서 이름·행정구역 게이트를 **모두 통과하는
  후보가 정확히 1개**면 `matched(0.7)`로 자동확정한다. 신규 장소 자동확정 원칙과 정합하도록
  **poi kind(refined) + 이름 게이트 통과 후보만** 단일 통과 대상이며(address·coordinate·unrefined
  echo 제외 — 단건 `vworld_unrefined_single` 차단과 대칭), 이로써 unrefined 좌표 echo가 다건에서
  재승격되던 구멍도 닫는다. ADR-16의 "매칭 실패는 자동 확정하지 않는다"는 유지하되, **게이트가
  정밀도를 지키는 전제에서만** ambiguous 자동확정을 허용하도록 경계를 좁힌다. 무게이트 자동확정은
  여전히 금지다.
- grounding(T-165)·이름·행정구역·is_domestic **네 불리언 게이트가 전부 통과**해야 MATCHED가
  된다. 가중 합성 신뢰도 점수는 도입하지 않는다(보정 데이터 없는 가중치는 가짜 정밀도).
  기존 `confidence_score`(1.0/0.7 등)와 게이트 결과 코드만 쓰고, 결과 코드는
  `provider_evidence_json.geocoding.identity`에 누적해 PR-07 queue_reason 파생과 후속 T-167
  auto-match audit에서 재사용한다.

### 결과

- (긍정) 주소 결과를 포함해 "검색 이름과 다른 장소가 1.0으로 자동확정"이 불가능해지고(G4 충족),
  지역 불일치·이름 불일치·미검증·국내 미확인이 사유 코드로 검수 큐에 표시된다. FP의 downstream
  전파를 원천 차단한다.
- (긍정) 다건이어도 poi 게이트 단일 통과분은 자동확정돼 검수 유입이 준다.
- (부정) VWorld get_coord 주경로가 정제 **주소**(address kind)를 돌려주는데 질의는 장소명이라,
  신규 장소 다수가 `name_unverified`로 검수 큐에 간다. 이는 **의도된 정밀도 우선 트레이드오프**
  (ADR-16·§2.4)다. address kind 자동확정률 하락은 T-169 baseline live yield로 실측하고, 근본
  수리(주소 전용 API에 장소명 질의를 넣는 설계 부정합 — POI 검색 경로 우선순위화)는 로드맵
  백로그로 둔다.
- (부정) 시도 수준 별칭 asset은 수기 관리 대상이며 시군구까지는 검증하지 않는다(동음 지명
  오검출을 피해 정밀도를 택함). "광주"(광역시)↔"경기 광주시"처럼 축약이 겹치는 소수 사례는
  안전하게 검수 큐로 보낸다.
- (인지) is_domestic None(`domestic_unverified`)은 별도 enum 대신 "해외 후보"로 표기돼 의미가
  다소 넓고, **`is_domestic IS false` 서버 벌크 제외(Agent B/PR-10)에는 잡히지 않는다**(None ≠
  false). 전용 queue_reason·벌크 대상 포함은 프런트 union 변경이 필요해 보류하며 여기 인지
  사항으로만 남긴다.

### 관련

- ADR-16(검수 UX·자동확정 금지)의 적용 경계를 좁히고, T-165(raw grounding 게이트)와 결합한다.
  변경 파일은 `backend/ktc/etl/geocoding.py`·`geocode_service.py`·`region_gate.py`(신규)·
  `services/place_service.py`(queue_reason). 후속 T-167이 이 게이트 위에 병합 제안·auto-match
  audit을 얹는다.

---

## ADR-39: 이름 정규화·중복 병합 제안·auto-match audit 표본 (자동 병합 금지·정밀도 우선)

- **상태**: 채택 (2026-07-13)
- **결정자**: 사용자, AI agent

### 맥락

배치 dedup이 `(video_id, official_name)` 완전 문자열 일치라 "성심당/성심당 본점"이 별개
후보·별개 장소가 되어 언급 수가 흩어졌다(D6). 장소 병합은 100m 반경 + 이름 게이트(T-166)뿐이고,
`_normalize_name`은 공백+casefold만 했다. 또 자동확정(MATCHED, reviewer=system)은 게이트 통과
후 검수 큐에서 사라져 **자동확정 정밀도(뒤집힘 비율)를 실측할 표본이 없다**(§7 지표, G9). pg_trgm
GIN 유사도 병합은 확정 장소 수백 건 규모에 과잉이라 기각한다(§2.3).

### 결정

**자동 병합은 하지 않는다.** 정규화 개선 + 병합 "제안" + 정밀도 측정 표본까지만 하고, 실제 자동
병합은 provider native ID·주소·좌표가 일치하는 좁은 경우만 후속 도입 대상으로 남긴다(로드맵 PR-14
개정판).

- **이름 정규화(D6)**: 공용 `ktc/etl/place_name.py`를 단일 출처로 두고 자동확정 이름 게이트·배치
  dedup·병합 제안이 공유한다. `normalize_place_name`은 공백+casefold에 더해 **보수적 지점 접미
  `본점`·`본관`·`직영점`만** 끝에서 제거한다. 배치 dedup 키를 `(video_id, 정규화 이름)`으로 완화해
  같은 영상 내 변형 표기 중복을 막는다.
- **N호점 정규화 제외(정밀도)**: 로드맵 PR-14 초안은 접미 목록에 `[0-9]+호점`을 포함했으나,
  이를 제거하면 "롯데리아 1호점"·"2호점"이 같은 정규화 이름이 되어 **서로 다른 실지점을 뭉갠다**
  (배치 dedup에서 후자 조용히 폐기, 300m 내 다른 번호 지점 자동 재사용). 번호 지점은 distinct
  store를 구분하는 식별자이므로 **`N호점`을 정규식에서 제외**한다 — 방금 T-166(ADR-38)에서 세운
  정밀도 우선 방향과 정합. 광범위한 `…점$` 제거도 같은 이유로 금지한다.
- **병합 제안(자동 병합 금지)**: `place_service.merge_suggestions_for_place`가 확정 장소의 잠재
  중복(정규화 이름 유사 + 근접)을 산출하고 `GET /destinations/{place_id}/merge-suggestions`로
  노출한다. 자동으로 상태를 바꾸지 않으며 실제 병합은 사람이 `merge_places`로 실행한다.
- **auto-match audit 표본(G9)**: 자동확정 시 `AUTO_MATCH_AUDIT_SAMPLE_RATE`(기본 0.1) 비율로
  후보를 audit 표본(`extracted_place_candidates.audit_status='pending'`)으로 **표시**한다. 표본
  선택은 `candidate.id` sha256 기반 **결정적** 판정(전역 random 미사용, 재현성). 사람이
  `POST /destinations/audit/{candidate_id}`로 정확/오확정을 기록하고(검토자는 admin proxy actor에서
  유도 — provenance 위조 방지), `audit_summary`가 오확정률(`misconfirmed/reviewed`)을 집계한다.
  **표본이라도 자동확정(MATCHED)·export 상태는 유지한다** — audit은 노출 차단이 아니라 사후
  관측이며, 오확정 회수는 별도 reopen(T-160/T-184)에서 운영자가 수행한다.
- **병합 반경 300m(config 상수화)**: 근접 재사용 반경을 `GEOCODE_MERGE_RADIUS_METERS`(기본 300m)로
  상수화한다. 이 경로는 재사용 전 이름 게이트(후보 AI명 vs 기존 장소명)를 통과해야 MATCHED가
  되므로(ADR-38) 100→300m 상향이 오병합을 늘리지 않는다(무검증 반경 확대 금지 원칙과 정합).

### 결과

- (긍정) 변형 표기 중복이 dedup·병합 제안 단계에서 잡히고, 자동확정 정밀도를 audit 표본으로
  처음 실측할 수 있게 된다(G9).
- (긍정) N호점 유지로 번호 지점의 조용한 폐기·오재사용을 막아 정밀도를 지킨다(로드맵 초안 대비 편차).
- (부정/인지) 병합 제안은 산출·노출까지만이고 병합 실행 UI는 사람 판단으로 범위 밖이다. audit
  표본율(기본 0.1)과 결정성은 config·id 해시로 조절 가능하되, 표본 검토는 수기 운영에 의존한다.

### 관련

- ADR-38(자동확정 identity 게이트) 위에 병합 제안·audit 표본을 얹는다. 변경 파일은
  `backend/ktc/etl/place_name.py`(신규)·`geocode_service.py`·`batch_poi_service.py`·
  `services/place_service.py`·`api/routes.py`·`models/extracted_place_candidate.py`·migration
  `20260713_0022`. pg_trgm 유사도 병합은 §2.3에서 기각(중복 실측치가 유의미할 때 재론).

---

## ADR-40: 검수 되돌리기 fencing과 후보 생성 장소의 참조 기반 생명주기

- **상태**: 채택 (2026-07-13)
- **결정자**: 사용자, AI agent

### 맥락

T-160의 candidate soft delete로 삭제 행 자체는 복구 가능해졌지만, IGNORED 외에 MATCHED와
USER_CORRECTED를 되돌릴 때 연결 장소를 지워도 되는지는 알 수 없었다. 기존 장소와 후보 검수 중
새로 만든 장소가 같은 `travel_places`에 섞여 있어 단순 reference count만으로는 영구 장소를 지울
위험이 있었다. 여러 검수자가 동시에 작업하면 오래된 화면의 복구 요청, forward 응답 유실, 늦은
cache 응답이 다른 사람의 확정 결과를 내 작업으로 오인할 수도 있었다. 영상 제외는 후보 상태와 별도
운영 정책이며, DB 행 정리가 RustFS 객체 삭제로 번져서는 안 된다.

### 결정

- **장소 origin을 명시한다**: `travel_places.lifecycle_origin`은 `candidate_created`, `persistent`,
  `legacy_unknown` 세 값만 허용한다. migration 이전 장소는 추정하지 않고 `legacy_unknown`으로
  backfill한다. 후보 검수와 자동 지오코딩이 새로 만든 장소만 `candidate_created`와
  `origin_candidate_id`를 기록한다. `origin_candidate_id`는 삭제 소유권이 아니라 생성 provenance다.
- **전역 참조 0인 후보 생성 장소만 정리한다**: 어느 후보가 마지막 참조를 제거하든 활성 후보의
  `matched_place_id`와 `video_place_mappings`가 모두 0일 때 `candidate_created` 장소만 지운다.
  `persistent`, `legacy_unknown`, 공유 장소는 보존한다. 장소 merge 시 보존 강도는
  `persistent > legacy_unknown > candidate_created`다. 장소를 정리할 때 `MediaAsset.place_id`만
  해제하고 asset 행과 RustFS 객체는 삭제하지 않는다.
- **revision은 DB가 소유한다**: 후보와 장소의 모든 UPDATE는 PostgreSQL BEFORE UPDATE trigger가
  `state_revision`을 정확히 1 증가시킨다. local/test/e2e `create_all` bootstrap도 같은 trigger를
  설치한다. resolve와 delete는 클라이언트 `expected_revision`을, reopen은 후보의 prior/effective
  상태·revision과 연결 장소 ID·revision을 담은 strict canonical base64url descriptor를 선행 조건으로
  쓴다. descriptor는 인증 수단이 아니라 stale write fencing 정보이며 브라우저는 내용을 해석하지 않는다.
- **응답 유실은 operation identity와 완료 snapshot으로 판정한다**: 브라우저 forward mutation은 요청
  전에 UUID `client_operation_id`를 만든다. 서버는 resolution과 audit을 candidate core transaction에
  함께 기록하고, resolve 뒤 행정구역 보강까지 끝난 다음 별도 finalizer가
  `provider_evidence_json.review.last_client_operation`에 최종 candidate revision과 연결 place
  ID/revision을 묶는다. 현재 candidate/place snapshot과 이 표식이 정확히 같을 때만 API가 operation
  ID를 노출한다. 응답이 없거나 5xx여도 exact detail의 기대 post-state·undo descriptor·최신 operation
  ID가 모두 일치할 때만 내 성공으로 승격한다. 기대 상태지만 finalizer 표식만 비어 있는 짧은 구간은
  제한된 backoff 재조회만 허용한다. 409·4xx·DELETE preflight 실패·다른 ID·revision 불일치는 타 작업
  결과로 보고 undo를 만들지 않는다.
- **모든 비대기 상태를 reopen할 수 있다**: deleted, ignored, matched, user_corrected를
  `needs_review`로 되돌리고 해당 후보 mapping만 제거한다. 후보 생성 고아 장소만 위 규칙으로 정리하고
  export는 같은 transaction에서 targeted tombstone으로 전이한다. `youtube_videos.is_excluded`는
  reopen과 독립적으로 유지한다. 감사 로그와 도메인 전이는 단일 commit이다.
- **잠금 순서를 고정한다**: 관련 writer는
  `place lifecycle advisory(174) → feature export advisory(175) → candidate → place → mapping → asset`
  순서를 공유한다. feature snapshot/changes는 export lock 아래 sync와 page 읽기를 한 transaction에서
  commit해 늦은 upsert가 reopen tombstone 뒤에 나타나는 write skew를 막는다.
- **UI는 마지막 단건 복구만 제공한다**: 성공 snackbar는 마지막 처리 1건만 기한 없이 유지하고 다음
  단건 처리가 대체한다. 모바일 상세의 session handoff는 생성 시각·operation ID를 포함하고 읽기 전에
  제거하며 5분 뒤 만료한다. 최근 N건 stack과 `U` 단축키는 T-187 범위다. `removed` 목록은 ignored와
  soft-deleted 후보를 합치며 행 액션은 상세 확인과 복구뿐이다. 복구 화면에서는 외부 장소 검색·AI
  의견·VWorld 지도를 호출하지 않는다.

### 결과

- (긍정) 확정·제외·삭제 실수를 한 번의 복구 동작으로 되돌리면서 공유·기존 장소와 미디어 원본을
  보존한다.
- (긍정) revision, place revision, operation identity가 각각 stale write, 장소 변경, 응답 유실 뒤
  타인 결과 오인을 막는다.
- (긍정) export tombstone·감사 로그·후보 상태가 한 transaction에 묶이고 영상 제외 정책은 흔들리지 않는다.
- (부정) 모든 UPDATE에 revision trigger가 동작하므로 의미 없는 ORM UPDATE도 descriptor를 만료시킨다.
  이는 오래된 복구보다 최신 상태 재확인을 우선하는 의도된 보수성이다.
- (부정) resolve core commit과 operation finalizer 사이에는 짧은 완료 구간이 있다. 브라우저는 기대
  상태·빈 표식 조합에서만 제한적으로 재조회하며, finalizer가 실패하거나 다른 writer가 먼저 바꾸면
  안전하게 undo 제공을 포기한다.
- (부정) migration 이전 장소는 자동 정리되지 않아 고아가 남을 수 있다. 생성 provenance를 추정해
  오삭제하는 것보다 안전한 보존을 택한다.

### 관련

- ADR-22(feature export), ADR-37(cursor snapshot), T-160(candidate soft delete), T-183(검수 queue
  fencing)을 확장한다. T-185 bulk도 같은 filter snapshot·revision·operation identity 원칙을 따라야 한다.

---

## ADR-41: 장시간 AI 분석의 parent generation·claim token fencing과 사람 판정 우선

- **상태**: 채택 (2026-07-13)
- **결정자**: 사용자, AI agent

### 맥락

`video_analysis`는 DB transaction을 닫은 채 Gemini admission과 외부 호출을 오래 기다린다. 그동안
parent `crawl_runs` heartbeat가 만료되면 같은 run ID가 `retry_count`를 올려 재투입될 수 있다. 분석
row의 `running` 시각만 보고 회수하면 살아 있는 worker를 훔칠 수 있고, 회수하지 않으면 중단된 row가
영구 고착된다. token 없이 늦은 worker가 돌아오면 새 owner의 성공 결과나 실패 상태를 덮을 수 있으며,
동일 영상·분석 종류의 중복 run은 stale 재시도 뒤 마지막 응답으로 먼저 확정된 canonical 결과를
역전할 수 있다. reconcile 재시도는 상태를 유지하는 사람 검수 메모나 auto-match audit 판정도 AI
메모로 덮을 수 있었다.

### 결정

- `youtube_video_analysis_runs`에 nullable `owner_crawl_run_id`, `owner_retry_count`, `claim_token`을 둔다.
  scheduler claim은 현재 parent가 `running`이고 retry generation이 같은 transaction에서만 token을
  발급한다. migration은 후보 생명주기 `0026`을 변경하지 않고 별도 `0027`로 추가한다.
- 회수는 parent가 종료됐거나 retry generation이 바뀌었거나 heartbeat가 만료된 경우에 같은 row를
  `pending`으로 되돌리고 token을 회전한다. owner가 없는 legacy/direct row만 보수적인 시간 만료를 쓴다.
- `_mark_running`, 외부 호출 실패, 성공 apply, stale 재시도 소진은 모두
  `parent row → analysis row`를 잠가 parent state/retry와 token이 캡처값과 같은지 확인한다. 성공 apply는
  그 앞에 feature export lock을 잡고 transaction이 끝날 때까지 parent를 잠근다. 소유권이 바뀌면
  canonical 영상·후보·dirty outbox·최신 analysis row를 전혀 수정하지 않고 `ownership_lost`로 종료한다.
- parent heartbeat·DONE/FAILED/CANCELLED도 실행 시작 때 캡처한 `retry_count`가 현재 generation과 같을
  때만 기록한다. 이전 attempt는 새 generation의 parent 상태를 종결하지 않는다.
- 같은 영상·분석 종류에서 다른 run이 canonical 결과를 먼저 확정하면 늦은 결과는 재시도하지 않고
  `superseded_by_concurrent_result` terminal 이력으로 남긴다. 이미 DONE peer가 있으면 남은 pending은
  외부 LLM을 호출하지 않고 supersede한다. 실제 입력 drift만 같은 token으로 최대 3회 재시도한다.
- reconcile prompt snapshot에는 사람 review와 audit metadata를 포함한다. `NEEDS_REVIEW`의 사람
  `reviewed_*` 또는 audit lifecycle이 있는 후보는 AI가 상태·메모·판정을 바꾸지 않고, reconcile 의견만
  `provider_evidence_json.reconcile`에 남긴다.

### 결과

- (긍정) process 중단 복구와 살아 있는 장시간 호출의 안전성을 동시에 확보하고, 늦은 성공·실패가
  최신 canonical 결과를 역전하지 못한다.
- (긍정) 중복 분석의 외부 API 낭비를 줄이고 first-wins 이력을 명시적으로 감사할 수 있다.
- (긍정) 사람 검수 메모와 audit 통계가 AI 재시도로 오염되지 않는다.
- (부정) 분석 claim마다 parent·analysis row lock과 UUID 저장이 추가된다. 외부 호출 중에는 lock을
  보유하지 않으며 apply 경계에서만 사용해 DB connection 장기 점유는 피한다.
- (부정) owner 없는 legacy/direct `running` row는 parent heartbeat를 참조할 수 없어 시간 기반 회수를
  사용한다. scheduler가 새로 claim한 순간부터는 generation/token 계약을 적용한다.

### 관련

- ADR-9(ETL 복원력), ADR-13/30(scheduler 작업 실행), ADR-22(feature export), ADR-40(사람 검수
  revision fencing)을 확장한다.

---

## ADR-42: 검수 bulk의 서버 membership snapshot과 멱등 청크 실행

- **상태**: 채택 (2026-07-13)
- **결정자**: 사용자, AI agent

### 맥락

기존 검수 화면의 다중 삭제는 브라우저가 불러온 후보 ID마다 단건 `DELETE`를 병렬 호출했다. 따라서
501번째 이후 후보와 아직 불러오지 않은 해외 후보는 “모두” 작업에서 빠지고, 중간 응답 유실 때 어느
요청이 반영됐는지 다시 판정해야 했다. 최대 500 ID를 한 transaction으로 처리하는 단순 bulk도 정확한
전체 membership을 표현하지 못하며, 대량 filter 작업 동안 장소 생명주기·feature export 잠금을 오래
보유한다. `queue_reason=foreign`에는 국내 여부 미확인 표식도 포함되므로 해외 확정 후보만 제외하려는
사용자 의도와도 다르다.

### 결정

- **preview가 membership 정본이다**: 요청은 `candidate_ids` 명시 선택(최대 500)과 목록 filter 중
  정확히 하나만 사용한다. filter는 검수 목록과 같은 literal 검색·source provenance·국내 여부·사유·
  source kind·grounding·상태 의미를 재사용하되 cursor·limit·정렬·`newer_than`·딥링크 ID는 제외한다.
  서버는 preview transaction에서 대상 ID와 candidate revision을 operation item으로 모두 고정하고
  정확한 `total`을 반환한다. filter 안전 상한은 10,000건이며 10,001번째 대상이 확인되면 잘라내지
  않고 HTTP 413으로 요청을 거부한다.
- **해외는 boolean으로만 고른다**: “현재 filter의 해외 판정 후보 모두 제외”는
  `is_domestic=false`를 강제한다. `queue_reason=foreign`을 대신 사용하거나 `NULL`을 해외로 간주하지
  않는다. UI는 LLM 판정임과 제거 목록에서 복구할 수 있음을 정확한 preview 건수와 함께 고지한다.
- **확인 token은 bearer secret이다**: preview는 무작위 opaque token을 한 번 반환하고 DB에는 강한
  hash만 저장한다. operation은 actor·action·scope·만료 시각에 묶이며 bulk endpoint는 로그인 BFF
  admin proxy만 호출할 수 있다. 브라우저는 token을 메모리에만 보관하고 URL·storage·로그에 남기지
  않는다. 최초 실행 전 만료·actor 불일치·token 변조는 거부하며, 확인 시간 안에 시작한 operation은
  여러 chunk가 5분을 넘어도 중단하지 않는다.
- **실행은 bounded chunk다**: operation은 고정된 item을 최대 100건씩 짧은 transaction으로 처리한다.
  client는 현재 `cursor`와 새 `request_id`를 보내며 서버는 cursor의 단조 진행을 검증하고 같은
  `(cursor, request_id)` receipt를 durable하게 replay한다. 응답 유실 retry는 같은 request ID를
  재사용한다. 다른 request ID로 이미 소비된 cursor를 보내면 다음 chunk를 암묵 실행하지 않고
  conflict로 거부한다.
- **item 결과를 명시한다**: preview revision과 현재 revision·상태가 다르면 해당 item을 conflict로
  남긴다. 성공 item은 T-184의 resolve/soft delete/reopen 생명주기, export tombstone·dirty outbox,
  감사 불변식을 같은 transaction에서 지킨다. 실패를 숨기거나 전체 성공으로 표시하지 않으며 응답은
  chunk의 processed/succeeded/conflicts/failed와 operation remaining/next cursor/complete를 분리한다.
- **UI scope도 fencing한다**: preview 중 filter/action/선택이 A→B→A로 돌아와도 이전 응답을 다시
  활성화하지 않는다. 실행 중에는 중복 확인을 막고 receipt 기준 진행률을 표시한다. 완료 또는 partial
  종료 뒤에는 선택을 지우고 첫 page에서 새 목록 snapshot을 열어 정확한 total을 다시 읽는다. bulk
  작업은 여러 후보를 한 번에 바꾸므로 마지막 단건 undo snackbar를 만들지 않고 `removed` 목록의
  reopen 경로를 사용한다.

### 결과

- (긍정) 로드 여부와 무관한 정확한 대상 수를 확인하고 500건을 넘는 filter 작업도 빠짐없이 처리한다.
- (긍정) process·network 재시도와 동시 검수에서도 같은 후보를 두 번 전이하거나 다음 chunk를 건너뛰지
  않는다.
- (긍정) transaction 크기와 잠금 시간을 제한하면서 stale item과 시스템 실패를 사용자에게 구분해
  보여준다.
- (부정) operation/item/receipt 영속 행이 추가되고 단건 API보다 상태 머신이 복잡하다. 현재는 감사와
  응답 유실 판정을 위해 자동 삭제하지 않으므로, 데이터 증가가 실제 운영 부담이 되면 보존 기간과
  정리 작업을 별도 ADR로 결정해야 한다.
- (부정) preview 뒤 새로 들어온 후보는 operation에 포함되지 않는다. “모두”는 확인 화면에 표시된
  snapshot 전체를 뜻하며 완료 뒤 새 snapshot에서 후속 후보를 처리한다.

### 관련

- ADR-22(feature export), ADR-36(admin proxy), ADR-37(목록 filter snapshot), ADR-40(후보·장소
  revision/operation fencing), T-160·T-177·T-184를 확장한다.

---

## ADR-43: 프레임 비전/OCR 실험 경로의 격리 플래그와 recall source_kind 자동확정 차단

- **상태**: 채택 (2026-07-14) — 코드는 병합돼도 **게이트 off + 미배포** 상태로만 존재한다.
- **결정자**: 사용자, AI agent

### 맥락

자막·whisper가 전부 실패하는 영상은 description(T-168) 외에 원료가 전무하다. `docs/plan-t173-vision-ocr.md`
(로드맵 PR-19)는 이런 영상에서 균등 간격 프레임을 뽑아 Gemini 비전 1콜로 화면 텍스트(간판·하드섭 자막·지도
라벨)를 OCR해 검수 전용 `visual` 후보를 만드는 실험 경로를 제안했다. 착수 게이트(§1: 유효 원료 전무 영상
비율 20%+ ∧ B4/PR-29 provider 정책 승인)는 아직 GO 판정이 나지 않았고 측정도 배포 후에만 가능하므로,
사용자는 게이트 판정과 무관하게 **구현만 먼저 진행하되 기본 완전 비활성**으로 코드를 병합하도록 지시했다.
2렌즈 검증(부록 B)은 두 가지 잠재 사고를 지적했다: (1) `generate_multimodal`은 Gemini 전용이라 DeepSeek
엔진에서 `ValueError`를 던지는데 비전 OCR 경로가 이를 그대로 재사용하면 배치 job이 죽는다. (2) 기존
description recall 자동확정 예외가 `source_kind == DESCRIPTION`만 검사해 VISUAL 후보는 걸러지지 않고
정상 자동확정 경로로 흘러 export까지 전파될 수 있었다(치명 리스크).

### 결정

- **`VISUAL_EXTRACTION_ENABLED` kill switch(기본 false)가 모든 취득·호출의 최상위 게이트다**: 진입점
  (`visual_extraction.run_visual_extraction`)이 이 플래그를 확인하는 것을 함수의 **첫 동작**으로 강제한다.
  꺼져 있으면 대상 선별 쿼리조차 실행하지 않고 로그 1줄만 남기고 반환한다(원본 미디어 저장 kill switch,
  `frame_extraction.store_raw_media`와 동일 패턴). 상시 비용은 0이다.
- **DeepSeek 엔진에서는 no-op한다**: 플래그가 켜져 있어도 런타임 엔진이 DeepSeek이면(`is_deepseek_model`)
  스트림 취득·비전 호출을 시도하지 않고 조용히 skip한다. `generate_multimodal`이 ValueError를 던지게
  두지 않는다 — 배치 job은 항상 정상 종료해야 한다.
- **자동확정 recall 예외를 source_kind 집합으로 일반화한다**: `geocode_service`의 자동확정 exception을
  `candidate.source_kind == DESCRIPTION`에서 `candidate.source_kind in {DESCRIPTION, VISUAL}`로 넓힌다.
  이 예외가 유일한 방어선이다(VISUAL은 grounding 게이트가 transcript 전용이라 막지 않는다) — VISUAL
  후보는 지오코딩은 수행하되(좌표·주소를 검수 evidence로만 남김) 상태는 항상 `needs_review`로 고정한다.
  review_note는 국내 확정 시 `visual_only`, 미확인 시 기존과 동일한 `domestic_unverified`(FOREIGN 버킷)를
  쓴다.
- **VISUAL 후보는 grounding_status=not_applicable로 고정한다**: OCR 추출 텍스트는 transcript raw
  timestamp segment가 아니므로 `evaluate_transcript_grounding`으로 평가하면 근거 없이 missing/unverified로
  오판정된다. description·transcript 경로의 원문 대조 grounding 평가는 그대로 두고(무회귀), 후보 persist
  공용 헬퍼(`_persist_candidates`, description/visual 공유 refactor)가 source_kind로 분기해 VISUAL만
  건너뛴다.
- **비전 호출은 영상당 정확히 1콜로 구조적으로 강제한다**: N개 프레임을 inline_data parts로 묶어 단일
  `generate_multimodal` 호출로 보내고(반복/재분할 금지), `VISUAL_FRAME_MAX`(8)로 clip해 상한을 강제한다.
  `llm_client._estimate_gemini_tokens`에 정지 이미지 전용 저-가산 상수를 추가해(기존 `file_data` 스트리밍
  하한 65,536을 그대로 쓰면 8프레임=524k로 무료 티어 TPM을 구조적으로 초과) quota reservation 단계 stall을
  막는다. 기본 프레임 수는 계획서 제안(8)보다 낮춘 6으로 둔다.
- **DDL 변경 없이 idempotent 재선별한다**: `source_kind='visual'`·`AssetType.FRAME` 모두 기존 String
  컬럼의 python enum 값이라 마이그레이션이 불필요하다. 대상 재선별은 새 컬럼 대신 기존
  `extracted_place_candidates`(source_kind=visual)·`media_assets`(asset_type=frame) EXISTS 체크로
  구현한다.
- **prod 활성화는 별도 승인 절차를 통과해야만 한다**: 지표 게이트(§1 GO)를 넘어도 B4/PR-29 provider 정책
  승인 전에는 플래그를 켜지 않는다. 이 ADR은 코드 존재를 승인하는 것이지 활성화를 승인하는 것이 아니다.

### 결과

- (긍정) 자막 실패 영상의 실질 화면 텍스트(간판·하드섭 자막)를 회수할 수 있는 경로가 준비되지만, 게이트
  GO 판정과 정책 승인 전에는 코드가 존재해도 어떤 실비용·데이터 변화도 만들지 않는다.
- (긍정) description recall과 동일한 자동확정 차단 원칙을 재사용해 저신뢰 소스가 사람 검수 없이 export로
  새는 구조적 취약점을 원천에서 막는다(집합 일반화로 향후 다른 recall source_kind 추가도 같은 방어선을
  공유).
- (긍정) `_persist_candidates` 공용화로 description·visual 두 recall 경로의 evidence·dedup·grounding
  분기 로직이 한 곳에 모여 향후 세 번째 recall source_kind가 추가돼도 중복 구현이 필요 없다.
- (부정) 이번 PR은 Agent A(백엔드: 후보·evidence·asset_id 생성)까지만 다루고 Agent B(media asset 바이트
  서빙 BFF/프록시, 검수 프레임 썸네일 UI)는 별도 후속 태스크로 남는다 — 플래그가 켜져도 서빙 라우트가
  없으면 프레임을 눈으로 확인할 수 없다.
- (부정) 프레임 이미지의 RustFS "저장"은 원본 미디어 저장 정책(ADR-15) 대상이며, 프레임 스트림 취득
  자체의 전용 정책 게이트는 아직 없다(`VISUAL_EXTRACTION_ENABLED`가 사실상의 게이트 역할을 겸한다) —
  B4/PR-29 provider 정책이 확정되면 관계를 재검토해야 한다.

### 관련

- ADR-15(RustFS 미디어 저장), ADR-16(장소 매칭 검수 UX), T-165(원문 대조 grounding), T-168(description
  recall 경로), T-158(provider 정책 kill switch 패턴), T-161(멀티모달 게이트웨이)을 확장한다.

---

## ADR-44: provider 정책 미확정 Google Places의 비영속 수동 확정

- **상태**: 채택 (2026-08-11)
- **결정자**: 사용자, AI agent

### 맥락

Google Places 결과는 검수자가 장소 후보를 판단하는 데 유용하지만, 원본 이름·주소·좌표·category·place ID의
저장과 Gemini 재전달을 허용할 provider 정책은 아직 확정되지 않았다. 기존의 전면 선택 차단은 검수자가
Google 결과를 지도에서 비교하고도 후보 확정을 시작할 수 없게 만들었다. 반대로 선택값을 폼에 자동 복사한
뒤 `manual`로만 표기하면 원본 데이터를 영구 저장하지 않는다는 기존 정책을 실질적으로 위반한다.

### 결정

- Google 결과는 화면·지도에서 **입력 보조로만 선택**할 수 있다. 선택하면 이름·위도·경도와 category를
  자동 주입하지 않고, 앞선 선택값도 비워 검수자가 독립적으로 수기 입력한 값만 확정할 수 있게 한다.
- 이 경로의 확정 요청은 항상 `api_source=manual`이며 Google의 evidence, place ID, 이름·주소·좌표·category,
  검색어, 선택 시각을 DB·감사 로그·외부 export에 넣지 않는다. 서버는 직접 호출한 opinion 요청에서도
  Google hit을 제거한다.
- 현재 서버의 Google provider 선택 결과 영속 차단은 유지한다. 향후 원본 저장 또는 자동 채움을 허용하려면
  이용 약관·표시·보존·제3자 전송을 포함한 provider 정책을 별도 ADR로 확정해야 한다.

### 결과

- (긍정) Google 결과를 검색·선택해 지도와 후보를 비교할 수 있으면서 원본 데이터의 영구 저장 경계를
  유지한다.
- (긍정) UI 우회나 직접 API 요청으로 Google 원본을 Gemini에 보내는 경로를 막는다.
- (부정) 검수자는 이름과 좌표를 다시 입력해야 하므로 저장 허용 provider보다 확정 속도가 느리다.
- (부정) 정책 확정 전에는 Google 결과를 근거로 한 자동 확정·원본 provenance 재현을 제공하지 않는다.

### 관련

- ADR-16(장소 매칭 검수 UX), ADR-36(admin proxy), `docs/provider-policy.md`, T-174를 확장한다.

---

## ADR-45: Google Places의 명시 선택 검수 확정 저장 범위

- **상태**: 채택 (2026-08-13) — ADR-44의 Google 비영속 수동 확정 결정을 이 범위에서 대체한다.
- **결정자**: 사용자, AI agent

### 맥락

검수 화면은 Google Places·Kakao·Naver 검색 결과를 비교하지만, ADR-44는 Google 결과를
수동 입력 보조로만 제한했다. 사용자는 검수자가 명시적으로 선택한 Google Places 결과도
다른 provider와 같이 장소 확정에 사용할 수 있도록 지시했다. 다만 provider 응답 cache와
외부 feature export는 별도 정책 경계이며, Google Maps Platform 약관·attribution 리스크도
해소되지 않았다.

### 결정

- 검수자가 명시적으로 선택한 Google Places hit은 `travel_places`와
  `provider_evidence_json.review.resolutions[]`에 확정 provenance로 저장할 수 있다. provider
  native ID·검색 query·검색/선택 시각·원본 필드와 실제 확정값은 기존 resolution 스키마로 분리 보존하고,
  서버는 검증한 selected provider에서 `api_source=google`을 도출한다.
- Google hit은 검수 지도 marker·근접 100m 중복 확인·재시도에서 다른 허용 hit과 같은 capability를 쓴다.
  Web과 MCP는 같은 `resolve_candidate` 도메인 경계를 통과한다.
- 이 결정은 **검수자가 명시적으로 선택해 확정하는 경로만** 허용한다. `geocoding.py`와 T-170의
  `PROVIDER_CACHE_POLICY`는 바꾸지 않으며 Google provider 응답 cache는 deny-by-default로 유지한다.
  Google 원본 `TravelPlace`의 candidate·mapping은 feature export `PENDING`으로 두고 기존 export ledger는
  tombstone으로 회수해 외부 feature export를 자동 허용하지 않는다.
- `docs/provider-policy.md`의 약관·attribution·비-Google 지도 표시 리스크는 제거하지 않는다. 저장·표시
  예외는 사용자가 인지한 운영 결정이며, cache·외부 공급 범위를 넓히려면 별도 결정이 필요하다.

### 결과

- (긍정) 운영자는 provider에 관계없이 검수 근거를 비교한 뒤 명시적으로 선택한 결과를 확정할 수 있고,
  선택 당시의 provenance가 감사·되돌리기 경로에 남는다.
- (긍정) feature export 방어 계층이 Google 신규 upsert와 기존 ledger를 모두 막아, 검수 저장 예외가
  외부 공급으로 번지지 않는다.
- (부정) Google 정책과의 긴장은 남아 있으며, cache 또는 외부 공급으로 범위를 넓히려면 provider 정책을
  재검토해야 한다.

### 관련

- ADR-16(장소 매칭 검수 UX), ADR-36(admin proxy), ADR-44(이 범위에서 대체),
  `docs/provider-policy.md`, T-170 cache 정책과 feature export 정책을 확장한다.

---

## ADR-46: 스케줄러 정상 종료와 메모리 사용 상한

- **상태**: 채택 (2026-10-03)
- **결정자**: 사용자, AI agent

### 맥락

DB 연결 오류가 APScheduler의 다음 실행 타이머 등록을 중단시켜 프로세스가 살아 있는
상태로 예약 실행이 멈췄다. 별도로 종료 신호를 처리하지 않고, 자막·Whisper를 취소할 수
없는 스레드에서 실행하며, 두 작업 레인이 전사 모델을 각각 올릴 수 있었다.

### 결정

- SIGTERM·SIGINT를 DB 초기화부터 처리한다. 예약 실행을 일시 정지하고 진행 중 작업에
  기본 20초 완료 시간을 준 뒤 취소 정리와 DB 저장을 기다린다. 사용자 중지는
  `cancelled`, 실행자 종료는 소유권을 확인한 현재 작업·분석 lease를 `pending`으로
  돌린다. 정상 종료는 실패 재시도 횟수를 차감하지 않는다. DB가 내려가 저장하지
  못하면 기존 heartbeat 만료 복구를 사용한다.
- 실행 advisory lock은 작업 내내 동일한 물리 DB 연결로 보유·해제한다. 해제하지
  못한 연결은 무효화해 잠금을 가진 채 풀에 재사용하지 않는다.
- 운영 비동기 자막·전사는 자식 프로세스에서 실행한다. 두 작업 레인이 공유하는
  상한은 Whisper 1개, 캡션 최대 3개다. 전사 모델은 CPU 스레드 2개·worker 1개로
  실행하며, 전사는 RSS 합계 1GiB, 캡션은 256MiB·120초로 제한한다.
  전사는 소리를 5분쯤씩 잘라 조각마다 새 자식에서 하고, 시간은 내려받기나 조각 하나에
  1800초, 영상 하나에 7200초로 제한한다.
  취소·한도 초과 시 프로세스 그룹을 정리해 다운로드·FFmpeg와 임시 파일도 회수한다.
  결과 전달은 최대 8MiB JSON으로 제한한다. 모델 메모리는 자식 종료와 함께 반환된다.
- LLM 동기 HTTP의 취소는 추가 재시도를 막고 현재 호출이 끝날 때까지 기다린다.
  Docker는 `init`을 사용하고 종료 유예 180초, 메모리 상한 2GiB·예약 512MiB,
  CPU 상한 2개를 둔다. 다른 HTTP 제한을 사용하는 배포는 그에 맞춰 종료 유예도 조정한다.
  익명 메모리 1.5GiB 이상이면 신규 작업 claim을 보류하고 사용량이 내려가면 재개한다.
- 내부 주기 점검은 `misfire_grace_time=None`, `coalesce=True`, `max_instances=1`로
  늦더라도 현재 대기열을 한 번 처리한다. DB 오류 자동 재시도와 jobstore 연결 확인을
  유지하고 예약 저장소의 연결·쿼리·잠금 대기 시간도 제한한다.

### 결과와 한계

정상 종료 뒤 작업을 이어서 실행할 수 있고, 모델 중복 적재와 남은 전사 프로세스를
제거한다. 원본 RustFS 객체는 삭제하지 않는다. 갑작스러운 SIGKILL·커널 OOM·호스트 전원
차단은 정상 종료를 보장할 수 없어 heartbeat 기반 복구가 계속 필요하다. 메모리 상한은
호스트 전체의 다른 서비스가 일으킨 자원 압박까지 제거하지 않는다.

---

## ADR-47: 스케줄러 DB 일시 오류의 단계별 자동 재시도

- **상태**: accepted
- **일자**: 2026-10-03
- **결정자**: 사용자, AI agent

### 맥락

예약 타이머 복구와 외부 API 재시도만으로는 DB 초기화·예약 등록 실패와 작업 중
일시 DB 오류를 복구하지 못한다. 반대로 모든 작업 예외를 재실행하면 잘못된 설정과
데이터 오류까지 반복한다.

### 결정

- DB 초기화와 예약 등록은 일시 연결 장애·DB 복구·직렬화 충돌·교착을 구분해
  2·4·8·16·30초 백오프로 복구를 기다린다. 종료 요청은 대기를 즉시 중단한다.
  초기화와 상태 저장은 새 연결·세션에서 재시도하며 실패한 트랜잭션을 재사용하지 않는다.
- 부분 등록된 예약과 구 worker가 실행되지 않도록 등록 완료까지 일시 정지한다.
  DB 오류 때문에 실패한 구 job 제거도 기동 재시도로 전달한다.
- 작업 중 일시 DB 오류는 기존 `SCHEDULER_MAX_RETRIES` 예산을 사용한다(기본 3회).
  handler 종료 뒤 백오프 중에도 heartbeat와 사용자 중지를 처리한다. 현재 소유권을
  확인하고 분석 lease를 회수한 다음 `retry_count`를 증가시켜 대기열로 돌린다.
  중지·정상 종료는 자동 재시도 예산을 차감하지 않는다.
- PostgreSQL SQLSTATE의 연결 오류·복구·트랜잭션 충돌을 재시도한다. 인증·권한·DB 부재·
  제약·구문 오류는 제외하며 기존 외부 API 자체 재시도를 작업 전체 재시도로 확장하지 않는다.
  오류 원문 대신 종류와 시도 횟수를 운영 로그에 기록한다.

### 결과와 한계

기동 중 일시 DB 장애로 프로세스를 반복 종료하지 않고 복구 후 예약을 시작한다.
작업 재시도는 기존 멱등 적재·분석 소유권 계약을 따른다. 재투입 저장 자체가 불가능하면
현재 lease를 남겨 기존 heartbeat 만료 복구가 처리한다. 재시도는 DB 장애 원인을 제거하지
않으며 영구 오류와 예산 소진은 실패 상태와 운영 점검 대상으로 남긴다.

---

## ADR-48: Concierge 실행자를 공용 Dagster code location으로 이관한다

- 상태: accepted
- 날짜: 2026-10-06
- 결정자: human, Codex

기존 수집 domain 상태·멱등성·재시작 lineage를 유지하고 Map·PinVi·Geo의 공용
Dagster instance에 code server만 합류한다. Common recovery policy/HTTP/health와
login/menu/dashboard를 사용한다. DB backend/generation admission과 native owner/attempt
CAS로 두 실행 방식의 중복 claim과 늦은 쓰기를 차단한다. provider 실패는 자동 과금 재시도 없이
실패로 표시하고, crash/timeout만 terminal/stale/physical lease 확인 후 최대 3회 복구한다.
메모리 예약과 stdlib guardian/watchdog은 run worker에서 분리한다. 상세 결정과 운영 경계는
[설계](dagster-migration-plan.md)와 [적용 가이드](dagster-adoption.md)에 기록한다.
운영 전환은 별도 drain 창이다. APScheduler는 rollback profile로 보존한다(2026-11-02 갱신: 소유자 지시로
Manager #578이 그 profile 서비스를 지웠다 — rollback은 이전 이미지 재활성화, [적용 가이드](dagster-adoption.md#장애와-rollback)).

**퇴역 완료(2026-12-17).** 앱 코드의 APScheduler 실행자도 지웠다. handler·실행 lease·heartbeat/취소·DB 일시 오류
재투입은 Dagster 비의존 `ktc.jobs.handlers`/`ktc.jobs.execution`으로, DB 재시도 판정은 `ktc.core.db_retry`(Common
`pg_verdict`)로 옮겼다. `execute_run`은 `orchestrator_run_id` 없는 행을 거부하고, 외부 취소 때 스스로 재투입하지
않는다(인계는 `runtime.finish_interrupt`). `crawl_run_service.claim_next_pending`/`requeue_stale`, `ktc.cli scheduler`,
compose `scheduler` 서비스, `SCHEDULER_{POLL_INTERVAL,SHUTDOWN_GRACE}_SECONDS`·`SCHEDULER_JOBSTORE_*`, APScheduler와
psycopg 3 선언(옛 jobstore 전용)을 함께 지웠다. ADR-46의 종료 drain·타이머 복구와 ADR-47의 기동·예약 등록 재시도도
이 실행자와 함께 사라졌고, 작업 단위 DB 재시도(ADR-47)와 메모리 high-water(ADR-46)는 Dagster 경로에 남는다.
`scheduler_control`의 `legacy` 값은 "claim할 실행자 없음(일시정지)"을 뜻한다. schema는 바꾸지 않았다
(`apscheduler_jobs` 잔재 drop은 후속 T-341).

---

## ADR-49: geo 데이터 토큰과 행정코드 재해결

- 상태: accepted (T-199/T-200 구현·격리 수용 완료; 운영 changed-token 전량·자동 실행은 별도 미검증)
- 날짜: 2026-10-13
- 결정자: human, AI agent
- 관계: ADR-19(VWorld 우선 지오코딩), ADR-32(공개 API 키), kor-travel-geo ADR-067(`POST /v2/dataset/version`)·ADR-069(데이터 토큰), kor-travel-map ADR-109(릴리스 재지오코딩)

### 현재 계약과 수용 (2026-10-19)

현재 제품은 PR #250/#251/#258이며 #259에서 실제 HTTP/PostGIS47건과 Map 소비3건,
운영 UI91을 검증했다. 구현의 accepted 상태는 운영 변경 토큰 전량·자동 실행의 완료와 다르다.
[현재 수용 경계](track-acceptance-current.md)를 따른다.

| 계약 | 현재 코드의 정본 |
| --- | --- |
| nullable 시도 토큰·부분 인덱스 | backend/ktc/models/travel_place.py의 TravelPlace와 migration0031 |
| 헤더 인증·정상 미해결·쓰기 fence | backend/ktc/etl/admin_region_service.py의 fetch_admin_region_lookup, refresh_place_admin_codes_isolated |
| 최초 기준선·재개·최종 토큰 | backend/ktc/etl/admin_region_refresh.py의 claim_baseline, read_progress, refresh_admin_regions |
| job·admission·maintenance | backend/ktc/dagster/definitions.py의 concierge_admin_region_refresh |
| payload와 dirty outbox | backend/ktc/services/feature_export_service.py |

- 토큰은 마지막 정상 시도의 데이터 지문이다. force 재해결의 정상 미해결은 기존 코드를 유지하고
  unresolved source·시도 토큰을 기록하며, 통신/파싱 오류는 토큰을 전진시키지 않는다.
- reverse와 within-radius는 X-KTG-API-Key 헤더를 쓴다. 두 응답의 지문이 다르면 하나의
  최신 provenance로 봉인하지 않는다. 수정된 좌표·버전과 충돌한 늦은 응답은 쓰지 않는다.
- 양 내부 키가 없는 첫 관측은 기준선만 원자 저장한다. 같은 기준선 지문은 noop이다.
  후속 지문 변경은 짧은 DB 세션과 장소별 commit으로 처리하고 진행 위치를 보존한다.
- 최종 stale 대상이 없어야 완료 토큰을 전진시킨다. 부분 실패 후 이미 성공한 장소는
  재호출하지 않으며, 실패 대상과 중단 뒤 남은 대상을 재개한다.
- geo_release dirty와 payload 토큰은 현재 구현이다. Concierge 해시에 포함하고 Map은
  주소 토큰을 원천 해시에서 제외하며 현재 지문과 맞는 주소만 신뢰한다.
- 내부 cursor/progress는 공개 settings allowlist에 넣지 않는다. daemon OFF이므로
  자동 주기와 운영 changed-token 전량 전파는 이번 격리 검증으로 대체하지 않는다.

### 최초 설계 기록의 읽기 범위

아래 맥락·승인 대기 표현·file:line은 2026-10-13 설계 이력이다. 현재 구현 위치는 위
이름 있는 함수/모델 표가 정본이며, 과거 줄 번호를 현재 소스 위치로 해석하지 않는다.
역사적 승인 대기를 새 구현 blocker로 부활시키지 않는다. 수용 조건 변경은 현재 수용
기록에 명시하며 실제 운영 미검증 조건을 성공으로 바꾸지 않는다.

### 맥락

`travel_places`의 법정동·시군구 코드와 명칭은 kor-travel-geo v2 `POST /v2/reverse` 응답의
산물이다(`backend/ktc/etl/admin_region_service.py:264-310`, 저장 컬럼
`backend/ktc/models/travel_place.py:126-133`). `POST /v2/regions/within-radius` fallback은
reverse가 `status: OK`이고 후보 코드가 불완전할 때만 호출되며(`:288-304`), reverse가
`status: NOT_FOUND`면 fallback 없이 None이다(`:286-287`). 그러나 어떤 geo 데이터로 해석했는지는
기록하지 않으며, `enrich_place_admin_codes`(`:229-230`)와
`enrich_place_admin_codes_isolated`(`:129-131`)는 두 코드가 모두 있으면 다시 호출하지 않는다.
재해결 경로는 좌표 보정 시 코드를 NULL로
되돌리는 `correct_place`뿐이고(`backend/ktc/services/place_service.py:1722-1730`), backfill
스크립트는 NULL 코드만 채운다(`scripts/backfill-place-admin-codes.py:22-48`). 따라서 geo가
주소 데이터셋을 새 릴리스로 바꿔 법정동이 신설·폐지·개명돼도 확정 장소의 코드·명칭은
영구히 stale하고, 그 값이 결과 화면의 시군구 facet과 feature export payload
(`backend/ktc/services/feature_export_service.py:216-222`)를 거쳐 kor-travel-map까지 전파된다.

geo 쪽은 기존 `POST /v2/dataset/version`(ADR-067, 운영 중)의 `current`에 `data_token`을
더하고 네 v2 응답 최상위에 `dataset{version_token, data_token}`을 싣는다(ADR-069 proposed).
`version_token`은 릴리스 행마다 바뀌지만 `data_token`(`dd1-` + 서빙 데이터 내용 지문)은
데이터가 같은 재빌드에서는 바뀌지 않는다. 소비자 규약은 "`data_token` 동등성, 없으면 바뀐
것으로 본다"이다.

같은 geo를 쓰는 두 호출처는 API 키를 `?key=` 쿼리로 보낸다
(`admin_region_service.py:275, 322`). geo는 헤더 `X-KTG-API-Key`와 쿼리를 둘 다 받으므로
(kor-travel-geo `src/kortravelgeo/api/public_api_key.py:23-44`, geo @02a3c2e) 전환에 geo
변경은 없다.

### 결정

1. **토큰 컬럼 = "마지막으로 geo가 답한 시도의 토큰".** `travel_places.admin_code_geo_data_token
   VARCHAR(40) NULL` + 부분 인덱스 `(admin_code_geo_data_token) WHERE is_geocoded`(refresh 대상
   쿼리용; 마이그레이션 직전 head `20261006_0030`). 코드가 채워진 성공뿐 아니라 geo가 정상
   응답했으나 후보가 없어 None으로 끝난 시도에도 토큰을 쓴다 — 그러지 않으면 해상·섬 등 해결
   불가 장소가 refresh 대상에 영원히 남아 설정 토큰이 전진하지 못하고 매 주기 geo를 다시
   때린다. None 시도는 `admin_code_source='kor-travel-geo-v2:unresolved'`로 표시하고 코드 열은
   건드리지 않는다(기존 상수 `ADMIN_CODE_SOURCE = "kor-travel-geo-v2"`(`admin_region_service.py:17`)는
   성공에만; 새 상수는 그 옆에 둔다).
   **`unresolved`/`errored`의 경계(실측 기준)**: geo v2 reverse는 후보 0건을 `status: NOT_FOUND`
   + **HTTP 200**으로 돌려주고(geo `src/kortravelgeo/core/reverse_geocoder.py:73`,
   `core/v2.py:77`; geo @02a3c2e), geo의 `status: ERROR` 바디는 예외 핸들러가 항상 4xx/5xx로
   보내므로(`api/responses.py:174-179`, `exceptions.py`의 모든 `http_status`가 400~504)
   concierge의 `raise_for_status()`(`:284, :330`)가 `:286/:332`의 `status` 검사보다 먼저
   예외로 바꾼다. 즉 `:286`의 `status != "OK"` 분기가 실제로 잡는 것은 정상 "후보 없음"이다
   (`regions/within-radius`는 항상 `status: OK`에 빈 목록 — geo `client.py:730-760`).
   따라서 **`unresolved` = HTTP 2xx 응답(`status`가 `OK`든 `NOT_FOUND`든)에서 reverse 후보·
   (호출됐다면) within-radius가 코드를 주지 않은 경우**, **`errored` = `raise_for_status()`
   예외(4xx/5xx, geo ERROR 바디 포함)·timeout·네트워크 예외·JSON 파싱 실패**다. `errored`는
   토큰을 쓰지 않고 센다(다음 run이 다시 본다). reverse `NOT_FOUND`에서 within-radius를
   추가로 부를지는 현재 동작 유지(호출 1회로 unresolved 확정)이며 변경 여부는 열린 결정이다.
   **`unresolved` 기록은 refresh job의 force 경로(결정 4)에서만 한다.** 기존 bool 경로
   (`enrich_place_admin_codes`, `:217-262`)와 `enrich_place_admin_codes_isolated`(`:94-183`)는
   None에서 종전처럼 아무것도 쓰지 않고(`:258-259`, `:152-153`; 토큰 NULL 유지) 다음 refresh가
   닫는다. 성공/시도 두 열 안보다 열 하나가 단순해 이 안을 채택한다(소유자 승인 대기 — 아래
   열린 결정).
2. **토큰은 두 파싱 지점에서 읽는다.** `AdminRegion`(`admin_region_service.py:21-29`)에
   `data_token: str | None`을 더하고, 응답 최상위 `dataset.data_token`을 쥔 두 곳 —
   `fetch_admin_region`(`/v2/reverse`, `:264-310`)과 `_fetch_region_within_radius`
   (`/v2/regions/within-radius`, `:312-335`) — 에서 읽는다. 후보 단위 `_region_from_candidate`
   (`:377`)는 토큰을 모른다. `_merge_region`(`:406`)은 **실제로 코드를 준 응답**의 토큰을 택하고,
   두 응답의 토큰이 서로 다르면(두 호출 사이에 geo 릴리스가 바뀐 경우) None으로 둬 다음
   refresh 대상이 되게 한다. `apply_admin_region`(`:367`)이 토큰 열을 함께 쓴다. 응답에
   `dataset`이 없으면(옛 geo·과도기) 토큰은 None이다. `AdminEnrichmentSnapshot`/`_admin_snapshot`
   (`:31-67`)에 토큰 열을 포함해 isolated 경로의 늦은 쓰기 fence(`:167`, 비교 집합)가 refresh
   job의 선행 쓰기(토큰만 바뀐 경우 포함)를 덮어쓰지 않게 한다. ETL 확정·post-commit
   (`enrich_place_admin_codes_isolated` `:94-183`, 호출 `place_service.py:1619-1663`)·MCP
   `correct_place`/`resolve_place_candidate`(`mcp_server/tools.py:467-563, 679-811`) 경로는
   `apply_admin_region`이 토큰을 함께 쓰게 된 것 외에 변경 없고(단 `correct_place`의 코드 NULL
   되돌림에 토큰 열을 더한다 — 결정 6) 신규 MCP 도구도 없다.
3. **geo 호출 인증을 헤더로 바꾼다(소유자 승인 대기 — 열린 결정).** 두 호출처의
   `params={"key": api_key}`를 `headers={"X-KTG-API-Key": api_key}`로 바꾸고 예외 메시지에서
   URL query를 제거한다. refresh job이 시간당 전 장소를 호출하면 access log와 Dagster 예외
   메시지에 키가 반복 남기 때문이다. kor-travel-map 정본(헤더로만 보냄 — Map origin/main
   @c4d17343e `docs/integration-map.md:567-575`, geo 인증 문단; Map 문서 PR 머지 뒤 줄 번호
   재조정)과도 일치한다.
4. **재해결은 maintenance job `concierge_admin_region_refresh`가 한다.**
   `concierge_maintenance` 센서(`backend/ktc/dagster/definitions.py:338-372`)의 `(name, op,
   enabled, interval)` 목록에 한 줄을 더해 `scheduler_control.generation`·backend 게이트·
   `active()` 중복 방지를 그대로 상속한다. 배선 제약: 센서는 `jobs=JOBS[2:]`(`:339`)만 발화할
   수 있으므로 새 job은 `JOBS`(`:160-165`) **끝에** append하고, op는 `MaintenanceConfig`를 받아
   (`run_config` `:378`) `admitted()` 게이트(`:119`)를 탄다. 기본 주기 1 h
   (`ADMIN_REGION_REFRESH_ENABLED` / `_INTERVAL_SECONDS` / `_ERROR_RATIO`). 동작:
   - `POST /v2/dataset/version` → `current.data_token`. `system_settings['kor_travel_geo_data_token']`
     과 같아도 행별 stale 대상이 있는지 먼저 확인한다(신규·좌표 보정 뒤 NULL 토큰 포함).
     **2026-10-17 첫 관측 정합(PR #258)**: Geo ADR-069 D8:253에 따라 CURSOR와 PROGRESS가
     모두 없으면 token과 PROGRESS의 {token,after:0,ceiling:null,phase:"baseline"}만 같은
     transaction의 두 insert-only claim으로 저장한다. 충돌하면 두 claim을 함께 rollback하고
     pending으로 끝낸다. 첫 관측은 state=baseline·장소/dirty 0이며 완료 재해결로 세지 않는다.
     CURSOR·marker·현재 token이 모두 같으면 후속 tick도 stale와 무관하게 noop이다.
     실제 token 변경에서는 기존 일반 progress로 바꾸고 원래 keyset 처리를 한다.
     기존 PROGRESS가 있으면 재개 우선이며, CURSOR-only+stale는 종전처럼 재해결한다.
     baseline 표식 밖에서는 토큰도 같고 stale 대상도 없을 때만 무동작이다.
     현재 token None이면 저장·재해결 없이 종료한다. 상세: [기준선 설계](geo-first-token-baseline.md).
     이 키는 job 내부 커서이므로 job이 `SystemSetting` 행을 직접 읽고(`get_setting`,
     `backend/ktc/services/settings_service.py:72-77` — 키 검증 없음) 직접 upsert한다.
     `ALLOWED_SETTING_KEYS`(`:37-39`)에는 넣지 않는다 — 넣으면 운영 `POST /settings`
     (`backend/ktc/api/routes.py:3542-3553`, `set_many` 경유)로 편집 가능한 표면이 열려
     운영자가 임의 값을 넣으면 전 장소 재시도, geo 토큰과 같게 넣으면 영구 무동작이 된다.
     `GET /settings`(`get_all`)에는 읽기 전용으로 보일 수 있다(무해).
   - 대상: `is_geocoded AND admin_code_geo_data_token IS DISTINCT FROM :current`
     (`latitude/longitude`는 NOT NULL, `travel_place.py:110-111`). `place_id` keyset, 페이지 50.
     1의 "시도 토큰" 의미 덕에 해결 불가 장소는 릴리스당 한 번만 시도된다.
   - **쓰기 경로는 isolated 경로의 force 변형이다.** 장소마다
     `enrich_place_admin_codes_isolated`(`:94-183`)의 구조 — 짧은 read 세션(HTTP 전 transaction
     종료 `:141-142`) → HTTP → `FOR UPDATE` write 세션 + `_admin_snapshot` fence(`:167`; 좌표·xmin·
     admin 필드·토큰 동일 확인) — 를 재사용하는 `force=True` 변형을 쓴다. skip 조건(`:129-131`)만
     `force`로 우회한다. 세션을 쥔 채 HTTP를 하는 bool 경로(`enrich_place_admin_codes`,
     `:217-262`)는 쓰지 않는다 — 50건 × 10 s timeout 동안 transaction·connection을 쥐고, 그 사이
     `correct_place`(`place_service.py:1722-1730`)가 새 좌표로 commit한 뒤 post-commit enrich가 쓴
     새 코드·토큰을 옛 좌표로 계산한 코드가 현재 토큰으로 덮어 다음 릴리스까지 틀린 채 남기
     때문이다. fence 불일치는 `skipped`로 센다(쓰기 0·토큰 미기록 → 다음 tick 대상). 장소마다
     write 세션이 commit하므로 중단 시 재개 가능하다.
   - outcome: 현재 함수들은 예외와 None을 모두 `False`로 삼키므로(`:152-153, :182-183`,
     `:250-261`) refresh 경로용 `EnrichOutcome ∈ {resolved, unresolved, errored, skipped}`를
     돌려주는 변형을 더한다(기존 bool 호출처는 불변). `resolved` → 코드·명칭·토큰 쓰기,
     `unresolved` → 토큰 + `…:unresolved`(코드 열 유지), `errored` → 아무것도 쓰지 않고 센다,
     `skipped` → fence 불일치. dirty 표시(결정 5)는 같은 write 세션에서 한다.
   - run 끝에 `errored / attempted > 5%`(표본 ≥ 50)이면 op `Failure`(설정 토큰 미전진).
     첫 관측의 baseline 저장을 제외한 재해결에서 설정 토큰은
     **대상 쿼리(위 `IS DISTINCT FROM :current`)가 0건이 될 때만**
     `system_settings['kor_travel_geo_data_token'] = current`로 전진한다 — run이 keyset을 끝까지
     훑었어도 `errored`/`skipped` 장소(토큰 미기록)가 남아 있으면 문턱 미만이라도 전진하지 않고,
     다음 tick이 그 장소만 다시 본다. 도중 실패하면 설정은 그대로라 다음 tick이 이어서 한다.
     op 메타 `scanned/resolved/unresolved/errored/skipped/dirty`.
   - **Manager lane 1줄 선행.** 공용 Dagster의 `kortravelcommon/job` lane은 job 이름별이라
     (`kor-travel-docker-manager` `config/dagster-shared/dagster.yaml:95-106`, origin/main
     @094d397 기준; lane 집합 단언 테스트 `backend/tests/test_concierge_shared_dagster.py:56-57`)
     새 job은 `concierge/concierge_admin_region_refresh` limit 1 한 줄을 Manager에 먼저 넣는다.
     이 lane은 refresh job의 자기 중복만 막는다. `feature_exports`와의 동시 실행은 그대로
     허용하며 무해하다 — 둘 다 멱등이다(아래 5). lane과 별도로 Manager `dagster/code_location`
     concierge 상한 2(`dagster.yaml:92-94`) 안에서 interactive/batch/source_scan/feature_exports와
     슬롯을 나누므로 시간당 refresh가 큐에서 기다릴 수 있다(지연 허용, 상향은 열린 결정 아님).
5. **dirty 배선과 export payload 토큰(해시 정책은 소유자 승인 대기 — 열린 결정).** 코드·명칭
   4개 중 하나라도 바뀌거나 토큰이 바뀌면 같은 세션에서
   `mark_place_candidates_dirty(session, place_id, reason="geo_release")`
   (`feature_export_service.py:389`; reason은 기존 호출처처럼 리터럴 — `place_service.py:1735`
   선례)를 호출한다. 시간당 reconcile(`sync_feature_exports`, `:654-668`)은 안전망이다. export
   payload `place.address`(`:216-222`)에 `geo_data_token`(= `travel_places.admin_code_geo_data_token`,
   NULL 허용)을 additive로 싣는다(`SCHEMA_VERSION`(`:56`)은 올리지 않는다). 단 성공 source가
   `kor-travel-geo-v2`일 때만 토큰을 제공한다. `…:unresolved`는 옛 코드를 유지하므로 export
   토큰을 NULL로 두어 마지막 시도 토큰이 최신 코드의 provenance로 오인되지 않게 한다. concierge 쪽
   `_payload_hash`(`:272-281`)에는 포함되므로 토큰만 바뀐 장소도 재발행된다. **kor-travel-map은
   자기 `raw_payload_hash`에서 이 토큰을 제외**하고, payload 토큰이 Map의 run-scoped 현재
   토큰과 같을 때만 payload 코드를 신뢰한다(Map ADR-109). 그래야 Map 적재 순서와 무관하게
   stale 코드가 현재 토큰으로 봉인되지 않고, 릴리스마다 concierge feature 전부의
   `row_revision`이 전진하지도 않는다.
6. **MCP replay 가정 철회.** `review bulk`의 "replay"는 같은 `request_id` 재호출에 receipt의
   `response_json`을 deepcopy해 돌려주는 경로이고(`place_service.py:3834-3840`;
   `mcp_server/tools.py:506, 718`의 `replayed=True`) `travel_places` 행정코드 열을 다시 쓰지
   않는다. 따라서 replay 복원용 토큰 처리는 두지 않는다. 남는 확인은 `audit_logs.payload_json`을
   DB에 되쓰는 별도 경로 부재 grep(T-199)뿐이며(결과에 따른 닫음은 열린 결정),
   `correct_place`(`place_service.py:1727-1730`, 네 코드 열을 직접 `None`으로 두는 블록)가
   코드를 NULL로 되돌릴 때 토큰 열도 함께 NULL로 되돌려 다음 enrich가 새 토큰을 쓰게 한다
   (`backend/ktc/services/place_service.py` 수정 — T-199).

### T-200 구현 보강 — 오류 구간 뒤의 재개

전역 완료 토큰과 별도로 내부 `system_settings['kor_travel_geo_refresh_progress']`에
현재 token·마지막 시도 place ID·이번 순회의 최대 place ID를 저장한다. 시작 시 최대 ID를
고정하고 재개에도 유지해 새 장소가 계속 생겨도 tail이 유한하게 끝나 앞 구간으로 돌아온다.
한 바퀴를 마친 다음 run에서만 새 최대 ID를 잡는다. 장소별 시도 뒤 짧은 세션으로 checkpoint하고
다음 run은 그 뒤 ID부터 이어간다. 마지막 장소 이후에는 앞 구간으로 한 번만 wrap해 이전
오류를 재시도한다. token이 달라지면 이전 순회 위치를 사용하지 않는다. 둘 다 공개 settings
allowlist에는 추가하지 않는다.

표본 50개부터 오류 비율이 문턱을 넘으면 곧바로 Failure로 중단하되 checkpoint는 보존한다.
실패 앞 구간이 native 실행 예산을 반복 소진해 뒤 정상 장소가 영구 미처리되는 문제를 막는다.
최종 stale 재검사에서 대상이 0일 때만 전역 완료 토큰을 전진시키며 오류/skip을 성공으로
봉인하지 않는다. 시도 결과와 checkpoint 사이에 끊기면 마지막 실패 시도는 다시 호출할 수
있다. 완료된 token의 장소는 keyset 대상에서 제외하므로 완료한 결과를 반복 보강하지 않는다.

### 대안

- `scripts/backfill-place-admin-codes.py`에 `--stale-token` 옵션: 수동·호스트 실행이라 Dagster
  관측 밖이고 dirty 배선이 스크립트 책임이 된다 — 기각. 스크립트는 NULL 채우기용으로 유지한다.
- `enrich`에 "토큰 다르면 재호출"만: 확정·보정 이벤트가 없는 장소는 영원히 stale — 기각.
- `version_token` 비교: 데이터가 같은 재빌드마다 전 장소를 다시 호출한다 — geo ADR-069의
  `data_token` 동등성으로 대체.
- refresh가 bool 경로 `enrich_place_admin_codes(session, place, force=True)`를 배치 세션에서
  호출(설계 초안): HTTP 동안 transaction 보유 + `correct_place`와의 경주에 fence 없음 — 기각,
  결정 4의 isolated force 변형으로 대체(2차 리뷰).
- `kor_travel_geo_data_token`을 `ALLOWED_SETTING_KEYS`에 추가(설계 초안): 운영 settings API
  편집 표면 확대 — 기각, 직접 upsert(결정 4)로 대체(2차 리뷰).

### 결과와 한계

- 양 내부 키가 없는 첫 관측은 token과 baseline marker만 원자 저장하며 장소 재해결·dirty·
  재발행은 없다. 같은 token의 후속 baseline tick도 재해결하지 않는다. 실제 후속 token 변경은
  stale geocoded 장소를 재호출한다(장소별 commit·재개 가능·예외 비율 가드).
  기존 CURSOR-only+stale와 일반 progress 재개는 baseline 예외 밖에서 종전처럼 처리한다.
- **배포 선행**: Map T-GR-03(ADR-109; `raw_payload_hash`에서 `address.geo_data_token` 제외 +
  토큰 신뢰 규칙) prod 배포 → 그 뒤 concierge T-200 배포. 순서가 뒤집히면 Map concierge
  provider가 concierge `payload_hash`를 그대로 채택하면 실제 token 변경의 재해결·재발행으로
  concierge feature의 `row_revision`이 불필요하게 전진할 수 있다. 기준선 저장 tick은 재발행하지
  않는다. T-199 배포 1회의 전량 재발행(payload 필드
  추가)은 `docs/feature-export-api.md` 기존 규칙대로 허용된다.
- **`unresolved` 장소는 옛 코드·명칭을 유지한다**(화면·export에 그대로 나가고 `source`로만
  구분; 다음 릴리스에서 재시도). 코드를 지우지 않는 이유: 해상·섬처럼 주소 후보가 없는 좌표가
  대부분이고 옛 값이 없는 값보다 낫다. 구현자는 "unresolved면 코드 NULL"로 만들지 않는다.
- 재해결 진행 중 결과 화면 시군구 facet에 옛/새 코드가 함께 보일 수 있다(짧은 창, 자가 치유,
  배지 없음). sessionStorage의 옛 시군구 선택은 0건을 돌려줄 수 있다 — 문서화만 한다.
- `region_gate.py`의 `SIDO_ALIASES`(`backend/ktc/etl/region_gate.py:25`)는 하드코딩 표라 geo
  릴리스가 알려 주지 않는다 — 행정구역 개편 시 사람이 고친다.
- `data_token`이 없는 geo(배포 전·지문 실패)에는 아무것도 하지 않는다(안전 방향은 "바뀜"이지만
  계획 없이 종료 — 소비자가 헛도는 것을 막는다).
- `kor_travel_geo_data_token`은 운영 UI·settings API로 편집할 수 없다. 기존 progress를 남기고
  CURSOR만 명시적으로 없앤 경우는 원 재시도/재개 의미를 유지한다. CURSOR와 PROGRESS를 둘 다
  없애면 다음 tick은 새 기준선 관측이므로 전량 재해결 수단으로 취급하지 않는다.

### 열린 결정(소유자)

- refresh 주기 기본 1 h와 `errored` 비율 문턱 5%/표본 50.
- 토큰 열 "마지막 시도" 의미(채택) vs 성공/시도 두 열.
- geo 호출 인증을 `?key=` 쿼리에서 `X-KTG-API-Key` 헤더로 전환(결정 3; geo 변경 0, 두 호출처
  2줄) 승인.
- export payload `geo_data_token`의 해시 정책(결정 5): concierge `_payload_hash` 포함·Map
  `raw_payload_hash` 제외 승인(Map ADR-109와 쌍).
- reverse `NOT_FOUND`(후보 0건)에서 `regions/within-radius`를 추가로 호출해 해상·섬 장소에
  시군구만이라도 채울지(현재 동작은 fallback 없이 None, `:286-287`; 기본은 현재 동작 유지).
- `kor_travel_geo_data_token`을 `ALLOWED_SETTING_KEYS` 밖에서 직접 upsert하는 안(결정 4;
  설계 §11 초안과 다름) 승인.
- MCP replay(결정 6): T-199에서 `audit_logs.payload_json` 되쓰기 경로 부재가 확인되면 닫는다.
  있으면 복원 시 토큰 열을 NULL로 되돌려 다음 refresh 대상화.
- `region_gate.py` `SIDO_ALIASES` 등 범위 밖 drift(하드코딩 시도 표)를 백로그 항목으로 올릴지.
- `DestinationWorkspace`의 sessionStorage 시군구 선택이 facet에 없을 때 자동 해제할지(기본
  문서화만).
- Map/geo ADR 번호는 각 저장소 문서 PR 머지로 확정되며 이 문서의 참조는 그때 맞춘다.

---

## ADR-50: kor-travel-geo가 odroid로 옮겨도 concierge는 REST로만 호출한다

- 상태: accepted (T-202a/T-203 구현 계약; 운영 전환의 개별 수용은 T-202b, Track 2 배포 순서의
  **consumer URL 전환 단계** — 이하 "전환 단계"; 설계 §11.2의 9단계, geo 플립·`mv_refresh` 다음 날))
- 날짜: 2026-10-13
- 결정자: human, AI agent
- 관계: ADR-19(VWorld 우선 지오코딩), ADR-32(공개 API 키), ADR-48(공용 Dagster code location),
  ADR-49(Track 1) — geo 이전 뒤 odroid full load의 새 `data_token`으로 refresh job(1 h maintenance job,
  LAN `POST /v2/dataset/version`)이 전 장소를 재지오코딩한다(수용 기본, 설계 §14-19; dump 복원이면 0) —
  결정 5. kor-travel-docker-manager **ADR-58**(호스트 프로필 Manager·odroid 재배치 — Track 2 정본),
  kor-travel-geo **ADR-070**(geo odroid 재배치), kor-travel-map **ADR-110**, kor-travel-transport
  **ADR-014**. 교차 저장소 번호는 Track 2 설계(2026-10-13)에서 고정된 값이다.
- 용어: 이 ADR의 "Track 2 설계 §n"·"§14-n"은 **Manager ADR-58**(작성 예정; 2026-10-13 설계 최종본의 절
  번호 기준)의 해당 절을 뜻한다 — ADR-58 머지 뒤 T-202b 선행 확인 (4)에서 절 번호를 재대조한다. "fact
  base"는 그 설계의 2026-10-13 실측 기록이며 concierge에 닿는 값(odroid 준비 상태·LAN RTT·n150 디렉터리
  성격)은 이 ADR 맥락에 옮겨 적었다.

### 현재 계약과 남은 효과 검증

Concierge는 Geo를 REST로 호출하며 환경값 반영에는 해당 runtime 재생성이 필요하다.
기본 client의 connect2초/read10초는 구현·회귀 검증됐다. T-202b의 모든 운영 수용 및
실제 연결 단절의 3초 미만 효과는 별도 증거로 관리한다. 아래 배포 순서·경로·줄 번호는
최초 설계 맥락이고, 현재 운영 상태를 과거의 미확인 값으로 추정하지 않는다.
[현재 수용 경계](track-acceptance-current.md)를 따른다.

### 맥락

Track 2(Manager ADR-58)는 kor-travel-geo·weather·transport 세 tenant를 n150(`<운영 호스트>`)에서
odroid(`<geo-host>`)로 옮긴다. **concierge는 n150에 남는다**(재배치 없음, 공용 PG도 n150). 포트·URL·
컨테이너명·compose 프로젝트명은 n150과 동일하고 **호스트만** `.14 → .13`이다(geo API `12501` 불변).

concierge가 geo를 부르는 곳은 둘이다 — `POST /v2/reverse`
(`backend/ktc/etl/admin_region_service.py:264-310`)와 `POST /v2/regions/within-radius`(`:312-335`).
설계 당시 두 호출은 `httpx.AsyncClient(timeout=10.0)`을 사용했다. T-199 PR #250에서 공통
`GEO_HTTP_TIMEOUT = httpx.Timeout(10.0, connect=2.0)`으로 분리했으며 기본 client 생성 경로에 적용했다.
T-203은 일반 보강·격리 보강·refresh의 연결 실패와 상태 보존을 검증한다. 값의 자리는 다음과 같다.

- **base URL** = env `KOR_TRAVEL_GEO_V2_BASE_URL`(`backend/ktc/core/config.py:268`, 기본 `""`). 비어
  있으면 `_configured`(`admin_region_service.py:439-443`)가 거부해 행정코드 보강을 건너뛴다
  (`:109-111`, `:232-234`). **운영 값의 자리** = n150 concierge 디렉터리
  (`${KOR_TRAVEL_CONCIERGE_REPO_DIR:-../kor-travel-concierge}`; n150의 이 디렉터리는 git 저장소가 아니다
  — 2026-10-13 실측, 출처 Track 2 fact base)의 `.env`(저장소 밖) — Manager compose가 그 파일을 `env_file`(`required: false`,
  `format: raw`)로 전달한다(kor-travel-docker-manager `docker-compose.yml:1198·1262·1307·1355`, origin/main
  @094d397; 같은 블록에 geo 관련 `environment` 항목은 없다 — Manager는 값을 렌더하지 않고 파일을 전달만
  한다). **`env_file` 수신 service는 compose 정의상 넷**(api·mcp·scheduler·dagster-code-server; ui 블록에는
  `env_file`이 없다)이지만 scheduler는 `profiles: [legacy-scheduler]`(`docker-compose.yml:1287`)의
  롤백 전용(ADR-48; 기본 미기동)이고 Manager `conc` target(`config/docker-targets.yml:491-502`)의
  `services`/`runtime_services`에도 없다. 따라서 **운영에서 env_file을 실제로 읽는 runtime 컨테이너는 셋**
  (api·mcp·dagster-code-server)이며, `--profile legacy-scheduler`로 scheduler **컨테이너**를 기동한 롤백
  상태(ADR-48; DB backend 전환 자체는 `ktc.cli scheduler-backend --activate legacy`, `backend/ktc/cli.py:27`
  — 둘은 별개 축이고 "넷째"의 조건은 compose profile 기동이다)라면 scheduler가 넷째가 된다(2026-11-02 갱신:
  Manager #578이 scheduler 서비스를 지워 `env_file` 수신 service는 셋뿐이다). `env_file`은
  컨테이너 **생성 시에만** 읽히므로 값 변경은
  `restart`로는 반영되지 않고 **재생성**이 필요하다. **운영 실값은 이 문서 작성 시점에 미확인**이다(Track 2
  설계 §2.2; 비어 있음·loopback·HAProxy 공개 host 중 무엇인지 읽는 것이 T-202b 선행 확인이다).
- **API 키** = `settings_service.get_secret(session, "kor_travel_geo_v2_api_key")`(`:138-140`, `:237`).
  `system_settings` 행이 있으면 그 값, 없으면 settings 속성 `kor_travel_geo_v2_api_key`
  (`backend/ktc/services/settings_service.py:33`의 `SECRET_ENV_ATTRS` 매핑, `get_secret` `:43-53`) =
  `KOR_TRAVEL_GEO_V2_API_KEY or VWORLD_SERVICE_KEY`(`config.py:384-386`). 즉 **DB 값이 env보다 우선**
  하고, 키는 운영 admin 설정 `POST /settings`(`backend/ktc/api/routes.py:3542-3553`, allowlist
  `settings_service.py:37-39`에 `kor_travel_geo_v2_api_key` 포함)로 바꿀 수 있다. 단 그 엔드포인트는
  **비밀 키의 빈 값을 "미입력=변경 없음"으로 건너뛴다**(`routes.py:3548-3550`) — 행이 한 번 생기면 운영
  UI/API로는 비울 수 없고, env 폴백으로 돌아가려면 DB에서 행을 직접 지워야 한다
  (`DELETE FROM system_settings WHERE key = 'kor_travel_geo_v2_api_key'`; ADR-49가
  `kor_travel_geo_data_token`에 쓴 것과 같은 경로).

**오늘의 호출 경로는 추정이다**(운영 실값 미확인, 설계 §2.2). 실값이 loopback이면 두 호출은 geo의
**신뢰 peer 면제**로 통과하며 키가 대조되지 않는다(kor-travel-geo
`src/kortravelgeo/api/public_api_key.py:55-56`, geo @6dd4951; Track 2 설계 §5.6 ⑥). 실값이 비어 있으면
호출 자체가 없고(위 `_configured`), HAProxy 공개 host였다면 peer가 HAProxy addr라 면제·장애 서술이 모두
달라진다 — 아래 "오늘" 서술은 loopback 가정이다. 전환 뒤 peer는 LAN `.14`가 되어 **키가 대조된다**.
odroid geo DB의 `public_api_keys`는 **full load 기준**으로 비어 있어 VWorld 공용 키 해시 폴백만
유효하다(`public_api_key.py:65` `active_hashes or _vworld_default_key_hashes`, geo @6dd4951); n150 dump
**복원**(§14-8)이면 n150의 `public_api_keys` 행(유무 미확인)이 그대로 따라온다.

장애 의미도 바뀐다(Track 2 설계 §2.2). 오늘(loopback 가정)은 피호출자가 같은 호스트라 다운 시 커널이
RST를 즉시 돌려주지만, odroid가 꺼지거나 링크가 끊기면 SYN이 응답 없이 **timeout 10 s까지** 간다. 두
호출은 best-effort(`except Exception: return False` — 비-isolated 경로 `:256-257`, isolated 경로 `:182-183`;
docstring `:102-106`대로 격리 session 안에서 흡수)라 장소 확정은 막히지 않지만, 확정 1건당 **최대 10 s**가
블록된다(설계 §2.2).
`within-radius`는 reverse가 `status: OK`를 돌려준 뒤에만 호출되므로(`:288-304`) 전원 off·링크 단절
시나리오는 첫 reverse의 connect timeout에서 끝난다 — 20 s는 한 요청 안에서 connect 뒤 read 단계에
링크가 끊기는 중간 단절에서만 생긴다. ADR-49의 refresh job(1 h; `POST /v2/dataset/version`을 먼저
부르고 토큰이 같으면 종료, 대상은 토큰이 다른 장소만, 페이지 50)은 **run 도중** geo를 잃으면 장소마다
timeout이 쌓여 `errored` 비율 가드(ADR-49 결정 4)로 op `Failure`가 나고 — 설정 토큰은 전진하지 않고
다음 tick이 다시 본다(추가 장치 없음) — geo가 **처음부터** 다운이면 version 호출 1회 timeout으로
끝난다(장소별 대기 없음).

odroid 준비 상태(2026-10-13 03:4xZ 실측, 출처 Track 2 fact base): WSL 직접 ssh·NOPASSWD sudo·docker 그룹·
NTP 수동 동기(시계 2026)는 **완료**, timesyncd 부팅 순서 사이클 영속화(drop-in)·`docker compose`
v2/buildx 설치·방화벽·fstab bind·swapfile은 **미완**. geo는 아직 n150에서 서빙 중이다.

### 결정

1. **REST만, 재배치·코드 배선 변경 없음.** concierge 코드·compose·Dagster 배선은 geo의 호스트를
   모른다. geo 호스트 이동은 concierge에게 **env 값 하나**의 변경이다 — 운영 env
   `KOR_TRAVEL_GEO_V2_BASE_URL=http://<geo-host>:12501`(**계획값**; 전환 전까지는 현재 값 유지). 값의
   자리는 맥락의 n150 concierge 디렉터리 `.env`(Manager compose `env_file`)이며 Manager는 그 값을
   **렌더하지 않는다**(Track 2 설계 §7.2 — 외부 저장소 값은 Manager 밖; 파일을 전달만 한다). 이 값은
   운영자가 바꾸고 **env_file을 받는 concierge runtime 컨테이너(api·mcp·dagster-code-server; 맥락 참조)만
   재생성**해 반영한다 — 효과로 정의한다: `restart`는 `env_file`을 다시 읽지 않고, 공용
   `kor-travel-shared-postgres`·plane·관측 컨테이너는 건드리지 않는다(`--no-deps`). 재생성 **명령**은
   Manager 정본에 위임한다: n150은 production mode라 Manager `ensure conc [--recreate]`
   (`docs/ktdctl-ui-migration.md:597`)는 **거부된다**(`compose_service.py:3621-3637` @094d397
   `"production ensure is not permitted"`; 같은 행의 "두 지점 하드스톱" 표기) — 허용된다 해도 `conc`
   target의 `services` 합집합(`docker-targets.yml:491-497`: 공용 PG·db-init·ui 포함, `depends_on: [prom]`
   `:481` 폐포)을 `up -d --force-recreate`하므로(`compose_service.py:3714-3719`) 범위가 맞지 않는다. Manager가
   production에서 허용하는 concierge 재생성 경로는 `ktdctl compose-boundary activate-concierge --confirm`
   (`docs/docker-management.md:490-493`; 구현 `backend/src/kor_travel_docker_manager/services/
   legacy_override_retirement.py:138-143·692-726` @094d397 — `up --detach --no-deps --force-recreate`
   api·mcp·dagster-code-server·ui; lock 경로는 production이면 `:401-402`, production·canonical rehearsal
   외에는 거부 `:417-419`)이고, 대안은 n150 호스트에서 Manager compose 프로젝트에 직접 `docker compose …
   up -d --no-deps --force-recreate kor-travel-concierge-api kor-travel-concierge-mcp
   kor-travel-concierge-dagster-code-server`다. 단 `activate-concierge`는 env 반영용 일반 명령이 아니라
   **C6c 이관 명령**이다 — 재생성 전에 trusted compose 부분만 투영(`_canonical_concierge_compose_projection`
   `:700-703`)해 경계 검증(`_validate_canonical_compose_projection` `:704-711`)을 통과해야 하고 `--confirm`·
   global-mutation lock·ui 재생성이 따라온다. **어느 쪽을 전환 단계 레시피로 쓸지는 Manager ADR-58이 확정**
   한다(열린 결정). 이 ADR은 **기대값만** 적는다.
   HAProxy 공개 host는 경유하지 않는다(오늘도 LAN/loopback 직결로 추정, 뒤에도 LAN 직결; TLS·HAProxy
   의존을 더하지 않는다).
2. **키의 자리는 DB 우선이며 정책은 geo 쪽 결정을 따른다.** 키 정책(Track 2 설계 §14-21, geo ADR-070)은
   소유자 결정이다: (가) **VWorld 공용 키 폴백 유지**(추천, 변경 0 — concierge는 env가 비면 이미 VWorld
   키다 `config.py:384-386`) 또는 (나) 소비자별 발급 키. 어느 쪽이든 **`system_settings['kor_travel_geo_v2_api_key']`
   행이 있으면 그 값이 쓰이므로 env만 갱신하면 효과가 없다** — (나)면 admin 설정(`POST /settings`)으로
   갱신하고, env 폴백으로 돌아가려면 **DB 행을 직접 삭제**한다(운영 `POST /settings`는 비밀 키의 빈 값을
   건너뛴다, `routes.py:3548-3550` — 맥락 참조). (가)의 "변경 0"은 **concierge의 유효 키(DB → env →
   `VWORLD_SERVICE_KEY`)가 geo의 `_vworld_default_key_hashes`와 같은 VWorld 키**라는 전제 위에 있다.
   전환 전에 운영 DB의 그 행 유무·값과 이 전제를 확인하는 것이 선행이다(T-202b).
   all-or-nothing 함정: geo DB에 키가 **하나라도** 발급되면 VWorld 폴백이 꺼져(`public_api_key.py:65`) 모든
   소비자가 발급 키를 가져야 한다. geo 재적재 뒤에는 `public_api_keys`가 비므로 (나)면 재발급·재설정이
   따라온다(Track 2 설계 §11.4). 키 **전달 방식**(`?key=` 쿼리 → `X-KTG-API-Key` 헤더, `:275`·`:322`)은
   ADR-49 결정 3의 열린 결정이고 이 ADR은 건드리지 않는다.
3. **전환은 Track 2 배포 순서의 consumer URL 전환 단계(설계 §11.2 9단계)에서만 한다.** geo 플립(8a/8b:
   odroid full load → `mv_refresh` → 키 정책 적용) **다음 날, geo 야간 job 창 밖**에 concierge env 갱신 →
   runtime 세 컨테이너 재생성(결정 1의 경로; 명령은 Manager ADR-58 정본) → **n150 geo-api가 stop인 상태에서**
   효과 검사. 호출 주체는 **api·dagster-code-server·mcp 세 컨테이너**다 — ETL 확정·refresh job은
   code-server에서, MCP post-commit 보정은 mcp 컨테이너에서(`backend/ktc/mcp_server/tools.py:492·540·704·788`)
   돌므로 api 경로만 확인하면 나머지가 옛 값(`.14`, stop)을 보며 best-effort False로 조용히 실패하는 상태가
   통과한다. 검사는 **전파**와 **효과**로 나눈다(세 컨테이너 모두 `network_mode: host`라 odroid access log의
   peer는 전부 `.14`로 같아 **어느 컨테이너가 불렀는지 peer로는 구분할 수 없다**): (a) 전파 = 세 컨테이너
   (옛 `legacy-scheduler` profile은 2026-11-02 Manager #578에서 제거) `docker exec <ctr> printenv
   KOR_TRAVEL_GEO_V2_BASE_URL`이 전부 `http://<geo-host>:12501` + 컨테이너 ID가 재생성 전후 바뀜;
   (b) 효과 = api 발 장소 확정 1건 성공 + code-server 발 1건(ETL 확정 또는 refresh tick — 발신 주체는
   Dagster run 로그로 식별) 성공 + odroid access log에 peer `.14`·키 경로 200 기록. 재생성 범위도 효과로
   검사한다: 전후 `kor-travel-shared-postgres`·공용 Dagster daemon/webserver 컨테이너 ID
   (`docker inspect -f '{{.Id}}'`) 불변. 키 경로가 실제로 강제됨은 음성 프로브
   1건(n150에서 잘못된 키로 `POST /v2/reverse` → 4xx)으로 묶는다 — peer가 `.14`면 정의상 면제가 아니지만
   200 하나로는 "VWorld 폴백이 켜져 있다"와 "키가 대조됐다"를 구분할 수 없다. concierge 측 게이트는
   "region 1 call"(T-202b 수용 기준)이다. 전환 전에는 아무것도 바꾸지 않는다.
4. **장애 모드: best-effort는 불변, connect timeout만 분리한다(T-203).** 두 `httpx.AsyncClient(timeout=10.0)`
   (`:90`, `:254`)가 모듈 상수 `GEO_HTTP_TIMEOUT = httpx.Timeout(10.0, connect=2.0)` 하나를 쓰게 한다 —
   odroid 전원 off·링크 단절 시 호출당 대기가 2 s로 줄어 장소 확정 지연 < 3 s(Track 2 설계 §11.3 "odroid
   전원 off drill"의 concierge 기준). read timeout 10 s와 `except Exception → False`는 그대로다. 검증
   기제는 하나로 고정한다: `http_client` 주입 경로(`:88-89`, `:251-252`)는 timeout을 우회하고
   `httpx.MockTransport`(기존 테스트 패턴)는 연결 단계가 없어 SYN 무응답을 흉내낼 수 없으며 "라우팅되지
   않는 주소"는 환경 의존이므로, 단위 테스트는 **`httpx.AsyncClient`를 기록용 더블로 바꿔 두 경로가
   `http_client=None`일 때 `timeout=GEO_HTTP_TIMEOUT`을 넘기는지 + 상수의 `connect == 2.0`·`read == 10.0`**을
   단언한다(결박 층 = 클라이언트 생성; 설계 §12·§13 T-CNC-02의 "연결 거부 호스트에 2 s 안 False"와 다른
   층이다 — 설계와 달리 쓴 점). 더블이 호출되려면 두 경로의 **HTTP 앞 단계**를 통과해야 한다: isolated
   경로는 `httpx.AsyncClient`(`:90`) 앞에서 `session_factory()`로 `TravelPlace` SELECT(`:116-126`, 행이 없으면
   False)와 `get_secret`(`:138-140`)을 먼저 하므로 기존 `session_factory` fixture에 장소 1건 seed +
   `settings_service.get_secret` monkeypatch(기존 테스트 `backend/tests/test_admin_region_service.py:106-148`
   패턴)가 전제이고, 더블의 `ConnectTimeout`은 **쓰기 세션(`:155`) 전**에 `:182-183`으로 흡수된다; 비-isolated
   경로는 `get_secret(session, …)`(`:237`)용 session(또는 같은 monkeypatch) + `TravelPlace(...)` 인스턴스면 된다.
   효과 층 시험은 **권장**으로 병기한다: TEST-NET `http://192.0.2.1:12501`로 `http_client=None` 호출 → 3 s
   안 `False`(네트워크 의존이라 `slow` 마커·CI 제외) — 채택 여부는 열린 결정. 실제 SYN 무응답 효과는
   Track 2 §11.3 전원 off drill(확정 지연 < 3 s)이 운영에서 잰다. **회로차단은 두지 않는다** — concierge의
   geo 호출은 ETL 확정·post-commit·MCP 보정·refresh job뿐이고 사용자 화면을 블록하지 않으므로(PinVi
   T-PNV-02와 다르다) 단순성 우선. 작업 지시문의 "회로차단은 후속 코드 T"는 이번 문서 PR 범위 밖이라는
   뜻이고 설계(§9.1·§13; T-CNC-02는 timeout 분리뿐)에 concierge 회로차단 항목은 없다 — 필요가 실측되면
   후속 T로 올린다(소유자 결정 항목이 아니다).
5. **Track 1과의 상호작용(Track 2 설계 §9.3·§14-19).** odroid에서 소스 ZIP으로 **full load**한 geo는 새
   `data_token`을 내므로, 전환 단계에서 URL을 `.13`으로 돌리는 순간 ADR-49의 refresh job(1 h 주기; concierge는
   Map과 달리 ≤5분 센서가 아니라 maintenance job이다)이 전 geocoded 장소를 재해결하고 그 전부가 dirty가
   되어 재발행된다. **수용을 기본으로 둔다**(설계 추천 — 새 소스로 적재했으면 재지오코딩이 정확성상
   옳다; 최종은 §14-19 소유자 결정, 아래 열린 결정 참조); n150 dump **복원** 지름길(§14-8)을 택하면
   토큰이 같아 이 비용은 0이다. concierge 쪽 추가 장치는 없다.
   T-200 배포 전이면 refresh job이 없어 ADR-49 맥락대로 stale이 유지될 뿐 전환 자체는 막히지 않는다.

### 대안

- concierge도 odroid로 재배치: 기각 — Track 2 범위 밖(Map/PinVi/concierge 재배치 없음, 공용 PG n150;
  설계 §1).
- HAProxy 공개 host(`geo-api.…`) 경유: 기각 — LAN 직결 유지(오늘도 직결), 공개 TLS·HAProxy 의존 추가.
- Manager가 concierge env를 렌더: 기각 — Manager 범용성·과결박 금지(설계 §7.2; 외부 저장소 값은 Manager
  밖).
- base URL을 `system_settings`로 옮겨 운영 UI에서 전환: 기각 — settings allowlist 표면 확대(ADR-49가
  `kor_travel_geo_data_token`에서 같은 이유로 기각); env 하나로 충분.
- connect timeout과 함께 회로차단 도입: 보류(결정 4).

### 결과와 한계

- 전환 자체의 코드 변경은 0이다. 저장소 변경은 T-202a(`.env.example` 주석, 즉시)와 T-203(timeout 상수
  + 테스트)뿐이고 둘 다 전환과 독립이라 먼저 머지할 수 있다.
- 운영 env 실값·`system_settings` 행 유무는 미확인이다 — 전환 단계 전 운영자 확인(T-202b 선행 확인)이
  선행이다. 실값이 비어 있다면 전환 단계는 "전환"이 아니라 "최초 설정"이다.
- 재생성 명령은 이 저장소가 정하지 않는다(결정 1): production Manager는 `ensure`를 거부하고, 허용되는
  경로(`compose-boundary activate-concierge` 또는 호스트 직접 `--no-deps --force-recreate`)의 선택은
  Manager ADR-58이 확정한다. Track 2 설계 §11.2의 "n150 `ensure map`" 표현도 같은 전제를 공유하므로
  Manager 트랙에 피드백한다.
- LAN RTT ≈9.7 ms(2026-10-13 실측, 출처 Track 2 fact base)가 호출마다 더해진다 — 확정 흐름에서는 무시할
  수 있다.
- odroid 방화벽은 (가) 우리 포트만 제한 + 그 외 accept / (나) default-deny 어느 안(설계 §4.3·§14-28,
  소유자 결정)에서도 `12501`을 n150 addr·HAProxy addr에만 허용하므로 — concierge는 n150에서 부른다 —
  정책과 무관하게 추가 허용이 필요 없다. 다른 호스트에서 concierge를 띄우면 열어야 한다.
- 최초 설계에서는 전환 뒤 accepted 승격을 예정했다. 현재는 구현 계약을 accepted로 정산하되
  T-202b 운영 조건과 장애 drill은 각각의 증거가 있어야 완료로 표시한다.

### 열린 결정(소유자)

- 키 정책 (가) VWorld 폴백 유지 vs (나) 소비자별 발급 — Track 2 설계 §14-21(geo ADR-070)과 하나로 결정.
- 운영 DB `system_settings['kor_travel_geo_v2_api_key']` 행의 유무·값(미확인) — (가)면 행을 DB에서 직접
  삭제하거나(운영 API로는 비울 수 없다, `routes.py:3548-3550`) VWorld 키와 같게 유지, (나)면 발급 키로
  갱신.
- 전환 단계 재해결 비용 수용(full load, 결정 5의 기본) vs n150 dump 복원(§14-8/§14-19) — concierge는
  결과만 받는다.
- production 재생성 경로 확정(Manager ADR-58): `ktdctl compose-boundary activate-concierge --confirm`
  (api·mcp·dagster-code-server·ui) vs 호스트 직접 `docker compose … up -d --no-deps --force-recreate`
  세 runtime 컨테이너 — 결정 1·T-202b의 명령은 이 확정을 따른다. Manager 트랙 피드백:
  `activate-concierge`는 C6c projection 검증·`--confirm`·global-mutation lock·ui 재생성을 동반하는 **이관
  명령**(`legacy_override_retirement.py:692-726`, `docker-management.md:490-493`)이라 env 반영 용도로 쓰려면
  ADR-58이 그 전제(검증 통과 조건·lock·ui 재생성 수용)를 명시해야 하고, 아니면 호스트 직접
  `--no-deps --force-recreate` 셋이 단순하다(소유자 원칙: 단순성·과결박 금지).
- T-203의 connect 상한 2 s(설계값) 승인, 그리고 효과 층 시험(TEST-NET `192.0.2.1:12501` → 3 s 안 False,
  `slow`·CI 제외) 채택 여부(결정 4; 기본은 생성 인자 더블만).

---

## 이력·대체·보류 ADR (요약)

핵심 구조·기능과 직접 관련된 ADR만 위 본문에 full로 유지한다. 아래는 다른 ADR로 대체되었거나 보류·이력성 결정이라 한 줄 요약으로 보존한 항목이다. 번호는 사라지지 않으며 상세 맥락이 필요하면 git 이력(이전 본문)을 참조한다.

- **ADR-4**: VWorld 지도 컴포넌트 통합 및 `.env` API 키 주입 — accepted, T-013에서 `maplibre-gl + VWorld WMTS` 직접 구성으로 보강(공개 wrapper 미사용).
- **ADR-5**: YouTube API 할당량 절약용 Scraping/Caching 전략 — superseded by ADR-11(공식 YouTube Data API 우선).
- **ADR-6**: Windows 환경 Playwright E2E 파이프라인 — superseded by ADR-23(앱 구동 환경 한정), 이후 ADR-33이 기본 E2E 검증 호스트를 n150 live/Linux로 옮기고 Windows 호스트 실행은 fallback 하니스로 축소.
- **ADR-8**: 지오코딩 공급자 전략 및 `kraddr-geo` 제외 — accepted, ADR-19로 VWorld 최우선 구현 기준 보강.
- **ADR-9**: ETL 복원력 보강 원칙 — accepted, 자막 3단계 폴백·멱등·watermark·작업 상태·429 백오프(ADR-11/ADR-30이 인용·확장).
- **ADR-10**: SQLite3 우선 구현과 PostGIS 전환 유보 — superseded by ADR-12, 이후 ADR-25로 PostgreSQL/PostGIS 전환.
- **ADR-12**: SQLite + SpatiaLite 임베디드 공간 DB 채택 — superseded by ADR-25(PostgreSQL/PostGIS).
- **ADR-14**: 프론트엔드 폼·상태·UI 스택(RHF·Zod·shadcn/ui·Tailwind·TanStack Query·`maplibre-gl + VWorld WMTS`) — accepted, ADR-29에서 디자인 시스템·Tailwind v4 관점으로 보강.
- **ADR-17**: 공간 컬럼을 ORM 밖 SpatiaLite DDL로 관리하고 저장소 계층에 캡슐화 — accepted, ADR-25 PostGIS 전환 후 폐기/PostGIS helper로 대체.
- **ADR-20**: 고도화 후보(sqlite-vec/PostGIS/멀티 워커 큐) 도입 보류와 수치 트리거 — accepted, PostGIS 전환 유보 결정은 ADR-25 사용자 요청으로 supersede.
- **ADR-21**: Next.js 16 / React 19 업그레이드와 ESLint flat config 전환 — accepted, `npm audit` 0건. Tailwind v4 전환은 후속 ADR-29에서 수행.
- **ADR-27(번호 오기)**: 배포명 `kor-travel-concierge`와 Python 패키지명 `ktc` 채택 — accepted(2026-06-13), 배포명/저장소명/패키지명(`ktc.*`)·`KTC_*` env·기본 DB `kor_travel_concierge` 결정. 동일 번호의 ADR-27(포트 정책 126xx)와 번호가 겹쳐 이력으로 보존한다.

## ADR-51: UI 세션 폐기는 같은 Linux 컨테이너의 private 파일 상태로 공유한다

- 상태: 채택(2026-10-14, 단일 Linux UI의 운영 인증·공개 UI91 검증 완료)
- 날짜: 2026-10-14

로그아웃의 모듈 Map은 Next Proxy와 Route Handler 번들 사이에 공유되지 않아 원 쿠키 재사용을 거절하지 못했다. 같은 단일 Linux UI 컨테이너의 private nonce·session ID hash marker를 정본으로 사용한다. nonce는 cookie 서명 namespace를 분리하며 상태 전체를 잃으면 기존 세션을 무효화한다. 프로세스 재시작은 파일 상태를 유지한다.

각 상태 helper의 호출자 대기는 2초다. 포화 시 인증을 거절하고, 고정 bundle별 최대 32개 미완 작업 슬롯을 실제 settle까지 유지한다. 이 정책은 syscall 취소나 전체 인증 요청 2초·총 RSS 상한을 의미하지 않는다. 폐기 목록은 process Map에 누적하지 않고 만료 hour 버킷을 streaming으로 청소한다.

private 저장소의 일시적 I/O 실패·포화는 보호 요청503/Retry-After로 거절하고 cookie 삭제·로그인 redirect를 하지 않는다. invalid cookie는 기존401/로그인 redirect다. 기록 실패는 로그인/로그아웃 503이고 성공 cookie·성공 audit로 바꾸지 않는다. UI 컨테이너 교체나 nonce 재생성 시 사용자는 다시 로그인한다. 분산 replica와 nonce 보존/개별 marker 유실은 자동 복구 보장 범위가 아니며, 부분 상태 복원 시 nonce 재생성이 필요하다. 새 backend schema·provider·Dagster plane 변경 없이 UI만 반영한다.

## ADR-52: 관리자 UI와 의존성·지도 산출물을 공통 정본으로 고정한다

- 상태: 구현 후보(2026-11-11). 정식 릴리스·독립 리뷰·원격 CI·머지·배포 수용은 아직 아님.

사용자 확정 요구에 따라 shadcn/ui의 Radix 계열을 @kor-travel/ui에서 소비한다.
관리 표 7개는 모두 공통 VirtualTable을 사용하며, 검수 행의 선택·키보드와 영상 자막 확장행은
공통 rowProps·renderRowDetails 계약에 연결한다. 모바일 Select의 OS picker와 빈 문자열 값 변환만
소비자 어댑터에 남긴다. Base UI와 직접 TanStack 표 구현은 제거한다.

공유 의존성은 부모의 version-targets.json exact 값을 따르며 Tailwind/plugin 4.3.5,
ESLint 10.14.0과 React Doctor 0.9.22를 적용한다. ESLint 10의 API를 지원하는 Next plugin,
typescript-eslint, react-hooks, import-x, jsx-a11y-x로 검사한다. 호환되지 않는 구 eslint-config-next와
eslint-plugin-react는 제거한다. --legacy-peer-deps·--force를 사용하지 않는다.
Doctor CI는 --scope full --blocking warning으로 전체 소스를 검사한다. 광역 off·ignore·baseline을 쓰지 않는다.
viewport에 따른 초기 상세 이동 한 줄만 국소 근거 예외로 두며 실제 Chromium으로 양 경로를 검증한다.
별도 doctor:audit는 inline disable을 무시하고 이 한 건만 재현함을 확인했다. 감사의 임시 소스 변경 때문에
lint·타입·build·수정과 순차 실행한다.

RHF와 Zod는 수집 폼과 공통 로그인에서, Zustand는 로그인 오류·자막 확장·지도 카메라·검수 선택/편집 snapshot에서 실제 사용한다.
검수 화면은 표시 패널·도메인 workflow hook·순수 권한 판정으로 분리하며 저장소 상태는 useSyncExternalStore로 구독한다.
Pretendard Variable은 공통 tokens 경로로 제공한다. 검수 workflow·인증·세션·BFF·저장 정책은
소비자 소유 경계를 유지한다.

지도는 GitHub main 9c46c57181d433c91f7e8837c4e4396204e9b583을 기준으로 부모가
web tsconfig·공개 mapStyle·라이선스를 보완한 core1.0.1/web1.0.3을 사용한다.
키 없는 환경은 빈 sources 스타일을 공개 mapStyle prop에 넘겨 더미 키·외부 타일 요청을 없앤다. 공통 UI0.2.0/tokens0.1.1과 같은 bytes를
vendor에 복사하고 common-artifacts.json의 SHA512와 npm lock integrity를 함께 검증한다.
후보 단계의 동일 버전 재pack은 정식 릴리스 재발행이 아니며, 최종 freeze의 단일pack에 다시 정렬한다.

check:dependencies는 공통 배포물의 check-dependencies.mjs --artifacts common-artifacts.json --source src와
소비자 경계 검사를 실행한다. CI는 strict peer 설치·guard·lint·Doctor·타입·단위·build·격리 브라우저를
필수 단계로 둔다. 실패나 미실행 gate를 성공으로 기록하지 않는다. 상세 실행 결과·남은 blocker·배포
go 조건은 [이관 보고서](reports/common-unification-20261111.md)에 기록한다.

## ADR-53: claim 전 실패는 backoff 뒤 유한 재발화하고, 결정적 오류는 반복하지 않는다

- 상태: accepted
- 날짜: 2026-11-24
- 결정자: human(수집 실패 개선 지시), Claude

배경: 2026-11-23 수집 실패 감사(Map 저장소 `docs/reports/2026-11-23-collection-failure-audit.md`
§1.2·§1.3 P2)에서 concierge 14일 실패율이 16.1%였다. 1,134건 중 1,127건은 code-server fd 고갈로
run이 시작조차 못 한 launch 실패(11-14~18, Manager 쪽 수정 대상)였고, concierge 코드가 원인인
것은 다음이었다. (1) dispatch sensor가 claim 전에 끝난 run을 15초 tick마다 곧바로 다시 띄워,
11-16 웹 수집 2건이 launch 장애 한 시간 안에 4회 예산을 소진하고 영구 실패했다. (2) 유지보수 job의
DB command timeout·statement timeout·geo 연결 실패가 재시도 없이 실패로 끝났다. (3) 작업 상태 갱신의
lock timeout(55P03)이 일시 오류로 분류되지 않았고, 실패한 flush 뒤 세션 재사용 오류(PendingRollbackError)가
원인을 가려 poi_batch가 바로 실패로 종결됐다.

결정:
- claim 전 재발화는 실패 횟수에 따른 지수 backoff(기준 60초·상한 900초, equal jitter)를 지난 뒤에만 한다.
  예산은 6회(대기 합 약 15~30분)이며 소진하면 기존처럼 failed+attention=open으로 종결하고 마지막 run을 사유에 남긴다.
- claim의 결정적 오류(SQLSTATE class 22·23·42·0A)는 그 run 안에서 즉시 같은 CAS로 종결한다. 일시 오류·메모리 high-water·분류하지 못한 오류는 pending을 유지한다.
- 유지보수 job은 일시 오류만 같은 run 안에서 최대 2회 다시 시도한다. 과금 구간이 있는 수집 op는 제외한다.
- 도메인 공용 일시 분류에 lock timeout(55P03)을 추가하고, PendingRollbackError는 앞선 flush 실패로 분류한다.

결과: launch 장애가 짧으면 사용자 작업이 살아남고, 길면 약 30분 안에 마지막 run과 함께 종결된다.
일시 오류는 유한 재시도, 결정적 오류는 1회로 끝난다. launch 실패 자체(fd 고갈)는 Manager가 고친다.

## ADR-54: Dagster run 하나는 프로세스 하나이고, 할 일 없는 source scan은 run을 띄우지 않는다

- 상태: accepted
- 날짜: 2026-12-12
- 결정자: human(공유 Dagster 비용 절감 지시), Claude

배경: 2026-12-11 n150 공유 Dagster 실측. concierge location 24시간 tick은 dispatch sensor(15초) 5,316회·유지보수
sensor(30초) 2,847회·회수 sensor(60초) 1,439회였고 run은 concierge_batch 283회·concierge_source_scan 282회였다.
source scan 7일 1,973회 중 1,971회가 대상 0·후속 0이었다 — 5분마다 빈 scan run이 crawl_run 하나를 만들고 dispatch
sensor가 그것을 batch run으로 한 번 더 띄웠다(run당 enqueue→종료 p50 약 20초). 모든 job이
`multiprocess_executor(max_concurrent=1)`이라 run worker가 location을 import한 뒤 step 자식 프로세스가 같은 import를
반복했다(event 기준 step 자식 기동 약 1.3초, import CPU 약 4초). code server 이미지는 `USER concierge`라 /app 아래에
bytecode cache를 쓰지 못해 프로세스마다 앱 소스를 다시 컴파일했다(/app 소스 222개, .pyc 0개).

결정:
- 모든 job은 `kortravelcommon.dagster_runtime.executor_for`로 executor를 고른다. op에 재시도 대기(`RetryPolicy.delay`)가
  없으므로 in-process executor다.
- 유지보수 op의 일시 오류 재시도(ADR-53, 최대 2회)는 `kortravelcommon.dagster_retry.retry_in_op`으로 op 안에서
  기다린 뒤 `RetryRequested(seconds_to_wait=0)`을 올린다. executor 대기는 in-process에서 종료 요청·max_runtime·drain을
  막는다. 대기는 job 이름을 key로 한 equal jitter(기준 30초·상한 120초)다.
- 유지보수 sensor는 source scan 주기마다 `has_scan_work`(due 대상 또는 poi_batch 없는 DISCOVERED 백로그 — scan
  handler와 같은 조건)를 먼저 묻고, 없으면 run을 띄우지 않는다. 판정 실패·5초 초과는 띄우고 op가 같은 판정을 다시 한다.
- dispatch sensor 15초 → 30초(대화형 발화 지연 최대 30초), 유지보수 sensor 30초 → 60초. 회수 sensor(60초)는 Common
  `reconciliation_sensor`가 고정한다.
- `concierge_batch`와 `concierge_source_scan`을 `consolidated_job`으로 합치지 않는다. batch run은 dispatch sensor가
  claim한 crawl_run 행 하나를 실행하고(run config에 행 id·재시도·세대), source scan은 그 행을 만드는 쪽이라 같은
  주기의 독립 사슬이 아니다. 빈 scan을 띄우지 않으면 둘 다 사라진다.
- code server 이미지는 빌드에서 `kortravelcommon.build_bytecode --stdlib --source /app/backend/ktc --source /app/scheduler`
  (checked-hash)로 bytecode를 만든다.

결과: 할 일 없는 날의 run은 하루 약 566회(batch 283 + scan 282) → 0회, dispatch tick은 5,316 → 약 2,880회,
유지보수 tick은 2,847 → 약 1,440회. run마다 step 자식 프로세스 하나(기동 약 1.3초·import CPU 약 4초)가 빠진다.
대신 대화형 작업 발화가 최대 15초 늦고, step 장애(OOM)는 run worker를 함께 끝낸다(job이 op 하나라 잃는 step은 없다).

## ADR-55: 관리 세션에 공용 기준 역할을 두고 런타임 설정은 관리자 proxy 전용으로 한다

- 상태: accepted
- 날짜: 2026-12-17
- 결정자: human(공용 설정 구역·메뉴·역할 공통화 지시, Common ADR-024), Claude

배경: `GET·POST /api/v1/settings`는 `require_api_key`만 거쳐 DB·정적 admin API 키로도 provider 키를 바꿀 수 있었다.
관리 세션에는 역할이 없었고 운영 콘솔만 사용자별 `KTC_OPS_USER_ROLES`를 썼다.

결정:
- (`KTC_ADMIN_SESSION_ROLES`는 ADR-56이 계정의 권한으로 바꿨다.) 기준 역할은 Common `kortravelcommon.admin_roles`의 `viewer` ⊂ `operator` ⊂ `admin`이다. BFF 서버가
  `KTC_ADMIN_SESSION_ROLES`(쉼표 구분, 변수가 없으면 `admin`, 빈 값은 역할 없음)를 읽어 `X-KTC-Roles`로 넘기고
  브라우저가 보낸 같은 헤더는 버린다. API는 관리자 proxy 비밀을 통과한 요청에서만 이 헤더를 읽는다.
- 인증이 필요한 환경(`Settings.auth_required`)에서 헤더가 없거나 비었거나 형식이 틀리면 403이다. 로컬은 헤더가 없을 때만 admin이다.
- 관리자 proxy 요청의 기본 등급은 조회 `viewer`, 쓰기 `operator`, 삭제(`DELETE`) `admin`이다. 런타임 설정 쓰기,
  공개 API 키 발급·폐기, 심층 조사 모델 변경, 로그인 기록 조회는 `admin`이다. 로그인 경계의 `POST /admin/auth-events`는
  역할 없이 proxy 비밀만 요구하고 BFF가 브라우저 쓰기를 막는다.
- `GET·POST /api/v1/settings`는 관리자 proxy 전용이다(조회 viewer, 쓰기 admin). admin API 키 자동화는 설정을 다룰 수 없다.
- 운영 콘솔은 `KTC_OPS_USER_ROLES`와 기준 역할을 함께 만족해야 한다. 조회는 viewer, 동작은 operator, 공용 등급 3
  (`run.force_terminate`)은 admin이다.
- 화면은 `GET /api/v1/admin/me`(`{actor, roles}`)로 rail 하단 `AdminIdentity`와 설정 편집 가능 여부를 정한다.
- 감사 기록의 비밀 가림은 Common `redact_secrets`를 쓴다. 대체 문자열은 `***`에서 `[REDACTED]`로 바뀐다.

## ADR-56: 관리자 계정을 여럿 두고 권한은 계정에서 읽는다

- 상태: accepted
- 날짜: 2026-12-24
- 결정자: human(공용 로그인의 여러 계정, Common ADR-028), Claude

배경: 관리 화면의 계정이 하나라 누가 무엇을 했는지 구별할 수 없었다. Common UI 1.10.0에 여러 계정이 들어갔다.

결정:
- 계정은 관리 웹의 비밀번호 저장소(`KTC_UI_PASSWORD_DB`)에 둔다. 저장, 로그인, 계정 관리 화면은 Common 것을 그대로 쓴다.
  첫 계정은 지금의 관리자(`KTC_ADMIN_USERNAME`)이고 비밀번호가 그대로다. 웹 컨테이너를 새로 만들면 전처럼 다시 로그인한다. DB migration은 없다.
- 권한은 관리자(`admin`)와 운영자(`operator`) 둘이다. 할 수 있는 일은 ADR-55의 등급을 그대로 쓴다. 운영자는 조회, 수집, 검수, 작업
  실행을 하고, 계정, 설정, 키, 삭제, 로그인과 작업 기록 조회는 관리자만 한다.
  `POST`로 자료를 지우는 후보 일괄 삭제와 영상 제외도 관리자만 한다. 되돌리기는 검수라 운영자도 하지만, 후보로 만든 장소가
  함께 지워지는 되돌리기(ADR-40)는 관리자만 한다. 일괄 되돌리기에 그런 후보가 있으면 하나도 처리하지 않는다.
  경로만으로는 부족하므로 본문도 본다. 작업을 만드는 API는 정한 항목만 넘기고, 유료 조사는 첫 계정만 하고, 이름은 확인한 계정에서만
  가져온다.
- 작업 기록(`audit_logs`)의 payload에 요청한 계정의 이름(`actor`)을 넣는다. API가 관리자 proxy 인증을 확인한 이름만 쓴다.
- 관리자 proxy 헤더를 보낸 요청이 인증에 실패하면 거절한다. 다른 인증으로 넘어가지 않는다.
- BFF는 `X-KTC-Actor`에 로그인한 계정의 이름을, `X-KTC-Roles`에 그 계정의 권한을 넣는다. 요청마다 저장소에서 읽으므로 권한을
  바꾸거나 계정을 멈추면 다음 요청부터 적용된다. ADR-55의 `KTC_ADMIN_SESSION_ROLES`는 없앤다.
- 운영 콘솔은 `KTC_OPS_USER_ROLES`에 적지 않은 계정에 기준 역할에 맞는 역할을 준다. 운영자와 관리자는 조회, 로그, 자원, 실패 처리,
  실행 조작을 쓰고 강제 종료는 관리자만 한다. 이름을 적은 계정은 적은 역할만 쓴다. 설정이 비면 지금처럼 아무도 쓰지 못한다.
- 운영 콘솔의 동작 기록은 관리자만 모두 본다. 다른 계정은 자기 동작만 보고, 요청 기록에서 다른 계정의 이름은 비어 보인다. 실시간
  채널(WebSocket과 그것을 대신하는 조회)은 계정으로 거르지 못하므로 `action`을 내보내지 않는다. 실패를 확인한 사람의 이름은 함께
  처리하는 데 필요해 그대로 보인다.
- 심층 조사의 모델 변경과 유료 조사는 지금처럼 첫 계정(`KTC_ADMIN_USERNAME`)만 한다.

결과: 작업 기록과 로그인 기록에 사람마다 다른 이름이 남는다. 이미 열린 실시간 연결은 계정을 멈춰도 최대 15분 남는다. 이전 이미지로 되돌리면 첫 계정만 로그인되고, 더한 계정은 저장소에
남아 다시 올리면 쓸 수 있다. 계정 정보가 API의 DB에 없으므로 작업 기록은 이름으로만 계정을 가리킨다. 이름은 바꾸거나 다시 쓸 수 없다.
