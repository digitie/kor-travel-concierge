"""생존 확인과 FastAPI 검증 응답에서 외부 의존성과 입력 노출을 막는다."""

import pytest
from fastapi.testclient import TestClient

from main import create_app


def test_health_and_validation_without_lifespan() -> None:
    app = create_app()

    @app.get("/validation-check")
    async def check(count: int) -> int:
        return count

    client = TestClient(app)
    assert client.get("/health").json() == {"status": "ok"}
    response = client.get("/validation-check?count=private-marker")
    assert response.status_code == 422
    error = response.json()["detail"][0]
    assert error["loc"] == ["query", "count"]
    assert set(error) == {"loc", "type", "msg"}
    assert "private-marker" not in response.text


@pytest.mark.parametrize(
    ("searched", "selected", "suffix", "message"),
    [
        ("2026-07-13T01:00:00", "2026-07-13T01:00:01Z", ["searched_at"], "timezone"),
        ("2026-07-13T01:00:00Z", "2026-07-13T01:00:01", ["selected_at"], "timezone"),
        ("2026-07-13T01:00:02Z", "2026-07-13T01:00:01Z", [], "선택 시각은 검색 시각보다"),
    ],
)
def test_selected_hit_public_errors_hide_request_values(searched, selected, suffix, message):
    client = TestClient(create_app())
    response = client.post(
        "/api/v1/destinations/unmatched/999999/resolve",
        json={
            "client_operation_id": "00000000-0000-4000-8000-000000000001",
            "expected_revision": 1,
            "action": "create_place",
            "selected_hit": {
                "provider": "kakao",
                "query": "private-marker",
                "name": "private-place",
                "lat": 37.0,
                "lon": 127.0,
                "searched_at": searched,
                "selected_at": selected,
            },
        },
    )
    assert response.status_code == 422
    (error,) = response.json()["detail"]
    assert set(error) == {"loc", "type", "msg"}
    assert error["loc"] == ["body", "selected_hit", *suffix]
    assert error["type"] == "value_error"
    assert message in error["msg"]
    for value in ("private-marker", "private-place", searched, selected):
        assert value not in response.text


@pytest.mark.parametrize(
    ("path", "body"),
    [
        ("/api/v1/destinations/1/correct", {"latitude": 37.0, "longitude": 127.0}),
        ("/api/v1/place-search/opinion", {"query": "q", "hits": [{"provider": "kakao", "name": "n", "latitude": 37.0}]}),
        (
            "/api/v1/destinations/unmatched/1/resolve",
            {"client_operation_id": "00000000-0000-4000-8000-000000000001", "expected_revision": 1,
             "action": "create_place", "longitude": 127.0},
        ),
        (
            # 새 이름이 함께 있어도 고른 검색 결과 안의 옛 이름을 조용히 버리지 않는다.
            "/api/v1/destinations/unmatched/1/resolve",
            {"client_operation_id": "00000000-0000-4000-8000-000000000001", "expected_revision": 1,
             "action": "create_place",
             "selected_hit": {"provider": "kakao", "query": "q", "name": "n", "lat": 37.0, "lon": 127.0,
                              "latitude": 37.0, "searched_at": "2026-11-11T00:00:00Z",
                              "selected_at": "2026-11-11T00:00:01Z"}},
        ),
    ],
)
def test_old_coordinate_names_are_rejected(path, body) -> None:
    """배포 전에 열어 둔 화면이 옛 이름을 보내면 조용히 버리지 않고 새로 고치라고 알린다."""
    response = TestClient(create_app()).post(path, json=body)
    assert response.status_code == 422
    (error,) = response.json()["detail"]
    assert "lat과 lon" in error["msg"]


def test_version_reports_service_and_commit(monkeypatch) -> None:
    client = TestClient(create_app())
    monkeypatch.delenv("KTC_GIT_COMMIT", raising=False)
    assert client.get("/version").json() == {
        "service": "kor-travel-concierge-api", "version": "0.1.0", "commit": None,
    }
    monkeypatch.setenv("KTC_GIT_COMMIT", "0" * 40)
    assert client.get("/version").json()["commit"] == "0" * 40


class _FakeConnection:
    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def execute(self, statement):
        return None


class _FakeEngine:
    def __init__(self, error: BaseException | None = None) -> None:
        self.error = error

    def connect(self):
        if self.error is not None:
            raise self.error
        return _FakeConnection()


def test_readyz_reports_database_reachability(monkeypatch) -> None:
    from ktc.core import database

    client = TestClient(create_app())
    monkeypatch.setattr(database, "engine", _FakeEngine())
    ok = client.get("/readyz")
    assert ok.status_code == 200
    assert ok.headers["cache-control"] == "no-store"
    assert ok.json()["status"] == "ok"
    assert ok.json()["checks"]["database"]["status"] == "ok"

    monkeypatch.setattr(
        database, "engine", _FakeEngine(OSError("db-host-secret-marker refused"))
    )
    down = client.get("/readyz")
    assert down.status_code == 503
    body = down.json()
    assert body["status"] == "unavailable"
    assert body["checks"]["database"] == {
        "status": "error",
        "latency_ms": body["checks"]["database"]["latency_ms"],
        "error_type": "OSError",
    }
    assert "db-host-secret-marker" not in down.text
    assert "503" in create_app().openapi()["paths"]["/readyz"]["get"]["responses"]
