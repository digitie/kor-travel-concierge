"""PR 범위 판정: 모르면 돌리고, 그 job이 읽지 않는 파일만 바뀐 PR에서만 건너뛴다."""

from __future__ import annotations

import importlib.util
import subprocess
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location("ci_scope", ROOT / "scripts/ci_scope.py")
assert SPEC and SPEC.loader
ci_scope = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(ci_scope)
CI = yaml.safe_load((ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8"))


@pytest.mark.parametrize(
    ("path", "backend", "frontend"),
    [
        ("docs/tasks.md", False, False),
        ("README.md", False, False),
        ("backend/ktc/cli.py", True, False),
        ("dagster/requirements.txt", True, False),
        ("deploy/prometheus/alerts.yml", True, False),
        ("frontend/src/app/layout.tsx", False, True),
        ("frontend/Dockerfile", True, True),
        ("tests/package-lock.json", False, True),
        (".nvmrc", False, True),
        ("docker-compose.yml", True, True),
        ("scripts/n150-live-ui-e2e.sh", True, True),
        ("scripts/ci_scope.py", True, True),
        (".github/workflows/ci.yml", True, True),
        ("kor-travel-common.policy.toml", True, True),
        ("new-directory/file", True, True),
    ],
)
def test_only_unrelated_paths_skip_a_job(path: str, backend: bool, frontend: bool) -> None:
    assert ci_scope.decide(["docs/tasks.md", path]) == {"backend": backend, "frontend": frontend}


@pytest.mark.parametrize("files", [None, []])
def test_unknown_or_empty_change_runs_everything(files: list[str] | None) -> None:
    assert ci_scope.decide(files) == {"backend": True, "frontend": True}


def test_rename_out_of_a_scope_still_counts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def git(*args: str) -> None:
        subprocess.run(
            ["git", "-c", "user.name=t", "-c", "user.email=t@example.test", *args],
            cwd=tmp_path,
            check=True,
            capture_output=True,
        )

    old = tmp_path / "frontend/화면.ts"
    old.parent.mkdir()
    old.write_text("같은 내용\n" * 20, encoding="utf-8")
    git("init", "-q")
    git("add", ".")
    git("commit", "-qm", "a")
    (tmp_path / "docs").mkdir()
    old.rename(tmp_path / "docs/moved.md")
    git("add", "-A")
    git("commit", "-qm", "b")
    monkeypatch.chdir(tmp_path)
    assert ci_scope.changed_files("HEAD^1") == ["docs/moved.md", "frontend/화면.ts"]
    assert ci_scope.decide(ci_scope.changed_files("HEAD^1"))["frontend"]
    assert ci_scope.changed_files("no-such-ref") is None


def test_push_runs_only_on_main() -> None:
    # push 실행의 gate도 같은 커밋의 PR 검사로 쓰인다. PyYAML은 on을 True로 읽는다.
    assert CI[True]["push"] == {"branches": ["main"]}


def test_scope_narrows_only_against_the_default_branch() -> None:
    scope = next(step for step in CI["jobs"]["changes"]["steps"] if step.get("id") == "scope")
    assert scope["env"]["BASE"] == (
        "${{ github.base_ref == github.event.repository.default_branch && 'HEAD^1' || '' }}"
    )
    assert scope["run"] == 'python3 -B scripts/ci_scope.py --base "$BASE"'
