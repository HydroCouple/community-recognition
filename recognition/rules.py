"""Detection rules: one function per automatically detected badge.

Each rule returns Candidates. A rule never decides an award; a badge reviewer
does, by merging the weekly award pull request.

Labels count only when applied by a member of the maintainers team who is not
the person the badge would go to. Membership is checked as it stands at run
time, because GitHub does not keep team-membership history.
"""

import re
from collections import defaultdict
from datetime import datetime, timedelta
from fnmatch import fnmatch

from recognition.model import Candidate

_DISCUSSION_URL = re.compile(r"https://github\.com/([\w.-]+/[\w.-]+)/discussions/(\d+)")


def parse_time(value):
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


class Context:
    def __init__(self, source, config):
        self.source = source
        self.config = config
        self._cache = {}

    def _cached(self, key, load):
        if key not in self._cache:
            self._cache[key] = load()
        return self._cache[key]

    def pulls(self, repo):
        return self._cached(("pulls", repo), lambda: self.source.merged_pulls(repo))

    def issues(self, repo):
        return self._cached(("issues", repo), lambda: self.source.issues(repo))

    def discussions(self, repo):
        return self._cached(("discussions", repo), lambda: self.source.discussions(repo))

    def members(self, group):
        def load():
            logins = set()
            for slug in self.config.teams(group):
                logins |= {login.lower() for login in self.source.team_members(slug)}
            return logins
        return self._cached(("team", group), load)

    def is_bot(self, login):
        login = login.lower()
        return login.endswith("[bot]") or login == "ghost" or login in self.config.ignored_logins

    def all_pulls(self):
        return [pull for repo in self.config.repos for pull in self.pulls(repo)]

    def release_dates(self):
        """Dates of the engine's x.y.0 release tags, oldest first."""
        def load():
            pattern = re.compile(self.config.release_tag_pattern)
            tags = [tag for tag in self.source.release_tags(self.config.engine)
                    if pattern.match(tag["name"])]
            return sorted(parse_time(tag["date"]) for tag in tags)
        return self._cached("releases", load)

    def window(self, when):
        """Index of the release window containing `when`.

        Window 0 ends at the first x.y.0 tag; the last window is still open.
        """
        when = parse_time(when) if isinstance(when, str) else when
        return sum(1 for date in self.release_dates() if date < when)


def recipients(ctx, pull):
    people = [pull["author"], *pull.get("coauthors", [])]
    return [login for login in dict.fromkeys(people) if not ctx.is_bot(login)]


def qualifying_label(ctx, item, labels, group="maintainers", exclude=()):
    """The earliest event applying one of `labels` by a member of `group`.

    The label must still be on the item, and the person who applied it must not
    be anyone in `exclude` (the would-be recipients).
    """
    labels = set(labels)
    if not labels & set(item["labels"]):
        return None
    members = ctx.members(group)
    excluded = {login.lower() for login in exclude}
    events = [
        event for event in item["label_events"]
        if event["label"] in labels
        and event["label"] in item["labels"]
        and event["actor"].lower() in members
        and event["actor"].lower() not in excluded
    ]
    return min(events, key=lambda event: event["created_at"]) if events else None


def _paths_match(path, patterns):
    return any(fnmatch(path, pattern) for pattern in patterns)


# Contribution ---------------------------------------------------------------

def first_flush(ctx, rule):
    first = {}
    for pull in sorted(ctx.all_pulls(), key=lambda pull: pull["merged_at"]):
        for login in recipients(ctx, pull):
            first.setdefault(login.lower(), (login, pull))
    return [Candidate(login, "firstFlush", pull["url"], "firstFlush", pull["merged_at"])
            for login, pull in first.values()]


def cipp(ctx, rule):
    label = rule.get("label", "bug")
    return [
        Candidate(login, "cipp", pull["url"], "cipp", pull["merged_at"])
        for pull in ctx.all_pulls()
        if any(label in labels for labels in pull["closing_issue_labels"])
        for login in recipients(ctx, pull)
    ]


def labeled_pull(badge):
    def rule_fn(ctx, rule):
        candidates = []
        for pull in ctx.all_pulls():
            people = recipients(ctx, pull)
            event = qualifying_label(ctx, pull, [rule["label"]], exclude=[pull["author"]])
            if not event:
                continue
            for login in people:
                if login.lower() != event["actor"].lower():
                    candidates.append(Candidate(login, badge, pull["url"], badge, pull["merged_at"],
                                                f"label `{rule['label']}` by @{event['actor']}"))
        return candidates
    return rule_fn


def base_flow(ctx, rule):
    needed = rule.get("consecutive_windows", 2)
    windows = defaultdict(dict)
    for pull in sorted(ctx.all_pulls(), key=lambda pull: pull["merged_at"]):
        index = ctx.window(pull["merged_at"])
        for login in recipients(ctx, pull):
            windows[login].setdefault(index, pull)
    candidates = []
    for login, by_window in windows.items():
        indexes = sorted(by_window)
        for i in range(len(indexes) - needed + 1):
            run = indexes[i:i + needed]
            if run[-1] - run[0] == needed - 1:
                pull = by_window[run[-1]]
                candidates.append(Candidate(login, "baseFlow", pull["url"], "baseFlow",
                                            pull["merged_at"]))
                break
    return candidates


