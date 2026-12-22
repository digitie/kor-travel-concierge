## 2026-12-21 — Concierge API 수집 지표와 경보 규칙 (T-509)

- [Prometheus 경보](prometheus-alerting.md) 여섯 개와 Common 재사용 워크플로를 추가했다. 상태 확인과 자체 수집을 HTTP 계측에서 제외했다. 수집 요청이 DB를 열지 않도록 기존 갱신 작업에서 저장 키 판독 상태를 두 오류 코드로만 집계한다.
- WSL에서 Common 정적 검사, Prometheus 2.53.1 규칙 검사와 판정 시험, API 지표 시험을 통과했다.
- 다음: Manager 담당자가 배포한 커밋과 인증 방식, 작업자 수, 수집 성공을 확인한 뒤 경보 사본을 반영한다.
