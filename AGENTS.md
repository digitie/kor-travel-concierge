# AGENTS.md

<!-- kor-travel-common AGENTS 공통 절 시작 · 판 2026-09 · 정본 templates/AGENTS.common.md · 규약 docs/standards/agent-conventions.md §2 -->
<!-- 이 마커와 "공통 절 끝" 마커 사이는 common이 배포하는 문구이며 저장소는 바꾸지 않는다. 저장소 고유 규칙(목표·식별자·환경·도메인 DO NOT·포트·검증 명령)은 끝 마커 뒤 로컬 절에 둔다. -->

## A. 작업 원칙

### Think Before Coding

- 요청이 모호할 때는 해석을 조용히 정하지 말 것
- 중요한 가정은 숨기지 말고 드러낼 것
- 해석에 따라 구현 방향이 크게 달라지면 그 차이를 먼저 표면화할 것
- 안전하게 진행하기 어려울 정도로 혼란스러우면 추측하지 말고 확인할 것

### Simplicity First

- 요청을 완전히 해결하는 최소한의 코드만 작성할 것
- 요청되지 않은 기능을 추가하지 말 것
- 일회성 용도를 위해 추상화를 만들지 말 것
- 구체적인 필요 없이 설정 가능성이나 유연성을 늘리지 말 것
- 구현이 문제에 비해 커졌다고 느껴지면 줄일 것

### Surgical Changes

- 요청을 처리하는 데 필요한 코드만 변경할 것
- 작업이 요구하지 않으면 주변 로직까지 다시 쓰지 말 것
- 관련 없는 코드의 포맷, 이름, 스타일을 건드리지 말 것
- 사용자가 더 넓은 변경을 원한 것이 아니라면 기존 패턴을 맞출 것
- 관련 없는 문제를 발견하면 패치에 섞지 말고 따로 언급할 것

### Goal-Driven Execution

- 모호한 요청을 구체적이고 검증 가능한 결과로 바꿀 것
- 버그 수정은 재현 없이 바로 신뢰하지 말 것
- 리팩터링은 동작 보존을 전제로 전후 기대를 확인할 것
- 넓고 막연한 점검보다 목적이 분명한 검증을 선호할 것
- 완전한 검증이 불가능하면 무엇이 아직 미검증인지 밝힐 것

### Practical Bias

- 비단순 작업에서는 성급함보다 신중함을 우선할 것
- 변경 내역은 리뷰 가능한 범위와 요청 범위에 가깝게 유지할 것
- 아주 단순하고 명백한 한 줄 작업은 과하게 무겁게 다루지 말 것

## B. Ruthless Review

- 코드가 동작한다는 이유만으로 검증이 끝났다고 여기지 말 것
- 적대적 리뷰어로 세워 숨겨진 취약점과 부작용을 집요하게 찾아낼 것
- 당연하다고 믿은 가정을 의심하고 코드가 실패하는 시나리오를 찾을 것
- 숨겨진 부작용과 취약점이 소명되기 전까지는 완료로 보지 말 것

## C. 문서 언어 정책

모든 Markdown 문서, 코드 주석, docstring, 사용자에게 보이는 문자열은 한국어로 쓴다. 공식 API 필드명, 코드 식별자, 명령어, URL, 패키지명, 라이브러리·제공자 원문, 환경변수, 표준 키워드(ADR·CHANGELOG 절 제목·SemVer 라벨)처럼 그대로 보존해야 하는 값만 영어를 유지한다. 커밋 제목은 Conventional Commits 영어 type 뒤에 한국어 문장을 쓴다.

예외는 세 가지뿐이다.

1. `.claude/`, `.agents/`, `.codex/`, `.opencode/` 아래의 벤더링된 upstream agent/skill 원문(동기화 충실성을 위해 원문 유지).
2. 원 프로젝트에서 가져온 원칙 소제목(Think Before Coding 등).
3. 인용한 reference 원문 — 원문을 유지할 때는 한국어 적용 메모를 반드시 함께 둔다. `design.md`/`DESIGN.md` 본문은 한국어다.

## D. 문서 정본과 우선순위

지시가 충돌하면 다음 순서를 따른다.

