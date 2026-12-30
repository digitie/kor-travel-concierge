"""FastAPI 애플리케이션 엔트리포인트.

설정 로더(`ktc.core.config`)와 API 라우터(`ktc.api`)를 조립한다. 무거운 ETL
작업은 직접 수행하지 않고, 라우터가 `crawl_runs` 작업만 생성한다.
"""

import asyncio
import logging
import os
from contextlib import asynccontextmanager, suppress

import uvicorn
from fastapi import Depends, FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from kortravelcommon.health import (
    ProbeSuccess,
    bounded_probe,
    liveness,
    readiness_status_code,
)
from kortravelcommon.ops.request_id import RequestIdMiddleware
from kortravelcommon.ops.request_log import RequestLogMiddleware
from kortravelcommon.prometheus_http import HttpObservation, instrument_http
from kortravelcommon.provider_keys import ProviderKeyError
from kortravelcommon.provider_keys.metrics import provider_keys_exposition
from kortravelcommon.secrets import (
    SECRET_KEY_MISSING,
    SECRET_KEY_MISSING_STATUS,
    SecretKeyMissing,
)
from kortravelcommon.validation import safe_validation_errors
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from sqlalchemy import text

from ktc import telemetry
from ktc.api import ops as ops_api
from ktc.api import router
from ktc.api.routes import REQUEST_VALUE_ERRORS
from ktc.core import database, ops_console
from ktc.core.access_log import install_log_redaction
from ktc.core.config import get_settings
from ktc.core.database import init_db
from ktc.core.security import (
    ADMIN_ACTOR_HEADER_NAME,
    ADMIN_PROXY_SECRET_HEADER_NAME,
    require_prometheus_access,
)
from ktc.services import provider_key_service, public_api_key_service


def _warn_on_risky_auth_config() -> None:
    """위험한 인증 구성을 기동 시 경고한다(차단하지는 않는다)."""
    settings = get_settings()
    logger = logging.getLogger("ktc.security")
    if settings.api_trusted_client_bypass_active:
        logger.warning(
            "API_TRUSTED_CLIENT_CIDRS 키 없는 우회가 활성화되었다. client IP는 "
            "FORWARDED_ALLOW_IPS=*에서 X-Forwarded-For로 위조될 수 있으니, "
            "FORWARDED_ALLOW_IPS를 실제 프록시 IP로 고정했는지 반드시 확인하라."
        )
    if settings.auth_required and not settings.KTC_ADMIN_PROXY_SECRET.strip():
        logger.warning(
            "auth_required 환경이지만 KTC_ADMIN_PROXY_SECRET이 비어 있어 관리자 API가 "
            "모두 403으로 차단된다(fail-closed). 관리자 기능을 쓰려면 비밀을 설정하라."
        )
    # 짧거나 예시 값인 `API_KEYS`는 요청마다 401로 드러나게 두지 않고 여기서 기동을 멈춘다.
    public_api_key_service.require_usable_server_keys(settings)
    # 형식이 틀린 암호화 키는 여기서 SecretKeyInvalid로 기동을 멈춘다(조용히 "없음"으로 넘기지 않는다).
    if provider_key_service.credential_cipher(settings) is None:
        logger.warning(
            "%s가 없어 설정 화면에서 외부 API 키를 저장할 수 없고(503 SECRET_KEY_MISSING), "
            "이미 저장한 키는 읽지 못한다.",
            provider_key_service.CREDENTIAL_KEY_ENV,
        )


@asynccontextmanager
async def _watch_provider_keys():
    """다른 프로세스에서 바꾼 외부 API 키를 30초 안에 쓰고, 지표가 읽을 상태를 갱신한다."""
    task = asyncio.create_task(provider_key_service.provider_keys(database.engine).watch())
    try:
        yield
    finally:
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task


