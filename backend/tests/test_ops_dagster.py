"""공용 Dagster 목록과 상세로 옮긴 기존 관리 화면의 경계."""

import httpx
import pytest
from fastapi.testclient import TestClient
from ktc.api import ops_dagster

from .test_ops_live import _admin_headers, _app, _settings


def test_retired_dagster_summary_has_no_route():
    from main import app

    assert "/api/v1/admin/dagster/summary" not in app.openapi()["paths"]


@pytest.mark.parametrize(
    "group,statuses",
    [
        ("active", ["NOT_STARTED", "QUEUED", "STARTING", "STARTED", "CANCELING"]),
        ("finished", ["SUCCESS", "FAILURE", "CANCELED"]),
    ],
)
def test_ops_dagster_run_groups_are_scoped_and_paged(monkeypatch, group, statuses):
    settings = _settings()
    location = settings.KTC_DAGSTER_LOCATION

    async def fake_request(_client, method, url, *, json, **kwargs):
        variables = json["variables"]
        assert variables["filter"] == {
            "tags": [
                {"key": ".dagster/repository", "value": f"__repository__@{location}"}
            ],
            "statuses": statuses,
        }
        assert variables["limit"] == 31
        runs = [
            {
                "runId": str(i),
                "jobName": "concierge_batch",
                "status": statuses[0],
                "repositoryOrigin": {
                    "repositoryLocationName": location,
                    "repositoryName": "__repository__",
                },
            }
            for i in range(31)
        ]
        payload = {"runsOrError": {"__typename": "Runs", "results": runs}}
        return httpx.Response(
            200, request=httpx.Request(method, url), json={"data": payload}
        )

    monkeypatch.setattr(ops_dagster, "bounded_request", fake_request)
    app, _ = _app(settings)
    path = "/api/v1/admin/ops/dagster/runs"
    with TestClient(app, client=("127.0.0.1", 50000)) as client:
        assert client.get(path).status_code == 403
        headers = _admin_headers()
        params = {"page_size": 30, "group": group}
        result = client.get(path, params=params, headers=headers)
        assert (
            result.status_code == 200 and result.headers["cache-control"] == "no-store"
        )
        assert len(result.json()["data"]["items"]) == 30
        cursor = result.json()["meta"]["page"]["next_cursor"]
        assert cursor
        assert (
            client.get(path, params={"cursor": cursor}, headers=headers).status_code
            == 422
        )
        assert (
            client.get(
                path, params={**params, "status": "SUCCESS"}, headers=headers
            ).status_code
            == 422
        )
        assert (
            client.get(path, params={"group": "other"}, headers=headers).status_code
            == 422
        )


@pytest.mark.parametrize(
    "public,valid",
    [
        ("https://dagster.example.invalid/base/", True),
        ("https://user@example.invalid", False),
        ("https://example.invalid/?debug=true", False),
        ("javascript:alert(1)", False),
    ],
)
def test_ops_dagster_native_links_and_domain_tags(monkeypatch, public, valid):
    settings = _settings(KTC_DAGSTER_PUBLIC_URL=public)
    location = settings.KTC_DAGSTER_LOCATION
    run_id = "6cdef1b5-8104-486c-9556-b6621c404ffd"
    tags = [
        {"key": "dagster/max_runtime", "value": "600"},
        {"key": "concierge/crawl_run_id", "value": "25"},
    ]
    repo = {
        "__typename": "Repository",
        "name": "__repository__",
        "location": {"name": location},
        "pipelines": [{"isJob": True, "name": "concierge_batch"}],
        "sensors": [],
        "schedules": [],
        "assetNodes": [],
    }

    async def fake_request(_client, method, url, *, json, **kwargs):
        payload = {
            "repositoryOrError": repo,
            "runsOrError": {"__typename": "Runs", "results": []},
            "runOrError": {
                "__typename": "Run",
                "runId": run_id,
                "jobName": "concierge_batch",
                "status": "SUCCESS",
                "tags": tags,
                "repositoryOrigin": {
                    "repositoryLocationName": location,
                    "repositoryName": "__repository__",
                },
            },
        }
        return httpx.Response(
            200, request=httpx.Request(method, url), json={"data": payload}
        )

    monkeypatch.setattr(ops_dagster, "bounded_request", fake_request)
    app, _ = _app(settings)
    path = "/api/v1/admin/ops/dagster"
    with TestClient(
        app, client=("127.0.0.1", 50000), headers=_admin_headers()
    ) as client:
        catalog = client.get(path + "/catalog")
        detail = client.get(path + "/runs/" + run_id)
        assert catalog.json()["data"]["locations"][0]["jobs"][0]["label"] == "대량 수집"
        assert detail.json()["data"]["run"]["tags"] == {"concierge/crawl_run_id": "25"}
        assert detail.json()["data"]["run"]["max_runtime_ms"] == 600000
        if valid:
            assert catalog.headers["link"].endswith(
                f'/locations/__repository__%40{location}>; rel="alternate"'
            )
            assert detail.headers["link"] == f'<{public}runs/{run_id}>; rel="alternate"'
        else:
            assert "link" not in catalog.headers and "link" not in detail.headers
        for item in tags:
            item["value"] = "9999999999"
        run = client.get(path + "/runs/" + run_id).json()["data"]["run"]
        assert run["tags"] == {} and run["max_runtime_ms"] is None
        repo["location"]["name"] = "elsewhere"
        assert client.get(path + "/catalog").status_code == 503
