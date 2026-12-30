"""API 인증(인증 코드) 동작 테스트.

로컬 환경에서는 인증 없이 통과하고, 비-local 환경에서는 `X-API-Key`를 요구하는지
검증한다. 인증 정책은 `Settings`에만 의존하므로 `get_settings`를 오버라이드해
환경을 모사한다. 외부에 발급한 키의 조건과 관리 API는 `test_public_api_keys.py`에 있다.
"""

from __future__ import annotations

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text

from ktc.core import database
from ktc.core.config import Settings, get_settings
from ktc.core.database import get_repeatable_read_session, get_session
from ktc.core.security import is_read_scope_path
from ktc.services import place_service
from main import app
from tests.external_keys import issue_key

# 운영에서 받는 길이(32자 이상)의 가짜 값이다.
PROD_API_KEY = "fake-operator-key-0Qw8Zr2Lm5Tb7Xc4"
OTHER_API_KEY = "fake-operator-key-9Hs3Vn6Kd1Pf8Yg2"


def _make_client(session_factory, settings: Settings) -> AsyncClient:
    async def override_get_session():
        async with session_factory() as s:
            yield s

    async def override_repeatable_read_session():
        async with session_factory() as s:
            yield s

    app.dependency_overrides[get_session] = override_get_session
    app.dependency_overrides[
        get_repeatable_read_session
    ] = override_repeatable_read_session
    app.dependency_overrides[get_settings] = lambda: settings
    transport = ASGITransport(app=app)
    return AsyncClient(transport=transport, base_url="http://test")


@pytest_asyncio.fixture
async def prod_client(session_factory):
    """인증이 강제되는 비-local 환경 클라이언트."""
    settings = Settings(
        APP_ENV="production",
        API_AUTH_ENABLED=True,
        API_KEYS=f"{PROD_API_KEY},{OTHER_API_KEY}",
    )
    async with _make_client(session_factory, settings) as ac:
        yield ac
    app.dependency_overrides.clear()


@pytest_asyncio.fixture
async def local_client(session_factory):
    """로컬 환경 클라이언트(인증 우회)."""
    settings = Settings(APP_ENV="local")
    async with _make_client(session_factory, settings) as ac:
        yield ac
    app.dependency_overrides.clear()


async def test_local_env_bypasses_auth(local_client):
    """로컬 실행은 인증 코드 없이도 동작한다."""
    resp = await local_client.get("/api/v1/runs")
    assert resp.status_code == 200


async def test_non_local_requires_api_key(prod_client):
    """비-local 환경에서 인증 코드 없는 요청은 401."""
    resp = await prod_client.get("/api/v1/runs")
    assert resp.status_code == 401


async def test_non_local_rejects_wrong_key(prod_client):
    resp = await prod_client.get("/api/v1/runs", headers={"X-API-Key": "wrong"})
    assert resp.status_code == 401


async def test_non_local_accepts_valid_key(prod_client):
    resp = await prod_client.get("/api/v1/runs", headers={"X-API-Key": PROD_API_KEY})
    assert resp.status_code == 200


async def test_list_reads_in_a_separate_repeatable_read_session(
    session_factory, monkeypatch
):
    """인증과 따로 연 session에서 목록 transaction 격리를 보장한다."""
    settings = Settings(APP_ENV="production", API_AUTH_ENABLED=True, API_KEYS="")
    api_key = (await issue_key(session_factory)).value

    observed: dict[str, str] = {}
    original_list = place_service.list_place_summaries_page

    async def observed_list(session, **kwargs):
        observed["isolation"] = str(
            await session.scalar(text("SHOW transaction_isolation"))
        )
        return await original_list(session, **kwargs)

    monkeypatch.setattr(database, "async_session_factory", session_factory)
    monkeypatch.setattr(place_service, "list_place_summaries_page", observed_list)
    async with _make_client(session_factory, settings) as ac:
        # 테스트 override가 아닌 실제 목록 전용 dependency를 사용한다.
        app.dependency_overrides.pop(get_repeatable_read_session)
        response = await ac.get(
            "/api/v1/destinations", headers={"X-API-Key": api_key}
        )

    assert response.status_code == 200
    assert observed == {"isolation": "repeatable read"}
    app.dependency_overrides.clear()


