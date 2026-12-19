"""Load badges/rules.toml."""

import tomllib
from dataclasses import dataclass
from pathlib import Path


@dataclass
class Config:
    data: dict

    @property
    def org(self):
        return self.data["project"]["org"]

    @property
    def engine(self):
        return self.data["project"]["engine"]

    @property
    def lab(self):
        return self.data["project"]["lab"]

    @property
    def repos(self):
        return self.data["project"]["repos"]

    @property
    def engine_branch(self):
        return self.data["project"].get("engine_branch", "main")

    @property
    def badges_file(self):
        return self.data["project"].get("badges_file", "BADGES.md")

    @property
    def release_tag_pattern(self):
        return self.data["project"]["release_tag_pattern"]

    @property
    def badges_url(self):
        return f"https://github.com/{self.engine}/blob/{self.engine_branch}/{self.badges_file}"

    def teams(self, name):
        return self.data["teams"][name]

    @property
    def ignored_logins(self):
        return {login.lower() for login in self.data.get("bots", {}).get("ignore", [])}

    @property
    def aliases(self):
        return {old.lower(): new for old, new in self.data.get("aliases", {}).items()}

    def canonical(self, login):
        """The account a person's badges are recorded under."""
        return self.aliases.get(login.lower(), login)

    @property
    def reported_by_field(self):
        """The issue-body field naming who an issue was filed for (empty to turn it off)."""
        return self.data.get("issues", {}).get("reported_by_field", "Reported by")

    def rule(self, key):
        return self.data.get("rules", {}).get(key, {})

    def rule_enabled(self, key):
        return self.rule(key).get("enabled", True)


def load_config(path):
    with open(Path(path), "rb") as fh:
        return Config(tomllib.load(fh))
