# 변경 기록

## Unreleased

- Changed: 상태 화면에서 아직 확인하지 못한 저장소 용량은 `—`, 빈 저장소는 `0 B`로 표시한다. 용량 단위는 `KiB`·`MiB` 등으로 표기한다.
- Changed: 공용 UI 1.15.1·Common Python 1.17.0으로 올렸다. 설정과 로그 화면을 읽지 못했을 때도 요청 번호를 단추로 복사한다. API 명세의 수집 화면 다섯 경로에 503을, 주기 미리보기에 409를 적었다. 서버의 답은 그대로다.
- Changed: 공용 UI 1.14.0·Common Python 1.16.0으로 올렸다. 수집 일정 화면은 겹침 계산을 기다리지 않고 먼저 뜨고, 세는 동안에는 "계산 중"으로 적는다. 브라우저 탭의 제목이 "영역 - 페이지"가 된다. API 명세의 수집 일정 응답에 값이 늘었다. 화면과 API를 함께 올린다.
- Added: 요청이 실패하면 오류 문구 아래에 요청 번호와 복사 단추가 나온다. 이 번호로 운영 화면의 로그에서 그 요청을 찾는다.
- Fixed: Dagster 화면의 "실행 검색" 칸 테두리를 다른 입력 칸과 같은 색으로 맞췄다.
- Changed: 관리 화면이 쓰는 요청 본문(장소 보정, 후보 확정, AI 의견)과 장소 검색 응답의 좌표 이름을 `lat`/`lon`으로 바꿨다. 옛 이름을 보내면 422로 거절한다. 화면과 API를 함께 올린다. Map이 읽는 내보내기와 MCP의 이름은 그대로다.
- Added: 장소 목록과 상세, 보정과 확정의 결과, 합치기 제안, 가까운 장소 안내, 테마 장소의 응답에 `lat`/`lon`을 더했다. `latitude`/`longitude`도 같은 값으로 남는다.
- Added: API 인증 키를 `X-KTC-Api-Key` 헤더로도 받는다. `X-API-Key`는 계속 받는다. 둘을 함께 보내면 값이 같아야 하고, 다르면 키가 없을 때처럼 거절한다.
- Changed: API 문서 화면 `/docs`와 `/redoc`은 로컬 환경(`APP_ENV=local/test/e2e`)에서만 열린다. 명세 `/openapi.json`은 그대로 준다.
- Changed: 관리 화면의 가장 작은 글자가 12px이다. 직접 적던 글자 크기를 화면의 글자 단계로 옮겼다. 10·11px은 12px, 18px은 17px, 22px은 20px이 되고 12·13·15px은 그대로다. 표의 줄 간격이 조금 넓어진다.
- Changed: 후보 상세와 장소 상세의 삭제를 확인 창으로 묻는다. 먼저 초점을 받는 것은 취소다. 확인 창의 취소와 실행 단추는 크기가 같다.
- Fixed: 처리 중인 단추가 초점을 잃지 않는다. 누른 단추에 도는 표시가 나오고, 두 번 누르거나 Enter를 눌러도 요청은 한 번만 간다. 다른 일이 끝나기를 기다리는 단추는 전처럼 흐리게 막는다.
- Changed: 한글 라벨에서 넓힌 자간을 뺐고, 지도 자리의 안내는 왼쪽에 둔다.
- Fixed: 작업, 수집, 영상, POI 표를 키보드로 스크롤할 수 있고 화면 읽기 프로그램이 표의 이름을 읽는다. 스크롤해도 머리글이 남는다.
- Added: `GET /version`. 서비스 이름, 판, 소스 커밋을 돌려준다. 커밋은 이미지를 만들 때 `--build-arg KTC_GIT_COMMIT=<커밋>`으로 넣고, 넣지 않으면 null이다.
- Changed: 다른 origin에서 부른 화면이 응답의 `X-Request-ID`와 `Retry-After`를 읽을 수 있다. API 명세에 `/readyz`의 503 응답을 적었다. 동작은 그대로다.
- Fixed: 자막이 없는 긴 영상을 받아쓸 때 메모리가 영상 길이만큼 늘지 않는다. 소리를 5분쯤씩 말이 쉬는 곳에서 잘라 차례로 받아쓴다. 조각이 끝날 때마다 실행 자리를 내놓아, 긴 영상을 받아쓰는 동안에도 다른 작업의 자막 요청이 시간 초과로 실패하지 않는다.
- Changed: `WHISPER_TIMEOUT_SECONDS`는 이제 조각 하나의 한도다. 영상 하나의 한도는 새 `WHISPER_VIDEO_TIMEOUT_SECONDS`(기본 7200초)다. 작업에 남은 시간이 모자라면 새 영상을 받아쓰지 않고, 같은 조건의 다음 작업을 만들어 이어서 한다.
- Fixed: 차단, 요청 한도, 시간·메모리 초과로 자막을 얻지 못한 영상을 설명만으로 완료하지 않는다. 실패로 남겨 다시 처리할 수 있게 한다. 말이 없거나 자막이 없는 영상은 전처럼 설명에서 검수용 후보를 뽑는다.
- Fixed: 100분이 넘는 영상의 자막에서 시각이 본문에 섞여 보이던 것을 고쳤다.
- Fixed: 손가락으로 쓰는 넓은 화면의 작업 이력 표에서 상세, 다시 시작, 삭제 단추가 잘리지 않는다.
- Changed: 공용 UI 1.13.0·Common Python 1.15.0으로 올렸다. API 서버가 뜰 때 수집 목록에 쓰는 Dagster 상태를 미리 읽는다.
- Added: 운영 콘솔에 "수집 일정" 화면을 더했다. 반복 수집의 대상 수, 간격, 다음 확인 때, 최근 실행과 쓴 자원을 본다(migration 0043). 간격은 지금처럼 수집 화면에서 대상마다 바꾼다.
- Changed: 공용 UI 1.12.1·Common Python 1.14.1로 올렸다. 첫 메뉴와 화면 제목이 "결과"에서 "홈"으로 바뀌고 제목 옆에 무엇이 있는지 한 줄로 적는다. 로그인과 첫 비밀번호 화면이 메뉴와 같은 색을 쓴다. 메뉴 아이콘은 다른 관리 화면과 같다. 손가락으로 쓰는 화면에서는 단추와 입력 칸이 44px로 커진다. 좁은 화면의 검수 목록은 커진 고르기 아래에 후보 표가 보이게 높이를 늘렸다.
- Fixed: 홈 목록에서 화면 폭이 좁아도 장소 이름을 줄이지 않고 모두 보인다. 분류와 횟수는 자리가 없으면 아래 줄로 내려간다. 고르기의 처음 글자도 잘리지 않고, 고른 값이 길면 말줄임표로 줄이고 마우스를 올리면 전체를 보인다.
- Fixed: 수집 일정, 운영 개요 같은 운영 화면의 제목에 메뉴의 영역과 이름이 나온다. 전에는 영역이 "운영"으로만 보였다.
- Changed: 공용 UI 1.11.1·Common Python 1.13.1로 올렸다. 화면 의존성에 `echarts`와 `motion`이 더해졌다.
- Added: 관리자 계정을 여럿 만든다. "비밀번호·키" 화면에서 계정을 더하고, 권한(관리자, 운영자)을 바꾸고, 비밀번호를 초기화하고, 사용을 중지한다. 지금 쓰는 계정과 비밀번호가 첫 관리자 계정이다. 웹 컨테이너를 새로 만들면 전처럼 다시 로그인한다. 작업 기록에 로그인한 계정의 이름이 남는다. DB migration은 없다.
- Fixed: 계정의 권한을 받는 데 오래 걸리면 본문에 "권한을 확인하고 있습니다"를 보인다. 전에는 권한이 없는 화면과 똑같이 단추만 없었다.
- Fixed: 음성 전사가 음성 파일을 열지 못하던 것을 고쳤다. `av`를 `faster-whisper` 1.2.1이 쓸 수 있는 18.1.1로 맞췄다.
- Changed: 운영자는 조회, 수집, 검수, 작업 실행을 하고 계정, 설정, 키, 삭제(후보 일괄 삭제, 영상 제외, 장소가 지워지는 되돌리기 포함), 로그인과 작업 기록 조회는 관리자만 한다. `KTC_ADMIN_SESSION_ROLES`는 없앴다. 권한은 계정에서 읽는다. 운영자에게는 삭제 단추가 보이지 않는다. 자기 비밀번호는 누구나 바꾼다. "비밀번호·키" 화면에는 계정과 키만 보이고 AI 설정은 "설정"에만 있다.
- Changed: 운영 콘솔은 `KTC_OPS_USER_ROLES`에 이름을 적지 않은 계정도 계정의 권한만큼 쓴다. 설정이 비어 있으면 지금처럼 닫혀 있다.
- Changed: 운영 콘솔에서 관리자가 아니면 자기 동작 기록만 보고, 요청 기록에서 다른 계정의 이름은 비어 보인다. 실시간 채널은 `action`을 내보내지 않는다.
- Changed: 자막 강제 재전사의 모델은 `tiny`, `base`, `small`, `medium`만 받는다. 후보 확정 요청의 `reviewed_by`를 없앴다(전부터 쓰지 않던 값이고, 검토자는 로그인한 계정이다).
- Changed: 관리자 proxy 인증이 실패한 요청은 거절로 통일했다. 유료 심층 조사를 쓸 수 없는 계정에는 단추 대신 이유를 보인다.
- Changed: Python을 3.14로 올렸다. API, MCP, Dagster 이미지와 CI가 모두 3.14를 쓴다. API 문서의 422 기본 문구가 `Unprocessable Content`로 바뀐다. 운영 콘솔 API가 422를 낼 때 `title`도 같은 문구가 된다. 다른 응답 본문과 DB는 그대로다.
- Added: MCP에 인증 없는 `GET /health`를 더했다. 프로세스가 답하는지만 알린다.
- Changed: 공용 UI 1.10.0·Common Python 1.12.0·Dagster 1.13.35·`cryptography` 51.0.1·Node 26.15.1로 올렸다. Dagster 코드 서버는 공용 Dagster가 1.13.35 이상이어야 한다. 관리 화면에서 뒤로 가기로 열린 창을 닫을 수 있다.
- Changed: 설정 화면의 외부 API 키를 Common 공용 저장소로 옮겼다. 표가 `provider_api_keys`로 바뀐다(migration 0041, 암호문을 그대로 옮기고 옛 행은 남긴다). 화면에 값의 출처와 저장한 때와 사람이 보이고 저장한 값을 지울 수 있다. 바꾼 값은 30초 안에 API, MCP, Dagster에 닿는다. API는 `GET·PATCH /api/v1/settings/provider-keys`이고 `POST /api/v1/settings`는 키를 받지 않는다.
- Changed: `ktcctl rotate-provider-keys`와 `clear-provider-key`를 `ktcctl provider-keys rotate`와 `provider-keys clear <이름>`으로 바꿨다. `status`와 `rotate --check`를 더했다. 저장, 지우기, 교체는 감사 기록과 함께 저장되거나 함께 취소된다.
- Changed: 로그인, 로그아웃, 비밀번호 변경, 화면 진입 검사를 `@kor-travel/ui/admin-auth`로 바꿨다. 쿠키 이름과 형식은 그대로라 배포 뒤에도 로그인이 유지된다. 비밀번호를 바꾸면 그 전에 로그인한 다른 기기는 다시 로그인해야 한다. 로그인 시도 제한은 접속 주소를 기준으로 한다. 신뢰하는 프록시의 단 수는 `KTC_UI_TRUSTED_PROXY_HOPS`로 정하고, 비우면 옛 이름 `KTC_UI_TRUST_FORWARDED_IPS`를 읽는다.
- Changed: 로그인 기록의 사유를 한국어로 보인다. 로그인 기록에 입력한 아이디 원문을 남기지 않는다.
- Added: 외부에 발급하는 키마다 만료일, 1분과 하루 호출 한도, 쓸 수 있는 사이트를 정하고 설정 화면에서 사용량을 본다(migration 0042). 이미 발급한 키는 조건이 그대로이고 새로 발급할 때 1년, 1분 60회, 하루 10,000회(브라우저 지도는 1분 300회, 하루 20,000회)를 먼저 채워 둔다. 한도를 넘으면 429와 `Retry-After`로 답한다.
- Changed: 외부 키 저장과 확인을 Common `external_keys`로 바꿨다. 외부 키는 읽기 권한으로만 발급한다. 새 키는 헤더로만 받고, 사이트를 정한 키만 `?key=`로 받는다. 그 사이트의 브라우저에서 부르려면 `CORS_ALLOW_ORIGINS`에도 사이트를 넣는다. 관리 API의 키 번호는 문자열이 됐다. `PUBLIC_API_KEY_CACHE_TTL_SECONDS`는 없앴다.
- Changed: `API_KEYS`에 32자보다 짧은 값이나 예시 값이 있으면 API가 뜨지 않는다. 배포 전에 새 API 이미지에서 `python -m kortravelcommon.service_tokens API_KEYS`로 확인한다.
- Fixed: 일반 설정 저장은 감사 기록과 함께 저장되거나 함께 취소된다.
- Fixed: 작업과 수집 화면에서 목록을 자동으로 새로 읽을 때 열어 둔 확인 창과 도움말이 닫히지 않는다. 작업이 끝나면 "중지를 요청했습니다." 안내를 지운다.
- Changed: API와 MCP의 로그에서 주소에 든 키, 토큰, 검색어를 같은 규칙으로 가린다.
- Security: 설정 화면에서 저장하는 provider 키를 Common `SecretCipher`로 암호화해 저장한다(`KTC_CREDENTIAL_ENCRYPTION_KEY`, migration 0040이 기존 평문 행을 암호화). key가 없으면 키 저장이 503 `SECRET_KEY_MISSING`이고, 저장한 값을 읽지 못하면 화면에 "읽을 수 없음"으로 보이며 `.env` 키로 대신 호출하지 않는다.
- Changed: Common Python 1.8.1·UI 1.6.1·vworld-map 1.1.0으로 올렸다. 지도 로딩·실패 안내, 작업 이력 "더 보기"(불러온 수/전체), 상태 로그 목록(전체 복사)이 공용 부품으로 바뀐다. 0038 downgrade는 운영자 확정 행이 있으면 거절한다.
- Removed: 옛 APScheduler 실행기(`ktcctl scheduler`, compose `scheduler` 서비스, `scheduler/`)를 지웠다. 작업 실행은 Dagster 하나다.
- Changed: 호출 로그·재시도·provider 실패 판정·LLM 입장 제한·프로세스 슬롯·감시자·지역 판정·문서 조각 검사를 Common 구현으로 바꿨다. LLM 입장 카운터 표가 `llm_rate_state`로 바뀐다(migration 0039).
- Changed: 관리 UI 세션·BFF·감사 기록과 VWorld 지도 초기화를 Common `@kor-travel/ui`로 바꿨다. RustFS를 끄면 상태 화면에 "꺼짐"으로 표시한다. 수집 화면의 작업 상태 이름을 작업 화면과 맞췄다.