async def test_admin_proxy_bypasses_public_api_key(session_factory):
    settings = Settings(
        APP_ENV="production",
        API_AUTH_ENABLED=True,
        API_KEYS="",
        KTC_ADMIN_PROXY_SECRET="proxy-secret-with-enough-length",
    )
    async with _make_client(session_factory, settings) as ac:
        resp = await ac.get(
            "/api/v1/admin/login-events",
            headers={
                "X-KTC-Actor": "admin",
                "X-KTC-Admin-Proxy-Secret": "proxy-secret-with-enough-length",
                "X-KTC-Roles": "admin",
            },
        )
        assert resp.status_code == 200
    app.dependency_overrides.clear()


async def test_admin_proxy_rejects_missing_or_wrong_secret(session_factory):
    settings = Settings(
        APP_ENV="production",
        API_AUTH_ENABLED=True,
        API_KEYS="",
        KTC_ADMIN_PROXY_SECRET="proxy-secret-with-enough-length",
    )
    async with _make_client(session_factory, settings) as ac:
        missing = await ac.get(
            "/api/v1/admin/login-events",
            headers={"X-KTC-Actor": "admin"},
        )
        wrong = await ac.get(
            "/api/v1/admin/login-events",
            headers={
                "X-KTC-Actor": "admin",
                "X-KTC-Admin-Proxy-Secret": "wrong-secret",
            },
        )
        ok = await ac.get(
            "/api/v1/admin/login-events",
            headers={
                "X-KTC-Actor": "admin",
                "X-KTC-Admin-Proxy-Secret": "proxy-secret-with-enough-length",
                "X-KTC-Roles": "admin",
            },
        )

    assert missing.status_code == 403
    assert wrong.status_code == 403
    assert ok.status_code == 200
    app.dependency_overrides.clear()


async def test_trusted_client_cidr_bypasses_key_when_enabled(session_factory):
    """키 없는 CIDR 우회는 명시 활성화해도 read 공급 경로만 허용한다."""
    settings = Settings(
        APP_ENV="production",
        API_AUTH_ENABLED=True,
        API_KEYS="",
        API_TRUSTED_CLIENT_CIDRS="127.0.0.0/8",
        API_TRUSTED_CLIENT_BYPASS_ENABLED=True,
    )
    async with _make_client(session_factory, settings) as ac:
        read_resp = await ac.get("/api/v1/destinations")
        admin_resp = await ac.get("/api/v1/runs")
        assert read_resp.status_code == 200
        assert admin_resp.status_code == 403
    app.dependency_overrides.clear()


async def test_trusted_client_cidr_ignored_without_enable_flag(session_factory):
    """활성 플래그 없이 CIDR만 설정하면 우회되지 않는다(스푸핑 위험 차단)."""
    settings = Settings(
        APP_ENV="production",
        API_AUTH_ENABLED=True,
        API_KEYS="",
        API_TRUSTED_CLIENT_CIDRS="127.0.0.0/8",
        # API_TRUSTED_CLIENT_BYPASS_ENABLED 기본 False
    )
    async with _make_client(session_factory, settings) as ac:
        resp = await ac.get("/api/v1/runs")
        assert resp.status_code == 401
    app.dependency_overrides.clear()


async def test_deny_all_when_auth_required_but_no_keys(session_factory):
    """인증이 필요한데 정적/공개 키가 모두 없으면 전부 거부한다."""
    settings = Settings(APP_ENV="production", API_AUTH_ENABLED=True, API_KEYS="")
    async with _make_client(session_factory, settings) as ac:
        resp = await ac.get("/api/v1/runs")
        assert resp.status_code == 401
    app.dependency_overrides.clear()


