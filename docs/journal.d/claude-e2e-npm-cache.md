## 2026-12-22 — live UI 러너 리뷰 반영

- `npx playwright` 대신 설치된 `node_modules/.bin/playwright`만 실행한다. 검사를 건너뛰는 실행에서 볼륨이 비어 있으면 고정하지 않은 최신 Playwright를 받아 운영 자격과 함께 실행할 수 있었다. 이제 바로 멈춘다.
- 강제 재설치와 검사 생략을 함께 켜면 거부한다. 다른 러너를 기다릴 때는 안내를 출력하고 900초가 지나면 멈춘다.
- 자격 값은 Playwright를 띄울 때만 보인다. 캐시한 Node·npm의 버전 확인과 설치 검사에도 넘기지 않는다.
- 설치 키에 `npm ci` 옵션을 넣었다. 트리 검사는 lockfile에 없는 중첩 패키지도 찾는다.
- 재사용하기 전 확인을 `--version`과 `require`에서 작은 고정 설정의 `playwright test --list`로 바꿨다. 개발 PC에서 0.9~1.1초로 예전 확인(1.6~1.8초)보다 짧고, 비어 있는 `@playwright/test/index.js`처럼 예전 확인이 놓치던 손상도 찾는다. 저장소의 실제 설정은 쓰지 않는다. 시험 파일의 오류까지 설치 손상으로 보고 매번 다시 설치하기 때문이다.
- 보호 코드를 하나씩 지우거나 바꾸면 각각 시험이 실패하는 것을 확인했다.
- 다음: 병합 뒤 n150에서 live UI 러너를 두 번 돌려 둘째 실행이 `live_e2e_npm=reuse`인지 확인한다.

## 2026-12-22 — 자막 병렬 시험이 가끔 실패하던 문제

- `test_caption_parallel_fetch_is_faster_than_sequential`이 로컬 백엔드 전체 시험 두 번에서 모두, 따로 돌린 14번 중 2번 실패했다. 제품 코드의 문제는 아니다.
- 처리 전체 시간으로 판정했는데, 자막을 받는 구간은 32번 모두 병렬 0.16~0.18초, 순차 0.48~0.49초로 일정했고 뒤따르는 DB 저장 구간이 흔들렸다. 이제 자막을 받는 구간만 재며 기준값은 그대로다.
- 병렬 처리를 1개로 줄이는 결함을 넣으면 실패하는 것을 확인했다.
- 동시에 받는 개수의 시험은 상한을 넘지 않는지만 봤는데, 이제 상한 3개를 다 쓰는지도 본다. 2개나 4개로 바꾸면 실패한다.

## 2026-12-22 — MCP 기본 포트를 12602로 맞춤

- `MCP_PORT` 기본값과 Compose 컨테이너 안 포트를 12402에서 12602로 바꿨다. 12400번대는 kor-travel-forest에 배정할 예정이다(Manager #753, 병합 전).
- 운영 값은 바뀌지 않는다. Manager Compose가 `MCP_PORT`를 12602로 직접 넣고, n150에서도 12602로 듣는 것을 확인했다. 이 저장소 Compose의 호스트 포트도 그대로 12602다.
- Compose의 MCP 포트 두 값과 `config.py` 기본값이 같은지 보는 시험을 추가하고, `docker-compose.yml`만 바뀌어도 백엔드 CI가 돌게 했다.

## 2026-12-22 — 설치 재사용 시험을 실제 실행으로 바꿈

- 러너의 재사용 판단을 소스 글자로 확인하던 시험을 지우고, 컨테이너 안 스크립트를 가짜 npm으로 실제 실행하는 시험 8건으로 바꿨다.
- 재사용·복구 판단을 망가뜨리는 결함 아홉 가지를 하나씩 넣어 각각 실패하는 것을 확인했다.
- 캐시한 Node·npm이 손상되면 스스로 다시 만든다. `KTC_LIVE_E2E_FORCE_NPM_CI=1`도 Node·npm까지 다시 만든다. 전에는 볼륨을 직접 지워야 했다.
- 시험의 가짜 `sha256sum`이 입력을 읽지 않고 끝나, 가끔 러너가 내려받기로 넘어가 실제 네트워크에 접속하고 실패했다. 이제 진짜 `sha256sum`을 쓴다. 내려받기에
  쓰일 수 있는 명령은 바로 실패하게 막았고, 시험이 만든 임시 폴더는 시험이 끝날 때 지운다.

## 2026-12-12 — n150 live UI 러너 node_modules 재사용(설치 키)·nice/ionice 설치

- 매 live e2e 실행의 fresh `npm ci`가 n150 SATA SSD의 PSI io를 끌어올려 IO 게이트(20%)와 prod 적재에 부딪혔다(PinVi 실측: fresh `npm ci` 실행 PSI full 평균 69%·avg10 정점 86%). `scripts/n150-live-ui-e2e.sh`가 설치 키(tests lockfile·package.json·.npmrc·Node/npm·이미지·arch의 sha256)를 호스트에서 만들어 넘기고, 컨테이너는 volume stamp가 같고 `tests/scripts/verify-node-modules-lock.mjs`가 트리 = lockfile을 확인하면 `npm ci`를 건너뛴다. 설치가 필요하면 `nice -n 19 ionice -c 3`·`--prefer-offline`, 끝나면 같은 검사 뒤 stamp. exact Node+npm은 cache volume에 한 번만 푼다(매 실행 tar 해제·npm 전역 설치 제거). `KTC_LIVE_E2E_FORCE_NPM_CI=1`로 강제 재설치. 시작은 기존대로 gate-slot → io-guard.
- 시험: 러너 계약 시험(설치 키 전달·안정성·이미지 변경 시 키 변경·FORCE 값 검사·stamp 순서)과 트리 검사 시험(`verify-node-modules-lock.test.mjs`) — CI `frontend.yml`에 추가.