## 2026-12-14

- Fixed: 개별 아웃바운드 호출의 첫 조회가 실패하면 오류만 표시한다. 재시도가 성공하고 호출이 없을 때 빈 결과를 표시한다.
- Changed: 로그 원천별 건수와 요청 응답 정보를 표시한다. 첫 페이지로 돌아갈 때 늦게 저장된 기록이 맨 앞에 끼어들지 않으며 좁은 화면의 API 호출 표는 열 이름과 값을 세로로 보여 준다.
- Fixed: 로그 원천 버튼과 검색창의 클릭 영역을 넓히고, 검색 결과가 줄어도 입력 위치를 유지한다.
- Changed: 운영 콘솔에서 기간과 수준별로 로그를 검색하고 선택한 요청의 시간순 기록과 상세를 함께 볼 수 있다.

## 2026-12-13

- Fixed: 모바일 Dagster 카탈로그에서 긴 코드 위치 이름이 카드 안에서 줄바꿈된다.

- Added: 운영 개요에서 Concierge의 실행·대기 상태와 최근 실패 알림을 확인할 수 있다. 운영 메뉴를 데스크톱과 모바일에서 같은 순서로 표시한다.

- Fixed: 현재 메뉴에 마우스를 올려도 글자가 보이도록 수정했다. 수집 대상 이름은 한 줄로 표시하고 설정 글자 수와 지도 마커의 대비를 개선했다. Odroid의 미지원 PSI는 수집 누락에서 제외한다.

