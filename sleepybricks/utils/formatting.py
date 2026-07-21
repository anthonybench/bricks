"""Shared output formatting helpers for sleepybricks."""

from __future__ import annotations

import json
from typing import Callable, Sequence

import typer
from tabulate import tabulate


def renderTable(
    rows: Sequence[Sequence[object]],
    headers: Sequence[str],
    table_style: str,
) -> str:
    """Render rows as a tabulate table.

    Args:
        rows: Row sequences to render.
        headers: Column headers.
        table_style: Tabulate table format name (from the shared config).

    Returns:
        The rendered table string.
    """

    return tabulate(rows, headers=list(headers), tablefmt=table_style)


def _jsonKey(header: str) -> str:
    """Convert a column header into a machine-friendly JSON key.

    Args:
        header: The human-facing column header (e.g. ``"Job ID"``).

    Returns:
        A snake_case key (e.g. ``"job_id"``).
    """

    return header.strip().lower().replace(" ", "_")


def emitRows(
    rows: Sequence[Sequence[object]],
    headers: Sequence[str],
    *,
    label_fn: Callable[[str], str],
    table_style: str,
    as_json: bool,
) -> None:
    """Emit per-workspace result rows as either a table or JSON.

    By convention the first element of each row is the raw profile name. For
    table output it is decorated via ``label_fn`` (emoji + display name); for
    JSON output the raw profile is kept, since that is what pipelines want.

    Args:
        rows: Result rows; ``row[0]`` must be the raw profile name.
        headers: Column headers; ``headers[0]`` labels the profile column.
        label_fn: Maps a raw profile name to its decorated display label.
        table_style: Tabulate table format name.
        as_json: When ``True``, emit a JSON array of objects instead of a table.

    Returns:
        None.
    """

    if as_json:
        keys = [_jsonKey(header) for header in headers]
        payload = [dict(zip(keys, row)) for row in rows]
        typer.echo(json.dumps(payload, ensure_ascii=False, indent=2))
        return

    table_rows = [[label_fn(str(row[0])), *list(row)[1:]] for row in rows]
    typer.echo()
    typer.echo(tabulate(table_rows, headers=list(headers), tablefmt=table_style))
