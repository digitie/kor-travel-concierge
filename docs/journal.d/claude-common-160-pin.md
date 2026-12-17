## 2026-12-17 — Common Python 1.6.0·프런트엔드 1.4.0 적용과 옛 vendor 압축 파일 정리

- backend·Dagster의 Python 고정 커밋을 Common main `51a7a81`(1.6.0)으로 올렸다. 1.3.0 대비 `ai_search` 추가만 있고 의존성은 같다.
- UI·tokens·toast를 1.4.0으로 올리고 카탈로그와 프런트 정책 CI 참조를 `51a7a81`로 맞췄다. 릴리스 자산의 SHA-256과 SRI를 카탈로그와 대조했다.
- 설치하지 않는 옛 0.x·1.3.1 압축 파일 32개를 `frontend/vendor/`에서 지웠다.
- 다음: 공용화 1단계(목록 cursor·재시도·준비 확인·토스트·섹션 카드·운영 화면) 이관.
