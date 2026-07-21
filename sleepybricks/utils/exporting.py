"""CSV export helpers for sleepybricks.

Uses the standard library ``csv`` module: the ``sql`` results are already
materialized as plain Python rows, so serializing them is trivial and needs no
heavyweight dataframe dependency (pandas/polars) — their speed advantages apply
to in-memory data processing, not to writing a handful of result rows to disk.
"""

from __future__ import annotations

import csv
from pathlib import Path
from typing import Sequence


def resolveCsvPath(raw_path: str) -> Path:
    """Ensure an output path ends with a ``.csv`` extension.

    A path already ending in ``.csv`` is returned unchanged. Any other path —
    whether it lacks an extension or has a different one — gets ``.csv``
    appended (e.g. ``out`` -> ``out.csv``, ``out.txt`` -> ``out.txt.csv``).

    Args:
        raw_path: The user-provided output path.

    Returns:
        The resolved path with a guaranteed ``.csv`` extension.
    """

    path = Path(raw_path).expanduser()
    if path.suffix.lower() == ".csv":
        return path
    return path.with_name(f"{path.name}.csv")


def writeCsvRows(
    output_path: Path,
    headers: Sequence[str],
    rows: Sequence[Sequence[object]],
) -> None:
    """Write a header row and data rows to a CSV file.

    Args:
        output_path: Destination CSV path (parent directories are created).
        headers: Column headers.
        rows: Data rows.

    Returns:
        None.
    """

    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(list(headers))
        writer.writerows(rows)
