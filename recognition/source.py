"""Where detection rules get their data.

Rules read GitHub activity through a source object with these methods. Each
returns plain dicts so rules can be tested with recorded data:

merged_pulls(repo) -> [{
    "repo", "number", "url", "author", "merged_at", "body",
    "merge_commit": oid | None,               # the commit the merge put on its base
    "labels": [name],
    "label_events": [{"label", "actor", "created_at"}],
    "files": [{"path", "change"}],            # change: ADDED, MODIFIED, ...
    "closing_issue_labels": [[name]],         # one list per closed issue
    "coauthors": [login],                     # from Co-authored-by trailers
    "milestone": {"number", "title", "state", "url"} | None,
}]
issues(repo) -> [{
    "repo", "number", "url", "author", "created_at", "body",
    "labels": [name],
    "label_events": [{"label", "actor", "created_at"}],
    "triage_events": [{"type", "actor", "created_at"}],
}]
discussions(repo) -> [{
    "repo", "number", "url", "author", "created_at",
    "participants": [login],                  # comment and reply authors
    "answer": {"author", "created_at", "chosen_by"} | None,
}]
release_tags(repo) -> [{"name", "date"}]
team_members(slug) -> {login}             # raises if the team doesn't exist
discussion_author(repo, number) -> login | None
file_text(repo, path, ref) -> str
"""


class FixtureSource:
    """A source backed by an in-memory dict, for tests and offline runs."""

    def __init__(self, data):
        self.data = data

    def merged_pulls(self, repo):
        return self.data.get("pulls", {}).get(repo, [])

    def issues(self, repo):
        return self.data.get("issues", {}).get(repo, [])

    def discussions(self, repo):
        return self.data.get("discussions", {}).get(repo, [])

    def release_tags(self, repo):
        return self.data.get("tags", {}).get(repo, [])

    def team_members(self, slug):
        teams = self.data.get("teams", {})
        if slug not in teams:
            raise RuntimeError(f"team {slug} not found")
        return set(teams[slug])

    def discussion_author(self, repo, number):
        for discussion in self.discussions(repo):
            if discussion["number"] == number:
                return discussion["author"]
        return None

    def file_text(self, repo, path, ref="main"):
        return self.data["files"][f"{repo}:{path}"]