async def test_admin_proxy_rejected_outside_trusted_cidr(session_factory):
    """올바른 secret이어도 peer가 신뢰 CIDR 밖이면 관리자 API는 403."""
    settings = Settings(
        APP_ENV="production",
        API_AUTH_ENABLED=True,
        API_KEYS="",
        KTC_ADMIN_PROXY_SECRET="proxy-secret-with-enough-length",
        # 127.0.0.1(테스트 peer)을 포함하지 않는 CIDR로 좁힌다.
        KTC_ADMIN_TRUSTED_PROXY_CIDRS="10.123.0.0/24",
    )
    async with _make_client(session_factory, settings) as ac:
        resp = await ac.get(
            "/api/v1/admin/login-events",
            headers={
                "X-KTC-Actor": "admin",
                "X-KTC-Admin-Proxy-Secret": "proxy-secret-with-enough-length",
                "X-KTC-Roles": "admin",
            },
        )
        assert resp.status_code == 403
    app.dependency_overrides.clear()


async def test_health_is_open_without_key(prod_client):
    """health/liveness는 버전·인증과 무관하게 열려 있다."""
    resp = await prod_client.get("/health")
    assert resp.status_code == 200


async def test_login_event_retention_cap(session_factory, monkeypatch):
    """감사 로그가 보존 상한을 넘으면 오래된 행부터 정리된다."""
    from ktc.services import login_event_service

    class _CappedSettings:
        LOGIN_AUDIT_MAX_ROWS = 3

    monkeypatch.setattr(login_event_service, "get_settings", lambda: _CappedSettings())
    async with session_factory() as session:
        for _ in range(6):
            await login_event_service.record(
                session,
                event_type="login",
                outcome="denied",
                attempted_username="admin",
                reason="invalid_credentials",
                client_ip=None,
                user_agent=None,
                next_path=None,
            )
        rows = await login_event_service.list_recent(session, limit=100)
        assert len(rows) == 3


def test_settings_auth_required_rules():
    """auth_required 규칙: local 우회, 비-local 요구, 플래그 강제."""
    assert Settings(APP_ENV="local").auth_required is False
    assert Settings(APP_ENV="test").auth_required is False
    assert Settings(APP_ENV="production").auth_required is True
    assert Settings(APP_ENV="local", API_AUTH_ENABLED=True).auth_required is True


@pytest.mark.parametrize(
    "path",
    [
        "/api/v1/destinations",
        "/api/v1/destinations/facets",
        "/api/v1/destinations/export",
        "/api/v1/destinations/123/detail",
        "/api/v1/features/snapshot",
        "/api/v1/features/changes",
        "/api/v1/themes",
        "/api/v1/themes/places",
        "/api/v1/themes/video/abc_123/places",
        "/api/v1/categories",
        "/api/v1/categories/match",
    ],
)
def test_read_scope_policy_allows_only_declared_supply_paths(path):
    assert is_read_scope_path("GET", path) is True
    assert is_read_scope_path("HEAD", path) is True


@pytest.mark.parametrize(
    "method,path",
    [
        ("POST", "/api/v1/destinations"),
        ("GET", "/api/v1/runs"),
        ("GET", "/api/v1/runs/queue"),
        ("GET", "/api/v1/destinations/unmatched"),
        ("GET", "/api/v1/destinations/candidates/1/detail"),
        ("GET", "/api/v1/destinations/not-a-number/detail"),
        ("GET", "/api/v1/features/internal"),
        ("GET", "/api/v1/themes/internal"),
        ("GET", "/api/v1/categories/internal"),
    ],
)
def test_read_scope_policy_denies_unmatched_paths_by_default(method, path):
    assert is_read_scope_path(method, path) is False