@asynccontextmanager
async def lifespan(app: FastAPI):
    """애플리케이션 lifespan: 인증 구성 경고 후 DB를 준비하고 운영 콘솔 관측 기록을 연다."""
    _warn_on_risky_auth_config()
    await init_db()
    async with (
        _watch_provider_keys(),
        public_api_key_service.run_public_api_keys(database.engine),
        ops_console.api_lifespan(),
        ops_api.ops_lifespan(app.state.ops_runtime),
        telemetry.run_metrics_lifespan(enabled=get_settings().PROMETHEUS_METRICS_ENABLED),
    ):
        yield


def create_app() -> FastAPI:
    """애플리케이션 팩토리."""
    settings = get_settings()
    install_log_redaction()

    app = FastAPI(
        title="Travel Concierge Admin UI API",
        description="Travel Concierge Admin UI 운영 API",
        version="0.1.0",
        lifespan=lifespan,
        # 문서 화면은 로컬에서만 연다(공용 규약 S12). 명세 `/openapi.json`은 어디서나 준다.
        docs_url="/docs" if settings.is_local_env else None,
        redoc_url="/redoc" if settings.is_local_env else None,
    )

    # CORS: 개발·E2E에서 사용하는 프론트엔드 origin을 허용한다.
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_allow_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
        # 다른 origin의 화면도 오류를 알릴 때 쓸 요청 번호와, 다시 물을 때까지 기다릴 시간을 읽을 수 있어야 한다.
        expose_headers=["X-Request-ID", "Retry-After"],
    )

    @app.middleware("http")
    async def collect_http_metrics(request: Request, call_next):
        if not settings.PROMETHEUS_METRICS_ENABLED or request.scope["path"] in {
            "/health", "/readyz", "/metrics",
        }:
            return await call_next(request)

        def observe(sample: HttpObservation, response: Response | None) -> None:
            telemetry.record_http_request(
                method=sample.method,
                path=telemetry.request_path(request),
                status_code=sample.status_code,
                duration_seconds=sample.duration_seconds,
            )

        return await instrument_http(request.method, lambda: call_next(request), observe)

    # 운영 콘솔(T-221): 요청 로그는 요청 ID 안쪽(같은 ID를 기록), 요청 ID가 가장 바깥이다(나중에 더한 것이 바깥).
    # 수신 `X-Request-ID`는 관리자 proxy 비밀을 가진 BFF 요청에서만 믿는다(common 설계 §9.1).
    if settings.KTC_OPS_TELEMETRY_ENABLED:
        app.add_middleware(
            RequestLogMiddleware,
            sink=ops_console.request_sink,
            client_key=ops_console.request_client_key(),
            sample_rate=settings.KTC_OPS_REQUEST_LOG_SAMPLE_RATE,
        )
    app.add_middleware(RequestIdMiddleware, trust_incoming=ops_console.trust_request_id)

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
        detail = safe_validation_errors(
            exc.errors(), request=request, public_value_errors=REQUEST_VALUE_ERRORS
        )
        return JSONResponse(status_code=422, content={"detail": detail})

    # 외부 API 키의 저장과 읽기 실패(AC-16). 문구에는 이름만 있고 값과 암호문은 없다.
    @app.exception_handler(SecretKeyMissing)
    async def secret_key_missing(request: Request, exc: SecretKeyMissing) -> JSONResponse:
        return JSONResponse(
            status_code=SECRET_KEY_MISSING_STATUS,
            content={"detail": str(exc), "code": SECRET_KEY_MISSING},
            headers={"Cache-Control": "no-store"},
        )

    @app.exception_handler(ProviderKeyError)
    async def provider_key_error(request: Request, exc: ProviderKeyError) -> JSONResponse:
        headers = {"Cache-Control": "no-store"}
        if exc.retry_after is not None:
            headers["Retry-After"] = str(exc.retry_after)
        return JSONResponse(
            status_code=exc.status,
            content={"detail": str(exc), "code": exc.code},
            headers=headers,
        )

    @app.get("/")
    def read_root() -> dict[str, str]:
        return {
            "message": "Welcome to Travel Concierge Admin UI API",
            "status": "running",
        }

    @app.get("/health")
    def health() -> dict[str, str]:
        return liveness()

    @app.get("/version")
    def version() -> dict[str, str | None]:
        """지금 도는 API의 판과 소스 커밋. 커밋 없이 만든 이미지에서는 null이다."""
        return {
            "service": "kor-travel-concierge-api",
            "version": app.version,
            "commit": os.environ.get("KTC_GIT_COMMIT") or None,
        }

    async def _database_ping() -> None:
        async with database.engine.connect() as conn:
            await conn.execute(text("SELECT 1"))

    @app.get(
        "/readyz",
        responses={
            503: {
                "description": "DB에 닿지 못해 준비되지 않았다. 본문의 모양은 200과 같다.",
                "content": {"application/json": {"schema": {}}},
            }
        },
    )
    async def readyz() -> JSONResponse:
        """DB에 2초 안에 닿을 때만 준비 완료다. 실패 원문은 응답에 싣지 않는다."""
        probe = await bounded_probe(_database_ping, timeout_seconds=2.0)
        ready = isinstance(probe, ProbeSuccess)
        database_check: dict[str, object] = {
            "status": "ok" if ready else "error",
            "latency_ms": probe.latency_ms,
        }
        if not ready:
            database_check["error_type"] = probe.error_type
        return JSONResponse(
            status_code=readiness_status_code(ready),
            content={
                "status": "ok" if ready else "unavailable",
                "checks": {"database": database_check},
            },
            headers={"Cache-Control": "no-store"},
        )

    @app.get(
        "/metrics",
        include_in_schema=False,
        dependencies=[Depends(require_prometheus_access)],
    )
    async def prometheus_metrics() -> Response:
        engine = database.engine
        return Response(
            generate_latest()
            + provider_keys_exposition("ktc", provider_key_service.provider_keys(engine))
            + public_api_key_service.SERVER_KEY_USAGE.exposition()
            + public_api_key_service.public_api_keys(engine).exposition("ktc"),
            media_type=CONTENT_TYPE_LATEST,
        )

    app.include_router(router)
    # 운영 콘솔 `{ops}`(T-221): 실시간 채널·브리지·capabilities. 수명은 lifespan이 쥔다.
    app.state.ops_runtime = ops_api.OpsRuntime(settings)
    app.include_router(ops_api.build_router(app.state.ops_runtime))
    _describe_ops_proxy(app)
    return app


