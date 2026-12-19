import unittest

from helpers import ENGINE, config
from recognition.github import GitHubSource


class FakeGitHub:
    """Answers REST paths from a dict; unknown paths are a 404 (None), like GitHub._request."""

    def __init__(self, pages):
        self.pages = pages
        self.requested = []

    def rest_pages(self, path):
        self.requested.append(path)
        return self.pages.get(path)

    def rest(self, method, path, payload=None):
        self.requested.append(path)
        return self.pages.get(path)


class TeamMembers(unittest.TestCase):
    def test_reads_members(self):
        github = FakeGitHub({"/orgs/HydroCouple/teams/executive-director/members": [{"login": "caleb"}]})
        self.assertEqual(GitHubSource(github, "HydroCouple").team_members("executive-director"), {"caleb"})

    def test_missing_team_stops_instead_of_returning_no_one(self):
        source = GitHubSource(FakeGitHub({}), "HydroCouple")
        with self.assertRaisesRegex(RuntimeError, "HydroCouple/maintainers not found"):
            source.team_members("maintainers")

    def test_empty_team_is_fine(self):
        github = FakeGitHub({"/orgs/HydroCouple/teams/maintainers/members": []})
        self.assertEqual(GitHubSource(github, "HydroCouple").team_members("maintainers"), set())


class EngineBranch(unittest.TestCase):
    def test_badges_are_read_and_linked_on_the_engine_branch(self):
        cfg = config()
        self.assertEqual(cfg.engine_branch, "develop")
        self.assertEqual(cfg.badges_url,
                         f"https://github.com/{ENGINE}/blob/develop/BADGES.md")

    def test_file_text_requests_the_given_ref(self):
        github = FakeGitHub({})
        with self.assertRaisesRegex(RuntimeError, "not found on develop"):
            GitHubSource(github, "HydroCouple").file_text(ENGINE, "BADGES.md", "develop")
        self.assertEqual(github.requested,
                         [f"/repos/{ENGINE}/contents/BADGES.md?ref=develop"])

    def test_only_the_engine_is_scanned(self):
        cfg = config()
        self.assertEqual(cfg.repos, [ENGINE])
        self.assertFalse(cfg.rule_enabled("ratingCurve"))
        self.assertFalse(cfg.rule_enabled("fieldGuide"))


if __name__ == "__main__":
    unittest.main()
