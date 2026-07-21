"""Tests for the CSV export helpers."""

from __future__ import annotations

from pathlib import Path

from sleepybricks.utils.exporting import resolveCsvPath, writeCsvRows


def testResolveCsvPathAppendsWhenNoExtension() -> None:
    """A path with no extension gets ``.csv`` appended."""

    assert resolveCsvPath("out").name == "out.csv"


def testResolveCsvPathAppendsWhenDifferentExtension() -> None:
    """A path with a non-csv extension keeps it and gets ``.csv`` appended."""

    assert resolveCsvPath("out.txt").name == "out.txt.csv"


def testResolveCsvPathLeavesCsvUnchanged() -> None:
    """A path already ending in ``.csv`` is unchanged (case-insensitive)."""

    assert resolveCsvPath("out.csv").name == "out.csv"
    assert resolveCsvPath("out.CSV").name == "out.CSV"


def testWriteCsvRows(tmp_path: Path) -> None:
    """Rows are written with a header and created parent directories."""

    target = tmp_path / "nested" / "data.csv"
    writeCsvRows(target, ["a", "b"], [["1", "2"], ["3", "4"]])

    assert target.read_text(encoding="utf-8").splitlines() == ["a,b", "1,2", "3,4"]
