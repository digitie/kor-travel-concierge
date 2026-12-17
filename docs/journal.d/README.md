# 작업 일지와 재개 방법

## 작업을 이어받을 때

[재개 문서](../resume.md)에서 마지막 정리 시점의 상태를 확인한다.
`python3 ../kor-travel-common/tools/fragments.py print journal`로 아직 합치지 않은 기록을 읽고,
세 건보다 적으면 [기존 일지](../journal.md) 상단까지 읽는다.
미커밋 조각이 먼저 나오고 그 뒤로 현재 브랜치에 병합된 순서의 역순으로 나온다.
같은 작업의 더 최근 기록에 `- 다음:`이 있으면 그 내용을 우선한다.

## 일반 PR

- `docs/journal.d/<브랜치 이름의 / 를 - 로 바꾼 값>.md` 한 파일에 기록한다.
  이름은 영문과 숫자로 시작하고 점, 밑줄, 붙임표도 쓸 수 있다. 같은 이름이 이미 있으면 PR 번호를 덧붙인다.
- 아래처럼 UTF-8과 LF로 작성한다. 같은 PR의 추가 기록은 같은 파일 위에 쓴다.
  상대 링크는 합친 뒤의 `docs/journal.md` 기준으로 적는다.
- 병합한 조각과 `docs/journal.md`는 건드리지 않는다. 정정도 새 조각에 남긴다.
  전환 전에 연 PR은 기존 일지에 추가한 부분만 자기 조각으로 옮긴다.
- `docs/resume.md`는 접기 PR과 소유자의 우선순위 변경 때만 갱신한다.
  백로그 상태가 바뀔 때만 [작업 목록](../tasks.md)의 해당 항목을 수정한다.
- `python3 ../kor-travel-common/tools/fragments.py check`로 형식을 확인한다.
  커밋 뒤 `policy --base origin/main`으로 PR 변경 범위까지 검사한다.

```markdown
## 2026-12-13 — 작업 제목

- 변경 내용과 검증 결과를 적는다.
- 다음: 남은 작업을 적는다. 후속 작업이 없으면 이 줄을 생략한다.
```

## 여러 조각을 일지에 합칠 때

1. 전체 이력이 있는 저장소에서 `git fetch origin main` 후
   `git switch -c codex/fold-journal-YYYYMMDD origin/main`으로 전용 브랜치를 만든다.
2. `python3 ../kor-travel-common/tools/fragments.py print journal`로 순서와 후속 작업을 확인한다.
3. 깨끗한 상태에서 `python3 ../kor-travel-common/tools/fragments.py apply`를 실행한다.
   조각을 일지 앞에 합치고 해당 파일만 지운다. 이 안내는 남는다.
4. 후속 작업을 검토해 재개 문서의 현재 상태와 다음 한 작업을 갱신한다.
   일지, 삭제한 조각, 재개 문서만 커밋한다. 접기 자체의 조각은 만들지 않는다.
   그동안 다른 PR로 들어온 조각은 다음 접기에 남긴다. 과거 일지를 분리할 때는 별도 PR로
   `docs/archive/journal-*.md`를 추가하고 기존 일지를 줄인다.