- Added: 운영 콘솔 자원 화면에서 호스트·컨테이너·Dagster 대기열·DB 상태와 지표 수집 누락을 구분해 볼 수 있다.
- Changed: 기존 /dagster 즐겨찾기는 운영 콘솔의 Dagster 화면으로 이동한다.

- Fixed: 실패 집계와 전송 결과가 동시에 갱신될 때 이벤트의 상태가 과거 값으로 돌아가는 문제와 모바일 메뉴를 닫자마자 화면을 넓히면 본문을 사용할 수 없던 문제를 수정했다.

- Added: 운영 콘솔에서 Dagster 실패를 원인별로 조회하고 설정된 Telegram 그룹으로 경보를 보낸다.

- Added: 관리자 운영 콘솔에 로그·호출·요청 타임라인과 Concierge Dagster 조회를 추가했다. `/ops/x/jobs`에서 작업 큐를 확인할 수 있다.
- Fixed: 운영 WebSocket 연결과 마지막 커서부터 재연결을 지원한다. WebSocket 연결이 불가능하면 운영 이벤트 조회로 전환한다.
- Security: 운영 API·MCP·Dagster를 제한된 DB 역할로 실행한다. 운영 콘솔 보존 삭제에는 별도 정비 역할을 쓴다.

## 2026-12-12

