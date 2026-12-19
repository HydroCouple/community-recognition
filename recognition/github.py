"""Read and write GitHub through its REST and GraphQL APIs, using the standard library."""

import base64
import json
import os
import urllib.error
import urllib.request

API = "https://api.github.com"

_PULLS = """
query($owner: String!, $name: String!, $cursor: String) {
  repository(owner: $owner, name: $name) {
    pullRequests(states: MERGED, first: 40, after: $cursor,
                 orderBy: {field: CREATED_AT, direction: ASC}) {
      pageInfo { hasNextPage endCursor }
      nodes {
        number url mergedAt body
        mergeCommit { oid }
        author { login __typename }
        labels(first: 30) { nodes { name } }
        milestone { number title state url }
        files(first: 100) { nodes { path changeType } }
        closingIssuesReferences(first: 10) { nodes { labels(first: 20) { nodes { name } } } }
        commits(first: 100) { nodes { commit { authors(first: 10) { nodes { user { login } } } } } }
        timelineItems(first: 50, itemTypes: [LABELED_EVENT]) {
          nodes { ... on LabeledEvent { createdAt label { name } actor { login __typename } } }
        }
      }
    }
  }
}
"""

_ISSUES = """
query($owner: String!, $name: String!, $cursor: String) {
  repository(owner: $owner, name: $name) {
    issues(first: 50, after: $cursor, orderBy: {field: CREATED_AT, direction: ASC}) {
      pageInfo { hasNextPage endCursor }
      nodes {
        number url createdAt body
        author { login __typename }
        labels(first: 30) { nodes { name } }
        timelineItems(first: 100, itemTypes: [LABELED_EVENT, CLOSED_EVENT, ASSIGNED_EVENT,
                                               MARKED_AS_DUPLICATE_EVENT]) {
          nodes {
            __typename
            ... on LabeledEvent { createdAt label { name } actor { login __typename } }
            ... on ClosedEvent { createdAt actor { login __typename } }
            ... on AssignedEvent { createdAt actor { login __typename } }
            ... on MarkedAsDuplicateEvent { createdAt actor { login __typename } }
          }
        }
      }
    }
  }
}
"""

_DISCUSSIONS = """
query($owner: String!, $name: String!, $cursor: String) {
  repository(owner: $owner, name: $name) {
    discussions(first: 40, after: $cursor, orderBy: {field: CREATED_AT, direction: ASC}) {
      pageInfo { hasNextPage endCursor }
      nodes {
        number url createdAt
        author { login __typename }
        answer { createdAt author { login __typename } }
        answerChosenBy { login __typename }
        comments(first: 100) {
          nodes { author { login __typename } replies(first: 50) { nodes { author { login __typename } } } }
        }
      }
    }
  }
}
"""

_TAGS = """
query($owner: String!, $name: String!, $cursor: String) {
  repository(owner: $owner, name: $name) {
    refs(refPrefix: "refs/tags/", first: 100, after: $cursor) {
      pageInfo { hasNextPage endCursor }
      nodes {
        name
        target {
          ... on Commit { committedDate }
          ... on Tag { tagger { date } target { ... on Commit { committedDate } } }
        }
      }
    }
  }
}
"""

_DISCUSSION = """
query($owner: String!, $name: String!, $number: Int!) {
  repository(owner: $owner, name: $name) {
    discussion(number: $number) { id author { login __typename } }
  }
}
"""


def _login(node):
    """The account's login, with "[bot]" appended for bot accounts.

    GraphQL returns bot logins without the "[bot]" suffix that REST uses, so
    the account type is the only reliable signal.
    """
    node = node or {}
    login = node.get("login") or "ghost"
    if node.get("__typename") == "Bot" and not login.endswith("[bot]"):
        login += "[bot]"
    return login


class GitHub:
    def __init__(self, token=None):
        self.token = token or os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
        if not self.token:
            raise RuntimeError("set GITHUB_TOKEN to read from GitHub")

    def _request(self, method, url, payload=None):
        data = json.dumps(payload).encode() if payload is not None else None
        request = urllib.request.Request(url, data=data, method=method)
        request.add_header("Authorization", f"Bearer {self.token}")
        request.add_header("Accept", "application/vnd.github+json")
        request.add_header("X-GitHub-Api-Version", "2022-11-28")
        if data is not None:
            request.add_header("Content-Type", "application/json")
        try:
            with urllib.request.urlopen(request) as response:
                body = response.read()
                links = response.headers.get("Link", "")
        except urllib.error.HTTPError as error:
            if error.code == 404:
                return None, ""
            raise RuntimeError(f"{method} {url}: {error.code} {error.read()[:300]!r}") from error
        return (json.loads(body) if body else None), links

    def rest(self, method, path, payload=None):
        return self._request(method, f"{API}{path}", payload)[0]

    def rest_pages(self, path):
        url = f"{API}{path}{'&' if '?' in path else '?'}per_page=100"
        items = []
        while url:
            page, links = self._request("GET", url)
            if page is None:
                return None
            items.extend(page)
            url = None
            for part in links.split(","):
                if 'rel="next"' in part:
                    url = part[part.index("<") + 1:part.index(">")]
        return items

    def graphql(self, query, variables):
        result = self.rest("POST", "/graphql", {"query": query, "variables": variables})
        if result.get("errors"):
            raise RuntimeError(f"GraphQL errors: {result['errors']}")
        return result["data"]

    def _connection(self, query, repo, field):
        owner, name = repo.split("/")
        cursor = None
        while True:
            data = self.graphql(query, {"owner": owner, "name": name, "cursor": cursor})
            connection = data["repository"][field]
            yield from connection["nodes"]
            if not connection["pageInfo"]["hasNextPage"]:
                return
            cursor = connection["pageInfo"]["endCursor"]


