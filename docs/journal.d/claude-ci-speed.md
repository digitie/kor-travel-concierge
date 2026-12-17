## 2026-12-17 — CI 대기·실행 시간 단축

- 최근 성공 실행을 job·step 단위로 측정했다. 정책 검사(Psycopg 0.2분, 공통 프런트엔드 1.2분, 일지 0.1분)의 10분 이상은 실행이 아니라 계정 단위 runner 대기였다. 실제 실행은 backend 5.3분(pytest 244초), frontend 4.0분(common-ui Playwright 137초)이다.
- 같은 PR의 새 push가 이전 실행을 취소하도록 모든 workflow에 concurrency를 두었다. main push는 커밋마다 끝까지 돈다.
- Psycopg 정책과 공통 프런트엔드 정책은 PR에서 검사기가 읽는 파일이 바뀔 때만 돈다. main push와 수동 실행은 전체를 본다. 필수 check 설정이 없어 건너뛴 workflow가 병합을 막지 않는다.
- backend 일회용 PostGIS를 tmpfs에 두고 fsync·synchronous_commit·full_page_writes를 껐다. 느린 시험 상위 목록을 출력한다.