def _describe_ops_proxy(app: FastAPI) -> None:
    """실제 검증은 require_admin_proxy에서 수행한다. 두 헤더는 OR가 아닌 AND다."""
    generate = app.openapi

    def openapi():
        schema = generate()
        schemes = schema["components"].setdefault("securitySchemes", {})
        for name, header, description in (
            ("AdminProxy", ADMIN_PROXY_SECRET_HEADER_NAME, "신뢰된 관리자 프록시에서만 전달하는 내부 인증값"),
            ("AdminActor", ADMIN_ACTOR_HEADER_NAME, "프록시가 세션에서 확인한 운영 사용자. 작업별 권한 필요"),
        ):
            schemes[name] = {"type": "apiKey", "in": "header", "name": header, "description": description}
        for path, operations in schema["paths"].items():
            if path.startswith(ops_api.OPS_PREFIX + "/"):
                for method, operation in operations.items():
                    if method in {"get", "put", "post", "delete", "patch", "head", "options", "trace"}:
                        operation["security"] = [{"AdminProxy": [], "AdminActor": []}]
        return schema

    app.openapi = openapi


app = create_app()


if __name__ == "__main__":
    # 실행 환경은 Linux Docker 전용이다. Compose는 컨테이너 내부에서
    # `python -m ktc.cli api --host 0.0.0.0 --port 8000`으로 기동하고 host port 12601로
    # 매핑한다. WSL2 등에서 직접 실행할 때는 고정 라이브 포트 12601을 사용한다.
    uvicorn.run("main:app", host="0.0.0.0", port=12601, reload=True)
