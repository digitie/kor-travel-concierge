"""Kor Travel Concierge MCP 서버 엔트리포인트."""

from __future__ import annotations

import asyncio
from typing import Any

from starlette.requests import Request
from starlette.responses import JSONResponse

from ktc.core.access_log import install_log_redaction
from ktc.core.config import get_settings
from ktc.core.database import async_session_factory, init_db
from ktc.mcp_server.tools import ToolRuntime, register_mcp_tools, tool_metadata


def build_server(*, session_factory: Any = async_session_factory):
    """MCPServer 서버 인스턴스를 구성하고 도구를 등록한다."""
    from mcp.server import MCPServer

    settings = get_settings()
    install_log_redaction()
    server = MCPServer(
        "kor-travel-concierge",
        instructions=(
            "Kor Travel Concierge 여행 데이터베이스를 조회하고 수집, 보정, 병합, "
            "매칭 검수 작업을 수행하는 MCP 서버입니다."
        ),
    )
    runtime = ToolRuntime(
        session_factory=session_factory,
        write_enabled=settings.MCP_WRITE_ENABLED,
    )
    register_mcp_tools(server, runtime)

    @server.custom_route("/health", methods=["GET"])
    async def health(_request: Request) -> JSONResponse:
        """HTTP로 뜬 프로세스가 답하는지만 알린다. 인증을 받지 않으므로 내부 정보를 싣지 않는다."""
        return JSONResponse({"status": "ok"}, headers={"Cache-Control": "no-store"})

    return server


def registered_tool_metadata() -> list[dict[str, str]]:
    """현재 설정에서 서버가 등록하는 도구 metadata를 반환한다."""
    settings = get_settings()
    return tool_metadata(write_enabled=settings.MCP_WRITE_ENABLED)


def main() -> None:
    """DB를 초기화한 뒤 설정된 transport로 MCP 서버를 실행한다."""
    settings = get_settings()
    asyncio.run(init_db())
    server = build_server()
    options = {}
    if settings.MCP_TRANSPORT != "stdio":
        options.update(host=settings.MCP_HOST, port=settings.MCP_PORT)
    if settings.MCP_TRANSPORT == "streamable-http":
        options["streamable_http_path"] = settings.MCP_STREAMABLE_HTTP_PATH
    server.run(transport=settings.MCP_TRANSPORT, **options)


if __name__ == "__main__":
    main()
