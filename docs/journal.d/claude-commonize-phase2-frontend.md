## 2026-12-17 — 공통화 2단계 프런트: 관리 UI 세션·BFF·지도 연결부를 Common으로 이관

- Common 임시 통합 브랜치(8b0797fe, PR #228 #229 #231 #232 #235 #236 #239 #243 #249 합본)의
  ui·tokens·toast 1.4.0 tgz를 vendor에 넣었다. 버전 문자열은 발행본과 같고 integrity로만 구분된다.
  릴리스 때 다시 pin한다. 중앙 원장은 발행본 integrity라 프런트 정책 CI 대조는 이 pin에서 어긋난다.
- 세션 쿠키·로그인 실패 제한·Origin·신뢰 IP·감사 기록·BFF를 `@kor-travel/ui/admin-*`로 옮겼다.
  쿠키 형식(audience·`v`2·`ktc_ui_session`)과 `${비밀}:${nonce}` 서명, 파일 폐기 표식은 그대로라
  기존 쿠키가 유지된다. BFF는 브라우저 `X-Request-ID`를 버리고 새로 발급하며 행위자·프록시 비밀
  헤더를 서버에서 붙인다. 요청·응답 헤더는 허용 목록만 전달한다(Dagster `Link`는 추가로 허용).
- 동작 차이: 세션 비밀 미설정은 503, 클라이언트 IP는 XFF 오른쪽 N번째, 같은 버킷 동시 로그인 1건,
  로그인 본문 4KB 상한(413), 내부 API 3xx는 502다.
- 지도 키 공급·엔진 적재·WebGL 확인·로딩·재시도·카메라를 `@kor-travel/ui/map-engine`·`vworld-key`로
  옮겼다. 문구·`#vworld-map-container`·`data-status`는 같다. worker 복사는 Common 스크립트로,
  키 내장 검사 스크립트는 Common 검사기를 부르는 얇은 래퍼로 남겼다(CI·시험 경로 유지).
- `/collect`·헤더 작업 상태의 상태 라벨을 작업 화면과 같은 Common 운영 상태 레지스트리로 맞췄다.
  RustFS를 설정으로 끈 경우 상태 화면이 "오류" 대신 "꺼짐"(중립)으로 보인다.
  작업·상태 화면 새로고침 버튼은 Common `RefreshButton`으로 바꿨다.
- Linux 컨테이너(node 26.13.1·npm 12.0.1)에서 npm ci·check:dependencies·lint·doctor·type-check·
  vitest 52파일 547건·build·키 내장 검사·tests/scripts node test 17건을 통과했다. Playwright는 실행하지 않았다.
- 다음: Common 릴리스 뒤 재pin. 로컬 `Panel`→`AdminSectionCard`, `DataLoadError`→`InlineError`는
  DOM·동작이 달라 보류했다.
