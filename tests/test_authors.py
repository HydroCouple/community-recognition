import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from helpers import ENGINE, pull

from recognition import authors
from recognition.config import Config
from recognition.source import FixtureSource

CONFIG = Config({
    "project": {"engine": ENGINE},
    "bots": {"ignore": ["Copilot", "claude"]},
    "aliases": {"lead-old": "lead"},
})

AUTHORS_MD = """# Authors

<!-- BEGIN GENERATED: roles -->
stale
<!-- END GENERATED: roles -->

## Contributors

<!-- BEGIN GENERATED: contributors -->
stale
<!-- END GENERATED: contributors -->

## Upstream

Hand-written text stays.
"""

ROSTER_MD = """# Roster

## Lead developer

| Name | GitHub | In the project |
|---|---|---|
| Lea Lead | [@lead](https://github.com/lead) | founder |

## Maintainers

| Name | GitHub |
|---|---|
| Lea Lead | [@lead](https://github.com/lead) |
| Mia Maint | [@mia-m](https://github.com/mia-m) |
"""

SIGNATORIES_MD = """| GitHub account | Name |
|---|---|
| @alice | |
"""


class Repo:
    def __init__(self, path):
        self.path = Path(path)
        self.git("init", "-q", "-b", "main")

    def git(self, *args):
        env = dict(os.environ, GIT_AUTHOR_NAME="Someone", GIT_AUTHOR_EMAIL="someone@example.com",
                   GIT_COMMITTER_NAME="Someone", GIT_COMMITTER_EMAIL="someone@example.com",
                   GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_SYSTEM=os.devnull)
        return subprocess.run(["git", "-C", str(self.path), *args], check=True,
                              capture_output=True, text=True, env=env).stdout.strip()

    def commit(self, message="change"):
        self.git("commit", "-q", "--allow-empty", "-m", message)
        return self.git("rev-parse", "HEAD")

    def write(self, relative, text):
        (self.path / relative).write_text(text)


def make_repo(tmp):
    repo = Repo(tmp)
    repo.commit("start")
    shas = {name: repo.commit(name) for name in ("pr1", "pr2", "pr3", "pr4", "patch")}
    repo.git("checkout", "-q", "-b", "side")
    shas["side"] = repo.commit("side")
    repo.git("checkout", "-q", "main")
    repo.write("authors.toml", f"""
outputs = ["AUTHORS.md"]

[[credit]]
login = "dana"
evidence = ["{shas['patch']}"]
note = "Patch adapted in the commit above."
""")
    repo.write("ROSTER.md", ROSTER_MD)
    repo.write("CLA-SIGNATORIES.md", SIGNATORIES_MD)
    repo.write("AUTHORS.md", AUTHORS_MD)
    pulls = [
        pull(1, "alice", merge_commit=shas["pr1"]),
        pull(2, "bob", coauthors=["carol"], merge_commit=shas["pr2"]),
        pull(3, "Copilot", merge_commit=shas["pr3"]),
        pull(4, "lead-old", merge_commit=shas["pr4"]),
        pull(5, "dave", merge_commit=shas["side"]),          # merged, but not into this release
        pull(6, "erin", merge_commit="0" * 40),              # not fetched
        pull(7, "frank", merge_commit=None),
    ]
    return repo, FixtureSource({"pulls": {ENGINE: pulls}})


class ParsingTests(unittest.TestCase):
    def test_roster_sections_in_order(self):
        roles = authors.parse_roster(ROSTER_MD)
        self.assertEqual([heading for heading, _ in roles], ["Lead developer", "Maintainers"])
        self.assertEqual(roles[1][1], [("Lea Lead", "lead", ""), ("Mia Maint", "mia-m", "")])

    def test_signatories(self):
        self.assertEqual(authors.parse_signatories(SIGNATORIES_MD), {"alice"})

    def test_fill_needs_a_block(self):
        with self.assertRaises(ValueError):
            authors.fill("no blocks here", {"contributors": "- x\n"})


class BuildTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.repo, self.source = make_repo(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def build(self):
        return authors.build(self.repo.path, CONFIG, self.source)

    def test_lists(self):
        result = self.build()
        self.assertEqual([(h, [p.login for p in people]) for h, people in result.roles],
                         [("Lead developer", ["lead"]), ("Maintainers", ["mia-m"])])
        # Co-authors and credited people count; bots, aliases of role holders, and pull
        # requests merged outside the release don't.
        self.assertEqual([p.login for p in result.contributors], ["alice", "bob", "carol", "dana"])

    def test_warnings(self):
        warnings = self.build().warnings
        self.assertTrue(any("not in the local checkout" in w and "#6" in w for w in warnings))
        self.assertTrue(any(w.endswith("no row for @bob") for w in warnings))
        self.assertFalse(any(w.endswith("@alice") for w in warnings))

    def test_write_fills_blocks_with_usernames_and_check_is_then_clean(self):
        result = self.build()
        self.assertEqual(authors.write(self.repo.path, result, check=True), ["AUTHORS.md"])
        self.assertEqual(authors.write(self.repo.path, result), ["AUTHORS.md"])
        text = (self.repo.path / "AUTHORS.md").read_text()
        self.assertIn("## Lead developer\n\n- " + authors._avatar("lead")
                      + "Lea Lead ([@lead](https://github.com/lead)), founder\n", text)
        self.assertIn("<!-- BEGIN GENERATED: contributors -->\n"
                      "- " + authors._avatar("alice") + "[@alice](https://github.com/alice)\n"
                      "- " + authors._avatar("bob") + "[@bob](https://github.com/bob)\n", text)
        self.assertIn("Hand-written text stays.", text)
        self.assertNotIn("stale", text)
        self.assertNotIn("@", text.split("## Upstream")[1])
        self.assertEqual(authors.write(self.repo.path, result, check=True), [])

    def test_docs_page_has_no_remote_images(self):
        toml = self.repo.path / "authors.toml"
        toml.write_text('outputs = ["AUTHORS.md", "docs/authors.md"]\n' + "".join(
            l for l in toml.read_text().splitlines(True) if not l.startswith("outputs")))
        page = self.repo.path / "docs" / "authors.md"
        page.parent.mkdir(exist_ok=True)
        page.write_text((self.repo.path / "AUTHORS.md").read_text())
        authors.write(self.repo.path, self.build())
        self.assertNotIn("<img", page.read_text())
        self.assertIn("- [@alice](https://github.com/alice)\n", page.read_text())
        self.assertIn("<img", (self.repo.path / "AUTHORS.md").read_text())

    def test_credit_evidence_must_be_a_commit(self):
        toml = self.repo.path / "authors.toml"
        toml.write_text(toml.read_text().replace('evidence = ["', 'evidence = ["0000000'))
        with self.assertRaises(ValueError):
            self.build()


if __name__ == "__main__":
    unittest.main()
