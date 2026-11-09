"""/reject and /hold, posted by badge reviewers on the award pull request.

Comment text is untrusted. It is matched against a strict pattern here and
never passed to a shell.
"""

import re
from dataclasses import dataclass
from datetime import timedelta

_COMMAND = re.compile(
    r"^/(?P<verb>reject|hold)\s+@?(?P<login>[A-Za-z0-9](?:[A-Za-z0-9-]{0,38}))"
    r"\s+(?P<badge>[A-Za-z][A-Za-z0-9]{0,40})(?:\s+(?P<reason>\S.{0,499}))?$"
)


@dataclass(frozen=True)
class Command:
    verb: str
    login: str
    badge: str
    reason: str


def parse(body):
    """Return (commands, errors) for every line that starts with /reject or /hold."""
    commands, errors = [], []
    for raw in body.splitlines():
        line = raw.strip()
        if not re.match(r"^/(reject|hold)\b", line):
            continue
        match = _COMMAND.match(line)
        if not match:
            errors.append(f"Couldn't read `{line[:80]}`. Use `/reject @login badgeKey reason` "
                          "or `/hold @login badgeKey`.")
            continue
        command = Command(match["verb"], match["login"], match["badge"], (match["reason"] or "").strip())
        if command.verb == "reject" and not command.reason:
            errors.append(f"`/reject @{command.login} {command.badge}` needs a reason.")
            continue
        commands.append(command)
    return commands, errors


def apply(commands, actor, approvers, pending, today):
    """Apply commands from `actor` to the pending proposals.

    Returns (pending, rejected rows to add, held rows to add, reply lines).
    """
    if actor.lower() not in approvers:
        return pending, [], [], [f"@{actor}, only badge reviewers can reject or hold proposals."]
    pending = list(pending)
    rejected, held, replies = [], [], []
    for command in commands:
        match = next((row for row in pending
                      if row["login"].lower() == command.login.lower()
                      and row["badge"] == command.badge), None)
        if not match:
            replies.append(f"No pending proposal for @{command.login} `{command.badge}`.")
            continue
        pending.remove(match)
        if command.verb == "reject":
            rejected.append({"login": match["login"], "badge": match["badge"],
                             "evidence": match["evidence"], "reason": command.reason,
                             "by": actor, "at": today.isoformat()})
            replies.append(f"Rejected @{match['login']} `{match['badge']}`: {command.reason}")
        else:
            until = (today + timedelta(days=7)).isoformat()
            held.append({"login": match["login"], "badge": match["badge"],
                         "until": until, "by": actor, "at": today.isoformat()})
            replies.append(f"Holding @{match['login']} `{match['badge']}` until {until}.")
    return pending, rejected, held, replies
