"""관리자 기준 역할(viewer ⊂ operator ⊂ admin) 가드와 설정 화면 보안 경계(ADR-024)."""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from httpx import ASGITransport, AsyncClient
from kortravelcommon.ops.dagster_actions import DAGSTER_TARGETS
from kortravelcommon.ops.failure_actions import FAILURE_TARGETS

from ktc.api import ops_access
from ktc.core.admin_roles import ROLES_HEADER_NAME, method_role, request_roles
from ktc.core.config import Settings, get_settings
from ktc.core.database import get_repeatable_read_session, get_session
from ktc.services import audit_service, settings_service
from main import app

SECRET = "proxy-secret-with-enough-length"
STATIC_KEY = "fake-operator-key-0Qw8Zr2Lm5Tb7Xc4"


def _request(headers: dict[str, str]):
    return SimpleNamespace(headers=headers)


def _prod() -> Settings:
    return Settings(APP_ENV="production", API_AUTH_ENABLED=True, API_KEYS=STATIC_KEY,
                    KTC_ADMIN_PROXY_SECRET=SECRET)


def test_identifiers_follow_common_prefix():
    assert ROLES_HEADER_NAME == "X-KTC-Roles"


@pytest.mark.parametrize(("raw", "expected"), [
    ("viewer", ("viewer",)),
    ("Operator", ("viewer", "operator")),
    ("viewer, admin", ("viewer", "operator", "admin")),
])
def test_roles_header_expands_hierarchy(raw, expected):
    assert request_roles(_request({ROLES_HEADER_NAME: raw}), _prod()) == expected


@pytest.mark.parametrize("raw", [None, "", " , ", "root", "viewer,root", "destructive_admin", "a" * 200])
def test_production_fails_closed_on_missing_or_invalid_roles(raw):
    headers = {} if raw is None else {ROLES_HEADER_NAME: raw}
    with pytest.raises(HTTPException) as caught:
        request_roles(_request(headers), _prod())
    assert caught.value.status_code == 403


def test_local_without_header_is_single_admin_but_invalid_still_403():
    local = Settings(APP_ENV="local")
    assert request_roles(_request({}), local) == ("viewer", "operator", "admin")
    with pytest.raises(HTTPException):
        request_roles(_request({ROLES_HEADER_NAME: ""}), local)


def test_method_baseline():
    assert [method_role(m) for m in ("GET", "HEAD", "POST", "PUT", "PATCH", "DELETE")] == [
        "viewer", "viewer", "operator", "operator", "operator", "admin",
    ]


def test_ops_policy_intersects_session_roles():
    settings = Settings(KTC_OPS_USER_ROLES={
        "ops": ["viewer", "log_reader", "failure_operator", "destructive_admin"],
    })
    assert ops_access.policy(settings, "ops", ()).scopes == frozenset()
    viewer = ops_access.policy(settings, "ops", ("viewer",))
    assert "ops:read" in viewer.scopes and not viewer.actions
    operator = ops_access.policy(settings, "ops", ("viewer", "operator"))
    assert set(FAILURE_TARGETS) <= operator.actions
    assert "run.force_terminate" not in operator.actions
    assert "run.cancel" in operator.actions
    admin = ops_access.policy(settings, "ops", ("viewer", "operator", "admin"))
    assert admin.actions == frozenset({*FAILURE_TARGETS, *DAGSTER_TARGETS})


def test_ops_policy_for_accounts_not_listed():
    """관리 화면에서 만든 계정은 설정에 적지 않아도 계정의 권한만큼 운영 콘솔을 쓴다(ADR-56)."""
    settings = Settings(KTC_OPS_USER_ROLES={"listed": ["viewer"]})
    operator = ops_access.policy(settings, "second", ("viewer", "operator"))
    assert operator.scopes == {"ops:read", "ops:logs", "ops:metrics"}
    assert "run.cancel" in operator.actions and "run.force_terminate" not in operator.actions
    assert "run.force_terminate" in ops_access.policy(settings, "third", ("viewer", "operator", "admin")).actions
    assert ops_access.policy(settings, "fourth", ("viewer",)).actions == frozenset()
    assert ops_access.policy(settings, "fifth", ()).scopes == frozenset()
    # 다른 계정의 동작 기록은 관리자만 본다. 실시간 `action`에 필요한 권한은 아무에게도 주지 않는다.
    for roles, everyone in ((("viewer", "operator", "admin"), True), (("viewer", "operator"), False), ((), False)):
        access = ops_access.policy(settings, "second", roles)
        assert access.audit_actor == (None if everyone else "second")
        assert "ops:audit" not in access.scopes
    # 적은 계정은 관리자여도 적은 역할만 쓰고, 설정이 비면 아무도 쓰지 못한다.
    assert ops_access.policy(settings, "listed", ("viewer", "operator", "admin")).actions == frozenset()
    assert ops_access.policy(Settings(KTC_OPS_USER_ROLES={}), "second", ("admin",)).scopes == frozenset()


