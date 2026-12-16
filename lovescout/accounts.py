"""Parse a profile list or a text import into account rows."""
from __future__ import annotations


class AccountListError(ValueError):
    """The pasted list or file had no usable profile lines."""


def parse_accounts(text: str) -> list[tuple[str, str]]:
    """Return (label, profile_name) rows.

    Each line is a profile label, or ``label,profileName`` / ``label<tab>profileName``.
    Blank lines and ``#`` comments are ignored. Duplicate labels keep the first row.
    Labels are kept as typed. There is no email-format check.
    """
    rows: list[tuple[str, str]] = []
    seen: set[str] = set()
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        label, name = _split_line(line)
        label = label.strip()
        name = name.strip()
        if not label:
            continue
        key = label.casefold()
        if key in seen:
            continue
        seen.add(key)
        rows.append((label, name))
    if not rows:
        raise AccountListError("No profiles found.")
    return rows


def _split_line(line: str) -> tuple[str, str]:
    if "\t" in line:
        label, name = line.split("\t", 1)
        return label, name
    if "," in line:
        label, name = line.split(",", 1)
        return label, name
    return line, ""
