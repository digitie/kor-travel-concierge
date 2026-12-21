# 장소 조사와 검색 연동 경로

주소와 좌표는 Geo에 요청한다. 검색 결과의 판정과 저장 정책은 이 서비스가 소유한다.

| 경계 | 확인 위치 | 확인할 동작 |
|---|---|---|
| 소비 범위 | [kor-travel-common.lock.json](../kor-travel-common.lock.json) | 패키지 버전과 잠금 파일 경로를 대조한다. |
| API | [backend/main.py](../backend/main.py) | 잘못된 입력의 응답과 공개 필드, 관리자 권한을 확인한다. |
| 관리 화면 | [frontend/src/app/(admin)/layout.tsx](../frontend/src/app/(admin)/layout.tsx) | 세션 변경 후 이전 데이터가 남는지 확인한다. |
| 수집 | [backend/ktc/dagster/definitions.py](../backend/ktc/dagster/definitions.py) | 예약 상태와 실행 주체가 둘 이상 생기지 않는지 확인한다. |
| 검사 | [.github/workflows/common-adoption.yml](../.github/workflows/common-adoption.yml) | 공용 검사기의 고정 리비전과 이 저장소의 실제 검사 범위를 확인한다. |
