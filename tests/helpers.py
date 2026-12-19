"""Builders for recorded GitHub data used across the tests."""

from pathlib import Path

from recognition.config import load_config
from recognition.rules import Context
from recognition.source import FixtureSource
from recognition.vocab import parse_badges

ROOT = Path(__file__).resolve().parents[1]
BADGES_MD = ROOT / "tests" / "fixtures" / "BADGES.md"
ENGINE = "HydroCouple/openswmm.engine"
LAB = "HydroCouple/openswmm.lab"
TEAMS = {"trunk": ["triager"], "interceptor": [], "pumpstation": [], "executive-director": ["lead"],
         "recognition-reviewers": ["reviewer"]}
T0 = "2026-03-01T00:00:00Z"


def config():
    return load_config(ROOT / "badges" / "rules.toml")


def vocab():
    return parse_badges(BADGES_MD.read_text())


def label(name, actor, at="2026-03-02T00:00:00Z"):
    return {"label": name, "actor": actor, "created_at": at}


def pull(number, author, merged_at=T0, repo=ENGINE, labels=(), label_events=(), files=(),
         closing=(), coauthors=(), body="", milestone=None, merge_commit=None):
    return {
        "repo": repo, "number": number, "author": author, "merged_at": merged_at,
        "url": f"https://github.com/{repo}/pull/{number}", "body": body,
        "labels": list(labels), "label_events": list(label_events),
        "files": [{"path": path, "change": change} for path, change in files],
        "closing_issue_labels": [list(labels_) for labels_ in closing],
        "coauthors": list(coauthors), "milestone": milestone, "merge_commit": merge_commit,
    }


def issue(number, author, labels=(), label_events=(), triage=(), body="", repo=ENGINE,
          created_at=T0):
    return {
        "repo": repo, "number": number, "author": author, "created_at": created_at,
        "url": f"https://github.com/{repo}/issues/{number}", "body": body,
        "labels": list(labels), "label_events": list(label_events),
        "triage_events": list(triage),
    }


def discussion(number, author, participants=(), answer=None, repo=ENGINE, created_at=T0):
    return {
        "repo": repo, "number": number, "author": author, "created_at": created_at,
        "url": f"https://github.com/{repo}/discussions/{number}",
        "participants": list(participants), "answer": answer,
    }


def fixture_data(pulls=(), issues=(), discussions=(), tags=()):
    data = {"pulls": {}, "issues": {}, "discussions": {}, "tags": {ENGINE: list(tags)},
            "teams": TEAMS, "files": {f"{ENGINE}:BADGES.md": BADGES_MD.read_text()}}
    for kind, items in (("pulls", pulls), ("issues", issues), ("discussions", discussions)):
        for item in items:
            data[kind].setdefault(item["repo"], []).append(item)
    return data


def context(**kwargs):
    return Context(FixtureSource(fixture_data(**kwargs)), config())


def found(candidates, badge=None):
    return {(c.login, c.badge) for c in candidates if badge is None or c.badge == badge}
