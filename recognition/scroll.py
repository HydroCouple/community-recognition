"""The badge scroll: every badge awarded between two dates, such as two releases.

The award date is the date the approving merge reached main, read from git
history, so it doesn't depend on anything the bot wrote.
"""

import subprocess
from collections import OrderedDict

from recognition.ledger import LOG, added_rows, git_show, parse_jsonl


def awards_between(repo_dir, start, end):
    """[(award date, row)] for rows added to the log on main between start and end (ISO dates)."""
    out = subprocess.run(
        ["git", "-C", str(repo_dir), "log", "--first-parent", "--reverse",
         "--format=%H %cI", "--", LOG],
        capture_output=True, text=True, check=True).stdout
    awards = []
    for line in out.splitlines():
        sha, when = line.split(" ", 1)
        day = when[:10]
        if not (start <= day < end):
            continue
        before = parse_jsonl(git_show(repo_dir, f"{sha}^", LOG))
        after = parse_jsonl(git_show(repo_dir, sha, LOG))
        awards.extend((day, row) for row in added_rows(before, after))
    return awards


def render(awards, vocab, start, end, excluded=("capitalImprovement",)):
    lines = [f"# Badge scroll: {start} to {end}", ""]
    by_category = OrderedDict()
    for day, row in awards:
        if row["badge"] in excluded or row["badge"] not in vocab:
            continue
        by_category.setdefault(vocab[row["badge"]].category, []).append(row)
    if not by_category:
        lines.append("*No badges were awarded in this period.*")
    for category, rows in by_category.items():
        lines += [f"## {category}", ""]
        for row in rows:
            badge = vocab[row["badge"]]
            lines.append(f"- {badge.symbol} **{badge.name}**: @{row['login']}")
        lines.append("")
    return "\n".join(lines) + "\n"
