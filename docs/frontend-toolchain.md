# 프론트엔드·브라우저 하니스 도구 계약

Node 버전은 루트 `.nvmrc`, npm 버전은 `frontend/package.json`과 `tests/package.json`의 `packageManager`가 정한다. 두 `package.json`의 `engines`도 같은 값이고 `.npmrc`의 `engine-strict=true`가 다른 버전의 설치를 막는다. `frontend/Dockerfile`은 같은 버전의 Node 이미지를 digest로 고정하고 같은 npm을 설치한다. 버전과 digest의 현재 값은 그 파일들에서 보며 여기에 따로 적지 않는다. 버전이 서로 맞는지는 CI의 `policy`가 본다.

로컬에서는 `.nvmrc`의 Node를 고른 뒤 `frontend`와 `tests`에서 각각 설치한다. 운영 서버의 전역 Node와 npm은 바꾸지 않는다.

~~~bash
npm install --global "$(node -p 'require("./package.json").packageManager')"
npm ci --engine-strict --strict-peer-deps
~~~

공용 UI·tokens·toast와 지도 패키지는 `frontend/vendor`의 묶음을 쓴다. `common-artifacts.json`이 출처와 해시를 적고 `npm run check:dependencies`가 lock과 맞는지 본다. 묶음은 Common의 `tools/update_frontend_artifacts.py`로 바꾸고 직접 고치지 않는다.

CI의 `frontend`는 의존성 검사, lint, Doctor, 타입, 단위 시험, build, 웹 이미지 검사(이미지 안에서 비밀번호 저장소를 만들고 로그인까지), 공용 UI 브라우저 시험을 차례로 돌린다. 경고도 실패로 본다. 공용 UI 브라우저 시험은 `npm --prefix tests run test:common-ui`로 로컬에서도 돌린다.

지도는 `frontend/src/components/VWorldMap.tsx`가 `vworld-map-web`의 부품을 동적으로 불러와 그린다.

## 공개 build 입력과 기존 공식 재빌드 경로

현재 frontend source의 NEXT_PUBLIC 입력은 NEXT_PUBLIC_API_BASE_URL 하나다. Docker builder에 이것만 ARG/ENV로 전달하고 own Compose의 frontend build.args에도 이것만 연결한다. .env/.env.*는 계속 build context에서 제외하며 BACKEND_API_KEY, 관리자 password hash/session/proxy secret 등 server-only 값은 build ARG에 넣지 않는다.

**브라우저 지도용 VWorld 키는 build 입력이 아니다(T-212).** UI 서버가 실행 시 `KTC_VWORLD_BROWSER_KEY`를 읽는다: 인증된 관리자 route group의 레이아웃(`src/app/(admin)/layout.tsx`)이 `connection()`으로 요청 시점 렌더링을 강제한 뒤 env를 읽어 client context(`VWorldKeyProvider`)로 내려주고, `VWorldMap`이 그 값을 쓴다. 그래서 이미지 하나로 키를 넣고 바꿀 수 있고(컨테이너 재생성만, 재빌드 불필요), 키를 빠뜨린 build가 "키 없는" 이미지를 조용히 만드는 자리가 없다. 키는 로그인한 관리자의 HTML(RSC payload)로만 간다 — 예전에는 인증 없이 열리는 `/_next/static` chunk에 박혀 있었다. 이를 위해 `src/proxy.ts` matcher가 인증 예외를 경로 prefix(`/_next/static/`·`/_next/image`·`/favicon.ico`·`/maplibre/`)로만 정한다. 예전 matcher는 확장자(`.png`·`.js`·`.css`·`.map` 등)로 끝나는 모든 경로를 뺐기 때문에 `/place/x.png`·`/review/1.css`처럼 동적 segment에 확장자를 붙이면 proxy 없이 관리자 레이아웃이 렌더됐다(데이터 BFF는 따로 인증해 데이터는 새지 않았다). T-212 이전 이미지(2026-11-19·11-25 빌드)의 `.next/static`과 그것을 빌드한 장비의 BuildKit cache에는 옛 방식대로 키가 남아 있다 — "로그인한 관리자에게만"을 엄밀히 얻으려면 키를 교체하고 옛 이미지를 정리한다. 키가 비었거나 자리표시자이거나 형식이 다르면(영숫자·`-`·`_` 외 문자, 따옴표) 키 없음으로 보고 지도에 "VWorld 지도 키 없음"을 띄우며, 서버 기동 때(`src/instrumentation.ts`) 이름과 상태만 담은 경고를 한 번 남긴다(값은 어디에도 출력하지 않는다).

