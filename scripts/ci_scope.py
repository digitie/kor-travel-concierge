"""PR이 바꾼 파일로 backend·frontend job을 돌릴지 정한다(ci.yml의 changes job).

결과를 GITHUB_OUTPUT에 ``backend=true|false``, ``frontend=true|false``로 적는다. 기본은 실행이고, 그 job이
읽지 않는다고 확인한 경로만 바뀌었을 때 false다. ``--base``가 비었거나 비교하지 못하면 모두 돌린다.
"""

from __future__ import annotations

import argparse
import os
import re
import subprocess

DOCS = r"docs/|[^/]+\.md$|LICENSE|\.(agents|claude|codex|opencode)/"
# 이 경로만 바뀌면 그 job은 결과가 같다. backend 시험은 화면 이미지의 Dockerfile도 읽는다.
UNRELATED = {
    "backend": re.compile(rf"{DOCS}|frontend/(?!Dockerfile$)|tests/|\.nvmrc$"),
    "frontend": re.compile(rf"{DOCS}|backend/|etl/|mcp/|dagster/|deploy/|Dockerfile\.python$|alembic"),
}


def changed_files(base: str) -> list[str] | None:
    """base부터 HEAD까지 바뀐 파일. 비교하지 못하면 None."""
    result = subprocess.run(
        # 이름만 바꾼 파일도 옛 경로가 나와야 한다. 한글 경로는 -z로 그대로 읽는다.
        ["git", "diff", "--name-only", "--no-renames", "-z", base, "HEAD", "--"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    if result.returncode != 0:
        print(f"비교하지 못해 모두 돌린다: {result.stderr.strip()}")
        return None
    return [name for name in result.stdout.split("\0") if name]


def decide(files: list[str] | None) -> dict[str, bool]:
    return {
        job: not files or any(not unrelated.match(name) for name in files)
        for job, unrelated in UNRELATED.items()
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", default="")
    base = parser.parse_args().base
    files = changed_files(base) if base else None
    for name in files or []:
        print(name)
    lines = [f"{job}={'true' if run else 'false'}" for job, run in decide(files).items()]
    print("\n".join(lines))
    if output := os.environ.get("GITHUB_OUTPUT"):
        with open(output, "a", encoding="utf-8") as stream:
            stream.write("\n".join(lines) + "\n")


if __name__ == "__main__":
    main()