1. 사용자 요청
2. 이 `AGENTS.md`(공통 절 + 로컬 절)
3. accepted ADR
4. `SKILL.md`와 `docs/architecture/` 정본
5. 선택한 상세 task(`docs/tasks/T-NNN-*.md`)
6. 그 밖의 `docs/` 문서(공통 규칙은 kor-travel-common `docs/standards/`, 환경은 `docs/dev-environment.md`)
7. 코드와 테스트
8. review·journal 등 역사 기록
9. 최소한의 되돌릴 수 있는 가정

구조적 결정은 ADR, 현재 설계는 architecture, 저장소 간 공통 규칙은 kor-travel-common의 standards, 실행 범위와 수용 기준은 task, 반복 절차는 runbook에 둔다. 같은 규범을 두 문서에 복제하지 않는다. `SKILL.md`는 작업별 문서 라우터이며 도메인 DO NOT 목록만 추가로 가질 수 있다. `CLAUDE.md`는 이 파일을 가리키는 포인터이며 이 파일과 상충하면 `CLAUDE.md`를 고친다.

## E. 문서 읽기 정책

`AGENTS.md`는 모든 작업에 적용되는 짧은 규칙의 정본이고 `docs/README.md`는 상세 문서 라우터다. 문서 전체를 선제적으로 읽지 말고 아래 단계만 따른다.

### 반드시 참조

1. 이 `AGENTS.md`
2. `docs/README.md` — 문서 분류와 정본 위치
3. `docs/resume.md` — 현재 상태, 다음 작업, 차단 조건
4. 구현 task가 정해졌다면 해당 상세 task 한 파일

task를 고르는 작업일 때만 `docs/tasks.md`를 읽는다. 이미 task가 지정됐다면 전체 backlog를 다시 읽지 않는다.

### 필요할 때만 참조

| 상황 | 먼저 읽을 문서 | 다음 문서 |
|---|---|---|
| 구조·책임·데이터 흐름 변경 | `docs/architecture/README.md` | 그 문서가 가리키는 상세 설계 한두 개 |
| branch·검증·PR·merge | `docs/runbooks/agent-workflow.md` | 실패했을 때만 `agent-failure-patterns.md` |
| 개발 환경·worktree·빌드 | `docs/dev-environment.md` | 해당 패키지의 README |
| 공통 토큰·UI·OpenAPI·버전 규칙 | kor-travel-common `docs/standards/README.md` | 해당 규칙 문서 하나 |
| 기존 결정을 변경 | `docs/adr/README.md` | 관련 ADR 본문만 |
| 문서·task·journal 유지 | `docs/runbooks/documentation-maintenance.md` | 필요한 기록 문서만 |

### 특수한 경우에만 참조

- `docs/reviews/`: 적대적 리뷰를 수행하거나 과거 finding을 추적할 때만 읽는다.
- `docs/journal.md`·`docs/archive/`: 과거 작업의 원인·명령·결과를 추적할 때만 `rg`로 검색한다.
- `docs/adr/` 전체: 구조적 결정의 이력을 감사할 때만 읽는다. 보통은 색인에서 관련 ADR 하나만 고른다.
- `docs/tasks/` 전체와 `docs/tasks-done.md`: backlog 감사나 의존성 재설계 때만 읽는다.
- 형제 저장소 원본과 kor-travel-common `docs/survey/`: 계약·근거를 검증할 때만 연다.

### 토큰 절약 규칙

- 인덱스 → 관련 상세 문서 → 필요한 절의 순서로 점진적으로 읽는다.
- `rg`로 제목·식별자·링크를 먼저 찾고, 관련 없는 긴 문서나 과거 로그를 통째로 읽지 않는다.
- 한 문서에서 답이 확인되면 단순 배경 링크를 연쇄적으로 따라가지 않는다.
- review·journal·ADR는 역사 기록이다. 현재 요구사항은 accepted ADR, architecture 정본과 열린 task에서 확인한다.
- 문서가 충돌하면 조용히 선택하지 말고 정본 우선순위와 충돌 위치를 밝힌다.

## F. 절대 하지 말 것 (공통)

1. `main`(trunk)에 직접 push하지 않는다. 모든 변경은 branch와 PR을 거친다.
2. 비밀·자격증명·`.env`·`*.local.md`·운영 호스트 주소·내부 접속정보를 커밋하지 않는다.
3. `git add -A`와 `git add .`을 사용하지 않는다. 파일을 경로별로 명시해 stage한다.
4. 실행하지 못한 gate를 통과로 표시하지 않는다. 0 test·skip을 pass로 집계하지 않으며, 명령을 적었다는 사실은 실행·성공의 증거가 아니다. 미실행은 `NOT_RUN(사유)`로 남긴다.
5. 한 사실을 두 곳에서 독립적으로 선언하지 않는다. 정본 하나를 정하고 나머지는 링크한다.

