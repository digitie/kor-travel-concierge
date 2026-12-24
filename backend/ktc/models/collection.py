"""운영 콘솔 "수집 일정" 화면의 표. 열과 규칙은 Common이 정하고 migration 0043이 만든다.

- `collection_run_load`: 실행마다 쓴 CPU, 메모리, 디스크, DB. Dagster 코드 서버가 적는다.
- `collection_run_load_watch`: 실시간 화면을 보는 중인지. 보는 동안만 촘촘하게 잰다.
- `dagster_schedule_settings`: 화면에서 바꾼 Dagster 일정. Concierge에는 일정이 없어 비어 있다. 공용 읽기가 이 표를 본다.
"""

from __future__ import annotations

from kortravelcommon.collection_load import collection_load_tables
from kortravelcommon.schedule_settings import schedule_settings_table

from ktc.models.base import Base

SCHEDULE_SETTINGS = schedule_settings_table(Base.metadata)
COLLECTION_LOADS = collection_load_tables(Base.metadata)
