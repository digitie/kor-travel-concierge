"""Kor Travel Concierge CLI entrypoint."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import NoReturn


def main(argv: list[str] | None = None) -> int:
    """Run the ktcctl command."""
    parser = argparse.ArgumentParser(
        prog="ktcctl",
        description="Kor Travel Concierge 운영 CLI",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    api_parser = subparsers.add_parser("api", help="FastAPI 서버를 실행합니다.")
    api_parser.add_argument("--host", default="0.0.0.0")
    api_parser.add_argument("--port", type=int, default=12601)
    api_parser.add_argument("--reload", action="store_true")

    subparsers.add_parser("mcp", help="MCP 서버를 실행합니다.")
    subparsers.add_parser("ops-purge", help="운영 콘솔 관측 자료의 보존 정책을 한 번 적용합니다.")
    subparsers.add_parser(
        "rotate-provider-keys",
        help="저장한 provider 키를 KTC_CREDENTIAL_ENCRYPTION_KEY의 첫 key로 다시 암호화합니다(AC-16 key 교체 3단계).",
    )
    clear = subparsers.add_parser(
        "clear-provider-key",
        help="저장한 provider 키 하나를 지웁니다(key 분실 등으로 읽을 수 없게 된 값의 복구용, key 불필요).",
    )
    clear.add_argument("name", help="provider 키 이름(예: kakao_rest_api_key)")
    control = subparsers.add_parser(
        "scheduler-backend",
        help="drain 후 claim 허용 실행 방식/세대를 전환합니다(legacy=실행자 없음, 사실상 일시정지).",
    )
    control.add_argument("--activate", choices=["legacy", "dagster"])
    control.add_argument("--expected-generation", type=int)
    subparsers.add_parser("etl", help="ETL 샘플 파이프라인을 실행합니다.")

    args = parser.parse_args(argv)
    if args.command == "api":
        return _run_api(host=args.host, port=args.port, reload=args.reload)
    if args.command == "mcp":
        return _run_mcp()
    if args.command == "scheduler-backend":
        if args.activate and args.expected_generation is None:
            parser.error("--activate에는 --expected-generation이 필요합니다")
        from ktc.dagster.control import main as control_main
        return control_main(args.activate, args.expected_generation)
    if args.command == "ops-purge":
        return _run_ops_purge()
    if args.command == "rotate-provider-keys":
        return _run_rotate_provider_keys()
    if args.command == "clear-provider-key":
        return _run_clear_provider_key(args.name)
    if args.command == "etl":
        return _run_etl()
    _unreachable(args.command)


def _run_api(*, host: str, port: int, reload: bool) -> int:
    import uvicorn

    uvicorn.run("main:app", host=host, port=port, reload=reload)
    return 0


def _run_mcp() -> int:
    from ktc.mcp_server.server import main as mcp_main

    mcp_main()
    return 0


def _run_ops_purge() -> int:
    import asyncio

    from ktc.core.ops_console import RETENTION, _telemetry_engine, purge_once

    async def purge() -> int:
        engine = _telemetry_engine()
        try:
            result = await purge_once(engine)
        finally:
            await engine.dispose()
        print(result)
        return 0 if result.keys() == {*RETENTION, "ops_event"} else 1

    return asyncio.run(purge())


def _run_rotate_provider_keys() -> int:
    import asyncio

    from ktc.core.database import async_session_factory
    from ktc.services.settings_service import rotate_secrets

    async def rotate() -> int:
        async with async_session_factory() as session:
            names = await rotate_secrets(session)
        # 행 키 이름만 출력한다(값·암호문은 출력하지 않는다).
        print(f"provider 키 {len(names)}개를 다시 암호화했습니다: {', '.join(names) or '-'}")
        return 0

    return asyncio.run(rotate())


def _run_clear_provider_key(name: str) -> int:
    import asyncio

    from ktc.core.database import async_session_factory
    from ktc.services.settings_service import SECRET_ENV_ATTRS, clear_secret

    if name not in SECRET_ENV_ATTRS:
        print(f"알 수 없는 provider 키 이름입니다. 가능한 값: {', '.join(SECRET_ENV_ATTRS)}")
        return 2

    async def clear() -> int:
        async with async_session_factory() as session:
            cleared = await clear_secret(session, name)
        print(f"{name}: {'지웠습니다' if cleared else '저장한 값이 없습니다'}")
        return 0

    return asyncio.run(clear())


def _run_etl() -> int:
    _ensure_repo_root_on_path()
    from etl.runner import run_etl_pipeline

    run_etl_pipeline()
    return 0


def _ensure_repo_root_on_path() -> None:
    repo_root = Path(__file__).resolve().parents[2]
    etl_dir = repo_root / "etl"
    for path in (repo_root, etl_dir):
        text = str(path)
        if text not in sys.path:
            sys.path.insert(0, text)


def _unreachable(command: str) -> NoReturn:
    raise RuntimeError(f"지원하지 않는 ktcctl command: {command}")


if __name__ == "__main__":
    raise SystemExit(main())