kor-travel-common 소비자 권고(SHOULD): `@main`·branch 참조로 패키지·워크플로를 설치하지 않는다(태그 또는 SHA). 패키지에서 온 `tokens.css`·컴포넌트 사본을 앱에서 고치지 않고 오버라이드 파일 또는 common PR로 해결한다. 도메인 DO NOT은 `SKILL.md` §4 로컬 목록에 둔다.

## G. 완료와 push

1. 변경 범위에 맞는 검증 계층(문서 검증 → 단위 → 빌드·타입 → e2e → 배포 스모크)만 실행하고 결과·명령·exit code를 남긴다.
2. 비단순 변경은 전문 영역이 다른 리뷰어 서브에이전트 2인의 독립 적대적 리뷰(full 또는 light)를 거치고 finding을 `FIXED`/`REJECTED_WITH_EVIDENCE`/`DEFERRED`로 disposition한 뒤 영향받은 검증을 다시 실행한다.
3. H의 기록 갱신 규칙에 따라 직접 관련된 기록만 갱신한다.
4. push 전 보안 감사: `git status`로 사용자·로컬 파일 혼입 확인 → `git diff --staged` 전체를 직접 읽기 → `api[_-]?key|secret|password|passwd|token|pbkdf2_sha256|AKIA[0-9A-Z]{16}|BEGIN [A-Z ]*PRIVATE KEY` grep → `.env.example`은 placeholder만인지 확인 → 신규 파일이 비밀 운반체가 아닌지 점검 → 인증·세션·권한을 바꿨다면 보안 리뷰를 추가로 요청.
5. PR 본문에는 task와 목적 / 통과한 gate와 정확한 명령 / 리뷰어 2인의 영역·report·disposition / 실패·미실행 검증과 남은 위험 / evidence 위치와 digest / rollback 방법을 적는다.
6. 필수 check가 있는 저장소는 CI green, 리뷰 gate, 미해결 `P0`/`P1` 없음이 확인되기 전 merge하지 않는다. CI가 없는 저장소는 로컬 gate 결과를 PR 본문에 기록하고 `docs/runbooks/branch-protection.md`에 required check가 등록될 때까지 "미적용"을 명시한다.

## H. 기록 갱신

변경과 직접 관련된 기록만 갱신한다.

- 구조적 결정이 생기면 새 ADR과 `docs/adr/README.md` 색인(다음 후보 번호 갱신).
- 현재 상태나 다음 한 작업이 바뀌면 `docs/resume.md`.
- 작업 재현 정보(명령·결과·도구 fallback·미실행 검증·소비 저장소 상태)가 필요하면 `docs/journal.md` 최상단. 기존 항목은 사실 오류 correction 외에 고치지 않는다.
- task 상태·acceptance·evidence가 바뀌면 `docs/tasks.md`와 상세 task, 완료는 `docs/tasks-done.md`.
- 사용자 가시 변경이면 `CHANGELOG.md`.

journal·resume가 220 KiB에 근접하면 `docs/archive/` 분리 규약(kor-travel-common `docs/standards/agent-conventions.md` §9)을 따른다.

## I. 개발 환경·worktree·CodeGraph 진입점

- 정본 OS·셸·경로·worktree 프로필(고정 또는 임시)은 이 저장소의 `docs/dev-environment.md`와 ADR이 선언한다. 이 절은 OS를 규정하지 않는다.
- 불변 조건: 같은 branch를 두 worktree에서 checkout하지 않는다 · trunk는 사람 전용이며 branch 이름은 `agent/<agent>-<task>`(저장소가 다른 접두를 쓰면 로컬 절이 정본) · worktree마다 CodeGraph 수명주기를 따른다(최초 `codegraph init -i`, 전환·pull·merge 뒤 `sync`, 분석 전후 `status`; 없으면 `rg`·compiler·test로 대체하고 한계를 기록) · 임시 worktree는 merge 또는 abandon 뒤 활성 프로세스·미커밋 변경을 확인하고 `git worktree remove`·`git worktree prune`으로 제거한다.
- 리뷰 기준선은 이동 가능한 branch가 아니라 commit object-only(`git show`/`git diff`) 또는 `git worktree add --detach`로 만든다.

