"""Tests for the ``put-file`` command."""

from __future__ import annotations

from pathlib import Path

import pytest
from databricks.sdk.service.workspace import ImportFormat, Language
from typer.testing import CliRunner

import sleepybricks.cli.commands.put_file as put_file_cmd
from sleepybricks.main import app
from tests.conftest import writeDatabricksConfig
from tests.fakes import FakeClient

runner = CliRunner()


def _localFile(tmp_path: Path, name: str = "notebook.py") -> Path:
    path = tmp_path / name
    path.write_text("print('hi')\n", encoding="utf-8")
    return path


def testUploadsNotebookToWorkspaceAsNotebook(
    env, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A .py file sent to the workspace is imported as a notebook (SOURCE format)."""

    writeDatabricksConfig(env.cfg, ["dev"])
    fake = FakeClient()
    monkeypatch.setattr(put_file_cmd, "getClient", lambda profile: fake)
    local = _localFile(tmp_path, "notebook.py")

    result = runner.invoke(app, ["put-file", str(local), "/Users/me/notebook", "dev"])

    assert result.exit_code == 0
    assert fake.workspace.uploaded == [("/Users/me/notebook", True)]
    assert fake.workspace.upload_formats == [
        ("/Users/me/notebook", ImportFormat.SOURCE, Language.PYTHON)
    ]
    assert fake.dbfs.uploaded == []
    assert "uploaded → notebook" in result.output


def testUploadsNonNotebookToWorkspaceAsFile(
    env, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A non-notebook extension falls back to AUTO (stored as a workspace file)."""

    writeDatabricksConfig(env.cfg, ["dev"])
    fake = FakeClient()
    monkeypatch.setattr(put_file_cmd, "getClient", lambda profile: fake)
    local = _localFile(tmp_path, "data.txt")

    result = runner.invoke(app, ["put-file", str(local), "/Users/me/data.txt", "dev"])

    assert result.exit_code == 0
    assert fake.workspace.upload_formats == [("/Users/me/data.txt", ImportFormat.AUTO, None)]
    assert "uploaded → workspace" in result.output


def testUploadsToFilestorePath(env, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """A /FileStore destination uses the DBFS API."""

    writeDatabricksConfig(env.cfg, ["dev"])
    fake = FakeClient()
    monkeypatch.setattr(put_file_cmd, "getClient", lambda profile: fake)
    local = _localFile(tmp_path)

    result = runner.invoke(app, ["put-file", str(local), "/FileStore/tmp/notebook.py", "dev"])

    assert result.exit_code == 0
    assert fake.dbfs.uploaded == [("/FileStore/tmp/notebook.py", True)]
    assert fake.workspace.uploaded == []
    assert "uploaded → dbfs" in result.output


def testMissingLocalFileIsRejected(env, tmp_path: Path) -> None:
    """A non-existent local file is rejected before any upload."""

    writeDatabricksConfig(env.cfg, ["dev"])

    result = runner.invoke(app, ["put-file", str(tmp_path / "nope.py"), "/Users/me/x.py", "dev"])

    assert result.exit_code != 0
