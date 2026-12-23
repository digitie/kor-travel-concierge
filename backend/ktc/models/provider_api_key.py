"""설정 화면에서 저장한 외부 API 키(암호문). 열과 규칙은 `kortravelcommon.provider_keys`가 정한다.

migration 0041이 만들고 `system_settings`의 키 행을 암호문 그대로 옮겼다. 읽고 쓰는 코드는
`ktc.services.provider_key_service`에 있다.
"""

from __future__ import annotations

from kortravelcommon.provider_keys import provider_key_table

from ktc.models.base import Base

provider_api_keys = provider_key_table(Base.metadata, name="provider_api_keys")