<!-- kor-travel-common AGENTS 공통 절 끝 · 아래부터 로컬 절 -->

## 프로젝트별 적용 범위

연동 경계와 검증 위치는 [연동 문서](docs/integration-map.md)에 둔다. 작업 이력과 재개 정보는 아래 저장소별 파일과 갱신 절차를 따른다.

## 목표

`kor-travel-concierge`는 YouTube 여행 콘텐츠에서 여행지(POI) 정보를 추출·저장하고 외부에 공급하는 서비스다.

1. **수집·추출·저장**: 사용자가 지정한 키워드·플레이리스트·사용자 입력을 바탕으로 YouTube를 검색하고, 동영상·자막·동영상 정보를 확인해 여행 관련 장소 정보를 추출·저장한다. 1회 추출과 사용자가 설정한 주기의 반복 추출을 모두 지원하며, 동영상 원본도 저장한다.
2. **AI + 외부 API 보강**: 키워드 정제, 자막 정리, 자막에서의 POI 추출은 AI agent의 도움을 받고, 외부 API(지오코딩 등)로 정보를 수정·보완한다.
3. **외부 공급**: REST API를 통해 외부에서 저장된 여행 정보를 가져갈 수 있다.

## 라이선스

자체 작성 코드의 기본 라이선스는 [GPL-3.0-or-later](./LICENSE)이며 GPLv3 제7조에 따른 추가 허가는 없다. [기존 MIT 허가와 외부 고지](./THIRD_PARTY_NOTICES.md), 각 배포본의 저작권·라이선스 원문을 보존한다.

## 문서 언어 정책

이 저장소의 **모든 Markdown 문서는 한글로 작성한다**. 예외 없음. `README.md`, `CLAUDE.md`, `SKILL.md`도 본문은 한글이다.

다음 항목만 영어를 유지한다 — 한글로 옮기면 의미가 변하거나 정확성이 깨지기 때문:

- **코드 식별자**: 함수/타입/prop/이벤트/모듈 이름 (`useVWorldMap`, `TravelDestination`, `GeminiEngineSettings`, `'use client'`).
- **명령어와 경로**: `npm run dev`, `poetry run uvicorn`, `F:\dev\kor-travel-concierge\frontend`, `pytest`.
- **외부 공식 용어**: Next.js, React, FastAPI, SQLAlchemy, PostgreSQL, PostGIS, SQLite3, SpatiaLite, Alembic, RustFS, Playwright, MapLibre GL JS, WMTS, REST API, Gemini API, ETL.
- **벤더/제품명**: Google, Kakao, Naver, VWorld, YouTube, OpenAI.
- **표준 keyword**: ADR, CHANGELOG, ISO 8601 날짜, semver 라벨(`Added`/`Changed`/`Removed`/`Fixed`/`Security`).
- **shell 출력 / 로그 예시**: 그대로 캡처한 문자열은 보존.

설명 문장, 절제목, 표 column 헤더, ADR 본문, 빠른 시작 가이드, 일지 항목은 한글로 적는다. 새 문서를 만들 때 영문 초안을 두지 않는다 — 처음부터 한글로 쓴다.

## 역할

이 저장소(GitHub 저장소 이름 `kor-travel-concierge`)는 Gemini를 활용하여 YouTube의 여행 컨텐츠를 검색, 분석, 요약하고 정리하여 여행지 데이터를 구축하는 **지능형 여행 비서 애플리케이션**이다. 시스템은 다음 네 부분으로 구성된다:
1. **Next.js & React 프론트엔드**: 수집된 데이터 조회, 검색 키워드 및 유튜버 CRUD, VWorld 지도 기반 위치 매핑, Gemini Deep Research 실행 및 설정 화면.
2. **MCP 서버 UX**: AI 에이전트가 여행 데이터베이스를 조회하고 키워드/유튜버 CRUD, 보정, 병합, ETL 실행 트리거를 수행하는 읽기/쓰기 도구 표면.
3. **FastAPI & SQLAlchemy 2.0 백엔드**: PostgreSQL + PostGIS 기반으로 비동기 API 엔드포인트와 도메인 로직을 서빙하며, schema 이력은 Alembic으로 관리한다.
4. **ETL 파이프라인**: 공식 YouTube Data API v3 검색 및 업데이트 탐색 → 자막/전사/Gemini 활용 영상 정리 및 POI 추출 → 대표 프레임 추출 및 원본 동영상·자막·전사 결과·대표 프레임 RustFS 저장 → 외부 REST API 연동 주소 보정 작업 수행.

