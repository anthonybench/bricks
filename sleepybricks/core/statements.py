"""Pure helpers for splitting multi-statement SQL input.

The Statement Execution API runs exactly one statement per call and keeps no
session between calls. The ``sql`` command therefore splits its input on ``;``
and runs the pieces in order, tracking ``USE`` statements itself so the active
catalog/schema carries over the way it would in the SQL editor.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

# Characters that open a quoted region in which ``;`` is literal.
_QUOTES = {"'", '"', "`"}

# ``USE CATALOG c`` / ``USE SCHEMA s`` / ``USE DATABASE s`` / ``USE s`` / ``USE c.s``.
# Identifiers may be backtick-quoted.
_IDENT = r"(?:`(?:[^`]|``)+`|[^\s.`;]+)"
_USE_RE = re.compile(
    rf"^\s*USE\s+(?:(?P<kind>CATALOG|SCHEMA|DATABASE)\s+)?"
    rf"(?P<name>{_IDENT}(?:\.{_IDENT})?)\s*$",
    re.IGNORECASE,
)


def _isBlank(statement: str) -> bool:
    """Return whether a statement is empty once comments and whitespace are removed."""

    without_block = re.sub(r"/\*.*?\*/", "", statement, flags=re.DOTALL)
    without_line = re.sub(r"--[^\n]*", "", without_block)
    return not without_line.strip()


def splitStatements(sql: str) -> list[str]:
    """Split SQL text into individual statements on top-level ``;``.

    Semicolons inside single/double-quoted strings, backtick-quoted identifiers,
    ``--`` line comments, and ``/* */`` block comments are not separators.
    Backslash escapes and doubled quote characters inside quotes are honored.
    Empty and comment-only pieces are dropped.

    Args:
        sql: The raw SQL text.

    Returns:
        The statements in order, stripped, without their trailing ``;``.
    """

    statements: list[str] = []
    current: list[str] = []
    i = 0
    length = len(sql)
    quote: str | None = None

    while i < length:
        char = sql[i]
        nxt = sql[i + 1] if i + 1 < length else ""

        if quote is not None:
            current.append(char)
            if char == "\\" and quote != "`" and nxt:
                current.append(nxt)
                i += 2
                continue
            if char == quote:
                if nxt == quote:  # doubled quote is an escaped literal quote
                    current.append(nxt)
                    i += 2
                    continue
                quote = None
            i += 1
            continue

        if char == "-" and nxt == "-":
            end = sql.find("\n", i)
            end = length if end == -1 else end
            current.append(sql[i:end])
            i = end
            continue

        if char == "/" and nxt == "*":
            end = sql.find("*/", i + 2)
            end = length if end == -1 else end + 2
            current.append(sql[i:end])
            i = end
            continue

        if char in _QUOTES:
            quote = char
            current.append(char)
            i += 1
            continue

        if char == ";":
            statements.append("".join(current))
            current = []
            i += 1
            continue

        current.append(char)
        i += 1

    statements.append("".join(current))
    return [statement.strip() for statement in statements if not _isBlank(statement)]


@dataclass(frozen=True)
class UseTarget:
    """The catalog and/or schema a ``USE`` statement switches to.

    Attributes:
        catalog: The new default catalog, or ``None`` if unchanged.
        schema: The new default schema, or ``None`` if unchanged.
    """

    catalog: str | None
    schema: str | None


def _unquote(identifier: str) -> str:
    """Strip backtick quoting from an identifier."""

    if identifier.startswith("`") and identifier.endswith("`"):
        return identifier[1:-1].replace("``", "`")
    return identifier


def _splitQualified(name: str) -> list[str]:
    """Split ``a.b`` on the dot that isn't inside backticks."""

    parts: list[str] = []
    current: list[str] = []
    in_tick = False
    for char in name:
        if char == "`":
            in_tick = not in_tick
        if char == "." and not in_tick:
            parts.append("".join(current))
            current = []
            continue
        current.append(char)
    parts.append("".join(current))
    return [_unquote(part) for part in parts]


def parseUse(statement: str) -> UseTarget | None:
    """Recognize a ``USE`` statement and return what it switches to.

    Comments are stripped before matching. ``USE CATALOG c`` sets the catalog;
    ``USE SCHEMA s``, ``USE DATABASE s`` and bare ``USE s`` set the schema; a
    qualified ``c.s`` sets both.

    Args:
        statement: A single SQL statement.

    Returns:
        The :class:`UseTarget`, or ``None`` when the statement is not a ``USE``.
    """

    without_block = re.sub(r"/\*.*?\*/", " ", statement, flags=re.DOTALL)
    cleaned = re.sub(r"--[^\n]*", " ", without_block)
    match = _USE_RE.match(cleaned)
    if match is None:
        return None

    kind = (match.group("kind") or "").upper()
    parts = _splitQualified(match.group("name"))
    if kind == "CATALOG":
        return UseTarget(catalog=parts[0], schema=None) if len(parts) == 1 else None
    if len(parts) == 2:
        return UseTarget(catalog=parts[0], schema=parts[1])
    return UseTarget(catalog=None, schema=parts[0])
