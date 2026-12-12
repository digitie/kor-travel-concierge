"""Dagster code server heartbeat 계약(H1) — 점검마다 Python+grpc를 띄우지 않는다.

이미지 기본 CMD가 Common heartbeat 래퍼 안에서 code server를 실행하고, Docker HEALTHCHECK은
heartbeat 파일 신선도만 GNU find로 본다. 외부 서비스/DB 접근 없음.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
COMMON_RE = re.compile(
    r"^kor-travel-common\[[a-z,-]+\] @ git\+https://github\.com/digitie/kor-travel-common\.git"
    r"@([0-9a-f]{40})#subdirectory=packages/py/kor-travel-common$",
    re.M,
)
HEARTBEAT_FIND = [
    "find", "/tmp/kt-heartbeat", "-mmin", "+2", "-exec", "python", "-I", "-m",
    "kortravelcommon.heartbeat", "check", "--max-age", "120", "--escalate-after", "600",
    "--escalate-never-healthy-after", "1800", "--hold-while-run-workers",
    "--escalate-ceiling", "7200", "--file", "{}", "+",
]


def _dagster_stage() -> str:
    dockerfile = (ROOT / "Dockerfile.python").read_text(encoding="utf-8")
    return dockerfile[dockerfile.index("FROM runtime AS dagster"):dockerfile.index("FROM runtime AS api")]


def _instruction(stage: str, keyword: str) -> list[str]:
    match = re.search(rf"^{keyword} (?:--[^\n]*\\\n\s+CMD )?(\[.*\])$", stage, re.M)
    assert match is not None, keyword
    return json.loads(match.group(1))


def test_api_and_code_server_pin_the_same_common_commit():
    pins = {
        name: COMMON_RE.findall((ROOT / name).read_text(encoding="utf-8"))
        for name in ("backend/requirements.txt", "dagster/requirements.txt")
    }
    assert all(len(found) == 1 for found in pins.values()), pins
    assert len({found[0] for found in pins.values()}) == 1


def test_code_server_runs_inside_the_heartbeat_wrapper_with_the_manager_probe():
    assert _instruction(_dagster_stage(), "CMD") == [
        "python", "-m", "kortravelcommon.heartbeat", "run", "--file", "/tmp/kt-heartbeat",
        "--probe", "kortravelcommon.dagster_heartbeat:code_server_probe",
        "--", "dagster", "code-server", "start", "-h", "0.0.0.0", "-p", "12603",
        "-m", "ktc.dagster.definitions",
    ]


def test_code_server_healthcheck_only_checks_heartbeat_freshness():
    stage = _dagster_stage()
    assert _instruction(stage, "HEALTHCHECK") == HEARTBEAT_FIND
    assert "HEALTHCHECK --interval=30s --timeout=15s --start-period=60s --retries=3 \\" in stage
    assert "kortravelcommon.dagster_health" not in stage
    assert "kortravelcommon.grpc_health" not in stage


@pytest.mark.skipif(shutil.which("find") is None, reason="GNU find가 필요하다.")
def test_declared_find_probe_reports_fresh_stale_and_missing(tmp_path):
    import os
    import time

    heartbeat = tmp_path / "kt-heartbeat"
    argv = [*HEARTBEAT_FIND]
    argv[1] = str(heartbeat)
    argv[argv.index("python")] = sys.executable  # 시험 인터프리터(같은 Common 설치)로 check를 실행한다.

    def run() -> subprocess.CompletedProcess[bytes]:
        return subprocess.run(argv, capture_output=True, timeout=5, check=False)

    missing = run()
    assert missing.returncode == 1
    heartbeat.write_text("0\n")
    fresh = run()
    assert fresh.returncode == 0 and fresh.stdout == fresh.stderr == b""
    old = time.time() - 180
    os.utime(heartbeat, (old, old))
    stale = run()
    assert stale.returncode == 1 and stale.stdout == b""
