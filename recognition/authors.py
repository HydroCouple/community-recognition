"""Generate the engine's AUTHORS.md from the people on its merged pull requests.

Under the IP and Contribution Policy (section 13.1), AUTHORS.md lists everyone
whose contribution has been merged, regenerated at each release. People are
identified and listed by their GitHub username, and no email address is read
or recorded. This module fills two marked blocks:

  roles         one section per heading in ROSTER.md (Lead developer, Maintainers, ...)
  contributors  everyone else with merged work, by GitHub username

A contributor is the author or a co-author of a merged pull request whose merge
commit is part of the release. Co-authors come from Co-authored-by trailers that
GitHub links to an account, the same data badge detection uses. Inputs, all in
the engine repository unless noted:

  merged pull requests  from GitHub (or a fixture), with their merge commits
  local git             to check which merge commits the release contains
  authors.toml          output files, and credit for work merged under someone
                        else's commit or outside a pull request
  ROSTER.md             roles; a person appears once, under the first role listing them
  CLA-SIGNATORIES.md    checked, not changed: a warning names anyone without a row
  badges/rules.toml (this repository)
                        [bots] ignore list and [aliases], shared with badge detection

Each output file holds marked blocks, and only those blocks are rewritten:

  <!-- BEGIN GENERATED: contributors -->
  ...
  <!-- END GENERATED: contributors -->
"""

import re
import subprocess
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

AUTHORS_TOML = "authors.toml"
ROSTER = "ROSTER.md"
CLA_SIGNATORIES = "CLA-SIGNATORIES.md"
BLOCKS = ("roles", "contributors")

_LOGIN = re.compile(r"@([A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?)")
_BLOCK = "<!-- BEGIN GENERATED: {name} -->\n{body}<!-- END GENERATED: {name} -->"
_BLOCK_RE = "<!-- BEGIN GENERATED: {name} -->\n.*?<!-- END GENERATED: {name} -->"


@dataclass
class Person:
    login: str
    name: str = ""                                  # roles only, from ROSTER.md
    about: str = ""                                 # roles only, ROSTER.md's optional third column
    pulls: list = field(default_factory=list)       # merged pull request numbers
    credited: list = field(default_factory=list)    # credit entries from authors.toml


# Git ------------------------------------------------------------------------

def commit_exists(repo, sha):
    return subprocess.run(["git", "-C", str(repo), "cat-file", "-e", f"{sha}^{{commit}}"],
                          capture_output=True).returncode == 0


def is_ancestor(repo, sha, rev):
    return subprocess.run(["git", "-C", str(repo), "merge-base", "--is-ancestor", sha, rev],
                          capture_output=True).returncode == 0


# Inputs ---------------------------------------------------------------------

def load_toml(path):
    with open(path, "rb") as fh:
        return tomllib.load(fh)


def parse_roster(text):
    """[(role heading, [(name, login, about)])] from ROSTER.md's Name | GitHub tables.

    A third column, when a table has one, describes what the person did.
    """
    roles, current = [], None
    for raw in text.splitlines():
        line = raw.strip()
        if line.startswith("## "):
            current = (line[3:].strip(), [])
            roles.append(current)
            continue
        if current is None or not line.startswith("|"):
            continue
        cells = [cell.strip() for cell in line.strip("|").split("|")]
        if len(cells) < 2 or set(cells[0]) <= set("-: ") or cells[0].lower() == "name":
            continue
        login = _LOGIN.search(cells[1])
        if login:
            about = cells[2] if len(cells) > 2 else ""
            current[1].append((cells[0], login.group(1), about))
    return [(heading, people) for heading, people in roles if people]


def parse_signatories(text):
    """Lower-cased GitHub logins in the first column of CLA-SIGNATORIES.md's table."""
    logins = set()
    for raw in text.splitlines():
        line = raw.strip()
        if not line.startswith("|"):
            continue
        first = line.strip("|").split("|")[0].strip()
        if not first or set(first) <= set("-: ") or first.lower().startswith("github"):
            continue
        match = _LOGIN.search(first) or re.fullmatch(r"([A-Za-z0-9-]+)", first)
        if match:
            logins.add(match.group(1).lower())
    return logins


# Building the lists ---------------------------------------------------------

def is_bot(config, login):
    login = login.lower()
    return login.endswith("[bot]") or login == "ghost" or login in config.ignored_logins