async def test_read_key_allows_supply_and_denies_write_and_internal_gets(
    session_factory,
):
    settings = Settings(APP_ENV="production", API_AUTH_ENABLED=True, API_KEYS="")
    api_key = (await issue_key(session_factory)).value

    headers = {"X-API-Key": api_key}
    async with _make_client(session_factory, settings) as ac:
        destinations = await ac.get("/api/v1/destinations", headers=headers)
        snapshot = await ac.get("/api/v1/features/snapshot", headers=headers)
        harvest = await ac.post("/api/v1/harvest", headers=headers, json={})
        delete_place = await ac.delete("/api/v1/destinations/1", headers=headers)
        settings_get = await ac.get("/api/v1/settings", headers=headers)
        run_queue = await ac.get("/api/v1/runs/queue", headers=headers)
        unmatched = await ac.get("/api/v1/destinations/unmatched", headers=headers)
        candidate = await ac.get(
            "/api/v1/destinations/candidates/1/detail", headers=headers
        )

    assert destinations.status_code == 200
    assert snapshot.status_code == 200
    assert harvest.status_code == 403
    assert delete_place.status_code == 403
    assert settings_get.status_code == 403
    assert run_queue.status_code == 403
    assert unmatched.status_code == 403
    assert candidate.status_code == 403
    app.dependency_overrides.clear()


async def test_static_key_is_header_only_and_header_wins_over_query(session_factory):
    settings = Settings(APP_ENV="production", API_AUTH_ENABLED=True, API_KEYS=PROD_API_KEY)
    read_key = (await issue_key(session_factory)).value

    async with _make_client(session_factory, settings) as ac:
        static_query = await ac.get(f"/api/v1/destinations?key={PROD_API_KEY}")
        static_header = await ac.get("/api/v1/runs", headers={"X-API-Key": PROD_API_KEY})
        wrong_header = await ac.get(
            "/api/v1/destinations", params={"key": read_key}, headers={"X-API-Key": "invalid-header"}
        )
        wrong_query = await ac.get(
            "/api/v1/runs?key=invalid-query", headers={"X-API-Key": PROD_API_KEY}
        )
        twice = await ac.get(
            "/api/v1/runs", headers=[("X-API-Key", PROD_API_KEY), ("X-API-Key", PROD_API_KEY)]
        )

    assert static_query.status_code == 403
    assert static_header.status_code == 200
    assert wrong_header.status_code == 401
    assert wrong_header.headers["www-authenticate"] == "X-API-Key"
    assert wrong_query.status_code == 200
    assert twice.status_code == 401
    app.dependency_overrides.clear()


async def test_every_listed_static_key_works(prod_client):
    """목록에 새 키를 더했다가 옛 키를 빼는 방법으로 끊김 없이 바꾼다."""
    for key in (PROD_API_KEY, OTHER_API_KEY):
        assert (await prod_client.get("/api/v1/runs", headers={"X-API-Key": key})).status_code == 200


@pytest.mark.parametrize(("new", "old", "status"), [
    (PROD_API_KEY, None, 200),
    (PROD_API_KEY, PROD_API_KEY, 200),
    (PROD_API_KEY, "", 200),
    ("", PROD_API_KEY, 200),
    (PROD_API_KEY, OTHER_API_KEY, 401),
    (PROD_API_KEY, "wrong", 401),
    ("wrong", PROD_API_KEY, 401),
    ("wrong", None, 401),
])
async def test_both_header_names_carry_the_key(prod_client, new, old, status):
    """두 이름 가운데 하나만 와도 받고, 둘이 다르면 둘 다 아는 키여도 거절한다."""
    headers = {"X-KTC-Api-Key": new} | ({} if old is None else {"X-API-Key": old})
    assert (await prod_client.get("/api/v1/runs", headers=headers)).status_code == status


