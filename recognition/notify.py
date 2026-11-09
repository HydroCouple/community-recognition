"""After an award pull request merges, comment on the work that earned each badge."""

import re
from collections import OrderedDict

_ITEM = re.compile(r"^https://github\.com/([\w.-]+/[\w.-]+)/(issues|pull|discussions)/(\d+)$")


def marker(row):
    return f"<!-- hydrocouple-recognition:{row['login'].lower()}:{row['badge']} -->"


def plan(rows, vocab, badges_url, repos):
    """Group newly awarded rows by the item that earned them.

    Returns {evidence url: (repo, kind, number, comment body, [markers])}. Only
    issues, pull requests, and discussions in the project's own repositories
    get a comment; other evidence (milestones, outside links) is skipped.
    """
    grouped = OrderedDict()
    for row in rows:
        match = _ITEM.match(row["evidence"])
        if not match or match[1] not in repos or row["badge"] not in vocab:
            continue
        grouped.setdefault(row["evidence"], (match[1], match[2], int(match[3]), []))[3].append(row)
    plans = {}
    for url, (repo, kind, number, items) in grouped.items():
        lines = []
        for row in items:
            badge = vocab[row["badge"]]
            lines.append(f"{badge.symbol} @{row['login']} earned "
                         f"[**{badge.name}**]({badges_url}#{badge.anchor}) for this.")
        body = "\n".join(lines + ["", f"Thank you! See all [HydroCouple badges]({badges_url})."]
                         + [marker(row) for row in items])
        plans[url] = (repo, kind, number, body, [marker(row) for row in items])
    return plans


_ADD_DISCUSSION_COMMENT = """
mutation($id: ID!, $body: String!) {
  addDiscussionComment(input: {discussionId: $id, body: $body}) { comment { id } }
}
"""

_DISCUSSION_COMMENTS = """
query($owner: String!, $name: String!, $number: Int!) {
  repository(owner: $owner, name: $name) {
    discussion(number: $number) { id comments(first: 100) { nodes { body } } }
  }
}
"""


def send(github, plans):
    """Post each planned comment unless an earlier run already posted it."""
    sent = 0
    for repo, kind, number, body, markers in plans.values():
        if kind == "discussions":
            owner, name = repo.split("/")
            data = github.graphql(_DISCUSSION_COMMENTS,
                                  {"owner": owner, "name": name, "number": number})
            discussion = data["repository"]["discussion"]
            existing = " ".join(node["body"] for node in discussion["comments"]["nodes"])
            if all(m in existing for m in markers):
                continue
            github.graphql(_ADD_DISCUSSION_COMMENT, {"id": discussion["id"], "body": body})
        else:
            comments = github.rest_pages(f"/repos/{repo}/issues/{number}/comments") or []
            existing = " ".join(comment["body"] for comment in comments)
            if all(m in existing for m in markers):
                continue
            github.rest("POST", f"/repos/{repo}/issues/{number}/comments", {"body": body})
        sent += 1
    return sent
