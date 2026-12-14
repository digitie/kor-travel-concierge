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
                "latitude": 37.0,
                "longitude": 127.0,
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
