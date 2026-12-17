## 2026-12-17 — 작업·상태 화면의 공용 운영 부품 채택 (T-221)

- `/jobs`·`/jobs/{id}`·`/status`(업무 큐 `crawl_runs`)를 `@kor-travel/ui/ops` 부품으로 옮겼다. 상태·확인 배지는 Common 상태 레지스트리(`OpsToneBadge`)를 거쳐 `/ops` Dagster 화면과 같은 라벨·tone을 쓴다(완료→성공, 취소→취소됨, 대기→대기 중, 실행→진행 중, 지연→정체 의심). 쿼터 보류·확인 필요·재시작됨·단계 로그 `success`만 앱 확장 표로 더했다(`frontend/src/lib/crawl-run-status.ts`).
- 작업 이력 필터는 Common `FilterBar`(상태·유형 native select, "확인 필요만" switch, 초기화)로 바꿨다. "확인 필요만"은 그대로 `?attention=open` URL이 정본이다. 진행률은 `OpsMeter`, 시각은 KST `YYYY-MM-DD HH:mm:ss`(`formatKst`), 세부 정보·저장소 상세·검수 후보 집계는 `OpsFacts`, 요약 카드는 `StatStrip`이다.
- 화면 전체를 Common `JobDetail`·`RunDetail`로 바꾸지는 않았다. 두 화면은 Dagster run·step·event 계약을 전제로 해 `crawl_runs`(단계 로그 JSON·재시작 계보·attention·영상별 재처리)와 맞지 않는다. 경로는 그대로 두었다.
- 쓰지 않게 된 `JobLogDialog`(대화상자)·`MetricCard`·`CountList`·`MetricGrid`와 attention·진행 막대 색 helper를 지웠다. `JobLogDialog.tsx`는 `JobLogView.tsx`로 이름을 바꿨다.
- 리뷰 반영: 저장소 health 검사 실패는 앱 확장 `source.down`("오류", destructive)으로, 응답이 없을 때만 "확인 불가"로 보인다. 로그 보기는 작업 결과를 받아 쿼터 보류를 요약과 같게 판정하고, 로그 줄 시각은 KST 시각만·해석 불가 값은 원문으로 둔다. 같은 라벨로 겹치는 검수 후보 집계는 합치고 자산 목록은 유형 원문을 key로 따로 그린다. 영상 처리 요약은 항목별로 로딩을 표시한다. 쿼터 보류 판정은 `runOutcome` 하나를 쓴다.
- 다음: 수집 화면(`CollectWorkspace`)의 작업 상태 배지는 아직 옛 라벨(완료·취소)이다. 같은 어댑터로 맞추는 후속 PR이 필요하다.