## 식별자 (혼동 방지)

| 항목 | 값 |
|------|----|
| GitHub 저장소 이름 | `kor-travel-concierge` |
| 프론트엔드 프레임워크 | Next.js (React 기반) |
| 백엔드 프레임워크 | FastAPI (Python 기반) |
| ORM / 데이터베이스 | SQLAlchemy 2.0 / PostgreSQL + PostGIS (`asyncpg`, Alembic) |
| 지도 뷰 라이브러리 | `vworld-map-web/core (GitHub 고정 wrapper)` |
| E2E 테스트 도구 | Playwright — **n150 live/Linux 환경에서 우선 실행**, 불가할 때만 Windows 호스트 fallback(앱 런타임/배포와 개발 명령은 Linux Docker/WSL 전용, ADR-33) |
| REST API 경계 | 모든 엔드포인트는 `/api/v1` 프리픽스 아래(`/health`·`/`는 버전 없음). 브라우저는 same-origin Next BFF 경유로 호출하고 BFF가 서버 전용 admin `BACKEND_API_KEY`를 주입(키 비노출), 외부 소비자는 DB `read` 키로 명시된 공급 GET만 호출, 로컬(`APP_ENV=local/test/e2e`)은 무인증 우회 (ADR-24/36) |
| LLM API | Gemini API (1.5 / 2.0 / Flash 등 설정 가능) |
| MCP UX | 읽기/쓰기 모두 가능한 MCP 서버 |
| Geocoding / Reverse Geocoding | VWorld 최우선(`python-vworld-api`의 `AsyncVworldClient` 직접 사용), Kakao Local 주소·키워드 장소 검색 보조, Naver 보조 검증 (`kraddr-geo` 지오코딩 연계 없음; ADR-25의 `python-kraddr-geo` PostgreSQL/PostGIS DB 서버 재사용은 별도) |
| YouTube 수집 | 공식 YouTube Data API v3 우선, 비공식 의존은 자막/프레임 구간으로 격리 |
| 미디어 저장소 | 별도 로컬 Docker RustFS 서비스, 원본 동영상·자막·전사 결과·대표 프레임 무기한 보존 |
| 스케줄러 | Manager 공용 Dagster code location(`ktc.dagster.definitions`, 실행 코어 `ktc.jobs`). 옛 APScheduler 실행 서비스는 2026-11-02 Manager에서, 코드는 2026-12-17에 제거했다. rollback은 이전 이미지 재활성화 |
| 프론트엔드 폼/상태 | React Hook Form / Zod / shadcn/ui / Tailwind CSS / TanStack Query |

## 개발 환경 정책

