"""작업 일지 조각을 검사하고 병합 순서로 읽거나 정본에 합친다."""

import argparse
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DIR = "docs/journal.d"
JOURNAL = "docs/journal.md"
RESUME = "docs/resume.md"
README = f"{DIR}/README.md"


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT).decode("utf-8")


def validate(name, text):
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*\.md", Path(name).name):
        raise ValueError(f"{name} 파일 이름을 확인하세요.")
    if not re.match(r"## \d{4}-\d{2}-\d{2} — \S", text):
        raise ValueError(f"{name} 첫 줄은 '## YYYY-MM-DD — 제목'이어야 합니다.")
    if "\r" in text or re.search(r"^(?:#\s|<{7}|={7}|>{7})", text, re.MULTILINE):
        raise ValueError(f"{name} 줄바꿈, 최상위 제목 또는 충돌 표시를 확인하세요.")


def fragments():
    result = {}
    for path in sorted((ROOT / DIR).iterdir()):
        name = path.relative_to(ROOT).as_posix()
        if name == README:
            continue
        if path.is_symlink() or not path.is_file():
            raise ValueError(f"{name} 일반 파일만 허용합니다.")
        text = path.read_bytes().decode("utf-8")
        validate(name, text)
        result[name] = text
    return result


def render(parts, ref):
    if not parts:
        return ""
    history = git(
        "log",
        "--first-parent",
        "--diff-merges=first-parent",
        "--no-renames",
        "--diff-filter=A",
        "--format=",
        "--name-only",
        ref,
        "--",
        DIR,
    ).splitlines()
    rank = {}
    for name in history:
        rank.setdefault(name, len(rank))
    order = sorted(parts, key=lambda name: (rank.get(name, -1), name))
    return "".join(parts[name].strip() + "\n\n" for name in order)


def policy(base):
    ref = git("merge-base", base, "HEAD").strip()
    changes = git("diff", "--no-renames", "--name-status", "-z", ref, "HEAD").split(
        "\0"
    )
    files = dict(zip(changes[1::2], changes[::2]))
    removed = {}
    for name, status in files.items():
        if not name.startswith(DIR + "/") or name == README or status == "A":
            continue
        if status != "D":
            raise ValueError(f"병합된 조각을 수정할 수 없습니다. {name}")
        removed[name] = git("show", f"{ref}:{name}")
    if not removed and JOURNAL not in files:
        return
    original = git("show", f"{ref}:{JOURNAL}")
    current = git("show", f"HEAD:{JOURNAL}")
    if removed:
        if (
            set(files) - {JOURNAL, RESUME} - removed.keys()
            or current != render(removed, ref) + original
        ):
            raise ValueError(
                "접기 PR에는 삭제한 조각을 순서대로 합친 일지와 재개 문서만 허용합니다."
            )
    elif any(
        name.startswith("docs/archive/journal-") and status == "A"
        for name, status in files.items()
    ) and len(current) < len(original):
        return
    else:
        raise ValueError(
            "일지를 직접 편집하지 말고 docs/journal.d/에 새 조각을 추가하세요."
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true")
    mode.add_argument("--print", choices=["journal"], dest="preview")
    mode.add_argument("--apply", action="store_true")
    parser.add_argument("--base")
    args = parser.parse_args()
    try:
        parts = fragments()
        if args.check:
            if args.base:
                policy(args.base)
            return
        if not args.apply:
            print(render(parts, "HEAD"), end="")
            return
        base = args.base or "origin/main"
        if git("rev-parse", "--is-shallow-repository").strip() == "true":
            raise ValueError("전체 Git 이력이 필요합니다.")
        if git("rev-parse", "HEAD") != git("rev-parse", base) or git(
            "status", "--porcelain"
        ):
            raise ValueError("최신 기준 커밋에서 깨끗한 접기 브랜치를 만드세요.")
        if git("branch", "--show-current").strip() in ("", "main"):
            raise ValueError("접기 전용 브랜치가 필요합니다.")
        if not parts:
            return
        tracked = set(git("ls-files", "--", DIR).splitlines())
        if parts.keys() - tracked:
            raise ValueError("추적되지 않는 조각이 있습니다.")
        journal = ROOT / JOURNAL
        output = render(parts, "HEAD").encode() + journal.read_bytes()
        temp = journal.with_suffix(".md.tmp")
        with temp.open("xb") as stream:
            stream.write(output)
        temp.replace(journal)
        for name in parts:
            (ROOT / name).unlink()
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
