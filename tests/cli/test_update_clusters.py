"""Tests for the ``update-clusters`` command."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from typer.testing import CliRunner

import sleepybricks.cli.commands.update_clusters as clusters_cmd
from sleepybricks.main import app
from tests.conftest import writeDatabricksConfig
from tests.fakes import FakeClient, cluster, policy

runner = CliRunner()

LATEST = "15.4.x-scala2.12"
POLICY = "Personal Compute"  # matches the default bricks_personal_cluster_policy
NAME = "personal_cluster"  # matches the default bricks_personal_cluster_name


def testCreatesAndPinsWhenMissing(env, monkeypatch: pytest.MonkeyPatch) -> None:
    """A missing cluster is created and pinned."""

    writeDatabricksConfig(env.cfg, ["dev"])
    fake = FakeClient(policies=[policy(POLICY)], clusters=[], latest_lts=LATEST)
    monkeypatch.setattr(clusters_cmd, "getClient", lambda profile: fake)

    result = runner.invoke(app, ["update-clusters", "dev"])

    assert result.exit_code == 0
    assert len(fake.clusters.created) == 1
    assert fake.clusters.created[0]["cluster_name"] == NAME
    assert fake.clusters.created[0]["spark_version"] == LATEST
    assert fake.clusters.pinned == ["new-1"]
    assert "created + pinned" in result.output


def testRebuildsWhenOldVersion(env, monkeypatch: pytest.MonkeyPatch) -> None:
    """An out-of-date cluster is unpinned, deleted, rebuilt, and pinned."""

    writeDatabricksConfig(env.cfg, ["dev"])
    old = cluster(NAME, "13.3.x-scala2.12", cluster_id="old")
    fake = FakeClient(policies=[policy(POLICY)], clusters=[old], latest_lts=LATEST)
    monkeypatch.setattr(clusters_cmd, "getClient", lambda profile: fake)

    result = runner.invoke(app, ["update-clusters", "dev"])

    assert result.exit_code == 0
    assert fake.clusters.unpinned == ["old"]
    assert fake.clusters.permanently_deleted == ["old"]
    assert len(fake.clusters.created) == 1
    assert fake.clusters.pinned == ["new-1"]
    assert "rebuilt" in result.output


def testPinsWhenUpToDate(env, monkeypatch: pytest.MonkeyPatch) -> None:
    """An up-to-date cluster is simply (re)pinned, not rebuilt."""

    writeDatabricksConfig(env.cfg, ["dev"])
    current = cluster(NAME, LATEST, cluster_id="cur")
    fake = FakeClient(policies=[policy(POLICY)], clusters=[current], latest_lts=LATEST)
    monkeypatch.setattr(clusters_cmd, "getClient", lambda profile: fake)

    result = runner.invoke(app, ["update-clusters", "dev"])

    assert result.exit_code == 0
    assert fake.clusters.created == []
    assert fake.clusters.pinned == ["cur"]
    assert "up to date" in result.output


def testErrorsWhenPolicyMissing(env, monkeypatch: pytest.MonkeyPatch) -> None:
    """A missing cluster policy is reported gracefully and nothing is built."""

    writeDatabricksConfig(env.cfg, ["dev"])
    fake = FakeClient(policies=[], clusters=[], latest_lts=LATEST)
    monkeypatch.setattr(clusters_cmd, "getClient", lambda profile: fake)

    result = runner.invoke(app, ["update-clusters", "dev"])

    assert result.exit_code == 0
    assert fake.clusters.created == []
    assert f"policy '{POLICY}' not found" in result.output