@pytest.fixture
def make_client(session_factory):
    def factory(settings: Settings) -> AsyncClient:
        async def override_session():
            async with session_factory() as s:
                yield s

        app.dependency_overrides[get_session] = override_session
        app.dependency_overrides[get_repeatable_read_session] = override_session
        app.dependency_overrides[get_settings] = lambda: settings
        return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")

    yield factory
    app.dependency_overrides.clear()


def _proxy(roles: str | None) -> dict[str, str]:
    headers = {"X-KTC-Actor": "admin", "X-KTC-Admin-Proxy-Secret": SECRET}
    if roles is not None:
        headers[ROLES_HEADER_NAME] = roles
    return headers


async def test_settings_reject_admin_api_key_and_require_admin_role_to_write(make_client, session):
    async with make_client(_prod()) as ac:
        static_key = {"X-API-Key": STATIC_KEY}
        assert (await ac.get("/api/v1/settings", headers=static_key)).status_code == 403
        assert (
            await ac.post("/api/v1/settings", headers=static_key, json={"ai_preprompt": "x"})
        ).status_code == 403
        assert (await ac.get("/api/v1/settings", headers=_proxy(None))).status_code == 403
        assert (await ac.get("/api/v1/settings", headers=_proxy("viewer"))).status_code == 200
        for roles in ("viewer", "operator"):
            denied = await ac.post(
                "/api/v1/settings", headers=_proxy(roles), json={"ai_preprompt": "x"}
            )
            assert denied.status_code == 403
        saved = await ac.post(
            "/api/v1/settings",
            headers=_proxy("admin"),
            json={"ai_preprompt": "규칙"},
        )
        assert saved.status_code == 200
    logs = [log for log in await audit_service.list_recent(session) if log.action == "settings.update"]
    assert json.loads(logs[0].payload_json) == {"actor": "admin", "ai_preprompt": "규칙"}


async def test_settings_are_not_saved_without_audit_log(make_client, session, monkeypatch):
    async def fail(*_args, **_kwargs):
        raise RuntimeError("audit down")

    monkeypatch.setattr(audit_service, "record", fail)
    async with make_client(_prod()) as ac:
        with pytest.raises(RuntimeError, match="audit down"):
            await ac.post("/api/v1/settings", headers=_proxy("admin"), json={"ai_preprompt": "기록 없음"})
    assert await settings_service.get_setting(session, "ai_preprompt") is None


async def test_admin_me_reports_actor_and_expanded_roles(make_client):
    async with make_client(_prod()) as ac:
        me = await ac.get("/api/v1/admin/me", headers=_proxy("operator"))
        missing = await ac.get("/api/v1/admin/me", headers=_proxy(None))
    assert me.json() == {"actor": "admin", "roles": ["viewer", "operator"]}
    assert missing.status_code == 403


async def test_admin_paths_follow_role_grades(make_client):
    async with make_client(_prod()) as ac:
        viewer_keys = await ac.get("/api/v1/admin/public-api-keys", headers=_proxy("viewer"))
        operator_create = await ac.post(
            "/api/v1/admin/public-api-keys", headers=_proxy("operator"), json={"label": "x", "per_minute": 60, "per_day": 1000}
        )
        admin_create = await ac.post(
            "/api/v1/admin/public-api-keys", headers=_proxy("admin"), json={"label": "x", "per_minute": 60, "per_day": 1000}
        )
        key_id = admin_create.json()["item"]["id"]
        operator_revoke = await ac.delete(
            f"/api/v1/admin/public-api-keys/{key_id}", headers=_proxy("operator")
        )
        viewer_logins = await ac.get("/api/v1/admin/login-events", headers=_proxy("viewer"))
        admin_logins = await ac.get("/api/v1/admin/login-events", headers=_proxy("admin"))
        viewer_write = await ac.post("/api/v1/harvest", headers=_proxy("viewer"), json={})
        # 로그인 경계(세션 전)는 역할 없이 proxy 비밀만 요구한다.
        auth_event = await ac.post(
            "/api/v1/admin/auth-events",
            headers={"X-KTC-Actor": "ui-auth", "X-KTC-Admin-Proxy-Secret": SECRET},
            json={"event_type": "login", "outcome": "failed"},
        )
    assert viewer_keys.status_code == 200
    assert operator_create.status_code == 403
    assert admin_create.status_code == 200
    assert operator_revoke.status_code == 403
    assert viewer_logins.status_code == 403
    assert admin_logins.status_code == 200
    assert viewer_write.status_code == 403
    assert auth_event.status_code == 200


async def test_database_check(make_client):
    async with make_client(_prod()) as ac:
        path = "/api/v1/admin/api-checks/"
        assert (await ac.post(path + "database", headers=_proxy("operator"))).status_code == 403
        assert (await ac.post(path + "Database", headers=_proxy("admin"))).status_code == 404
        result = (await ac.post(path + "database", headers=_proxy("admin"))).json()
    assert result == {"id": "database", "status": "ok", "elapsed_ms": result["elapsed_ms"]}
    assert result["elapsed_ms"] >= 0