- Changed: Dagster code server 이미지가 `kortravelcommon.heartbeat` 래퍼 안에서 돌고, Docker HEALTHCHECK은 heartbeat 파일 신선도만 본다(점검마다 Python+grpc를 띄우지 않음). `kor-travel-common` 핀은 main이 이미 올린 py-v0.1.0.dev8 `060ee84`(dev7의 앞 컨테이너 실행·앞 부팅 파일로 escalation하지 않는 heartbeat 수정 포함)를 그대로 쓴다.
- Changed: own Compose `api` healthcheck이 점검마다 Python을 띄우지 않고 이미지의 curl을 셸 없이 부른다(2xx만 성공·redirect 실패). 주기는 30초(기동 중 5초)이고 Python 이미지에 curl이 들어간다. `api`·`frontend`는 `init: true`로 돈다.
- Changed: 주기 source scan은 수집할 대상(예약 시각이 지난 반복 수집 대상)이나 처리 못 한 영상이 있을 때만 작업을 만든다. 할 일이 없는 5분마다 '예약 스캔' 작업이 작업 목록에 쌓이지 않는다.
- Changed: 웹에서 시작한 수집이 실행되기까지 최대 30초 걸릴 수 있다(이전 15초).
- Internal: Dagster sensor는 concierge DB 연결을 tick마다 새로 맺지 않고 code server 안의 공용 pool을 쓴다. 할 일 없는 tick은 Dagster run 저장소를 묻지 않는다. 시간당 전량 feature export 대조가 기존 payload를 읽지 않는다. 쓰이지 않던 `feature_exports.payload_json` GIN 인덱스를 지우고, "최근 1회성 수집" 패널·작업 목록이 쓰는 `crawl_runs(job_type, id)` 인덱스를 더했다(migration 0032).
- Internal: Dagster job은 step 자식 프로세스 없이 run 하나가 프로세스 하나로 돈다. code server 이미지에 앱 소스 bytecode를 미리 만든다. kor-travel-common py 0.1.0.dev5.