앱 런타임/배포 실행 환경은 **Linux Docker 전용**이다(ADR-23). Windows 네이티브 **앱** 실행 경로는 배제하며, Windows 호스트에서는 **WSL2(Ubuntu) 안에서 Linux/Docker로 구동**한다. 모든 신규 스크립트·명령은 bash·Linux 기준으로 작성한다. **개발·검증·리포지토리 작업 명령은 `git`, `gh`, codegraph 계열 분석 명령까지 포함해 모두 WSL2(Ubuntu)를 포함한 Linux bash에서 실행한다**(ADR-33). **E2E Playwright 테스트 하니스는 n150 live/Linux 환경에서 우선 실행하고, n150 접근·브라우저·환경 제약으로 불가할 때만 Windows 호스트에서 fallback 실행한다**.
- **Codex 명령 실행 위치 강제**: 이 저장소에서 에이전트/Codex가 실행하는 모든 작업 명령은 WSL2(Ubuntu)를 포함한 Linux bash에서 수행한다. 과거 예외였던 `git` 명령, `gh`, codegraph 계열 인덱싱/분석 명령도 Linux에서 실행한다. Windows PowerShell/cmd는 n150 Playwright가 불가능할 때의 E2E fallback에만 사용한다.
- **기본 실행**: 단일 호스트 Docker Compose(ADR-18). `docker compose up --build`로 backend(8000), frontend(3000), rustfs, mcp를 함께 띄운다. Windows 사용자는 WSL2 + Docker Engine(또는 Docker Desktop WSL backend) 안에서 같은 명령을 bash로 실행한다.
- **REST API 경계**: REST 엔드포인트는 `/api/v1` 프리픽스 아래에 있다(`/health`·`/`만 버전 없음). 브라우저는 키를 직접 다루지 않고 same-origin Next BFF(`/api/v1/*` Route Handler)로 호출하며, BFF가 서버 사이드에서 백엔드로 프록시하면서 서버 전용 admin `BACKEND_API_KEY`로 `X-API-Key`를 주입한다(키는 브라우저에 노출되지 않음). 외부 소비자는 DB `read` 키를 header로 보내며 명시된 공급 GET만 호출한다. DB/static `admin` 키는 일반 운영 API용 header에서만 허용하고 `/admin/*`는 BFF proxy 전용이다. 로컬 실행(`APP_ENV=local/test/e2e`)은 인증 코드 없이 우회한다. 외부 노출 배포는 `APP_ENV=production`과 BFF/operator용 `API_KEYS`를 설정한다(ADR-24/36).
- **Python 환경**: 컨테이너 밖 로컬 개발은 Linux/WSL에서 `python3 -m venv .venv && . .venv/bin/activate`로 Python 3.10+ 가상환경을 만들어 FastAPI, SQLAlchemy, ETL 스크립트를 구동한다. DB 연결은 PostgreSQL/PostGIS 기준이다.
- **Node.js 환경**: 저장소 .nvmrc의 Node26.13.1/npm12.0.1을 사용한다. frontend와 tests private anchor 모두 exact engines/packageManager와 engine-strict를 따른다.
- **Playwright 구동(n150 우선)**: E2E 테스트 하니스는 **n150 live/Linux 환경에서 우선 실행**한다 — `cd tests; npm install --global npm@12.0.1; npm ci --engine-strict; npx playwright install; npx playwright test`. n150 접근, 브라우저 설치, 네트워크, DB, 계정 상태 때문에 해당 검증이 불가능할 때만 Windows 호스트에서 같은 명령을 fallback으로 실행한다. 이 fallback은 테스트 하니스에 한정되며 Windows 네이티브 앱 실행 경로나 앱 런타임 코드의 `win32` 분기를 되살리지 않는다. E2E 런처 스크립트 `tests/scripts/*.mjs`의 Windows 처리도 fallback 하니스 호환성 범위에서만 유지한다.
- **FFmpeg**: 컨테이너 이미지(`Dockerfile.python`)가 apt로 `/usr/bin/ffmpeg`를 제공한다. 호스트 자동 다운로드·경로 분기는 두지 않는다.
- **RustFS 환경**: 원본 동영상, 자막, 전사 결과, 대표 프레임은 별도 로컬 Docker RustFS 서비스에 저장하고 자동 만료 정책을 두지 않는다.
- **API 키 관리**: VWorld, Gemini, YouTube, Kakao, Naver, RustFS 등 외부 API 키와 접근 키는 절대 코드에 하드코딩하지 않고 `.env` 파일로 주입하며 로그 출력 시 마스킹 처리한다.

작업 전에 반드시 다음을 읽는다:

1. `CLAUDE.md` — 정본 문서 위치
2. `SKILL.md` — 에이전트 매뉴얼 및 Linux/Docker 개발 팁
3. `docs/architecture.md` — 전체 시스템 아키텍처 및 ETL 데이터 흐름
4. `docs/decisions.md` — ADR 기록(핵심 ADR 본문 + 말미 이력·대체 요약; 최신 번호는 마지막 `## ADR-NN` 헤더가 정본)
5. `docs/resume.md` — 마지막 정리 시점의 상태와 다음 한 작업
6. 최신 일지 3건 — `python3 ../kor-travel-common/tools/fragments.py print journal` 출력부터 읽고 부족하면 `docs/journal.md` 상단에서 보충한다.
7. `docs/tasks.md` — T-NNN 백로그

## 지시 우선순위

공통 절 D를 따른다.  이 저장소의 관련 문서는 `docs/architecture.md`, `docs/decisions.md`, `docs/resume.md`, `docs/tasks.md`, `docs/journal.d/`, `docs/journal.md`이다.

## 절대 하지 말 것 (DO NOT)

