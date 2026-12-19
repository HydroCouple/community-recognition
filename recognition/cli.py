"""Command-line entry points used by the GitHub workflows.

  detect    find badges and write the proposals onto the working tree
  command   apply /reject and /hold from a badge reviewer's comment
  notify    comment on the work behind newly awarded badges
  scroll    list badges awarded between two dates
  validate  check the human-edited award files
  authors   regenerate the engine's AUTHORS.md from its commit record
"""

import argparse
import json
import os
import sys
import tomllib
from collections import Counter
from dataclasses import replace
from datetime import date
from pathlib import Path

from recognition import authors as author_list
from recognition import commands as review
from recognition import notify as notifier
from recognition import scroll as scroller
from recognition.config import load_config
from recognition.github import GitHub, GitHubSource
from recognition.ledger import (BRANCH, CONTRIBUTORS, LOG, MANUAL, OPTOUT, REVOKED, Records,
                                added_rows, awarded_keys, load_manual, load_optout, load_revoked,
                                parse_jsonl, ref_exists, git_show)
from recognition.model import row_key
from recognition.pipeline import propose
from recognition.render import contributors_md, pr_body
from recognition.rules import Context, detect
from recognition.source import FixtureSource
from recognition.vocab import parse_badges


def _setup(args, need_source=True):
    repo_dir = Path(args.repo_dir)
    config = load_config(repo_dir / "badges" / "rules.toml")
    if args.fixtures:
        source = FixtureSource(json.loads(Path(args.fixtures).read_text()))
    elif need_source or not args.badges:
        source = GitHubSource(GitHub(), config.org)
    else:
        source = None
    if args.badges:
        badges_text = Path(args.badges).read_text()
    else:
        badges_text = source.file_text(config.engine, config.badges_file, config.engine_branch)
    return repo_dir, config, source, parse_badges(badges_text)


def _today(args):
    return date.fromisoformat(args.today) if args.today else date.today()


def _write_outputs(repo_dir, records, all_rows, vocab, config, pending, today, args, backfill=False):
    records.write(repo_dir)
    (repo_dir / CONTRIBUTORS).write_text(contributors_md(
        all_rows, vocab, config.badges_url, load_optout(repo_dir), load_revoked(repo_dir)))
    if args.out_body:
        Path(args.out_body).write_text(pr_body(pending, vocab, today, backfill))


def cmd_detect(args):
    repo_dir, config, source, vocab = _setup(args)
    today = _today(args)
    main = Records.from_dir(repo_dir)
    branch = (Records.from_ref(repo_dir, args.branch_ref)
              if ref_exists(repo_dir, args.branch_ref) else Records())
    previous = added_rows(main.log, branch.log)
    rejected = main.rejected + added_rows(main.rejected, branch.rejected)
    held = main.held + added_rows(main.held, branch.held)

    ctx = Context(source, config)
    candidates = [replace(c, login=config.canonical(c.login))
                  for c in detect(ctx) + load_manual(repo_dir)]
    pending, dropped = propose(candidates, vocab, awarded_keys(main.log), rejected, held,
                               load_revoked(repo_dir), load_optout(repo_dir), ctx.is_bot,
                               previous, today)

    _write_outputs(repo_dir, Records(main.log + pending, rejected, held), main.log + pending,
                   vocab, config, pending, today, args, args.backfill)
    summary = {"pending": len(pending),
               "by_badge": dict(Counter(row["badge"] for row in pending)),
               "dropped": dict(Counter(reason for _, reason in dropped))}
    if args.out_summary:
        Path(args.out_summary).write_text(json.dumps(summary, indent=2))
    print(json.dumps(summary, indent=2))
    return 0


