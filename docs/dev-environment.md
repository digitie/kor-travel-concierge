# Linux/Docker(및 WSL2) 개발 및 평가 환경 구축 가이드

본 문서는 `kor-travel-concierge` 프로젝트의 프론트엔드, 백엔드, ETL 파이프라인을 **Linux Docker**(앱 런타임/배포 전용, ADR-23)에서 빌드·실행하고, **E2E Playwright 테스트를 n150 live/Linux 환경에서 우선 실행**(ADR-33)하기 위한 상세 절차를 다룹니다. Windows 사용자는 앱 구동과 개발 작업을 WSL2(Ubuntu) + Docker 안에서 수행합니다.

> 앱 런타임을 Windows 네이티브로 직접 띄우지 않습니다. 모든 앱 실행 명령은 Linux/WSL2 bash 기준입니다.
> 에이전트/Codex가 이 저장소에서 실행하는 명령은 `git`, `gh`, codegraph 계열 인덱싱/분석 명령까지 포함해 WSL2(Ubuntu)를 포함한 Linux bash에서만 수행합니다.
> E2E Playwright는 n150 live/Linux 환경에서 우선 실행하고, n150 접근·브라우저·환경 제약으로 불가할 때만 Windows 호스트에서 fallback 실행합니다.
> ADR-25/T-061 이후 DB는 PostgreSQL + PostGIS입니다. 신규 DB 작업은 Alembic migration과 모델을 함께 갱신합니다.

---

## 1. 사전 요구사항