- 이름이 `NEXT_PUBLIC_*`가 아닌 것은 의도다 — Next는 `process.env.NEXT_PUBLIC_*`를 client·server 번들 **양쪽**에 build 때 값으로 박는다. 옛 이름 `NEXT_PUBLIC_VWORLD_SERVICE_KEY`는 소스·Dockerfile·Compose 어디에서도 읽지 않는다.
- 레이아웃의 `connection()`을 지우면 관리자 화면이 정적 prerender로 돌아가 build 때의 env가 HTML에 박힌다. CI(`frontend` workflow)는 build env에 sentinel 키를 두고 `scripts/assert-no-baked-map-key.mjs`로 `.next` 전체를 훑어 이것을 막는다. 격리 UI 시험(`tests/e2e/common-ui.spec.ts`)은 실행 env에만 다른 sentinel 키를 준 두 번째 서버에서 지도가 그 키로 타일을 요청하고, 로그인 전 응답(로그인 화면·`/`·확장자를 붙인 동적 경로)은 모두 로그인으로 보내며 키가 없음을 본다.
- 2026-11-18~25 운영 UI 이미지 여러 개가 옛 build arg 없이 빌드돼 지도가 "VWorld 지도 키 없음"으로 떴고(T-211), 그 임시 대응이던 builder 단계 키 가드(`require-vworld-build-key.mjs`, `KTC_ALLOW_KEYLESS_MAP_BUILD`)는 이 전환으로 없앴다.

Next의 client 공개 값(`NEXT_PUBLIC_API_BASE_URL`)은 production build에 고정된다. 이미 생성된 .next를 next start할 때 runtime ENV만 바꿔도 client 번들은 바뀌지 않는다. own Compose에서 그 공개 값을 변경하면 해당 공개 build 입력으로 이미지를 다시 빌드해야 한다. APP_ENV_FILE로 별도 파일을 쓰는 개발 경로는 기존 안내대로 --env-file의 보간 소스도 같은 파일로 맞춰야 한다. 기존 runtime env_file·server 인증값은 유지한다.

웹 이미지에는 Next standalone이 고른 실행 파일만 담는다. eslint, typescript, 소스, `next` 명령은 없고, 이미지 안에서 다시 빌드할 수 없다. 서버는 `node server.js`로 뜨며 주소와 포트는 `HOSTNAME`과 `PORT`로 정한다. `next.config.mjs`는 빌드할 때 굳는다.

Manager는 이미지에 `server.js`가 있으면 시작 모드(`build`, `prebuilt`)와 관계없이 `node server.js`로 띄우고, 없는 옛 이미지는 전과 같은 npm 명령으로 띄운다. 그래서 이 이미지는 두 명령을 모두 아는 Manager(digitie/kor-travel-docker-manager#762)를 설치한 뒤에 배포한다. 지도 키는 두 경우 모두 실행 env다. Manager가 root `.env`의 `KOR_TRAVEL_CONCIERGE_UI_VWORLD_SERVICE_KEY`를 `KTC_VWORLD_BROWSER_KEY`로 넘긴다. 공개 값 `NEXT_PUBLIC_API_BASE_URL`을 바꾸려면 이미지를 다시 빌드한다.

이미지를 만들 때 코드가 문자열 경로로 읽는 파일은 자동으로 들어가지 않는다. Manager의 `ktdctl ui-password`가 쓰는 비밀번호 모듈은 `next.config.mjs`의 `outputFileTracingIncludes`로 담는다.
