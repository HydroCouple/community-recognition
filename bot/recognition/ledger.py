"""The award record files in the community repository.

Bot-written (JSON Lines, one record per line):
  awards/log.jsonl       every badge awarded, with evidence; append-only
  awards/rejected.jsonl  proposals a badge reviewer rejected, with the reason
  awards/held.jsonl      proposals a badge reviewer deferred to a later week

Human-written (TOML):
  awards/manual.toml     badges proposed by named people
  awards/revoked.toml    badges removed by decision of the Executive Director
  awards/optout.toml     people who have left the contributors table
"""

import json
import subprocess
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from recognition.model import Candidate, row_key

LOG = "awards/log.jsonl"
REJECTED = "awards/rejected.jsonl"
HELD = "awards/held.jsonl"
MANUAL = "awards/manual.toml"
REVOKED = "awards/revoked.toml"
OPTOUT = "awards/optout.toml"
CONTRIBUTORS = "CONTRIBUTORS.md"
BRANCH = "awards/pending"


def parse_jsonl(text):
    return [json.loads(line) for line in (text or "").splitlines() if line.strip()]


def dump_jsonl(rows):
    return "".join(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n" for row in rows)


def git_show(repo_dir, ref, path):
    result = subprocess.run(["git", "-C", str(repo_dir), "show", f"{ref}:{path}"],
                            capture_output=True, text=True)
    return result.stdout if result.returncode == 0 else None


def ref_exists(repo_dir, ref):
    return subprocess.run(["git", "-C", str(repo_dir), "rev-parse", "--verify", "--quiet", ref],
                          capture_output=True).returncode == 0


@dataclass
class Records:
    log: list = field(default_factory=list)
    rejected: list = field(default_factory=list)
    held: list = field(default_factory=list)

    @classmethod
    def from_dir(cls, repo_dir):
        read = lambda name: parse_jsonl(_read(Path(repo_dir) / name))
        return cls(read(LOG), read(REJECTED), read(HELD))

    @classmethod
    def from_ref(cls, repo_dir, ref):
        read = lambda name: parse_jsonl(git_show(repo_dir, ref, name))
        return cls(read(LOG), read(REJECTED), read(HELD))

    def write(self, repo_dir):
        for name, rows in ((LOG, self.log), (REJECTED, self.rejected), (HELD, self.held)):
            path = Path(repo_dir) / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(dump_jsonl(rows))


def added_rows(base_rows, rows):
    """Rows present in `rows` but not in `base_rows`, in order."""
    seen = {json.dumps(row, sort_keys=True) for row in base_rows}
    return [row for row in rows if json.dumps(row, sort_keys=True) not in seen]


def _read(path):
    return path.read_text() if path.exists() else ""


def _toml(repo_dir, name):
    path = Path(repo_dir) / name
    if not path.exists():
        return {}
    with open(path, "rb") as fh:
        return tomllib.load(fh)


def load_manual(repo_dir):
    """Badges proposed by people. Each [[award]] needs login, badge, evidence, proposer."""
    candidates = []
    for entry in _toml(repo_dir, MANUAL).get("award", []):
        evidence = entry["evidence"]
        evidence = evidence if isinstance(evidence, list) else [evidence]
        note = entry.get("note", "")
        if len(evidence) > 1:
            note = "; ".join([note] + evidence[1:]) if note else "; ".join(evidence[1:])
        candidates.append(Candidate(
            entry["login"], entry["badge"], evidence[0], f"proposed by @{entry['proposer']}",
            str(entry.get("date", "")), note))
    return candidates


def load_revoked(repo_dir):
    return {(entry["login"].lower(), entry["badge"])
            for entry in _toml(repo_dir, REVOKED).get("revoked", [])}


def load_optout(repo_dir):
    return {entry["login"].lower() for entry in _toml(repo_dir, OPTOUT).get("optout", [])}


def awarded_keys(rows):
    return {row_key(row) for row in rows}
