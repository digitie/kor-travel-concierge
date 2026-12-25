"""Compose healthcheck 계약(H1) — 점검마다 인터프리터를 띄우지 않는 curl exec probe.

외부 서비스/DB 접근 없이 저장소의 compose·Dockerfile 선언과, 선언된 argv를 호스트 curl로
로컬 HTTP 서버에 실제로 실행한 판정을 함께 본다.
"""

from __future__ import annotations

import re
import shutil
import socket
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
import yaml

from ktc.core.config import Settings

ROOT = Path(__file__).resolve().parents[2]

CURL_PROBE = [
    "CMD", "curl", "-q", "--silent", "--fail", "--location", "--max-redirs", "0",
    "--max-time", "2", "--max-filesize", "1048576", "--noproxy", "*", "--output", "/dev/null",
]


def _services() -> dict:
    return yaml.safe_load((ROOT / "docker-compose.yml").read_text(encoding="utf-8"))["services"]


def _api_probe_argv(port: int) -> list[str]:
    argv = list(_services()["api"]["healthcheck"]["test"][1:])
    assert argv[-1] == "http://127.0.0.1:8000/health"
    argv[-1] = f"http://127.0.0.1:{port}/health"
    return argv


def test_api_health_is_exec_form_curl_without_an_interpreter():
    assert _services()["api"]["healthcheck"]["test"] == [*CURL_PROBE, "http://127.0.0.1:8000/health"]


def test_api_health_cadence_is_at_least_thirty_seconds_and_keeps_failure_window():
    hc = _services()["api"]["healthcheck"]
    assert (hc["interval"], hc["timeout"], hc["retries"], hc["start_period"], hc["start_interval"]) == (
        "30s", "3s", 4, "30s", "5s",
    )


def test_mcp_port_is_the_same_in_compose_and_settings_default():
    mcp = _services()["mcp"]
    published = [str(port).rsplit(":", 1)[-1] for port in mcp["ports"]]
    default = str(Settings.model_fields["MCP_PORT"].default)
    assert published == [default]
    assert str(mcp["environment"]["MCP_PORT"]) == default


def test_no_compose_healthcheck_spawns_python_or_node_or_a_shell():
    for name, service in _services().items():
        test = (service.get("healthcheck") or {}).get("test")
        if test is None:
            continue
        assert isinstance(test, list) and test[0] == "CMD", name
        assert test[1] not in {"python", "python3", "node", "sh", "bash"}, name
        interval = service["healthcheck"].get("interval", "30s")
        assert int(re.fullmatch(r"(\d+)s", interval).group(1)) >= 30, name


@pytest.mark.parametrize("name", ["api", "frontend", "dagster-code-server"])
def test_forking_project_containers_run_under_init(name):
    assert _services()[name].get("init") is True


def test_runtime_image_installs_curl_for_the_health_probe():
    dockerfile = (ROOT / "Dockerfile.python").read_text(encoding="utf-8")
    start = re.search(r"^FROM python:[0-9.]+-slim-trixie@sha256:[0-9a-f]{64} AS runtime$", dockerfile, re.M)
    assert start is not None
    runtime = dockerfile[start.start():dockerfile.index("FROM runtime AS dagster")]
    install = re.search(r"apt-get install -y --no-install-recommends(.*?)&& rm -rf /var/lib/apt/lists/\*", runtime, re.S)
    assert install is not None
    assert "curl" in install.group(1).split()
    assert not re.search(r"apt-get (purge|remove|autoremove)[^\n]*curl", dockerfile)
    # 최종 기본 target(api)이 runtime 위에 있어 curl을 그대로 가진다.
    # 기본 최종 target은 api다. 그 뒤에는 소스 커밋만 적는다.
    assert dockerfile.rpartition("\nFROM ")[2].splitlines()[0] == "runtime AS api"


needs_curl = pytest.mark.skipif(shutil.which("curl") is None, reason="호스트 curl이 필요하다.")


class _Server:
    def __init__(self, handler: type[BaseHTTPRequestHandler]):
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    def __enter__(self) -> int:
        self.thread.start()
        return self.server.server_port

    def __exit__(self, *_exc):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)


@needs_curl
@pytest.mark.parametrize(
    ("status", "body", "expected"),
    [
        (200, b"ok", 0),
        (204, b"", 0),
        (299, b"ok", 0),
        (302, b"", 47),
        (503, b"no", 22),
        (200, b"x" * 1048577, 63),
    ],
)
def test_declared_probe_is_quiet_strict_2xx_and_does_not_follow_redirects(status, body, expected):
    calls: list[str] = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            calls.append(self.path)
            self.send_response(status)
            self.send_header("Location", "/redirect-target")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            if status != 204:
                self.wfile.write(body)

        def log_message(self, *_args):
            pass

    with _Server(Handler) as port:
        result = subprocess.run(_api_probe_argv(port), capture_output=True, timeout=6, check=False)
    assert result.returncode == expected
    assert result.stdout == result.stderr == b""
    assert calls == ["/health"]


@needs_curl
def test_declared_probe_fails_on_a_truncated_body():
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Length", "100")
            self.end_headers()
            self.wfile.write(b"ok")
            self.wfile.flush()
            self.connection.shutdown(socket.SHUT_RDWR)
            self.close_connection = True

        def log_message(self, *_args):
            pass

    with _Server(Handler) as port:
        result = subprocess.run(_api_probe_argv(port), capture_output=True, timeout=6, check=False)
    assert result.returncode == 18
    assert result.stdout == result.stderr == b""


@needs_curl
def test_declared_probe_bounds_a_stalled_response_inside_the_docker_timeout():
    """헤더 뒤 멈춘 응답도 --max-time 2초에 스스로 끝난다(Docker timeout 3초 전)."""
    release = threading.Event()

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.end_headers()
            self.wfile.flush()
            release.wait(10)

        def log_message(self, *_args):
            pass

    try:
        with _Server(Handler) as port:
            started = time.monotonic()
            result = subprocess.run(_api_probe_argv(port), capture_output=True, timeout=8, check=False)
            elapsed = time.monotonic() - started
            release.set()
    finally:
        release.set()
    assert result.returncode == 28
    assert 1.5 <= elapsed < 3.0
    assert result.stdout == result.stderr == b""