# Files added or changed -----------------------------------------------------

def added_files(badge):
    def rule_fn(ctx, rule):
        candidates = []
        for pull in ctx.pulls(rule["repo"]):
            added = [f for f in pull["files"]
                     if f["change"] in ("ADDED", "COPIED") and _paths_match(f["path"], rule["paths"])]
            if not added:
                continue
            required = rule.get("require_any")
            if required and not any(_paths_match(f["path"], required) for f in pull["files"]):
                continue
            for login in recipients(ctx, pull):
                candidates.append(Candidate(login, badge, pull["url"], badge, pull["merged_at"]))
        return candidates
    return rule_fn


def unit_conversion(ctx, rule):
    return [
        Candidate(login, "unitConversion", pull["url"], "unitConversion", pull["merged_at"])
        for repo in rule.get("repos", ctx.config.repos)
        for pull in ctx.pulls(repo)
        if any(_paths_match(f["path"], rule["paths"]) for f in pull["files"])
        for login in recipients(ctx, pull)
    ]


def field_guide(ctx, rule):
    prefix = rule.get("milestone_prefix", "Tutorial series").lower()
    needed = rule.get("min_tutorials", 3)
    groups = defaultdict(list)
    for pull in ctx.pulls(rule["repo"]):
        milestone = pull.get("milestone")
        if not milestone or milestone["state"] != "CLOSED":
            continue
        if not milestone["title"].lower().startswith(prefix):
            continue
        if not any(f["change"] == "ADDED" and _paths_match(f["path"], rule["paths"])
                   for f in pull["files"]):
            continue
        groups[(pull["author"], milestone["url"])].append(pull)
    return [
        Candidate(author, "fieldGuide", url, "fieldGuide",
                  max(pull["merged_at"] for pull in pulls))
        for (author, url), pulls in groups.items()
        if len(pulls) >= needed and not ctx.is_bot(author)
    ]


# Issues ---------------------------------------------------------------------

def reporter(ctx, issue):
    """Who an issue's badges go to.

    An issue filed for someone else names them on its own line, for example
    "Reported by: @handle" (the field is set in [issues] in rules.toml). Without
    that line, the person who opened the issue is the reporter.
    """
    field = ctx.config.reported_by_field
    if field:
        match = re.search(rf"^\s*{re.escape(field)}:\s*@([A-Za-z0-9-]+(?:\[bot\])?)",
                          issue.get("body") or "",
                          re.IGNORECASE | re.MULTILINE)
        if match:
            return match.group(1)
    return issue["author"]


def labeled_issue(badge):
    def rule_fn(ctx, rule):
        labels = rule.get("labels") or [rule["label"]]
        group = rule.get("labeled_by", "maintainers")
        candidates = []
        for repo in ctx.config.repos:
            for issue in ctx.issues(repo):
                person = reporter(ctx, issue)
                if ctx.is_bot(person):
                    continue
                if rule.get("require_label") and rule["require_label"] not in issue["labels"]:
                    continue
                # Neither the reporter nor the person who filed for them may apply the label.
                event = qualifying_label(ctx, issue, labels, group,
                                         exclude=[issue["author"], person])
                if event:
                    note = f"label `{event['label']}` by @{event['actor']}"
                    if person.lower() != issue["author"].lower():
                        note += f"; filed by @{issue['author']} for @{person}"
                    candidates.append(Candidate(person, badge, issue["url"], badge,
                                                event["created_at"], note))
        return candidates
    return rule_fn


def cctv_crawl(ctx, rule):
    needed = rule.get("min_issues", 25)
    touched = defaultdict(dict)
    for repo in ctx.config.repos:
        for issue in ctx.issues(repo):
            for event in issue["triage_events"]:
                actor = event["actor"]
                if ctx.is_bot(actor) or actor.lower() == issue["author"].lower():
                    continue
                key = (actor, ctx.window(event["created_at"]))
                touched[key].setdefault(issue["url"], event["created_at"])
    candidates = []
    for (actor, _), issues in touched.items():
        if len(issues) >= needed:
            url, when = sorted(issues.items(), key=lambda item: item[1])[needed - 1]
            candidates.append(Candidate(actor, "cctvCrawl", url, "cctvCrawl", when,
                                        f"{len(issues)} issues triaged in one release cycle"))
    return candidates


def _linked_discussions(ctx, body):
    for repo, number in _DISCUSSION_URL.findall(body or ""):
        author = ctx.source.discussion_author(repo, int(number))
        if author:
            yield f"https://github.com/{repo}/discussions/{number}", author


