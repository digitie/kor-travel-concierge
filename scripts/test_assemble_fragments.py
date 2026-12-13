"""별도 Git 저장소에서 작업 일지의 병렬 병합과 접기를 검증한다."""

import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


class JournalTests(unittest.TestCase):
    def git(self, *args):
        subprocess.run(["git", *args], cwd=self.root, check=True, capture_output=True)

    def tool(self, *args, ok=True):
        result = subprocess.run(
            [sys.executable, "scripts/assemble_fragments.py", *args],
            check=False,
            cwd=self.root,
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, 0 if ok else 2, result.stderr)
        return result.stdout

    def commit(self):
        self.git("add", ".")
        self.git("commit", "-qm", "일지")

    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)
        (self.root / "scripts").mkdir()
        shutil.copy(
            Path(__file__).with_name("assemble_fragments.py"), self.root / "scripts"
        )
        self.parts = self.root / "docs/journal.d"
        self.parts.mkdir(parents=True)
        (self.parts / "README.md").write_text("# 안내\n")
        self.journal = self.root / "docs/journal.md"
        self.old = "## 2026-12-01 — 기존 기록\n\n본문\n"
        self.journal.write_text(self.old)
        self.git("init", "-q", "-b", "main")
        self.git("config", "user.name", "Journal")
        self.git("config", "user.email", "journal@example.invalid")
        self.git("config", "commit.gpgsign", "false")
        self.commit()

    def test_parallel(self):
        def add(name):
            text = f"## 2026-12-13 — {name}\n\n- 다음: 이어서 검토한다.\n"
            self.git("switch", "-c", name, "main")
            (self.parts / f"{name}.md").write_text(text)
            self.commit()
            self.tool("--check", "--base", "main")
            return text + "\n"

        a, b = add("a"), add("b")
        self.git("switch", "main")
        for name in ["a", "b"]:
            self.git("merge", "--no-ff", "-m", name, name)
        self.assertEqual(self.tool("--print", "journal"), b + a)
        self.tool("--apply", "--base", "main", ok=False)
        self.git("switch", "-c", "fold")
        self.tool("--apply", "--base", "main")
        self.assertEqual(self.journal.read_text(), b + a + self.old)
        self.assertEqual([p.name for p in self.parts.iterdir()], ["README.md"])
        self.commit()
        c = add("c")
        self.git("switch", "main")
        self.git("merge", "--ff-only", "c")
        self.git("switch", "fold")
        self.tool("--check", "--base", "main")
        self.git("switch", "main")
        self.git("merge", "-m", "접기", "fold")
        self.assertEqual(self.tool("--print", "journal"), c)
        self.assertEqual(self.journal.read_text(), b + a + self.old)

    def test_reject_invalid_or_dirty(self):
        self.git("switch", "-c", "work")
        path = self.parts / "a.md"
        for text in [
            "# 오류",
            self.old + "<<<<<<< HEAD",
            self.old + "# 제목",
            self.old.replace("\n", "\r\n"),
        ]:
            path.write_bytes(text.encode())
            self.tool("--check", ok=False)
        path.write_text(self.old)
        self.tool("--apply", "--base", "main", ok=False)
        self.assertTrue(path.exists())
        self.assertEqual(self.journal.read_text(), self.old)

    def test_reject_edits_and_loss(self):
        path = self.parts / "a.md"
        path.write_text(self.old)
        self.commit()
        self.git("switch", "-c", "edit")
        path.write_text(self.old + "추가")
        self.commit()
        self.tool("--check", "--base", "main", ok=False)
        path.unlink()
        self.commit()
        self.tool("--check", "--base", "main", ok=False)
        self.git("switch", "-c", "direct", "main")
        self.journal.write_text(self.old * 2)
        self.commit()
        self.tool("--check", "--base", "main", ok=False)


if __name__ == "__main__":
    unittest.main()