def cmd_command(args):
    repo_dir, config, source, vocab = _setup(args)
    today = _today(args)
    body = os.environ.get(args.body_env, "")
    commands, errors = review.parse(body)
    if not commands and not errors:
        return 0
    if not args.fixtures:
        pull = source.github.rest("GET", f"/repos/{args.community_repo}/pulls/{args.pr}")
        head = (pull or {}).get("head", {})
        if head.get("ref") != BRANCH or head.get("repo", {}).get("full_name") != args.community_repo:
            print("Not the award pull request; ignoring.")
            return 0

    main = Records.from_ref(repo_dir, args.main_ref)
    branch = Records.from_dir(repo_dir)
    pending = added_rows(main.log, branch.log)
    approvers = set()
    for slug in config.teams("approvers"):
        approvers |= {login.lower() for login in source.team_members(slug)}

    pending, rejected, held, replies = review.apply(commands, args.actor, approvers, pending, today)
    records = Records(main.log + pending, branch.rejected + rejected, branch.held + held)
    _write_outputs(repo_dir, records, main.log + pending, vocab, config, pending, today, args,
                   args.backfill)
    reply = "\n".join(errors + replies)
    if args.out_reply:
        Path(args.out_reply).write_text(reply + "\n")
    print(reply)
    return 0


def cmd_notify(args):
    repo_dir, config, source, vocab = _setup(args)
    before = parse_jsonl(git_show(repo_dir, f"{args.merge}^", LOG))
    after = parse_jsonl(git_show(repo_dir, args.merge, LOG))
    rows = added_rows(before, after)
    plans = notifier.plan(rows, vocab, config.badges_url, set(config.repos))
    if args.dry_run or args.fixtures:
        for url, (_, _, _, body, _) in plans.items():
            print(f"--- {url}\n{body}\n")
        return 0
    print(f"posted {notifier.send(source.github, plans)} comment(s)")
    return 0


def cmd_scroll(args):
    repo_dir, config, source, vocab = _setup(args, need_source=False)
    awards = scroller.awards_between(repo_dir, args.since, args.until)
    text = scroller.render(awards, vocab, args.since, args.until)
    if args.out:
        Path(args.out).write_text(text)
    print(text)
    return 0


def validate(repo_dir, vocab):
    """Return a list of problems in the human-edited award files and the log."""
    problems = []

    def load(name):
        path = repo_dir / name
        if not path.exists():
            return {}
        try:
            with open(path, "rb") as fh:
                return tomllib.load(fh)
        except tomllib.TOMLDecodeError as error:
            problems.append(f"{name}: {error}")
            return {}

    for i, entry in enumerate(load(MANUAL).get("award", []), 1):
        where = f"{MANUAL} award {i}"
        for field in ("login", "badge", "evidence", "proposer"):
            if not entry.get(field):
                problems.append(f"{where}: missing {field}")
        if entry.get("badge") and entry["badge"] not in vocab:
            problems.append(f"{where}: {entry['badge']!r} is not a badge in BADGES.md")
        evidence = entry.get("evidence", [])
        evidence = evidence if isinstance(evidence, list) else [evidence]
        if any(not str(url).startswith("https://") for url in evidence):
            problems.append(f"{where}: evidence must be https:// links")
        if entry.get("badge") == "upstreamCredit" and len(evidence) < 2:
            problems.append(f"{where}: Upstream Credit needs evidence of both the use and the "
                            "attribution (two or more links)")
    for i, entry in enumerate(load(REVOKED).get("revoked", []), 1):
        for field in ("login", "badge", "decision"):
            if not entry.get(field):
                problems.append(f"{REVOKED} entry {i}: missing {field}")
    for i, entry in enumerate(load(OPTOUT).get("optout", []), 1):
        if not entry.get("login"):
            problems.append(f"{OPTOUT} entry {i}: missing login")
    try:
        rows = parse_jsonl((repo_dir / LOG).read_text() if (repo_dir / LOG).exists() else "")
        keys = [row_key(row) for row in rows]
        for key in {k for k in keys if keys.count(k) > 1}:
            problems.append(f"{LOG}: {key[0]} has {key[1]} more than once")
    except (ValueError, KeyError) as error:
        problems.append(f"{LOG}: {error}")
    return problems


