"""접근 로그와 httpx 호출 로그에서 키, 토큰, 검색어를 가린다.

API와 MCP가 시작할 때 부른다. uvicorn은 주소를 query까지 적고, MCP SDK는 로그 수준을 INFO로 올려 httpx가 부른 주소도
남긴다.
"""

from __future__ import annotations

from kortravelcommon.ops.redaction import Redactor
from kortravelcommon.web.access_log import install_access_log_redaction

# 공용 규칙은 키와 토큰만 안다. 사람이 입력한 검색어는 앱이 더한다.
SEARCH_PARAMS = ("q", "query", "keyword")


def install_log_redaction() -> None:
    install_access_log_redaction(Redactor(extra_query_params=SEARCH_PARAMS))
