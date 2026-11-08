"""Core records shared across the bot."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Candidate:
    """A badge someone appears to have earned, with the evidence for it."""

    login: str
    badge: str
    evidence: str
    rule: str
    occurred_at: str
    note: str = ""

    @property
    def key(self):
        return (self.login.lower(), self.badge)

    def to_row(self, detected_at):
        row = {
            "login": self.login,
            "badge": self.badge,
            "evidence": self.evidence,
            "rule": self.rule,
            "occurred_at": self.occurred_at,
            "detected_at": detected_at,
        }
        if self.note:
            row["note"] = self.note
        return row


def row_key(row):
    return (row["login"].lower(), row["badge"])