def cmd_validate(args):
    repo_dir, config, source, vocab = _setup(args, need_source=False)
    problems = validate(repo_dir, vocab)
    for problem in problems:
        print(f"error: {problem}")
    if not problems:
        print(f"ok: {len(vocab)} badges in vocabulary; award files valid")
    return 1 if problems else 0


def cmd_authors(args):
    config = load_config(Path(args.repo_dir) / "badges" / "rules.toml")
    if args.fixtures:
        source = FixtureSource(json.loads(Path(args.fixtures).read_text()))
    else:
        source = GitHubSource(GitHub(), config.org)
    result = author_list.build(args.engine, config, source, args.rev)
    for warning in result.warnings:
        print(f"warning: {warning}", file=sys.stderr)
    changed = author_list.write(args.engine, result, check=args.check)
    counts = (f"{sum(len(people) for _, people in result.roles)} with roles, "
              f"{len(result.contributors)} contributors")
    if args.check:
        if changed:
            print(f"out of date: {', '.join(changed)} ({counts}); run without --check")
            return 1
        print(f"ok: up to date ({counts})")
        return 0
    print(f"{counts}; updated: {', '.join(changed) if changed else 'nothing'}")
    return 0


def build_parser():
    parser = argparse.ArgumentParser(prog="recognition")
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--repo-dir", default=".")
    common.add_argument("--badges", help="local BADGES.md (default: fetch from the engine repo)")
    common.add_argument("--fixtures", help="read GitHub data from a JSON file instead of the API")
    common.add_argument("--today", help="override today's date (YYYY-MM-DD)")
    sub = parser.add_subparsers(dest="command", required=True)

    detect_p = sub.add_parser("detect", parents=[common])
    detect_p.add_argument("--branch-ref", default=f"origin/{BRANCH}")
    detect_p.add_argument("--out-body")
    detect_p.add_argument("--out-summary")
    detect_p.add_argument("--backfill", action="store_true")
    detect_p.set_defaults(func=cmd_detect)

    command_p = sub.add_parser("command", parents=[common])
    command_p.add_argument("--actor", required=True)
    command_p.add_argument("--body-env", default="COMMENT_BODY",
                           help="environment variable holding the comment text")
    command_p.add_argument("--pr", type=int)
    command_p.add_argument("--community-repo", default=os.environ.get("GITHUB_REPOSITORY"))
    command_p.add_argument("--main-ref", default="origin/main")
    command_p.add_argument("--out-body")
    command_p.add_argument("--out-reply")
    command_p.add_argument("--backfill", action="store_true")
    command_p.set_defaults(func=cmd_command)

    notify_p = sub.add_parser("notify", parents=[common])
    notify_p.add_argument("--merge", required=True, help="the merge commit on main")
    notify_p.add_argument("--dry-run", action="store_true")
    notify_p.set_defaults(func=cmd_notify)

    scroll_p = sub.add_parser("scroll", parents=[common])
    scroll_p.add_argument("--since", required=True)
    scroll_p.add_argument("--until", required=True)
    scroll_p.add_argument("--out")
    scroll_p.set_defaults(func=cmd_scroll)

    validate_p = sub.add_parser("validate", parents=[common])
    validate_p.set_defaults(func=cmd_validate)

    authors_p = sub.add_parser("authors", help="regenerate the engine's AUTHORS.md")
    authors_p.add_argument("--repo-dir", default=".", help="this repository (for badges/rules.toml)")
    authors_p.add_argument("--engine", required=True, help="a checkout of openswmm.engine")
    authors_p.add_argument("--rev", default="HEAD", help="the release being prepared")
    authors_p.add_argument("--fixtures", help="read pull requests from a JSON file instead of the API")
    authors_p.add_argument("--check", action="store_true",
                           help="change nothing; exit 1 if a generated block is out of date")
    authors_p.set_defaults(func=cmd_authors)
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
