"""Tests for the ``snippets`` command."""

from __future__ import annotations

from types import SimpleNamespace

from typer.testing import CliRunner

from sleepybricks.main import app
from tests.conftest import writeDatabricksConfig

runner = CliRunner()


def testSnippetsPathsPrintsReference() -> None:
    """`snippets paths` prints the paths cheat sheet, no workspace needed."""

    result = runner.invoke(app, ["snippets", "paths"])

    assert result.exit_code == 0
    assert "dbfs:/" in result.output
    assert "/dbfs/" in result.output
    assert "/Repos/" in result.output
    assert "/Volumes/" in result.output


def testSnippetsUnknownTopicIsGraceful() -> None:
    """An unknown topic exits 1 and lists the available topics."""

    result = runner.invoke(app, ["snippets", "bogus"])

    assert result.exit_code == 1
    assert "Unknown snippet 'bogus'" in result.output
    assert "paths" in result.output


def testSnippetsWorkspacesListsConfiguredProfiles(env: SimpleNamespace) -> None:
    """`snippets workspaces` shows display name, profile, URL, and cloud."""

    writeDatabricksConfig(env.cfg, ["dev", "stg"])

    result = runner.invoke(app, ["snippets", "workspaces"])

    assert result.exit_code == 0
    # Profiles and their display names (from the default sleepyconfig snippet).
    assert "dev" in result.output
    assert "Development" in result.output
    assert "stg" in result.output
    # URL + cloud derived from the host (…cloud.databricks.com -> aws).
    assert "dev.example.cloud.databricks.com" in result.output
    assert "aws" in result.output


def testSnippetsWorkspacesGracefulWhenConfigMissing(env: SimpleNamespace) -> None:
    """`snippets workspaces` exits 1 when ~/.databrickscfg is absent."""

    result = runner.invoke(app, ["snippets", "workspaces"])

    assert result.exit_code == 1
    assert "Databricks config not found" in result.output
