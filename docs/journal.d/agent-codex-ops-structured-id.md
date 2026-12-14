## 2026-12-14 — Common 1.0.0 후보의 관측 ID 가림과 실시간 연결 종료

- Common #193·#194를 반영해 백엔드·Dagster의 Python과 프런트엔드 제작 기준을 `c000165`로, 카탈로그와 두 CI 정책을 `2a2fbb8`로 갱신했다. [제작 실행 49301033805](https://github.com/digitie/kor-travel-common/actions/runs/49301033805)의 출처를 이전 후보와 구분했다.
- 운영 콘솔에서 실시간 WebSocket을 사용하고 서버가 첫 `hello`에 `disconnect_supported: true`를 보낸 경우에만 공용 클라이언트가 `stop()`에서 `disconnect`를 보내고 서버의 `bye`와 정상 종료(1000)를 기다린다. 주기적 조회와 Dagster 작업 종료에는 적용되지 않는다.
- 로컬에서 Python·CI 고정값과 UI·tokens·toast 1.0.0의 선언, 원장, 잠금 파일, 압축 파일 내부 이름·버전 및 SRI를 대조했다. UI 압축 파일에서 종료 협상 조건을 확인했다. 빌드·실행 시험과 배포는 하지 않았다.