## 2026-11-26

- Fixed: 작업·검수 화면을 새로 열 때 간헐적으로 React hydration 오류(#418)가 나던 것을 고쳤다(T-212의 요청 시점 렌더링 회귀).
- Changed: 브라우저 지도용 VWorld 키를 이미지 build가 아니라 UI 서버 실행 시 `KTC_VWORLD_BROWSER_KEY`에서 읽는다. 키를 넣거나 바꿀 때 재빌드가 필요 없다(own Compose는 frontend 컨테이너만, 운영 Manager는 `activate-concierge`로 Concierge 네 runtime을 다시 만든다). 키는 로그인한 관리자 화면에만 내려간다.
- Removed: `NEXT_PUBLIC_VWORLD_SERVICE_KEY` build arg와 빈 키 빌드 실패 가드(`KTC_ALLOW_KEYLESS_MAP_BUILD`). frontend 이미지는 키 없이 빌드한다.
- Security: `/place/x.png`처럼 관리자 동적 경로에 정적 파일 확장자를 붙이면 로그인 없이 관리자 화면 껍데기가 열리던 우회를 막았다(데이터는 원래 따로 인증했다).
- 키가 비었거나 형식이 이상하면 지도는 전처럼 "VWorld 지도 키 없음"으로 뜨고, UI 서버 기동 로그에 경고가 한 줄 남는다(값은 출력하지 않는다).

## 2026-11-25

- 운영 UI 지도가 다시 VWorld 타일로 뜬다(11-20 이후 이미지가 지도 키 없이 빌드돼 "VWorld 지도 키 없음"이 떴다).
- frontend Docker 이미지는 VWorld 지도 키가 비었거나 자리표시자 그대로면 빌드가 실패한다. 키 없이 빌드할 때는 `KTC_ALLOW_KEYLESS_MAP_BUILD=1`을 명시한다.
- 장소 상세 모달과 검수 단축키 도움말 등 버튼으로 여는 대화상자를 닫으면 focus가 연 버튼으로 돌아온다. 이전에는 키보드 focus가 페이지 맨 앞으로 빠졌다.

## 2026-10-27

- 공통 로그인 폼을 `@kor-travel/ui` `0.1.0-dev.9`로 올렸다. dev.9는 hydration 준비 전 입력과 로그인 버튼을 잠그지만
  Concierge `/login`은 폼을 브라우저에서만 그리므로 사용자가 체감하는 변화는 없다.
- dev.9 의존에 맞춰 UI 기본 부품의 `@base-ui/react`를 1.8.0, 아이콘 `lucide-react`를 1.41.0으로 올렸다.
- 공통 Python 패키지를 최신 정본으로 올렸다. 사용하는 API가 하위 호환이라 동작 변화는 없다.

## 2026-10-19 문서 정산

- 이미 배포된 시도 토큰·헤더 인증·재해결 job·공급 토큰 계약을 현재형으로 기록했다. 공개 settings에 내부 진행 키를 추가하지 않는다.
- 운영 변경 토큰 전량·자동 실행은 별도 미검증이며 이번 문서 PR은 새 제품 배포가 아니다.


## 2026-10-14

- 로그아웃 폐기 상태를 같은 Linux UI 컨테이너의 인증 번들 사이에 공유하여 원 cookie 재사용을 거절한다.
- 인증 상태 I/O를 유한 입장 상한과 호출자 deadline으로 격리하고 일시 장애는503으로 구분해 유효 세션을 유지한다. 첫 반영·컨테이너 교체 시 다시 로그인이 필요하다.

## 2026-10-08

- 운영 UI E2E를 90개로 확대하고 재실행 가이드를 추가했다. 메뉴 저장 상태 복원의 hydration 오류, 수집 폼 오류 처리, 손상된 Dagster 응답의 상태 오염, 좁은 화면 설정 넘침과 결과 목록 선택의 문서 스크롤을 보강했다.

- 지도 준비가 15초 이상 지연되면 안내와 수동 재시도를 제공한다. WebGL 초기화 실패도 지도만 다시 시도할 수 있으며 장소 목록·선택을 보존한다. GPU 검사 자원 해제를 확인할 수 없으면 추가 지도 생성을 막고 새로고침/다른 브라우저를 안내한다.

## 2026-10-06

- 공용 Dagster code location과 domain 소유권·세대 migration을 추가했다. worker 중단/timeout은 유한 복구하고 provider 실패·명시 취소는 자동 부활하지 않는다.
- API/MCP에서 SDK를 분리하고 provider 합산 메모리 예약·guardian hard kill 회수를 보강했다.
- Common 로그인·메뉴·Dagster 대시보드를 적용했다. 운영 전환은 drain 후 별도 수행한다.

## 2026-10-03

### Changed

- DB 초기화·예약 등록의 일시 장애를 백오프로 복구하고, 작업 DB 오류는 최대 횟수 내에서
  새 세션으로 재시도한다. 영구 오류와 사용자 중지는 자동 재시도에서 제외한다.

- 스케줄러 종료 요청 시 진행 중 작업을 정리하고 다음 기동의 대기열로 되돌린다.
- 자막·Whisper 처리의 동시성·메모리·실행 시간을 제한하고 취소 시 자식 프로세스를 회수한다.
- 자원이 부족하면 새 작업을 보류하고, 종료된 LLM 작업의 추가 API 재시도를 중단한다.

### Fixed

- 호스트 지연 뒤 내부 예약 점검이 건너뛰는 문제와 실행 잠금 연결의 반환·해제 문제를 수정했다.

- DB 연결이 끊긴 뒤 스케줄러가 살아 있는 채 예약 실행만 멈추는 문제를 수정했다.
  DB 연결 오류 후 기존 재시도 주기로 예약 처리를 다시 실행한다.

## 2026-09-01

### Added

- 종료된 작업을 `/jobs`에서 삭제하고, 연결된 재시작·후속 작업이 있으면 삭제를 막는다.
- YouTube API와 작업 실패의 상세 원인을 작업 상세 화면에서 확인한다.
- Prometheus `/metrics` endpoint와 HTTP·작업 상태·오류 종류 지표를 제공한다.

### Changed

- 사이트명, 로그인 화면, 메뉴 상단 이름을 `Travel Concierge Admin UI`로 통일했다.
- `kor-travel-map` 최신 admin UI의 구조·컴포넌트 언어를 반영하되 기존 보라색 색상톤을 유지했다.
