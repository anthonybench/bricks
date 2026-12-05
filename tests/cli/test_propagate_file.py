"""Tests for the ``propagate-file`` command."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from databricks.sdk.service.workspace import ImportFormat, Language
from typer.testing import CliRunner

import sleepybricks.cli.commands.propagate_file as propagate_cmd
from sleepybricks.main import app
from tests.conftest import writeDatabricksConfig
from tests.fakes import FakeClient

runner = CliRunner()

PATH = "/Users/dingus@bingus.com/my_notebook"


def testPropagateNotebookImportsAsNotebook(env, monkeypatch: pytest.MonkeyPatch) -> None:
    """A notebook source is written to targets as a notebook (SOURCE + language)."""

    writeDatabricksConfig(env.cfg, ["dev", "qa"])
    source = FakeClient(
        workspace_notebooks={PATH: (b"# Databricks notebook source", Language.PYTHON)}
    )
    qa = FakeClient()
    clients = {"dev": source, "qa": qa}
    monkeypatch.setattr(propagate_cmd, "getClient", lambda profile: clients[profile])

    result = runner.invoke(app, ["propagate-file", "dev", PATH, "qa"])

    assert result.exit_code == 0
    assert qa.workspace.upload_formats == [(PATH, ImportFormat.SOURCE, Language.PYTHON)]
    assert "created" in result.output


def testPropagateFileStaysFile(env, monkeypatch: pytest.MonkeyPatch) -> None:
    """A plain-file source is written to targets with AUTO (not a notebook)."""

    writeDatabricksConfig(env.cfg, ["dev", "qa"])
    clients = {"dev": FakeClient(workspace_files={PATH: b"raw"}), "qa": FakeClient()}
    monkeypatch.setattr(propagate_cmd, "getClient", lambda profile: clients[profile])

    result = runner.invoke(app, ["propagate-file", "dev", PATH, "qa"])

    assert result.exit_code == 0
    assert clients["qa"].workspace.upload_formats == [(PATH, ImportFormat.AUTO, None)]


def testPropagateCreatesAndOverwrites(env, monkeypatch: pytest.MonkeyPatch) -> None:
    """The source file is written to targets, logging created vs overwritten."""

    writeDatabricksConfig(env.cfg, ["dev", "qa", "stg"])
    source = FakeClient(workspace_files={PATH: b"notebook-source"})
    qa = FakeClient()  # no file -> created
    stg = FakeClient(workspace_files={PATH: b"stale"})  # has file -> overwritten
    clients = {"dev": source, "qa": qa, "stg": stg}
    monkeypatch.setattr(propagate_cmd, "getClient", lambda profile: clients[profile])

    result = runner.invoke(app, ["propagate-file", "dev", PATH, "qa,stg"])

    assert result.exit_code == 0
    assert qa.workspace.uploaded == [(PATH, True)]
    assert stg.workspace.uploaded == [(PATH, True)]
    assert "created" in result.output
    assert "overwritten" in result.output


def testPropagateJsonOutput(env, monkeypatch: pytest.MonkeyPatch) -> None:
    """--json reports each target keyed by the raw profile."""

    import json

    writeDatabricksConfig(env.cfg, ["dev", "qa"])
    clients = {"dev": FakeClient(workspace_files={PATH: b"x"}), "qa": FakeClient()}
    monkeypatch.setattr(propagate_cmd, "getClient", lambda profile: clients[profile])

    result = runner.invoke(app, ["propagate-file", "dev", PATH, "qa", "--json"])

    assert result.exit_code == 0
    assert json.loads(result.output) == [
        {
            "workspace": "qa",
            "path": PATH,
            "status": "✅ created",
            "link": f"https://example.cloud.databricks.com/#workspace{PATH}",
        }
    ]


def testPropagateAbortsWhenSourceMissing(env, monkeypatch: pytest.MonkeyPatch) -> None:
    """If the source file can't be read, nothing is written and it exits 1."""

    writeDatabricksConfig(env.cfg, ["dev", "qa"])
    qa = FakeClient()
    clients = {"dev": FakeClient(), "qa": qa}  # source has no file
    monkeypatch.setattr(propagate_cmd, "getClient", lambda profile: clients[profile])

    result = runner.invoke(app, ["propagate-file", "dev", PATH, "qa"])

    assert result.exit_code == 1
    assert "Failed to read" in result.output
    assert qa.workspace.uploaded == []


def testPropagateRejectsMultipleSources(env) -> None:
    """A comma-separated source is rejected."""

    writeDatabricksConfig(env.cfg, ["dev", "qa", "stg"])

    result = runner.invoke(app, ["propagate-file", "dev,stg", PATH, "qa"])

    assert result.exit_code != 0


def testPropagateGracefulWhenSourceProfileUnknown(env, monkeypatch: pytest.MonkeyPatch) -> None:
    """An unknown source profile is reported before any read."""

    writeDatabricksConfig(env.cfg, ["qa"])  # 'dev' is not defined

    result = runner.invoke(app, ["propagate-file", "dev", PATH, "qa"])

    assert result.exit_code == 1
    assert "dev" in result.output


def testPropagateLinksToWrittenObjects(env, monkeypatch: pytest.MonkeyPatch) -> None:
    """Each successful target shows a link built from that target's host."""

    writeDatabricksConfig(env.cfg, ["dev", "qa"])
    clients = {
        "dev": FakeClient(workspace_files={PATH: b"raw"}),
        "qa": FakeClient(host="https://qa.cloud.databricks.com/"),
    }
    monkeypatch.setattr(propagate_cmd, "getClient", lambda profile: clients[profile])

    result = runner.invoke(app, ["propagate-file", "dev", PATH, "qa"])

    assert result.exit_code == 0
    assert f"https://qa.cloud.databricks.com/#workspace{PATH}" in result.output
