"""Tests for the ``about`` command."""

from __future__ import annotations

from typer.testing import CliRunner

from sleepybricks.main import app

runner = CliRunner()


def testAboutPrintsPublicLinks() -> None:
    """`about` prints the PyPI and GitHub URLs (no workspace/credentials needed)."""

    result = runner.invoke(app, ["about"])

    assert result.exit_code == 0
    assert "https://pypi.org/project/sleepybricks/" in result.output
    assert "github.com/anthonybench/bricks" in result.output
