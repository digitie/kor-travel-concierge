## 2026-12-17 — backend DB 시험 고정 비용 축소

- CI 전체 durations 측정에서 setup 106초·teardown 35초·call 90초였다. DB 시험 약 645건이 시험마다 schema 전체를 drop/create했다.
- conftest `engine`은 이제 마지막 전체 재생성 직후의 catalog 지문(schema·표·열·기본값·제약·색인·trigger·함수·view·enum/domain·정책·확장, PostGIS 소속 객체 제외)과 현재가 같을 때만 schema를 재사용한다. 같으면 metadata 표를 `TRUNCATE ... RESTART IDENTITY CASCADE`하고 독립 Sequence를 처음 값으로 되돌린다. 다르면 예전처럼 drop_all/create_all로 재생성한다. teardown의 drop_all은 없앴다.
- `KTC_TEST_PG_FULL_REBUILD=1`이면 매번 재생성해 격리 의심 시 대조할 수 있다.
- 지문이 행 변경은 무시하고 열·색인·schema·표·함수·제약 변경은 잡는지, TRUNCATE가 빈 표와 Sequence 시작값을 되돌리는지 시험을 추가했다. trigger 비활성화·함수 본문·기본값·열 타입·Sequence 삭제 감지는 PostGIS 18 컨테이너에서 따로 확인했다.