async def test_conflicting_headers_answer_like_a_missing_key(session_factory):
    """키 없는 요청을 받는 CIDR에서 와도, 주소에 맞는 키가 있어도 통과하지 못한다."""
    settings = Settings(
        APP_ENV="production", API_KEYS=PROD_API_KEY, FORWARDED_ALLOW_IPS="127.0.0.1",
        API_TRUSTED_CLIENT_BYPASS_ENABLED=True, API_TRUSTED_CLIENT_CIDRS="127.0.0.0/8",
    )
    assert settings.api_trusted_client_bypass_active
    read_key = (await issue_key(session_factory)).value
    conflict = {"X-KTC-Api-Key": PROD_API_KEY, "X-API-Key": "wrong"}
    async with _make_client(session_factory, settings) as ac:
        assert (await ac.get("/api/v1/destinations")).status_code == 200
        refused = await ac.get("/api/v1/destinations", headers=conflict)
        with_query = await ac.get("/api/v1/destinations", headers=conflict, params={"key": read_key})
    async with _make_client(session_factory, Settings(APP_ENV="production", API_KEYS=PROD_API_KEY)) as ac:
        missing = await ac.get("/api/v1/destinations")
    for response in (refused, with_query):
        assert (response.status_code, response.json()) == (missing.status_code, missing.json()) == (401, missing.json())
        assert response.headers["www-authenticate"] == missing.headers["www-authenticate"]
    app.dependency_overrides.clear()


async def test_new_header_does_not_open_the_admin_proxy(prod_client):
    """새 이름은 관리자 proxy의 헤더로 치지 않지만, 다른 proxy 헤더가 함께 오면 전처럼 거절한다."""
    key = {"X-KTC-Api-Key": PROD_API_KEY}
    assert (await prod_client.get("/api/v1/runs", headers=key | {"X-KTC-Actor": "forged"})).status_code == 403
    assert (await prod_client.get("/api/v1/admin/me", headers=key)).status_code == 403


@pytest.mark.parametrize(("env", "status"), [("production", 404), ("local", 200), ("e2e", 200)])
async def test_documentation_pages_open_only_locally(monkeypatch, env, status):
    import main

    monkeypatch.setattr(main, "get_settings", lambda: Settings(APP_ENV=env))
    transport = ASGITransport(app=main.create_app())
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        for path in ("/docs", "/redoc"):
            assert (await ac.get(path)).status_code == status
        assert (await ac.get("/openapi.json")).status_code == 200


@pytest.mark.parametrize("header", ["X-KTC-Api-Key", "X-API-Key"])
async def test_repeated_blank_header_cannot_fall_back_to_an_alias(prod_client, header):
    """비어 있어도 같은 헤더의 중복을 키 목록에서 지우지 않는다."""
    alias = "X-API-Key" if header == "X-KTC-Api-Key" else "X-KTC-Api-Key"
    headers = [(header, ""), (header, ""), (alias, PROD_API_KEY)]
    assert (await prod_client.get("/api/v1/runs", headers=headers)).status_code == 401


async def test_static_key_metrics_identify_list_positions_without_values(prod_client, monkeypatch):
    """고정 목록은 승인한 항목만 이름으로 세고 거절된 주소 키는 세지 않는다."""
    from kortravelcommon.service_tokens import ServiceTokenUsage

    from ktc.core.security import require_prometheus_access
    from ktc.services import public_api_key_service

    usage = ServiceTokenUsage("ktc")
    monkeypatch.setattr(public_api_key_service, "SERVER_KEY_USAGE", usage)
    monkeypatch.setitem(app.dependency_overrides, require_prometheus_access, lambda: None)
    for key in (PROD_API_KEY, OTHER_API_KEY, OTHER_API_KEY):
        response = await prod_client.get("/api/v1/runs", headers={"X-API-Key": key})
        assert response.status_code == 200
    assert (await prod_client.get("/api/v1/runs", params={"key": PROD_API_KEY})).status_code == 403
    metrics = await prod_client.get("/metrics")
    assert metrics.status_code == 200
    assert PROD_API_KEY not in metrics.text and OTHER_API_KEY not in metrics.text
    for index in (1, 2):
        sample = f'ktc_service_token_requests_total{{key="api-key-{index}",slot="current"}} {index}'
        assert sample in metrics.text.splitlines()
