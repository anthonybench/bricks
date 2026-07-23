"""Tests for the ``snippets`` command."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from typer.testing import CliRunner

import sleepybricks.cli.commands.snippets as snippets_cmd
from sleepybricks.main import app
from tests.conftest import writeDatabricksConfig
from tests.fakes import FakeClient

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


def testSnippetsWorkspacesListsConfiguredProfiles(
    env: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`snippets workspaces` shows display name, profile, URL, cloud, and region."""

    writeDatabricksConfig(env.cfg, ["dev", "stg"])
    monkeypatch.setattr(
        snippets_cmd, "getClient", lambda profile: FakeClient(default_zone="us-west-2a")
    )

    result = runner.invoke(app, ["snippets", "workspaces"])

    assert result.exit_code == 0
    # Profiles and their display names (from the default sleepyconfig snippet).
    assert "dev" in result.output
    assert "Development" in result.output
    assert "stg" in result.output
    # URL + cloud derived from the host (…cloud.databricks.com -> aws).
    assert "dev.example.cloud.databricks.com" in result.output
    assert "aws" in result.output
    # Region derived from the zones API (us-west-2a -> us-west-2).
    assert "us-west-2" in result.output


def testSnippetsWorkspacesRegionFallsBackWhenUnavailable(
    env: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Region degrades to '-' when the zones lookup fails (e.g. non-AWS/no auth)."""

    writeDatabricksConfig(env.cfg, ["dev"])

    def _boom(profile: str):
        raise RuntimeError("no zones here")

    monkeypatch.setattr(snippets_cmd, "getClient", _boom)

    result = runner.invoke(app, ["snippets", "workspaces"])

    assert result.exit_code == 0
    assert "dev" in result.output


def testRegionFromZoneDerivation() -> None:
    """AWS/GCP zone shapes reduce to their region; 'auto'/empty give '-'."""

    assert snippets_cmd._regionFromZone("us-west-2a") == "us-west-2"
    assert snippets_cmd._regionFromZone("us-east-1b") == "us-east-1"
    assert snippets_cmd._regionFromZone("us-central1-a") == "us-central1"
    assert snippets_cmd._regionFromZone("auto") == "-"
    assert snippets_cmd._regionFromZone("") == "-"


def testSnippetsWorkspacesGracefulWhenConfigMissing(env: SimpleNamespace) -> None:
    """`snippets workspaces` exits 1 when ~/.databrickscfg is absent."""

    result = runner.invoke(app, ["snippets", "workspaces"])

    assert result.exit_code == 1
    assert "Databricks config not found" in result.output
