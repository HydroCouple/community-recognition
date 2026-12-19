"""The weekly cycle end to end, in a temporary git repository:
detect -> a reviewer rejects one proposal -> merge -> detect again -> scroll."""

import contextlib
import io
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from helpers import BADGES_MD, ENGINE, ROOT, fixture_data, label, pull

from recognition.cli import main, validate
from recognition.ledger import LOG, REJECTED, parse_jsonl
from recognition.vocab import parse_badges


def git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], check=True,
                          capture_output=True, text=True).stdout


def quiet(argv):
    with contextlib.redirect_stdout(io.StringIO()):
        return main(argv)


class WeeklyCycle(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.repo = self.tmp / "community"
        self.repo.mkdir()
        for name in ("badges", "awards"):
            shutil.copytree(ROOT / name, self.repo / name)
        # Start with no awards. This repository's own award files hold real records,
        # and on the award branch its pending proposals, which the cycle doesn't expect.
        for path in (self.repo / "awards").iterdir():
            path.write_text("")
        shutil.copy(ROOT / "CONTRIBUTORS.md", self.repo)
        git(self.repo, "init", "-q", "-b", "main")
        git(self.repo, "config", "user.email", "test@example.com")
        git(self.repo, "config", "user.name", "Test")
        git(self.repo, "add", ".")
        git(self.repo, "commit", "-qm", "start")

        self.fixtures = self.tmp / "fixtures.json"
        self.fixtures.write_text(json.dumps(fixture_data(pulls=[
            pull(1, "alice", files=[("tests/benchmarks/manufactured/case-a/model.inp", "ADDED")]),
            pull(2, "bob", labels=["docs-fix"], label_events=[label("docs-fix", "triager")]),
        ])))
        self.common = ["--repo-dir", str(self.repo), "--fixtures", str(self.fixtures),
                       "--badges", str(BADGES_MD)]

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def detect(self, today):
        summary = self.tmp / "summary.json"
        quiet(["detect", *self.common, "--today", today, "--branch-ref", "awards/pending",
               "--out-summary", str(summary), "--out-body", str(self.tmp / "body.md")])
        return json.loads(summary.read_text())

    def log(self):
        return parse_jsonl((self.repo / LOG).read_text())

    def test_full_cycle(self):
        # Week 1: proposals land on the award branch.
        summary = self.detect("2026-10-01")
        self.assertEqual(summary["pending"], 4)  # firstFlush x2, dyeTest, asBuilt
        git(self.repo, "checkout", "-qB", "awards/pending")
        git(self.repo, "commit", "-qam", "propose")
        git(self.repo, "checkout", "-q", "main")

        # A day later: same proposals, original detection dates kept, nothing duplicated.
        git(self.repo, "reset", "-q", "--hard", "main")
        summary = self.detect("2026-10-02")
        self.assertEqual(summary["pending"], 4)
        self.assertEqual({row["detected_at"] for row in self.log()}, {"2026-10-01"})
        git(self.repo, "checkout", "-q", "--", ".")

        # A badge reviewer rejects one proposal on the award branch.
        git(self.repo, "checkout", "-q", "awards/pending")
        os.environ["COMMENT_BODY"] = "/reject @bob asBuilt the docs already matched"
        try:
            quiet(["command", *self.common, "--actor", "reviewer", "--main-ref", "main",
                   "--today", "2026-10-03", "--out-reply", str(self.tmp / "reply.md")])
        finally:
            del os.environ["COMMENT_BODY"]
        self.assertIn("Rejected @bob `asBuilt`", (self.tmp / "reply.md").read_text())
        self.assertEqual(len(self.log()), 3)
        self.assertEqual(parse_jsonl((self.repo / REJECTED).read_text())[0]["badge"], "asBuilt")
        git(self.repo, "commit", "-qam", "review")

        # Merge: the badges are awarded.
        git(self.repo, "checkout", "-q", "main")
        git(self.repo, "merge", "-q", "--no-ff", "awards/pending", "-m", "Badge awards")
        git(self.repo, "branch", "-qD", "awards/pending")
        self.assertIn("🧪", (self.repo / "CONTRIBUTORS.md").read_text())

        # Next week: nothing new to propose, and the rejection sticks.
        summary = self.detect("2026-10-08")
        self.assertEqual(summary["pending"], 0)
        self.assertEqual(summary["dropped"], {"already awarded": 3, "rejected by a reviewer": 1})

        # The badge scroll lists the three awards.
        scroll = self.tmp / "scroll.md"
        quiet(["scroll", *self.common, "--since", "2000-01-01", "--until", "2100-01-01",
               "--out", str(scroll)])
        text = scroll.read_text()
        self.assertIn("**Dye Test**: @alice", text)
        self.assertNotIn("As-Built", text)

    def test_validate_catches_bad_manual_entries(self):
        vocab = parse_badges(BADGES_MD.read_text())
        self.assertEqual(validate(self.repo, vocab), [])
        (self.repo / "awards/manual.toml").write_text(
            '[[award]]\nlogin = "x"\nbadge = "upstreamCredit"\n'
            'evidence = "https://example.org/tool"\nproposer = "officer"\n'
            '[[award]]\nlogin = "y"\nbadge = "madeUp"\nevidence = "https://e.org"\nproposer = "s"\n')
        problems = validate(self.repo, vocab)
        self.assertEqual(len(problems), 2)
        self.assertIn("Upstream Credit needs evidence", problems[0])


if __name__ == "__main__":
    unittest.main()
