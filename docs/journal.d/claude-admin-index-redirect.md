## 2026-12-19 — 관리 UI `/admin` 진입 뒤 로그인 404 수정

- 증상: 관리 홈은 `/`(`(admin)` route group)인데, `/admin`으로 들어오면(관리 화면이 `/admin`에 있는 geo와 같은 주소
  습관·북마크) proxy가 `next=/admin`을 정상 로컬 경로로 보존하고 로그인 뒤 그 경로로 돌아와 404가 났다.
- 수정: kor-travel-weather #395와 같게 `src/app/admin/page.tsx`가 `/admin`을 `/`로 보낸다. 관리 셸 레이아웃(지도 키·실시간
  채널 읽기)을 거치지 않게 route group 밖에 뒀다. `next` 정제 규칙(안전한 로컬 경로 유지, 외부·프로토콜 상대 주소 차단)은
  바꾸지 않았다. 단위 시험을 더했다.
- 검증: 새 단위 시험, `lint`, `type-check`.
- 다음: 다음 concierge web 배포에 함께 올린다(이번 PR은 배포하지 않는다).
