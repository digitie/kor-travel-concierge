# 작업 재개

2026-12-13 기준이다. 이후 변경은 [일지 읽는 법](journal.d/README.md)에 따라
`python3 ../kor-travel-common/tools/fragments.py print journal`의 최신 기록과 `- 다음:`을 먼저 대조한다.

## 현재 상태

- [T-221 운영 콘솔](ops-console-adoption-guide.md)은 n150에 `ffe83745959d`로 배포했다.
  Common Python 0.1.0.dev12, UI 0.2.14, tokens 0.1.15와 DB 0037을 사용한다.
  로그인과 운영 API를 확인했다. 첫 사전 로그아웃이 503으로 실패한 뒤 재검증에서 실환경 시험 5건이 통과했다.
- Telegram 경보를 활성화했다. 모의 전송은 검증했고 운영 그룹에서 실제 첫 경보 수신은 확인 전이다.
  다른 과제와 우선순위는 [백로그](tasks.md)에서 확인한다.

## 다음 한 작업

실제 실패가 발생하면 실패 원인별 발생 기록과 Telegram 전달 결과를 대조해 중복 없이 수신됐는지 확인한다.
시험을 위해 운영 장애를 만들거나 그룹에 메시지를 보내지 않는다.
