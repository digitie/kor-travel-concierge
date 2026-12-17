## 2026-12-17 — 프론트 중복 구현을 공통 Toast·섹션 카드로 교체

- 검수 되돌리기 알림(`ReviewUndoSnackbar`)과 설정 저장 완료 알림을 `@kor-travel/toast`로 옮겼다.
  `AppShell`이 공통 Toast provider와 viewport(`알림 (F8)`)를 한 번만 제공한다.
- 되돌리기 알림은 전처럼 자동으로 닫히지 않고 닫기 버튼과 알림 안에서 누른 Escape로만 닫힌다.
  처리 중에는 닫히지 않는다. 알림 밖에서 누른 Escape는 기본 동작을 막지 않고 닫기 요청만
  무시한다(검색어 지우기·popover 닫기 보존). 밀어 닫기 표현이 없어 끌기로는 닫지 않는다.
  되돌리기 버튼은 결과가 나올 때까지 알림을 유지하려고 `Toast.Action` 대신 일반 버튼으로 둔다.
- 설정 저장 완료 알림은 `#success-toast`를 유지하고 공통 Toast 기본 시간(5초) 뒤 닫힌다.
  예전에는 다음 저장까지 문구가 남아 있었다.
  밀어 닫을 때는 손가락을 따라 움직인다.
- 쓰이지 않던 로컬 `SectionCard`를 지우고 디자인 문서의 기준을 `@kor-travel/ui/admin-section-card`로 바꿨다.
- 지도(`VWorldMap`, `ReviewCandidateMap`)는 묶음 표시, 타일 실패 추적, 겹침 선택, 좌표 표시가
  없어 `map-controls`·`map-presentation`·`map-markers`에 맞는 부분이 없다. 번호 마커와 로딩·재시도
  화면은 공통에 대응 부품이 없어 그대로 둔다.
- Radix 알림은 화면 읽기용 사본을 1초 동안 함께 그린다. 같은 문구를 부분 일치로 찾던 e2e 4곳을
  정확 일치로 바꿨다.
- 다음: 공통 지도 wrapper가 나오면 `VWorldMap`의 로딩·재시도·키 없음 안내를 다시 비교한다.
