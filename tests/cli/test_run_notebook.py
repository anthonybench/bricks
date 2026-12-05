"""Tests for the ``run-notebook`` command."""

from __future__ import annotations

import json

import pytest
from databricks.sdk.service.workspace import Language
from typer.testing import CliRunner

import sleepybricks.cli.commands.run_notebook as run_nb_cmd
from sleepybricks.main import app
from tests.conftest import writeDatabricksConfig
from tests.fakes import FakeClient, cluster

runner = CliRunner()

NB = "/Users/me@example.com/my_nb"
NOTEBOOKS = {NB: (b"# Databricks notebook source", Language.PYTHON)}


def _patch(monkeypatch: pytest.MonkeyPatch, clients: dict[str, FakeClient]) -> None:
    monkeypatch.setattr(run_nb_cmd, "getClient", lambda profile: clients[profile])


def testSubmitsOneTimeRunOnPersonalCluster(env, monkeypatch: pytest.MonkeyPatch) -> None:
    """A one-time run is submitted on the personal cluster, with the run link shown."""

    writeDatabricksConfig(env.cfg, ["dev"])
    dev = FakeClient(
        workspace_notebooks=NOTEBOOKS,
        clusters=[cluster("personal_cluster", "15.4.x", cluster_id="pc-1")],
    )
    _patch(monkeypatch, {"dev": dev})

    result = runner.invoke(app, ["run-notebook", NB, "dev", "--param", "day=2026-12-04"])

    assert result.exit_code == 0, result.output
    [submitted] = dev.jobs.submitted
    [task] = submitted["tasks"]
    assert task.existing_cluster_id == "pc-1"
    assert task.notebook_task.notebook_path == NB
    assert task.notebook_task.base_parameters == {"day": "2026-12-04"}
    assert "submitted" in result.output
    assert "https://example.cloud.databricks.com/runs/7001" in result.output


def testNotesWhenClusterWillStart(env, monkeypatch: pytest.MonkeyPatch) -> None:
    """A stopped cluster is flagged as starting."""

    writeDatabricksConfig(env.cfg, ["dev"])
    dev = FakeClient(
        workspace_notebooks=NOTEBOOKS,
        clusters=[cluster("personal_cluster", "15.4.x", state="TERMINATED")],
    )
    _patch(monkeypatch, {"dev": dev})

    result = runner.invoke(app, ["run-notebook", NB, "dev"])

    assert "starting cluster" in result.output


def testMissingClusterSuggestsUpdateClusters(env, monkeypatch: pytest.MonkeyPatch) -> None:
    """Without the personal cluster, nothing runs and update-clusters is suggested."""

    writeDatabricksConfig(env.cfg, ["dev"])
    dev = FakeClient(workspace_notebooks=NOTEBOOKS)
    _patch(monkeypatch, {"dev": dev})

    result = runner.invoke(app, ["run-notebook", NB, "dev"])

    assert result.exit_code == 0
    assert dev.jobs.submitted == []
    assert "sleepybricks update-clusters dev" in result.output


def testRejectsNonNotebookAndMissingPath(env, monkeypatch: pytest.MonkeyPatch) -> None:
    """A plain file is refused, and a missing path is reported per workspace."""

    writeDatabricksConfig(env.cfg, ["dev", "stg"])
    clusters = [cluster("personal_cluster", "15.4.x")]
    dev = FakeClient(workspace_files={NB: b"raw"}, clusters=clusters)
    stg = FakeClient(clusters=clusters)
    _patch(monkeypatch, {"dev": dev, "stg": stg})

    result = runner.invoke(app, ["run-notebook", NB, "dev,stg", "--json"])

    rows = json.loads(result.output)
    assert rows[0]["status"] == "⚠️ not a notebook"
    assert "not found" in rows[1]["status"]
    assert dev.jobs.submitted == stg.jobs.submitted == []


def testWaitReportsOutcome(env, monkeypatch: pytest.MonkeyPatch) -> None:
    """--wait reports each run's final result."""

    writeDatabricksConfig(env.cfg, ["dev", "stg"])
    clusters = [cluster("personal_cluster", "15.4.x")]
    dev = FakeClient(workspace_notebooks=NOTEBOOKS, clusters=clusters)
    stg = FakeClient(workspace_notebooks=NOTEBOOKS, clusters=clusters)
    stg.jobs.result_state = "FAILED"
    _patch(monkeypatch, {"dev": dev, "stg": stg})

    result = runner.invoke(app, ["run-notebook", NB, "dev,stg", "--wait", "--json"])

    rows = json.loads(result.output)
    assert rows[0]["status"].startswith("✅ succeeded")
    assert rows[1]["status"].startswith("⚠️ FAILED")


def testBadParamIsRejected(env) -> None:
    """A --param without '=' is a usage error."""

    writeDatabricksConfig(env.cfg, ["dev"])

    result = runner.invoke(app, ["run-notebook", NB, "dev", "--param", "oops"])

    assert result.exit_code != 0