### 앱 런타임/개발 (Linux 또는 WSL2)
- **Docker Engine / Docker Compose**: 기본 실행 경로(단일 호스트 Compose). Windows 사용자는 Docker Desktop의 WSL2 backend 또는 WSL2 내부 Docker Engine을 사용합니다.
- **Node.js**: v20.9 이상. Next.js 16 기준 Node.js 20.9 이상이 필요합니다. ([다운로드](https://nodejs.org/))
- **Python**: v3.14(컨테이너 밖 로컬 개발 시). Linux/WSL의 `python3 -m venv`를 사용합니다.
- **PostgreSQL + PostGIS**: 로컬 개발은 `python-kraddr-geo`가 쓰는 PostgreSQL/PostGIS 서버를 재사용하되 별도 DB `kor_travel_concierge`를 사용합니다.
- **Git**: Linux/WSL 패키지 관리자로 설치해 Linux bash에서 실행합니다.

### E2E 테스트 (n150 live/Linux 우선, Windows fallback)
- **Node.js 20.9+**: n150 live/Linux 환경에 설치합니다. Windows fallback이 필요할 때만 Windows 호스트에도 설치합니다.
- **Playwright 브라우저**: `npx playwright install`로 설치합니다(아래 9절 참조).

---

## 2. 백엔드 (FastAPI) 환경 구축 — Linux/WSL2

가장 간단한 경로는 단일 호스트 Docker Compose입니다(7절·8절 참조). 컨테이너 밖에서 백엔드만 단독으로 돌리려면 다음을 따릅니다.

1. `backend` 디렉토리로 이동하여 Python 가상환경(`.venv`)을 생성합니다:
   ```bash
   cd backend
   python3 -m venv .venv
   ```

2. 가상환경을 활성화합니다:
   ```bash
   . .venv/bin/activate
   ```

3. 필수 패키지를 설치합니다:
   ```bash
   pip install --upgrade pip
   pip install -r requirements.txt
   ```

4. `.env`에 PostgreSQL/PostGIS DSN을 지정합니다:
   ```dotenv
   DATABASE_URL=postgresql+asyncpg://addr:addr@localhost:5432/kor_travel_concierge
   ```
   실제 테스트 DB를 사용할 때는 disposable DB DSN을 `KTC_TEST_PG_DSN`에 지정합니다.

5. 개발 서버를 실행합니다:
   ```bash
   cd ..
   ./ktcctl api
   ```
   서버는 `http://localhost:12601`에서 실행되며(`ktcctl api` 기본값은 host 고정 포트 `12601`에 바인딩), API 명세(Swagger UI)는 `http://localhost:12601/docs`에서 확인할 수 있습니다(`/docs`와 `/redoc`은 `APP_ENV=local/test/e2e`에서만 열립니다. `/openapi.json`은 늘 있습니다). REST 엔드포인트는 `/api/v1` 프리픽스 아래에 있고(`/`·`/health`·`/readyz`·`/version`만 버전 없음) `X-KTC-Api-Key`나 `X-API-Key` 인증을 받습니다. DB `read` 키는 명시된 공급 GET만, DB/static `admin` header 키는 일반 운영 API까지 허용하고 `/admin/*`는 BFF proxy만 허용합니다. 로컬(`APP_ENV=local/test/e2e`)은 무인증 우회합니다(ADR-24·ADR-36).

---

## 3. RustFS 로컬 미디어 저장소

RustFS는 앱 컨테이너에 포함하지 않고 별도의 로컬 Docker 서비스로 구동합니다. ETL이 확보한 원본 동영상, 자막 파일, 전사 결과, 대표 프레임은 RustFS에 저장하고 PostgreSQL + PostGIS DB에는 객체 URI와 체크섬만 기록합니다.

권장 로컬 포트:

- S3 API: `http://127.0.0.1:12101`
- 콘솔: `http://127.0.0.1:12105`
- 공개 객체 URL 기준: `http://127.0.0.1:12101/kor-travel-concierge`

Docker Compose 내부에서 `api`, `mcp`, `scheduler` 컨테이너가 RustFS에 접근할 때는
이 repo Compose 밖의 고정 RustFS 서비스를 `http://host.docker.internal:12101`로 호출합니다.
로컬 `.env`의 `RUSTFS_ENDPOINT=http://127.0.0.1:12101`은 컨테이너 밖 Linux/WSL2에서 직접 실행하는
Python 프로세스 기준으로 유지하고, Compose 컨테이너용 `RUSTFS_DOCKER_ENDPOINT`는
`http://host.docker.internal:12101`로 둡니다. 내장 RustFS profile을 임시로 켤 때만
`RUSTFS_DOCKER_ENDPOINT=http://rustfs:9000`으로 override합니다.

`.env`에는 다음 값을 둡니다.

```dotenv
RUSTFS_ENABLED=true
RUSTFS_ENDPOINT=http://127.0.0.1:12101
RUSTFS_PUBLIC_BASE_URL=http://127.0.0.1:12101/kor-travel-concierge
RUSTFS_DOCKER_ENDPOINT=http://host.docker.internal:12101
RUSTFS_CONSOLE_URL=http://127.0.0.1:12105
RUSTFS_ACCESS_KEY=your_rustfs_access_key_here
RUSTFS_SECRET_KEY=your_rustfs_secret_key_here
RUSTFS_BUCKET_RAW_VIDEOS=kor-travel-concierge
RUSTFS_BUCKET_SUBTITLES=kor-travel-concierge
RUSTFS_BUCKET_FRAMES=kor-travel-concierge
RUSTFS_OBJECT_PREFIX=features
RUSTFS_REGION=us-east-1
RUSTFS_HEALTH_PATH=/health/live
MEDIA_RETENTION_POLICY=infinite
```

초기 버킷은 단일 `kor-travel-concierge` 버킷입니다. 원본 동영상, 자막, 전사 결과, 대표 프레임 객체는 모두 `features/` prefix 아래에 저장합니다. 객체 저장소 lifecycle 만료 정책은 설정하지 않습니다. DB에서 영상이나 장소가 제외 처리되더라도 RustFS 객체는 자동 삭제하지 않습니다.

`raw_video`, `subtitle`, `transcript`, `frame` 자산은 모두 `kor-travel-concierge` 버킷을 사용하고 객체 키 prefix로만 구분합니다. `MEDIA_RETENTION_POLICY`는 새 `media_assets.retention_policy`의 전역 기본값이며, 현재 정책에서는 행 단위 값도 `infinite`로 고정해 RustFS lifecycle 만료보다 항상 우선합니다.

상태 확인은 `/health/live` 엔드포인트로 수행합니다. `scripts/verify-docker-compose.sh`는
RustFS health 확인 후 `api` 컨테이너 안에서 `scripts/verify_rustfs.py`를 실행해 기본 버킷을 만들고 `features/healthcheck/t014-smoke.txt` 객체를 업로드·조회합니다.
무기한 보존 원칙에 따라 smoke 객체도 자동 삭제하지 않고 같은 key로 덮어씁니다.

---

## 4. 프론트엔드 (Next.js) 환경 구축 — Linux/WSL2

가장 간단한 경로는 Docker Compose(7절·8절)로 `frontend` 컨테이너를 함께 띄우는 것입니다. 컨테이너 밖에서 프론트엔드만 단독으로 개발하려면 다음을 따릅니다.

1. 프로젝트 루트에서 로컬 개발 환경용 `.env` 파일을 생성합니다:
   ```bash
   cp .env.example .env
   ```
   `.env` 파일을 편집기로 열고, 발급받은 VWorld 지도 서비스 API 키를 입력합니다:
   ```dotenv
   KTC_VWORLD_BROWSER_KEY=발급받은_VWorld_키
   ```
   이 키는 build 입력이 아니다 — frontend 서버(`next dev`·`next start`)가 실행 시 읽어 로그인한 관리자
   화면에 내려준다. 비었거나 자리표시자 그대로면 지도가 "VWorld 지도 키 없음"으로 뜨고 서버 기동 로그에
   경고가 남는다(나머지 화면은 정상). 키를 바꾸면 서버만 다시 띄운다(`docs/frontend-toolchain.md`).

2. `frontend` 디렉토리로 이동하여 Node.js 의존성 패키지를 설치합니다:
   ```bash
   cd frontend
   npm install
   ```

3. Next.js 개발 서버를 실행합니다:
   ```bash
   npm run dev
   ```
   웹 브라우저에서 `http://localhost:3000`으로 접속하여 프론트엔드 화면을 확인합니다. 브라우저는 same-origin `/api/v1`(`NEXT_PUBLIC_API_BASE_URL` 기본 빈 값)로 호출하고, Next BFF Route Handler가 이를 서버 사이드에서 `BACKEND_ORIGIN`(기본 `http://localhost:12601`)으로 프록시하므로 별도 API base를 지정할 필요가 없습니다. 인증 환경에서는 BFF가 서버 전용 admin `BACKEND_API_KEY`로 `X-API-Key`를 주입하며, 로컬(`APP_ENV=local/test/e2e`)에서는 인증이 우회됩니다(ADR-24·ADR-36).

   `CORS_ALLOW_ORIGINS`는 환경변수, `.env`, 기본값 순서로 적용됩니다. 기본값에는 Web 고정 포트 `12605`, 프론트엔드 단독 개발 포트 `3000`, E2E 포트 `13100`의 `localhost` 및 `127.0.0.1` origin을 포함합니다.

4. 정적 검증을 실행합니다:
   ```bash
   npm run lint
   npm run type-check
   npm run build
   ```
   - `npm run lint`는 Next.js 16의 `next lint` 제거에 맞춰 ESLint flat config(`eslint.config.mjs`)와 `eslint .`를 사용합니다.
   - `npm run type-check`는 clean checkout에서도 `.next/dev/types`를 만들 수 있도록 `next typegen && tsc --noEmit`을 실행합니다.
   - Next.js 16 / React 19 업그레이드 이후 `npm audit`은 0건이어야 합니다. Next 내부 `postcss` transitive 보안 항목은 root `postcss` 버전과 맞추는 npm `overrides`로 관리합니다.

---

## 5. ETL 파이프라인 작동 테스트

ETL 프로세스는 백엔드 가상환경이 활성화된 상태에서 별도 Python 명령으로 트리거하거나, Dagster 실행자(§7)가 `crawl_runs`의 pending 작업을 처리합니다. RustFS가 켜져 있으면 자막, 전사 결과, 대표 프레임, 필요 시 원본 동영상 또는 오디오가 RustFS에 저장되어야 합니다.

실제 외부 서비스를 호출하는 통합 검증에는 다음 값이 필요합니다.

| 검증 범위 | 필요한 환경 변수 |
| --- | --- |
| Docker/API/UI/MCP/RustFS smoke | 외부 API 키 불필요. RustFS는 개발 기본값 사용 가능 |
| YouTube 검색·채널·재생목록 수집 | `YOUTUBE_API_KEY` |
| Gemini POI 추출·설명 보정·Deep Research | `GEMINI_API_KEY`, `GEMINI_ENGINE_VERSION` |
| VWorld 지오코딩·역지오코딩 | `VWORLD_SERVICE_KEY` |
| Kakao 키워드 장소 검색·Naver 보조 검증 | `KAKAO_REST_API_KEY`, `NAVER_CLIENT_ID`, `NAVER_CLIENT_SECRET` |
| 브라우저 VWorld 지도 타일 | `KTC_VWORLD_BROWSER_KEY` (frontend 실행 env) |
| 실제 RustFS 계정값 검증 | `RUSTFS_ACCESS_KEY`, `RUSTFS_SECRET_KEY` |
| 대표 프레임 추출 | `FFMPEG_PATH` |

VWorld 서버 호출은 `python-vworld-api`의 `AsyncVworldClient`를 직접 사용한다. `backend/requirements.txt`는 Docker 이미지에 `git` 바이너리를 요구하지 않도록 GitHub archive commit pin을 사용하며, 로컬 패키지 변경분을 바로 검증할 때만 다음처럼 editable 설치로 덮어쓴다.

```bash
cd backend
. .venv/bin/activate
pip install -e ../../python-vworld-api
```

Kakao 보조 경로는 공식 [Local API 개발 가이드](https://developers.kakao.com/docs/ko/local/dev-guide)의 주소 검색 후 결과가 없을 때 `GET /v2/local/search/keyword.json` 키워드 장소 검색을 사용한다. 내부 wrapper 계층은 늘리지 않고, 외부 응답을 내부 후보 모델로 바꾸는 최소 변환만 유지한다.

대표 프레임 추출 runtime은 `FFMPEG_PATH` 환경변수에 지정된 실행 파일만 직접 사용합니다. Docker Compose 이미지는 apt로 설치한 `/usr/bin/ffmpeg`를 사용하며, `DOCKER_FFMPEG_PATH`를 컨테이너 내부 `FFMPEG_PATH`(`/usr/bin/ffmpeg`)로 주입합니다. 컨테이너 밖 Linux/WSL2에서 직접 실행할 때는 `apt install ffmpeg` 후 `FFMPEG_PATH`를 설치된 `ffmpeg` 경로로 지정합니다.

YouTube E2E 입력은 표시명보다 API에서 바로 처리 가능한 ID를 사용합니다.

- 채널 기준: `UC...` 형식의 YouTube channel id
- 재생목록 기준: `PL...`, `UU...` 등 playlist id

`@handle`, 채널 URL, 유튜버 표시명은 현재 파이프라인의 1차 입력이 아닙니다. 사람이 보기 좋은 이름만 알고 있다면 먼저 YouTube Studio, 채널 페이지 metadata, 또는 YouTube Data API로 `UC...` channel id를 확인한 뒤 사용합니다. 가장 안정적인 E2E 입력은 재생목록 ID이며, 채널 ID를 주면 `channels.list`로 uploads playlist를 찾아 수집합니다.

1. `.env` 환경 변수가 루트에 선언되어 있거나, `etl/` 폴더 내에 배치되어 있는지 확인합니다.
2. 가상환경이 활성화된 터미널에서 다음 스크립트를 구동합니다:
   ```bash
   ./ktcctl etl
   ```
   - 스크립트가 돌아가며 공식 YouTube Data API v3, Gemini API, VWorld 지오코딩·역지오코딩, Kakao 키워드 장소 검색, Naver 보조 검증을 거쳐 PostgreSQL + PostGIS DB에 최종 적재하는 로그를 관측할 수 있습니다.
   - RustFS 저장이 활성화된 경우 `media_assets`에 객체 URI, 체크섬, 크기, `retention_policy = infinite`가 기록되는지 확인합니다.

---

## 6. MCP 서버 로컬 테스트

MCP 서버는 웹 브라우저를 거치지 않는 AI 에이전트용 읽기/쓰기 UX입니다. 백엔드와 같은 PostgreSQL + PostGIS DB와 도메인 서비스를 공유하며, 장시간 작업은 직접 실행하지 않고 `crawl_runs.pending` 작업으로 생성합니다.

```dotenv
MCP_WRITE_ENABLED=false
MCP_TRANSPORT=stdio
```

쓰기 도구를 직접 검증할 때만 `.env`에서 `MCP_WRITE_ENABLED=true`로 바꿉니다. 기본값은 읽기 도구만 노출하는 안전 모드입니다.

로컬 Python 가상환경에서 MCP 의존성을 함께 설치합니다.

```bash
cd backend
. .venv/bin/activate
pip install -r ../mcp/requirements.txt
cd ..
python mcp/server.py
```

실제 구현 패키지는 외부 MCP SDK 패키지 이름과 충돌하지 않도록 `ktc.mcp_server`에 둡니다. `mcp/server.py`는 Docker Compose의 기존 실행 명령을 보존하는 래퍼입니다.

등록 도구는 다음과 같습니다.

| 구분 | 도구 |
| --- | --- |
| 읽기 | `get_harvest_status`, `search_existing_places`, `get_place_detail` |
| 쓰기 | `harvest_travel_destinations`, `correct_place`, `merge_places`, `trigger_deep_research`, `review_unmatched_place`, `resolve_place_candidate` |

모든 쓰기 도구는 필수 `idempotency_key`를 받습니다. 같은 멱등 키로 재호출하면 새 변경을 만들지 않고 `audit_logs`에 저장된 이전 결과를 반환합니다. 로컬 테스트에서는 쓰기 도구 호출 후 `audit_logs.actor_type = 'mcp'` 행이 기록되는지, 실제 API 키가 로그에 출력되지 않는지 함께 확인합니다.

---

## 7. 작업 실행자(Dagster) 로컬 실행

API 서버나 MCP 서버가 만든 `crawl_runs.pending` 작업은 Dagster code location `ktc.dagster.definitions`가
claim해 실행합니다(ADR-48). 옛 APScheduler 실행자(`python -m ktc.cli scheduler`, compose `scheduler` 서비스)는
2026-12-17에 지웠습니다. compose의 `dagster-code-server`는 Manager 공용 `dagster.yaml`과 shared PG가 있어야
뜨므로, 로컬에서 작업을 끝까지 돌릴 때는 아래처럼 `dagster dev`(webserver + daemon + 임시 instance)를 씁니다.

```bash
# backend 가상환경에서. webserver는 개발 전용이라 requirements에 넣지 않는다.
pip install -c backend/application-constraints.txt -r dagster/requirements.txt dagster-webserver==1.13.35
export PYTHONPATH="$PWD:$PWD/backend" APP_ENV=local
export DAGSTER_HOME="$(mktemp -d)"   # 버리는 sqlite instance. 공용 instance를 가리키지 않는다.
alembic upgrade head                  # scheduler_control 행(legacy/0)을 만든다
# 새 DB는 legacy/0이라 아무 실행자도 claim하지 않는다. 실행 중 작업이 없을 때 dagster로 전환한다.
python -m ktc.cli scheduler-backend                                   # 현재 backend/generation 확인
python -m ktc.cli scheduler-backend --activate dagster --expected-generation 0
cd backend && dagster dev -m ktc.dagster.definitions -p 12613
```

- UI(`http://127.0.0.1:12613`)에서 sensor `concierge_dispatch`·`concierge_maintenance`·`concierge_recovery`를 켭니다.
  임시 instance라 sensor 상태는 매번 꺼진 채로 시작합니다.
- 로컬 기본값은 바꾸지 않았습니다. `scheduler_control` 행이 없는 `create_all` 시험 DB는 계속 `legacy/0`으로
  읽힙니다(`read_control`). 시험이 전환 세대를 0→1로 가정하기 때문입니다.
- 실행자 설정: `SCHEDULER_ENABLED`(false면 sensor가 run을 띄우지 않음), `SCHEDULER_MEMORY_HIGH_WATER_MB`,
  `SCHEDULER_HEARTBEAT_INTERVAL_SECONDS`, `SCHEDULER_STALE_THRESHOLD_SECONDS`, `SCHEDULER_MAX_RETRIES`,
  `SOURCE_SCAN_*`, `FEATURE_EXPORT_RECONCILE_*`, `ADMIN_REGION_REFRESH_*`, `KTC_DAGSTER_*`.
  `SCHEDULER_POLL_INTERVAL_SECONDS`·`SCHEDULER_SHUTDOWN_GRACE_SECONDS`·`SCHEDULER_JOBSTORE_*`는 지웠습니다
  (`.env`에 남아 있어도 무시합니다).

검증 시 API/MCP가 직접 장시간 작업을 실행하지 않고 `job_id`만 반환하는지 확인합니다. handler 예외나
지원하지 않는 job type은 `failed` 상태와 `last_error`로 남아야 합니다. `SOURCE_SCAN_ENABLED=true`이면
`concierge_maintenance` sensor가 할 일이 있을 때만 `concierge_source_scan` run을 띄우고, handler가 due
`source_targets`를 `harvest` 또는 `video_analysis` 작업으로 바꿉니다.

시험(`backend/tests`)은 Dagster instance 없이 `tests/crawl_harness.py`의 `run_pending`(claim → `execute_run`)으로
실행 코어를 검증합니다.

---

## 8. Docker Compose 통합 검증 — Linux/WSL2

이것이 기본 실행/검증 경로입니다. Linux 또는 WSL2(Ubuntu) 안에서 Docker Engine(또는 Docker Desktop WSL backend)이 실행 중인 상태로 다음을 실행합니다.

```bash
cp .env.example .env
# 실제 API 키가 필요한 경로를 검증할 때만 .env 값을 수정합니다.
./scripts/verify-docker-compose.sh
```

`.env.example`의 `DATABASE_URL`은 Compose 컨테이너가 호스트 PostgreSQL/PostGIS에
접속할 수 있도록 `host.docker.internal:5432`를 사용합니다. 컨테이너 밖 Linux/WSL2
venv에서 백엔드를 직접 실행할 때만 `localhost:5432`로 override합니다.

`scripts/verify-docker-compose.sh`가 수행하는 일:

1. `docker compose config --quiet`로 Compose 문법과 환경 변수 해석을 확인합니다.
2. `api`, `mcp`, `scheduler`, `frontend` 이미지를 빌드합니다(`SKIP_BUILD=1`로 생략 가능).
3. `rustfs`, `api`, `mcp`, `scheduler`, `frontend`를 단일 프로젝트(`kor-travel-concierge-verify`)로 실행합니다.
4. `http://127.0.0.1:12101/health/live`, `http://127.0.0.1:12601/health`, `http://127.0.0.1:12605` 응답을 확인합니다(dev는 내부 주소 `127.0.0.1` + 고정 12xxx 포트: API `12601`→컨테이너 `8000`, Web `12605`→컨테이너 `3000`, 외부 RustFS 서비스 `12101`/`12105`). API health(`/health`)는 버전 프리픽스 없이 노출되며, 검증 컨텍스트는 무인증입니다.
5. MCP가 떠 있는지 `curl http://127.0.0.1:12602/health`로 확인합니다. 인증 없이 `{"status":"ok"}`만 답합니다. MCP endpoint는 일반 브라우저 GET이 아니라 MCP client protocol로 접근해야 합니다.
6. `api` 컨테이너 안에서 `scripts/verify_rustfs.py`를 실행해 `kor-travel-concierge` 버킷 생성과 `features/healthcheck/t014-smoke.txt` 객체 업로드·조회를 확인합니다.
7. 기본적으로 `docker compose down`으로 컨테이너를 정리합니다.

컨테이너를 계속 띄워 화면을 확인하려면 `KEEP_RUNNING=1`을 지정합니다.

```bash
KEEP_RUNNING=1 ./scripts/verify-docker-compose.sh
```

단순히 dev로 라이브로 띄우기만 하려면 `scripts/start-live.sh`를 사용합니다. 이 스크립트는 Docker CLI를 확인한 뒤 `scripts/stop-fixed-ports.sh`로 이 repo 소유 고정 host port `12601`/`12602`/`12605` 점유 여부를 점검합니다. **이미 사용 중이면(개발 또는 prod 인스턴스일 수 있음) 새 포트로 바꾸지 않고, 강제 종료할지 사용자에게 물어봅니다. 거부하면 기동을 중지하고 떠 있는 인스턴스를 그대로 둡니다.** 비대화형(CI 등)에서 묻지 않고 회수하려면 `FORCE_KILL_PORTS=1`을 지정합니다(없으면 안전 중지). 포트가 비어 있거나 사용자가 종료를 승인하면 `docker compose up -d --build`로 `api`/`mcp`/`scheduler`/`frontend`를 띄웁니다. RustFS S3 API `12101`과 콘솔 `12105`는 외부 고정 Docker 서비스가 소유하므로 회수 대상이 아닙니다(점유 정리 패턴은 `python-krtour-map`에서 차용). 기동 후 dev 접속은 **내부 주소 127.0.0.1 + 고정 12xxx 포트**: API `http://127.0.0.1:12601`, MCP `http://127.0.0.1:12602/mcp`, Web `http://127.0.0.1:12605`, RustFS S3 API `http://127.0.0.1:12101`, 콘솔 `http://127.0.0.1:12105`. (prod는 같은 12xxx 포트를 공식 도메인 + 프록시로 노출 — §11/ADR-28.)

```bash
./scripts/start-live.sh
```

이 저장소의 로컬(dev) 포트는 prod와 동일한 고정 12xxx 값입니다. `docker-compose.yml`은 `${API_HOST_PORT}`, `${MCP_HOST_PORT}`, `${FRONTEND_HOST_PORT}`를 repo 서비스 포트로 읽고, RustFS용 `${RUSTFS_HOST_PORT}`/`${RUSTFS_CONSOLE_HOST_PORT}`는 선택형 `embedded-rustfs` profile에서만 사용합니다. 일반 개발·검증·라이브 실행에서는 `.env.example`의 고정값 API `12601`, MCP `12602`, Web `12605`, 외부 RustFS `12101`/`12105`를 유지합니다. 포트가 이미 사용 중이면 새 포트로 바꾸지 않고, 강제 종료 여부를 사용자에게 물어본 뒤(거부 시 중지) 같은 포트로 다시 올립니다.

Compose에서 MCP 서버는 로컬 `stdio` 기본값과 달리 `streamable-http` transport로 실행하며,
dev 기준 `http://127.0.0.1:12602/mcp`로 접근합니다.

---

## 9. E2E 통합 테스트 (Playwright) — n150 live/Linux 우선

> **우선 경로는 n150 live/Linux입니다.** 앱 런타임/배포와 개발 작업은 Linux/WSL2 Docker로만 구동합니다(2~8절). E2E Playwright 스위트도 n150 live/Linux 환경에서 먼저 실행하고, n150 접근·브라우저 설치·네트워크·DB·계정 상태 때문에 불가능할 때만 Windows 호스트에서 fallback 실행합니다. E2E 백엔드는 `APP_ENV=e2e`로 기동하므로 API 인증(`X-API-Key`)이 우회됩니다(ADR-24).

본 프로젝트는 프론트엔드와 백엔드가 정상적으로 메시지를 교환하고 PostgreSQL/PostGIS DB 적재 및 VWorld 지도 로딩이 깨지지 않는지 Playwright E2E로 검증합니다.

1. n150 live/Linux 환경에서 `tests` 디렉토리로 이동하여 의존 모듈을 설치합니다:
   ```bash
   cd ../tests
   npm install
   ```

2. Playwright 전용 헤드리스 브라우저를 다운로드합니다:
   ```bash
   npx playwright install
   ```

3. 테스트를 실행합니다. Playwright 설정이 backend `127.0.0.1:18080`과 frontend `127.0.0.1:13100` 개발 서버를 자동으로 기동합니다:
   ```bash
   npx playwright test
   ```
   - 특정 테스트 브라우저 UI를 보면서 시각적으로 검증하고 싶다면 `--headed` 플래그를 추가합니다:
     ```bash
     npx playwright test --headed
     ```
   - 포트를 바꾸려면 `E2E_BACKEND_PORT`, `E2E_FRONTEND_PORT`, `E2E_API_BASE_URL`, `E2E_FRONTEND_URL` 환경 변수를 지정합니다.
   - E2E는 `KTC_E2E_DATABASE_URL` 또는 `KTC_TEST_PG_DSN`이 가리키는 disposable PostgreSQL/PostGIS DB를 사용합니다. 매 테스트 시작 전에 `tests/scripts/seed_e2e.py`가 장소, 검수 후보, MCP 감사 로그, RustFS 대표 프레임 메타데이터를 재시드합니다.
   - 테스트 산출물(`tests/test-results`, `tests/playwright-report`)은 Git 추적 대상이 아닙니다.

4. n150에서 실행할 수 없을 때만 Windows 호스트 fallback을 사용합니다. 이 경우 `tests` 디렉토리에서 같은 명령을 PowerShell로 실행하고, 왜 n150 실행이 불가했는지 PR이나 작업 일지에 남깁니다.

검증 범위는 다음과 같습니다.

| 시나리오 | 확인 내용 |
| --- | --- |
| 메인 화면 | VWorld 지도 fallback/렌더링, 장소 목록, 검수 큐, 운영 패널, MCP 감사 로그 |
| 수집 시작 | `POST /api/v1/harvest` 호출, `job_id`, `pending` 상태 표시 |
| Deep Research 및 검수 | Deep Research 작업 생성, 매칭 실패 후보 사용자 보정 저장, 장소 목록 반영 |
| 설정 저장 | Gemini 엔진 설정 저장 및 `/api/v1/settings` 반영 |

Browser plugin이 없는 환경에서는 일반 Playwright CLI로 검증합니다. 제품 코드에는 E2E만을 위한 별도 adapter/wrapper를 추가하지 않고, REST API와 화면의 접근성 이름을 직접 사용합니다.

---

## 10. 트러블슈팅 — Linux/WSL2/Docker

### 1. PostgreSQL/PostGIS 연결 실패
T-061 이후 앱은 `DATABASE_URL`이 가리키는 PostgreSQL/PostGIS 서버에 연결해야 합니다.
- **해결책**: `python-kraddr-geo` 로컬 DB 서버가 실행 중인지, `kor_travel_concierge` DB가 생성되어 있는지, `DATABASE_URL`의 driver·host·port·user·password·DB 이름이 ADR-25와 맞는지 확인합니다. PostGIS 함수 오류가 나면 `CREATE EXTENSION postgis` 적용 여부를 확인합니다.

### 2. Alembic migration 실패
초기 schema 또는 후속 migration이 실패하면 앱 시작 시 테이블이 없거나 PostGIS 함수가 동작하지 않을 수 있습니다.
- **해결책**: `DATABASE_URL`을 확인한 뒤 `alembic upgrade head`를 실행합니다. 권한 오류가 나면 대상 DB에 `CREATE EXTENSION postgis`를 실행할 수 있는 권한 또는 사전 설치된 PostGIS extension이 필요합니다.
- **revision 충돌 사전 점검**: `alembic heads`가 정확히 한 head만 반환해야 합니다. CI의
  `test_migration_graph.py`는 revision ID 중복과 multiple heads를 차단합니다.
- **과거 중복 0016 판별**: `alembic_version=20260713_0016`인 DB는
  `public_api_keys.scope`가 있고 candidate soft delete 3컬럼은 없어야 정상 T-175 상태입니다.
  반대(candidate 컬럼만 존재), 둘 다 존재, 둘 다 없는 상태는 자동 upgrade하지 말고 먼저 백업한 뒤
  schema fingerprint에 맞는 수동 repair와 stamp 계획을 검토합니다.
- **0017 운영 적용**: API·MCP·scheduler write를 멈추고 장기 transaction이 없는지 확인한 뒤 유한
  `lock_timeout`/`statement_timeout`으로 migration을 적용합니다. 첫 soft delete write 전에는 snapshot
  복원 또는 0016 downgrade가 가능하지만, `deleted_at IS NOT NULL` 행이 하나라도 생긴 뒤에는 구 앱이나
  0016 schema로 rollback하지 않습니다. 이때는 maintenance/read-only를 유지하고 forward-fix하거나
  명시적으로 migration 전 snapshot을 복원합니다.

### 3. Docker / WSL2 환경 문제
WSL2에서 `docker` 명령을 찾지 못하거나 컨테이너가 기동하지 못할 수 있습니다.
- **해결책**: WSL2(Ubuntu) 안에서 Docker Engine을 설치하거나 Docker Desktop의 WSL backend 통합을 활성화하고, `docker` 명령이 PATH에 잡히는지 확인합니다. 빌드 캐시나 네트워크 문제로 이미지 빌드가 실패하면 `docker compose build --no-cache`로 재시도합니다. 고정 포트가 이미 점유된 경우 점유 프로세스를 정리한 뒤 같은 포트로 다시 올립니다.

### 4. VWorld 타일 로드 실패 (403 Forbidden)
지도가 나오지 않고 회색 배경만 출력되는 현상입니다.
- **해결책**: VWorld 개발자 센터에 등록된 API 키의 사용 도메인 설정이 실제 접속 origin을 포함하는지 재차 점검하십시오. Compose 기동 시 Web은 고정 host port `http://localhost:12605`(및 필요 시 API `http://localhost:12601`)이며, 프론트엔드를 컨테이너 밖에서 단독 실행하면 `http://localhost:3000`입니다.

### 5. RustFS 헬스체크 실패
RustFS 컨테이너는 실행 중인데 앱에서 저장소 연결 실패가 발생할 수 있습니다.
- **해결책**: `RUSTFS_ENDPOINT`가 S3 API 포트(`12101`)를 가리키는지 확인하고, 브라우저 콘솔 포트(`12105`)와 혼동하지 마십시오. 사용하는 RustFS 이미지에 따라 `/health`와 `/health/live` 중 실제 200 응답을 반환하는 경로를 `RUSTFS_HEALTH_PATH`에 지정합니다.

---

## 11. 프로덕션 배포 (외부 노출, 리버스 프록시 + TLS) — ADR-28

> **dev vs prod 한눈에 보기**
> - **dev(기본)**: 별도 지시가 없으면 이 repo의 실행/스크립트는 dev를 의미합니다. 여기에서 직접
>   (`bash scripts/start-live.sh` / `docker compose up` / `./ktcctl`) 띄우고, **내부 주소 `127.0.0.1`**
>   + **고정 12xxx 포트**(API `12601`, MCP `12602`, Web `12605`, RustFS `12101`/`12105`)로 접속합니다.
> - **prod**: **`kor-travel-docker-manager`**가 도커를 올리고 **공식 도메인**을 적용합니다. prod도 **같은
>   12xxx host 포트**를 쓰되, 그 포트를 공식 도메인 + TLS 리버스 프록시로 노출합니다(포트 번호는 동일,
>   접속 주소만 다름). 앱 코드 변경 없이 **환경변수 + 프록시**로만 구성합니다.

외부에 노출하는 prod는 앱/Compose가 기존 고정 host port를 그대로 띄우고, 프록시가 공개 도메인을 Host 기반으로 그 포트에 라우팅합니다. 아래 절차는 `kor-travel-docker-manager` 없이 단독 `docker compose`로 prod 구성을 재현/검증할 때의 참고 경로이며, 실제 운영 오케스트레이션은 `kor-travel-docker-manager`가 담당합니다.

> 실제 공개 도메인과 비밀은 **외부에 노출하지 않습니다.** git에 커밋하는 파일(`.env.example`, `deploy/Caddyfile`, 문서)에는 placeholder/`{$ENV}`만 두고, 실제 값은 gitignore된 `.env`(또는 `.env.production`)에만 둡니다.

### 도메인 → 포트 매핑

| 공개 도메인(예시) | → host port | 서비스 |
| --- | --- | --- |
| `<web>` | `127.0.0.1:12605` | Next.js Web + same-origin BFF |
| `<api>` | `127.0.0.1:12601` | REST API (`/api/v1`, `X-API-Key`) |
| `<mcp>` | `127.0.0.1:12602` | MCP (streamable-http `/mcp`, SSE 버퍼링 off) |
| `<s3-api>` | `127.0.0.1:12101` | RustFS S3 API / 공개 객체(미디어) |
| `<s3-console>` | `127.0.0.1:12105` | RustFS 관리 콘솔 |

RustFS 매핑: `s3-api.<...>`=S3 API/공개 객체 URL(`RUSTFS_PUBLIC_BASE_URL`), `s3.<...>`=콘솔(`RUSTFS_CONSOLE_URL`). 백엔드 boto3 연결(`RUSTFS_DOCKER_ENDPOINT`)은 같은 호스트 내부 경로(`host.docker.internal:12101`)를 유지합니다.

### 1) prod 환경변수 준비

`.env.production`(gitignore됨)을 prod 호스트에서 `.env`로 사용하거나 직접 지정합니다. 핵심 값:

```bash
APP_ENV=production
API_AUTH_ENABLED=true
API_KEYS=<32자 이상 무작위 키>       # BFF/operator용 static admin 키. 짧거나 예시 값이면 API가 뜨지 않음
BACKEND_API_KEY=<위 API_KEYS 중 하나>  # BFF가 백엔드에 주입; API_KEYS와 동일해야 함
CORS_ALLOW_ORIGINS=https://<web>
NEXT_PUBLIC_API_BASE_URL=            # 비워 둠(same-origin BFF)
BACKEND_ORIGIN=http://api:8000       # 컨테이너 내부
FORWARDED_ALLOW_IPS=*                # TLS 종단 프록시 뒤 X-Forwarded-* 신뢰(uvicorn이 직접 읽음)
RUSTFS_PUBLIC_BASE_URL=https://<s3-api>/kor-travel-concierge
RUSTFS_CONSOLE_URL=https://<s3-console>
MCP_WRITE_ENABLED=false              # 공개 MCP는 쓰기 끄고 프록시 인증으로 보호
```

### 2) 앱 기동 (단독 Compose 참고 경로)

두 가지 중 하나로 prod env를 적용합니다. **`--env-file`만으로는 부족합니다**: `--env-file`은 `${...}`
보간 소스만 바꾸고, 컨테이너로 들어가는 비밀 키(`GEMINI_API_KEY`, `YOUTUBE_API_KEY`, `KAKAO_*`,
`VWORLD_*` 등)는 `env_file:` 디렉티브가 결정하기 때문입니다.

```bash
# (A) 가장 단순: .env.production을 .env로 복사해 사용 (env_file과 보간이 같은 파일을 봄)
cp .env.production .env && docker compose up -d --build

# (B) 복사 없이: env_file 경로를 APP_ENV_FILE로 덮어쓰고 보간 소스도 같은 파일로 지정
APP_ENV_FILE=.env.production docker compose --env-file .env.production up -d --build
```

`RUSTFS_CONSOLE_URL`/`NEXT_PUBLIC_API_BASE_URL`/`CORS_ALLOW_ORIGINS` 등은 env-driven이라 prod 값이 컨테이너에 반영됩니다.

### 3) 리버스 프록시 (Caddy, 자동 TLS)

`deploy/Caddyfile`은 도메인을 `{$ENV}`로 읽는 자동 TLS 샘플입니다. 실제 도메인은 `.env(.production)`에서 주입합니다.

```bash
# 공개 도메인 5개의 A/AAAA 레코드(동적 DNS)가 이 호스트를 가리키고 80/443이 열려 있어야 함
caddy run --config deploy/Caddyfile --envfile .env.production
# 또는 systemd 서비스로 등록해 상시 구동
```

**MCP 보안**: MCP는 앱 자체 인증이 없어 `deploy/Caddyfile`에서 `basic_auth`로 보호합니다(기본 ON).
운영 자격증명은 `caddy hash-password`로 bcrypt 해시를 만들어 `MCP_BASIC_AUTH_HASH`(+`MCP_BASIC_AUTH_USER`)로
주입합니다(`.env.production` 참고). 미설정 시 Caddyfile의 잠금 기본 해시가 적용되어 Caddy는 정상 기동하되
아무도 인증할 수 없습니다(익명 노출 방지, fail-safe). `MCP_WRITE_ENABLED=false`도 유지합니다.

### 4) 검증

- `docker compose config`로 prod env substitution을 확인합니다.
- `https://<api>/health` 200, `https://<web>` 로드, 지도/미디어 URL이 `https://<s3-api>/...`로 나오는지 확인합니다.
- 인증: 키 없이 공급 API가 401, DB read 키 header로 공급 GET이 200, 같은 키로 내부 GET·안전한 쓰기가 403인지 확인합니다. static admin header는 일반 운영 API에 사용하되 `/admin/*`는 계속 BFF proxy만 통과해야 합니다. 브라우저는 same-origin BFF가 admin 키와 proxy credential을 주입하므로 정상 동작합니다. 외부 소비자에는 static admin 키를 배포하지 않습니다.

## 12. Gemini rate limit 티어 반영 절차 (T-161/PR-05 운영 액션)

LLM 게이트웨이(`backend/ktc/etl/llm_client.py`)는 모든 Gemini 호출 전에
`gemini_rate_limiter`로 quota를 예약합니다. 한도 값(`GEMINI_RATE_RPM/TPM/RPD`)은
**계약값이 아니라 예시**이며, 실제 한도는 모델·티어·계정 상태에 따라 다릅니다.
이 항목만은 코드가 아니라 **운영자 액션**입니다.

1. **결제 티어 확인**: Google AI Studio의 rate limits 화면에서 본인 계정/키의 실제
   RPM/TPM/RPD를 확인합니다. 확인 전에는 기본값(무료 티어 예시: 10/250k/1,500)을
   올리지 않습니다 — 근거 없이 올리면 429 폭주(T-101/T-105 재발)로 이어집니다.
2. **`.env.production` 반영**: 확인한 한도를 gitignore된 `.env.production`(또는 `.env`)의
   `GEMINI_RATE_RPM/TPM/RPD`에 반영합니다(예: 유료 Tier1 gemini-2.5-flash 기준
   1,000/1,000k/10,000). 커밋 산출물(`.env.example`)에는 placeholder/예시만 둡니다.
   주의: `GEMINI_RATE_TPM`을 멀티모달 고정 가산(65,536)+텍스트 추정 여유보다 낮게 두면
   video_analysis(YouTube URL 분석)가 예약 단계에서 즉시 보류됩니다.
3. **실측 확인**: 반영 후 backend 로그의 `llm_usage provider=... prompt_tokens=...
   estimated_tokens=...` 구조화 로그로 실측 토큰 분포를 관찰합니다. 이 로그가
   추정식(`estimate_tokens`, chars//2+2048)과 멀티모달 가산의 보정 근거입니다 —
   2주 이상 쌓인 뒤 estimated 대비 실측 편차를 보고 조정합니다.
