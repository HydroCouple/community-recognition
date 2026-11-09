"""Read the badge vocabulary from the engine's BADGES.md.

BADGES.md is a protected file, so it is the single source of truth for which
badges exist. A badge row is a five-column table row whose last cell is a
backticked key, for example:

| 🧪 | <a id="dye-test"></a>**Dye Test** | Added a verification case ... | Detected | `dyeTest` |
"""

import re
from dataclasses import dataclass

_ROW = re.compile(r"^\|(.+)\|$")
_KEY = re.compile(r"`([A-Za-z][A-Za-z0-9]*)`")
_ANCHOR = re.compile(r'<a id="([^"]+)"></a>')
_NAME = re.compile(r"\*\*(.+?)\*\*")


@dataclass(frozen=True)
class Badge:
    key: str
    name: str
    symbol: str
    anchor: str
    category: str


def parse_badges(text):
    """Return badges keyed by bot key, in document order."""
    badges = {}
    category = ""
    for raw in text.splitlines():
        line = raw.strip()
        if line.startswith("### "):
            category = line[4:].strip()
            continue
        match = _ROW.match(line)
        if not match:
            continue
        cells = [cell.strip() for cell in match.group(1).split("|")]
        if len(cells) != 5:
            continue
        key = _KEY.fullmatch(cells[4])
        if not key:
            continue
        key = key.group(1)
        anchor = _ANCHOR.search(cells[1])
        name = _NAME.search(cells[1])
        if not anchor or not name:
            raise ValueError(f"badge {key!r} needs an anchor and a bold name")
        if key in badges:
            raise ValueError(f"badge {key!r} is listed twice")
        badges[key] = Badge(key, name.group(1), cells[0], anchor.group(1), category)
    if not badges:
        raise ValueError("no badges found; is this BADGES.md?")
    return badges