1. **`main` 직접 푸시 금지** — 반드시 feature 브랜치 생성 후 작업하여 Pull Request(PR)를 작성하고 머지한다.
2. **API 키 평문 커밋 금지** — Gemini API 키, VWorld 서비스 키, YouTube API 키 등은 절대로 소스코드나 설정 파일에 평문으로 커밋하지 않는다. `.env`에 보관하며 `.gitignore`를 통해 추적을 방지한다.
3. **무분별한 YouTube API 할당량 소모 금지** — YouTube Data API v3를 공식 수집 경로로 사용하되, 검색 키워드 수와 수집 주기를 제한하고 캐싱으로 중복 호출을 막는다. 비공식 검색 크롤러는 기본 설계에 넣지 않는다.
4. **Windows 네이티브 앱 실행 경로 작성 금지** — 앱 런타임/배포 환경은 Linux Docker 전용이다(ADR-23/ADR-33). 모든 스크립트·명령은 bash·Linux 기준으로 작성하고, PowerShell(`*.ps1`)·cmd 전용 자산이나 `process.platform === 'win32'` 류의 Windows 전용 앱 분기를 새로 만들지 않는다. Windows 사용자는 WSL2(Ubuntu) 안에서 동일한 bash/Docker 명령으로 앱을 구동한다. **예외**: E2E Playwright 테스트 하니스는 n150 live/Linux 우선이며, 불가할 때만 Windows 호스트에서 fallback 실행한다. 이 예외는 테스트 하니스에 한정되며 Windows 네이티브 앱 실행 경로나 `win32` 앱 분기를 되살리지 않는다.
5. **데이터베이스 마이그레이션 누락 금지** — SQLAlchemy 2.0 스키마를 수정할 때 PostgreSQL/PostGIS schema와 Alembic migration을 함께 갱신해야 한다.
6. **RustFS 객체 자동 삭제 금지** — 원본 동영상, 자막, 전사 결과, 대표 프레임은 무기한 보존한다. DB 논리 삭제, 매칭 실패, 영상 제외 처리만으로 RustFS 객체를 삭제하지 않는다.
7. **매칭 실패 장소 자동 확정 금지** — 지오코딩 결과가 없거나 모호한 장소는 `needs_review` 후보로 남기고, 웹 UI 또는 MCP 검수 도구에서 사용자가 확정하도록 한다.
8. **PowerShell/cmd 직접 작업 금지** — 에이전트/Codex는 `git`, `gh`, codegraph, Docker, Python, Node.js, 테스트, 빌드, 파일 검색·확인 등 모든 개발 작업 명령을 WSL2(Ubuntu)를 포함한 Linux bash에서 실행한다. PowerShell/cmd 직접 실행은 n150 Playwright 검증이 불가능한 경우의 Windows E2E fallback에만 허용한다.
9. **remote 푸시 전 보안 감사 생략 금지** — `git push`(특히 PR 생성 직전) 전에 아래 **§보안 감사** 절차를 수행해, 비밀(API 키·세션 시크릿·비밀번호·prod 호스트/도메인 등)이나 `*.local.md`·`.env*`가 스테이징/커밋에 섞이지 않았는지 확인한다. 통과 전에는 푸시하지 않는다.
10. **배포 후 로그인 검증 생략 금지** — prod에 UI를 배포/재생성한 뒤에는 `GET /login` 200만 보지 말고 **로그인 POST(200 + Set-Cookie)** 와 UI 컨테이너 `${#KTC_ADMIN_PASSWORD_HASH} != 0`을 반드시 확인한다(반복적으로 깨진 항목). 절차·근본원인·복구는 `docs/deploy-runbook.local.md`(gitignore, 로컬 전용) 참조.

## prod 배포 & 보안 감사

**prod(n150) 배포 절차·접속·반복 함정의 정본은 `docs/deploy-runbook.local.md`** (gitignore된 로컬 전용, 민감정보 포함)에 있다. 배포 전 반드시 읽고, 특히 **UI 재생성 후 로그인 POST 검증**을 빼먹지 않는다. (이 런북은 커밋되지 않으므로 각 git worktree에도 같은 경로로 복사해 둔다.)

### remote 푸시 전 보안 감사 (필수 절차)

`git push` / PR 생성 직전에 아래를 수행한다(WSL bash). **하나라도 걸리면 푸시 중지** 후 원인 제거.

