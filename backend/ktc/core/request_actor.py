# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Youn-sok Choi (digitie)
"""지금 처리하는 관리 화면 요청의 계정 이름.

`ktc.core.security`가 관리자 proxy 인증을 확인한 뒤에만 넣고, 작업 기록(`audit_service.record`)이 읽는다.
관리 화면 요청이 아니면 `None`이다.
"""

from contextvars import ContextVar

request_actor: ContextVar[str | None] = ContextVar("ktc_request_actor", default=None)
