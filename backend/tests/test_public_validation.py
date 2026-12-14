"""생존 확인과 FastAPI 검증 응답에서 외부 의존성과 입력 노출을 막는다."""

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