class GitHubSource:
    """Reads the data the detection rules need. See recognition.source for shapes."""

    def __init__(self, github, org):
        self.github = github
        self.org = org
        self._teams = {}

    def merged_pulls(self, repo):
        pulls = []
        for node in self.github._connection(_PULLS, repo, "pullRequests"):
            author = _login(node["author"])
            coauthors = []
            for commit in node["commits"]["nodes"]:
                for person in commit["commit"]["authors"]["nodes"]:
                    login = (person.get("user") or {}).get("login")
                    if login and login != author and login not in coauthors:
                        coauthors.append(login)
            pulls.append({
                "repo": repo,
                "number": node["number"],
                "url": node["url"],
                "author": author,
                "merged_at": node["mergedAt"],
                "merge_commit": (node.get("mergeCommit") or {}).get("oid"),
                "body": node["body"] or "",
                "labels": [label["name"] for label in node["labels"]["nodes"]],
                "label_events": [
                    {"label": event["label"]["name"], "actor": _login(event["actor"]),
                     "created_at": event["createdAt"]}
                    for event in node["timelineItems"]["nodes"] if event
                ],
                "files": [{"path": f["path"], "change": f["changeType"]}
                          for f in node["files"]["nodes"]],
                "closing_issue_labels": [
                    [label["name"] for label in issue["labels"]["nodes"]]
                    for issue in node["closingIssuesReferences"]["nodes"]
                ],
                "coauthors": coauthors,
                "milestone": node["milestone"],
            })
        return pulls

    def issues(self, repo):
        issues = []
        for node in self.github._connection(_ISSUES, repo, "issues"):
            label_events, triage_events = [], []
            for event in node["timelineItems"]["nodes"]:
                kind = event["__typename"]
                actor = _login(event.get("actor"))
                triage_events.append({"type": kind, "actor": actor, "created_at": event["createdAt"]})
                if kind == "LabeledEvent":
                    label_events.append({"label": event["label"]["name"], "actor": actor,
                                         "created_at": event["createdAt"]})
            issues.append({
                "repo": repo,
                "number": node["number"],
                "url": node["url"],
                "author": _login(node["author"]),
                "created_at": node["createdAt"],
                "body": node["body"] or "",
                "labels": [label["name"] for label in node["labels"]["nodes"]],
                "label_events": label_events,
                "triage_events": triage_events,
            })
        return issues

    def discussions(self, repo):
        discussions = []
        for node in self.github._connection(_DISCUSSIONS, repo, "discussions"):
            participants = set()
            for comment in node["comments"]["nodes"]:
                participants.add(_login(comment["author"]))
                for reply in comment["replies"]["nodes"]:
                    participants.add(_login(reply["author"]))
            answer = None
            if node["answer"]:
                answer = {"author": _login(node["answer"]["author"]),
                          "created_at": node["answer"]["createdAt"],
                          "chosen_by": _login(node["answerChosenBy"])}
            discussions.append({
                "repo": repo,
                "number": node["number"],
                "url": node["url"],
                "author": _login(node["author"]),
                "created_at": node["createdAt"],
                "participants": sorted(participants),
                "answer": answer,
            })
        return discussions

    def release_tags(self, repo):
        tags = []
        for node in self.github._connection(_TAGS, repo, "refs"):
            target = node["target"] or {}
            date = (target.get("committedDate")
                    or (target.get("tagger") or {}).get("date")
                    or (target.get("target") or {}).get("committedDate"))
            if date:
                tags.append({"name": node["name"], "date": date})
        return tags

    def team_members(self, slug):
        if slug not in self._teams:
            members = self.github.rest_pages(f"/orgs/{self.org}/teams/{slug}/members")
            if members is None:
                # A 404 means the team doesn't exist or the token can't read org
                # members. Returning no one would silently drop every label badge
                # and refuse every reviewer, so stop instead.
                raise RuntimeError(
                    f"team {self.org}/{slug} not found, or the token lacks Members: read")
            self._teams[slug] = {member["login"] for member in members}
        return self._teams[slug]

    def discussion(self, repo, number):
        owner, name = repo.split("/")
        data = self.github.graphql(_DISCUSSION, {"owner": owner, "name": name, "number": number})
        return data["repository"]["discussion"]

    def discussion_author(self, repo, number):
        discussion = self.discussion(repo, number)
        return _login(discussion["author"]) if discussion else None

    def file_text(self, repo, path, ref="main"):
        content = self.github.rest("GET", f"/repos/{repo}/contents/{path}?ref={ref}")
        if content is None:
            raise RuntimeError(f"{path} not found on {ref} in {repo}")
        return base64.b64decode(content["content"]).decode()
