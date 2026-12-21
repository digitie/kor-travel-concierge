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
        if variables["cursor"] is None:
            runs[29]["repositoryOrigin"]["repositoryName"] = "other"
        else:
            assert variables["cursor"] == "29"
            del runs[29]["runId"]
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
        assert len(result.json()["data"]["items"]) == 29
        cursor = result.json()["meta"]["page"]["next_cursor"]
        assert cursor
        assert client.get(path, params={**params, "cursor": cursor}, headers=headers).status_code == 503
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
            "runsOrError": {
                "__typename": "Runs",
                "results": [
                    {
                        "runId": str(i),
                        "jobName": "concierge_batch",
                        "status": status,
                        "repositoryOrigin": {
                            "repositoryLocationName": location,
                            "repositoryName": "__repository__" if i < 3 else "other",
                        },
                    }
                    for i, status in enumerate(["SUCCESS", "CANCELED", "CANCELING", "FAILURE"])
                ],
            },
            "runOrError": {
                "__typename": "Run",
                "runId": run_id,
                "jobName": "concierge_batch",
                "status": "SUCCESS",
                "stepStats": [
                    {"stepKey": "load", "status": "SUCCESS", "attempts": [{}, {}]},
                    {"stepKey": "other", "status": "NEW", "attempts": []},
                ],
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
        job = catalog.json()["data"]["locations"][0]["jobs"][0]
        assert job["label"] == "대량 수집"
        assert job["stats_7d"]["runs"] == 3
        assert job["stats_7d"]["success_rate"] == 0.5
        assert detail.json()["data"]["run"]["tags"] == {"concierge/crawl_run_id": "25"}
        assert detail.json()["data"]["run"]["max_runtime_ms"] == 600000
        step, other = detail.json()["data"]["steps"]
        assert [a["status"] for a in step["attempts"]] == ["RETRYING", "SUCCEEDED"]
        assert other["status"] == "PENDING"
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


@pytest.mark.parametrize("invalid", ["id", "repository", "missing", "PythonError"])
def test_scope_precedes_dagster_event_read(monkeypatch, invalid):
    settings = _settings()
    run_id = "6cdef1b5-8104-486c-9556-b6621c404ffd"
    origin = {"repositoryLocationName": settings.KTC_DAGSTER_LOCATION, "repositoryName": "__repository__"}
    if invalid == "repository":
        origin["repositoryName"] = "other"
    if invalid == "missing":
        del origin["repositoryName"]
    node = {
        "__typename": "PythonError" if invalid == "PythonError" else "Run",
        "runId": "other" if invalid == "id" else run_id, "repositoryOrigin": origin,
    }
    calls = []

    async def fake_request(_client, method, url, *, json, **kwargs):
        calls.append(json["operationName"])
        return httpx.Response(200, request=httpx.Request(method, url), json={"data": {"runOrError": node}})

    monkeypatch.setattr(ops_dagster, "bounded_request", fake_request)
    app, _ = _app(settings)
    with TestClient(app, client=("127.0.0.1", 50000), headers=_admin_headers()) as client:
        response = client.get(f"/api/v1/admin/ops/dagster/runs/{run_id}/events")
        assert response.status_code == (503 if invalid == "PythonError" else 404)
    assert calls == ["KtOpsConciergeRun"]


def test_event_filter_preserves_raw_cursor_and_rejects_malformed_pages(monkeypatch):
    settings = _settings()
    run_id = "6cdef1b5-8104-486c-9556-b6621c404ffd"
    node = {
        "__typename": "Run", "runId": run_id,
        "repositoryOrigin": {"repositoryLocationName": settings.KTC_DAGSTER_LOCATION,
                             "repositoryName": "__repository__"},
    }
    row = {"runId": run_id, "timestamp": "1010000", "level": "CRITICAL", "stepKey": "load",
           "message": "token=fixture-secret"}
    first = {
        "__typename": "EventConnection", "hasMore": True, "cursor": "native-next",
        "events": [{**row, "level": "ERROR"}, {**row, "stepKey": "different"}],
    }
    page = first
    after = []

    async def fake_request(_client, method, url, *, json, **kwargs):
        if json["operationName"] == "KtOpsConciergeRunEvents":
            after.append(json["variables"]["cursor"])
        return httpx.Response(200, request=httpx.Request(method, url),
                              json={"data": {"runOrError": node, "logsForRun": page}})

    monkeypatch.setattr(ops_dagster, "bounded_request", fake_request)
    app, _ = _app(settings)
    path = f"/api/v1/admin/ops/dagster/runs/{run_id}/events"
    with TestClient(app, client=("127.0.0.1", 50000), headers=_admin_headers()) as client:
        params = {"errors_only": "true", "min_level": "CRITICAL", "step_key": "load"}
        data = client.get(path, params=params).json()
        assert data["data"] == {"items": []}
        cursor = data["meta"]["page"]["next_cursor"]
        assert cursor and cursor != "native-next"
        assert client.get(path, params={"cursor": cursor}).status_code == 422
        params["cursor"] = cursor
        # 등급 필터에 걸리는 행도 페이지 전체의 출처 검증을 통과해야 한다.
        for scope in ({}, {"runId": None}, {"runId": "other"}):
            invalid = {"timestamp": "1010001", "level": "INFO", **scope}
            page = {**first, "cursor": "raw-other", "events": [row, invalid]}
            failed = client.get(path, params=params)
            assert failed.status_code == 503
            assert "next_cursor" not in failed.text and "raw-other" not in failed.text
        for patch in (
            {}, {"cursor": "x" * 2048}, {"cursor": None}, {"cursor": " "}, {"cursor": 1}, {"hasMore": 1}, {"hasMore": None},
            {"hasMore": False, "events": [{}, None]}, {"hasMore": False, "events": {}},
            {"hasMore": False, "events": [{**row, "timestamp": "fixture-secret"}]},
        ):
            page = {**first, **patch}
            failed = client.get(path, params=params)
            assert failed.status_code == 503 and "fixture-secret" not in failed.text
        page = {**first, "hasMore": False, "events": [{**row, "timestamp": None}, row, row]}
        final = client.get(path, params=params)
        assert after[0] is None and set(after[1:]) == {"native-next"}
        assert "fixture-secret" not in final.text
        assert [i["log_id"] for i in final.json()["data"]["items"]] == [
            f"{run_id}:1010000:native-next:1", f"{run_id}:1010000:native-next:2",
        ]
        assert final.json()["meta"]["page"]["next_cursor"] is None