1. **스테이징 파일 점검**: `git diff --cached --name-only`에 `*.local.md`, `.env`(`.env.example` 제외), `.env.production`, `prod-access*`, 키/시크릿 파일이 **없어야** 한다.
2. **diff 비밀 스캔**: 커밋 대상 diff에서 일반 비밀 패턴을 검색한다(이 파일은 커밋되므로 **여기에 실제 호스트/도메인/비밀번호 같은 구체 값을 적지 않는다**).
   ```bash
   git diff --cached -U0 | grep -nEi '(api[_-]?key|secret|password|passwd|token|pbkdf2_sha256|AKIA[0-9A-Z]{16}|BEGIN [A-Z ]*PRIVATE KEY)' && echo '⛔ 의심 항목 발견 — 푸시 중지' || echo '✅ 일반 비밀 패턴 없음'
   ```
   - 매칭이 나오면 placeholder인지 실제 값인지 확인하고, 실제 값이면 제거하거나 `.local`/`.env`로 옮긴다.
   - **프로젝트별 민감 문자열**(prod 호스트 IP·도메인·SSH 사용자·관리자 비밀번호 등)은 `docs/deploy-runbook.local.md`의 "푸시 전 추가 스캔" 패턴으로도 함께 검색한다(그 값들은 런북에만 두고 커밋 파일에는 절대 적지 않는다).
3. **`.env.example`은 placeholder만** — 실제 키가 들어가지 않았는지 확인한다.
4. **신규 파일이 비밀 운반체가 아닌지** — 덤프·로그·백업(`*.log`, `docker compose config` 출력 등)이 섞이지 않았는지 확인한다.
5. 통과하면 푸시. 위 절차는 자동화/생략하지 말고 매 푸시 전에 실행한다.

## 작업 후 체크리스트

- [ ] 백엔드 파이썬 코드 스타일 및 린트 검사 통과
- [ ] 프론트엔드 TypeScript 빌드 및 타입 검사 통과
- [ ] Playwright E2E 테스트 (`npx playwright test`, **n150 live/Linux 우선, 불가 시 Windows fallback**) 통과
- [ ] [일지 규칙](docs/journal.d/README.md)에 따라 `docs/journal.d/<브랜치의 / 를 - 로>.md` 추가. 후속은 `- 다음:`에 기록한다.
- [ ] 일반 PR에서 `docs/journal.md`와 `docs/resume.md`를 직접 수정하지 않는다. 재개 문서는 접기 또는 소유자 우선순위 변경 때만 갱신한다.
- [ ] 백로그 상태가 바뀌면 `docs/tasks.md`의 해당 T-NNN 갱신
- [ ] 의사결정이 있었다면 `docs/decisions.md`에 ADR 추가
- [ ] 사용자 가시 변경이면 `CHANGELOG.md` 갱신 (배포 시)

## 검증

앱 런타임/배포 환경은 Linux Docker 전용이다. Windows 사용자는 WSL2(Ubuntu) 안에서 아래 bash 명령으로 앱·백엔드·프론트엔드를 구동·검증한다. 에이전트/Codex 실행 명령은 `git`, `gh`, codegraph를 포함해 모두 WSL2(Ubuntu)를 포함한 Linux bash에서 수행한다. **E2E Playwright는 n150 live/Linux 환경에서 우선 실행하고, 불가할 때만 Windows 호스트에서 fallback 실행한다**(ADR-33).

```bash
# --- Linux / WSL2 (앱 런타임·백엔드·프론트엔드) ---
# 단일 호스트 Docker Compose 통합 검증 (기본 실행 계약, ADR-18)
docker compose up --build       # host API 12601 / MCP 12602 / Web 12605 / RustFS 12101·12105
# 또는 smoke 검증 스크립트
bash scripts/verify-docker-compose.sh

# 백엔드 의존성 및 테스트 (컨테이너 밖 로컬 개발, Linux/WSL)
cd backend
python3 -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
pytest

# 프론트엔드 빌드 검사
cd ../frontend
npm ci
npm run build
```

```bash
# --- n150 live/Linux 환경 (E2E Playwright 우선 경로) ---
cd tests
npm install --global "$(node -p 'require("./package.json").packageManager')"
npm ci --engine-strict
npx playwright install
npx playwright test
```

```powershell
# --- Windows 호스트 fallback (n150에서 실행 불가할 때만) ---
cd tests
npm install --global "$(node -p 'require("./package.json").packageManager')"
npm ci --engine-strict
npx playwright install
npx playwright test
```
