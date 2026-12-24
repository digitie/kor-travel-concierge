"""Linux process 간 provider 동시성과 1GiB 메모리 예약 — Common `process_slots` 위임.

잠금 파일·`flock`·전부 아니면 놓고 다시 시도하는 예약은 Common `kortravelcommon.process_slots.reserve`가
맡는다. 이 모듈은 concierge 정책만 둔다: whisper pool 1슬롯, caption pool 최대 3슬롯, 메모리 256MiB×4
단위(1024MiB 초과 예약 거절), whisper는 모델 bootstrap이 캡션과 겹치지 않게 단위 전부를 잡는다.
긴 소리는 조각마다 자리를 내놓는다. 기다리는 시간은 느린 조각 하나(5분 소리)를 넘게 둔다.
FD 수명은 자식까지 이어진다(Common과 같다 — `LOCK_UN`을 쓰지 않는다).
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from kortravelcommon import process_slots as common_slots

MEMORY_UNIT_MB = 256
MEMORY_UNITS = 4

# 시험과 진단이 쓰는 잠금 원시 함수(Common 그대로).
open_lock = common_slots.open_lock
try_lock = common_slots.try_lock


@asynccontextmanager
async def reserve(
    directory, *, whisper: bool, memory_mb: int, caption_limit: int = 3, wait_seconds: float = 900
) -> AsyncIterator[tuple[int, ...]]:
    units = common_slots.memory_units(memory_mb, unit_mb=MEMORY_UNIT_MB)
    if units < 1 or units > MEMORY_UNITS:
        raise ValueError("provider 메모리 예약은 1~1024MiB만 허용합니다")
    if whisper:
        pool, pool_slots, units = "whisper", 1, MEMORY_UNITS
    else:
        pool, pool_slots = "caption", min(3, max(1, caption_limit))
    async with common_slots.reserve(
        directory,
        pool=pool,
        pool_slots=pool_slots,
        units=units,
        total_units=MEMORY_UNITS,
        wait_seconds=wait_seconds,
    ) as held:
        yield held