@dataclass
class Result:
    roles: list            # [(heading, [Person])]
    contributors: list     # [Person], by login
    warnings: list


def build(engine, config, source, rev="HEAD"):
    engine = Path(engine)
    data = load_toml(engine / AUTHORS_TOML)
    warnings = []
    people = {}

    def add(login):
        login = config.canonical(login)
        return people.setdefault(login.lower(), Person(login))

    missing = []
    for pull in source.merged_pulls(config.engine):
        sha = pull.get("merge_commit")
        if not sha:
            continue
        if not commit_exists(engine, sha):
            missing.append(pull["number"])
            continue
        if not is_ancestor(engine, sha, rev):
            continue
        for login in [pull["author"], *pull.get("coauthors", [])]:
            if not is_bot(config, login):
                add(login).pulls.append(pull["number"])
    if missing:
        warnings.append(f"merge commits of {len(missing)} merged pull request(s) are not in "
                        f"the local checkout (fetch, then run again): "
                        + ", ".join(f"#{n}" for n in sorted(missing)))

    for i, entry in enumerate(data.get("credit", []), 1):
        where = f"{AUTHORS_TOML} credit {i}"
        absent = [key for key in ("login", "evidence", "note") if not entry.get(key)]
        if absent:
            raise ValueError(f"{where}: missing {', '.join(absent)}")
        for sha in entry["evidence"]:
            if not commit_exists(engine, sha):
                raise ValueError(f"{where}: evidence {sha} is not a commit in {engine}")
            if not is_ancestor(engine, sha, rev):
                warnings.append(f"{where}: evidence {sha} is not part of {rev}")
        add(entry["login"]).credited.append(entry)

    roles, placed = [], set()
    roster_path = engine / ROSTER
    roster = parse_roster(roster_path.read_text()) if roster_path.exists() else []
    for heading, members in roster:
        listed = []
        for name, login, about in members:
            login = config.canonical(login)
            if login.lower() in placed:
                continue
            placed.add(login.lower())
            listed.append(Person(login, name, about))
        if listed:
            roles.append((heading, listed))

    contributors = sorted((p for key, p in people.items() if key not in placed),
                          key=lambda p: p.login.lower())

    signatories_path = engine / CLA_SIGNATORIES
    if signatories_path.exists():
        signed = parse_signatories(signatories_path.read_text())
        for person in [p for _, members in roles for p in members] + contributors:
            if person.login.lower() not in signed:
                warnings.append(f"{CLA_SIGNATORIES}: no row for @{person.login}")

    return Result(roles, contributors, warnings)


# Rendering ------------------------------------------------------------------

def _handle(login):
    return f"[@{login}](https://github.com/{login})"


def _avatar(login):
    return f'<img src="https://github.com/{login}.png?size=48" width="24" height="24" alt=""/> '


def render_blocks(result, avatars=True):
    avatar = _avatar if avatars else lambda login: ""
    roles = "\n\n".join(f"## {heading}\n\n" + "\n".join(
                            f"- {avatar(p.login)}{p.name} ({_handle(p.login)})"
                            + (f", {p.about}" if p.about else "") for p in members)
                        for heading, members in result.roles)
    return {
        "roles": roles + "\n" if roles else "",
        "contributors": "".join(f"- {avatar(p.login)}{_handle(p.login)}\n"
                                for p in result.contributors),
    }


def fill(text, blocks, path="file"):
    """Replace each marked block present in text; return the new text and the names filled."""
    filled = []
    for name, body in blocks.items():
        pattern = re.compile(_BLOCK_RE.format(name=re.escape(name)), re.DOTALL)
        if pattern.search(text):
            text = pattern.sub(lambda _: _BLOCK.format(name=name, body=body), text)
            filled.append(name)
    if not filled:
        raise ValueError(f"{path} has no GENERATED blocks")
    return text, filled


def write(engine, result, check=False):
    """Fill every output file listed in authors.toml; return the paths that changed."""
    engine = Path(engine)
    outputs = load_toml(engine / AUTHORS_TOML).get("outputs", ["AUTHORS.md"])
    changed = []
    for relative in outputs:
        path = engine / relative
        old = path.read_text()
        # The engine's documentation check allows only images kept in the repository.
        blocks = render_blocks(result, avatars=not relative.startswith("docs/"))
        new, _ = fill(old, blocks, relative)
        if new != old:
            changed.append(relative)
            if not check:
                path.write_text(new)
    return changed