def datum(ctx, rule):
    candidates = []
    for repo in ctx.config.repos:
        for issue in ctx.issues(repo):
            event = qualifying_label(ctx, issue, [rule["label"]],
                                     rule.get("labeled_by", "executive_director"))
            if not event:
                continue
            linked = list(_linked_discussions(ctx, issue["body"]))
            url, author = linked[0] if linked else (issue["url"], issue["author"])
            if not ctx.is_bot(author) and author.lower() != event["actor"].lower():
                candidates.append(Candidate(author, "datum", url, "datum", event["created_at"],
                                            f"accepted in {issue['url']}"))
    return candidates


def overflow_event(ctx, rule):
    candidates = []
    for repo in ctx.config.repos:
        for issue in ctx.issues(repo):
            event = qualifying_label(ctx, issue, [rule["label"]])
            if not event:
                continue
            for url, author in _linked_discussions(ctx, issue["body"]):
                if not ctx.is_bot(author) and author.lower() != event["actor"].lower():
                    candidates.append(Candidate(author, "overflowEvent", url, "overflowEvent",
                                                event["created_at"], f"roadmap item {issue['url']}"))
    return candidates


# Discussions ----------------------------------------------------------------

def _others(discussion):
    author = discussion["author"].lower()
    return {login for login in discussion["participants"] if login.lower() != author}


def ripple(ctx, rule):
    return [
        Candidate(d["author"], "ripple", d["url"], "ripple", d["created_at"])
        for repo in ctx.config.repos for d in ctx.discussions(repo)
        if not ctx.is_bot(d["author"])
        and len({p for p in _others(d) if not ctx.is_bot(p)}) >= rule.get("min_replies", 1)
    ]


def surcharge(ctx, rule):
    needed = rule.get("min_participants", 10)
    return [
        Candidate(d["author"], "surcharge", d["url"], "surcharge", d["created_at"],
                  f"{len(_others(d))} participants")
        for repo in ctx.config.repos for d in ctx.discussions(repo)
        if not ctx.is_bot(d["author"])
        and len({p for p in _others(d) if not ctx.is_bot(p)}) >= needed
    ]


def wet_weather_response(ctx, rule):
    needed = rule.get("min_answers", 3)
    span = timedelta(days=rule.get("window_days", 7))
    releases = ctx.release_dates()
    answers = defaultdict(list)
    for repo in ctx.config.repos:
        for d in ctx.discussions(repo):
            answer = d.get("answer")
            if not answer or ctx.is_bot(answer["author"]):
                continue
            if answer["chosen_by"].lower() == answer["author"].lower():
                continue
            when = parse_time(answer["created_at"])
            for release in releases:
                if release <= when < release + span:
                    answers[(answer["author"], release)].append((answer["created_at"], d["url"]))
    candidates = []
    for (login, release), found in answers.items():
        if len(found) >= needed:
            when, url = sorted(found)[needed - 1]
            candidates.append(Candidate(login, "wetWeatherResponse", url, "wetWeatherResponse",
                                        when, f"{len(found)} accepted answers in release week"))
    return candidates


def tributary(ctx, rule):
    field = re.compile(rf"{re.escape(rule.get('field', 'Referred by'))}:\s*@([A-Za-z0-9-]+)",
                       re.IGNORECASE)
    first = {}
    for pull in sorted(ctx.all_pulls(), key=lambda pull: pull["merged_at"]):
        first.setdefault(pull["author"].lower(), pull)
    candidates = []
    for author, pull in first.items():
        match = field.search(pull["body"])
        if not match or ctx.is_bot(pull["author"]):
            continue
        referrer = match.group(1)
        if referrer.lower() != author and not ctx.is_bot(referrer):
            candidates.append(Candidate(referrer, "tributary", pull["url"], "tributary",
                                        pull["merged_at"], f"referred @{pull['author']}"))
    return candidates


RULES = {
    "firstFlush": first_flush,
    "cipp": cipp,
    "trenchless": labeled_pull("trenchless"),
    "greenInfrastructure": labeled_pull("greenInfrastructure"),
    "asBuilt": labeled_pull("asBuilt"),
    "baseFlow": base_flow,
    "dyeTest": added_files("dyeTest"),
    "rainGauge": added_files("rainGauge"),
    "ratingCurve": added_files("ratingCurve"),
    "unitConversion": unit_conversion,
    "fieldGuide": field_guide,
    "smokeTest": labeled_issue("smokeTest"),
    "continuityError": labeled_issue("continuityError"),
    "leakDetection": labeled_issue("leakDetection"),
    "freeboard": labeled_issue("freeboard"),
    "cctvCrawl": cctv_crawl,
    "datum": datum,
    "overflowEvent": overflow_event,
    "ripple": ripple,
    "surcharge": surcharge,
    "wetWeatherResponse": wet_weather_response,
    "tributary": tributary,
}


def detect(ctx):
    """Run every enabled rule and return all candidates."""
    candidates = []
    for key, rule_fn in RULES.items():
        if ctx.config.rule_enabled(key):
            candidates.extend(rule_fn(ctx, ctx.config.rule(key)))
    return candidates
